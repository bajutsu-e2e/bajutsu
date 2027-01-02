"""The device pool.

Lease a device per scenario (a single-device run is a pool of one). The per-platform lease shape —
relaunch, device control, network observation, teardown — comes from the `Environment` seam, so the
pool never branches on the actuator name (BE-0009 Phase 0).
"""

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from bajutsu.common.backend_cli import simctl
from bajutsu.common.backends import (
    capabilities_for_run,
    default_available,
    resolve_evidence_providers,
    select_actuator,
    select_actuator_for_scenario,
)
from bajutsu.common.backends import make_driver as _make_driver
from bajutsu.common.config import Effective, resolve_preconditions
from bajutsu.common.drivers import base
from bajutsu.common.drivers.webview import DomSource
from bajutsu.common.evidence import FileSink
from bajutsu.common.evidence.network import Collector, NetworkCollector, _no_transitions
from bajutsu.common.evidence.patterns import PatternCounter
from bajutsu.common.evidence.redaction import Redactor
from bajutsu.common.evidence.sink import RunArtifactWriter
from bajutsu.common.orchestrator import DeviceControl, RelaunchFn, SkippedCapture
from bajutsu.common.orchestrator.evidence_rules import requested_intervals

# `device_control` / `device_relauncher` live with the platform lifecycle now; re-exported so
# `from bajutsu.common.runner import device_control, device_relauncher` keeps its import unchanged.
from bajutsu.common.platform_lifecycle import (
    LOOPBACK,
    CollectorHost,
    ProvisionProfile,
    RunEnvironment,
    device_control,
    device_relauncher,
    environment_for,
)
from bajutsu.common.platform_lifecycle.prestart import Prestart
from bajutsu.common.report import git_revision, run_provenance
from bajutsu.common.run_identity.stamp import RunIdentity
from bajutsu.common.runner.launch import ReadinessResult, await_ready, launch_driver
from bajutsu.common.runner.recovery import guarded_teardown
from bajutsu.common.runner.types import Lease, LeaseFn, _no_crash_artifacts
from bajutsu.common.scenario import Scenario, dump_scenario_file, redact_totp_secrets
from bajutsu.common.scenario.fixture_refs import fixture_digests

__all__ = ["device_control", "device_pool", "device_relauncher"]

_logger = logging.getLogger(__name__)


def _fallback_collector(
    make_driver: Callable[..., base.Driver], provider_name: str, udid: str
) -> Collector:
    """The read-only fallback provider's network collector (BE-0020)."""
    provider = make_driver(provider_name, udid)
    if not isinstance(provider, base.EvidenceProvider):
        raise TypeError(f"network provider {provider_name!r} cannot supply a collector")
    return provider.network_collector()


def _no_bridge() -> None:
    pass


def _chain(first: Callable[[], None], then: Callable[[], None]) -> Callable[[], None]:
    """One teardown that runs `first` and then `then`, even when `first` raises."""

    def _both() -> None:
        try:
            first()
        finally:
            then()

    return _both


def _alloc_zorder(lease_env: object) -> tuple[int, str] | None:
    """Reserve the port and per-run secret the in-app `nativeZ` responder answers on (BE-0355).

    One per lease, like the WebView bridge, so parallel devices never contend. The responder is a
    listener inside the app under test and iOS loopback is not isolated between apps, so it is given
    a fresh secret to require rather than left open to any co-resident process.
    """
    if getattr(lease_env, "observes_network_via_driver", lambda: False)():
        return None
    import secrets
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    return port, secrets.token_urlsafe(16)


def device_pool(
    udids: list[str],
    backends: list[str],
    eff: Effective,
    run_dir: Path,
    *,
    network: bool = False,
    log_predicate: str | None = None,
    log_subsystem: str | None = None,
    log_level: str = "info",
    secret_values: list[str] | None = None,
    provision: ProvisionProfile | None = None,
    identity: RunIdentity | None = None,
    pattern_counter: PatternCounter | None = None,
    available: Callable[[str], bool] = default_available,
    env_run: simctl.RunFn = simctl.real_run,
    make_driver: Callable[..., base.Driver] = _make_driver,
    evidence_providers: Callable[
        [list[str], str, Callable[[str], bool], frozenset[str]],
        tuple[dict[str, str], dict[str, str]],
    ] = resolve_evidence_providers,
) -> tuple[LeaseFn, Callable[[], None]]:
    """A pool of N≥1 devices for (parallel) runs.

    `lease(eff, scenario)` leases a free udid (blocking until one frees up), launches the app
    pointed at that device's own network collector, and returns a `Lease` whose evidence sink
    (interval recordings under `run_dir`), relaunch, and device control are all bound to the leased
    device; `Lease.release()` terminates the app and returns the udid to the pool. A single-device
    run is just a pool of one, so network collection / interval evidence / device control work the
    same whether `workers` is 1 or N. The only shared state is the thread-safe free-device queue and
    the collectors / catalog maps, whose only in-lease writes re-key one exclusively-leased device
    onto its replacement, so leases need no lock.

    Args:
        udids: The devices to pool; the web backend ignores these (one browser lane).
        backends: Requested platforms/actuators; the first available one is selected.
        eff: The resolved target config.
        run_dir: Where each lease's interval evidence is written.
        network: Observe network traffic — iOS starts one HTTP collector per device up front; web
            hooks the page per lease.
        log_predicate: An `os_log` predicate for captured iOS device logs. None applies the
            capture's default filter.
        log_subsystem: The app log subsystem to capture. None captures none.
        log_level: The `log stream --level` for captured device logs.
        secret_values: Raw secret values to redact from evidence.
        pattern_counter: The run's `redact.patterns` match counter, shared by every lease's sink.
        provision: The device provider's readiness report (BE-0236) — a cloud device handed over
            already booted / with the app installed lets the environment skip that setup. None (the
            local provider's inert profile) runs the full per-platform bring-up, unchanged.
        identity: The run's build and source identity (BE-0506), folded into each lease's
            provenance stamp. Read once by the caller, so a rebuild mid-run changes nothing.
        available: Actuator-availability probe, injectable for tests.
        env_run: The subprocess runner for simctl, injectable for tests.
        make_driver: Builds a backend's driver; injectable so a test can supply a read-only
            evidence provider's driver (BE-0020).
        evidence_providers: Resolves the read-only evidence provider per gap kind (BE-0020),
            injectable for tests; defaults to the same-platform resolver.

    Returns:
        A `(lease, shutdown)` pair: `lease` leases a device for one scenario; `shutdown` stops every
        device's collector.
    """
    pool = _DevicePool(
        udids=udids,
        backends=backends,
        eff=eff,
        run_dir=run_dir,
        network=network,
        log_predicate=log_predicate,
        log_subsystem=log_subsystem,
        log_level=log_level,
        secret_values=secret_values,
        provision=provision,
        identity=identity,
        pattern_counter=pattern_counter,
        available=available,
        env_run=env_run,
        make_driver=make_driver,
        evidence_providers=evidence_providers,
    )
    return pool.lease, pool.shutdown


@dataclass(kw_only=True)
class _DevicePool:
    """The state every lease of one `device_pool` shares, and the run-end sweep over it."""

    udids: list[str]
    backends: list[str]
    eff: Effective
    run_dir: Path
    network: bool
    log_predicate: str | None
    log_subsystem: str | None
    log_level: str
    secret_values: list[str] | None
    provision: ProvisionProfile | None
    identity: RunIdentity | None
    pattern_counter: PatternCounter | None
    available: Callable[[str], bool]
    env_run: simctl.RunFn
    make_driver: Callable[..., base.Driver]
    evidence_providers: Callable[
        [list[str], str, Callable[[str], bool], frozenset[str]],
        tuple[dict[str, str], dict[str, str]],
    ]

    def __post_init__(self) -> None:
        # Actuator selection is now per scenario (BE-0240): a lease resolves the cheapest actuator each
        # scenario can run on. Pool-level facts (device catalog, network-observation strategy, the
        # pre-started collectors) are *platform*-level — identical for every actuator on the platform — so a
        # representative `pool_actuator`
        # (availability-only, no scenario) reads them off one environment; nothing below branches on the
        # actuator name.
        pool_actuator = select_actuator(self.backends, self.available)
        self.pool_env: RunEnvironment = environment_for(
            pool_actuator,
            self.udids[0] if self.udids else "",
            self.env_run,
            provision=self.provision,
        )
        # Resolve the device model / OS once up front (static per device) so each result can name the
        # simulator it ran on in the report; best-effort, so a missing catalog just omits it. A
        # driver-observed platform (web) has no device catalog.
        self.catalog = self.pool_env.device_catalog()
        # Resolve the git revision once (a subprocess) and reuse it across leases; the per-scenario
        # BE-0049 provenance stamp below folds it in so a first-wait timeout diagnostic is self-contained
        # (BE-0231 Unit 1). The full run manifest still recomputes the same stamp post-run.
        self.git_rev = git_revision()
        self.free: queue.Queue[str] = queue.Queue()
        for udid in self.udids:
            self.free.put(udid)
        # One collector per device (its own reserved-band port, not an OS ephemeral one — see
        # `start_bridgeable`), started up front and reused across leases (cleared per scenario by the
        # run loop). If a start fails mid-setup, stop the ones already started so we don't leak
        # listening sockets. Only the external-receiver path (the device backends) pre-starts these; a
        # driver-observed platform (web) has no up-front receiver and hooks its collector to the page
        # built per lease instead. `run/cli.py`'s `_channel_available_for` mirrors this condition to
        # decide whether BE-0365's control channel can be armed for a scenario, so a change to which
        # runs pre-start a collector has to be reflected there too.
        self.collectors: dict[str, NetworkCollector] = {}
        # Resolved once, before any collector starts or any device is touched: a real iOS device that no
        # host address can be offered to fails here, naming the setting that fixes it.
        self.collector_host = (
            self.pool_env.collector_host(self.eff)
            if self.network and not self.pool_env.observes_network_via_driver()
            else CollectorHost()
        )
        if self.network and not self.pool_env.observes_network_via_driver():
            self._start_collectors()
        # One warm resident per device, kept across leases so its cold startup is paid once per device
        # rather than once per scenario (BE-0291) — the same "start it once, reuse it" shape as the
        # per-device collectors above. Keyed by udid and tagged with the actuator it was started for, so
        # a scenario that resolves to a *different* actuator on the device tears the warm one down before
        # the new actuator's environment starts (the one-actuator-per-device rule, BE-0240). Only an
        # environment that reports `has_reusable_resident()` (the Simulator XCUITest runner) is cached;
        # every other backend leaves this empty and its per-lease teardown unchanged. Access needs no
        # lock for the same reason the free queue and collectors don't: a udid is leased exclusively (it
        # is out of `free` for the whole lease), so this device's entry is only ever touched by that
        # lease, and `shutdown()` runs after every worker has joined.
        self.warm: dict[str, tuple[str, RunEnvironment, base.Driver]] = {}
        # Which udids this run has already cold-spawned at least once, so a *fresh* env built for one is a
        # respawn. This covers only the eviction path: a warm resume that fails drops the resident
        # (`warm.pop` below), so the retry is a cache miss (`cached is None`) that builds a fresh env — with
        # no instance history, it needs this signal to take the tighter respawn ceiling. The far more
        # common mid-run-crash path keeps the *same* env (the dead resident stays warm-cached, the retry
        # reuses it and respawns cold in place), which the env's own `_cold_spawned_before` catches instead.
        # Scoped to this pool, so a long-lived `serve` process (many runs) never carries one run's
        # spawn history into the next run's first cold start. Same no-lock reasoning as `warm`/`free`: a
        # udid is leased exclusively for the whole lease.
        self.ever_spawned: set[str] = set()
        # The first *wiring* defect (not an expected process failure — `guarded_teardown` already warns
        # those away) a lease's own end-of-lease teardown hit, across every lease this pool ever ran.
        # `release()` cannot raise it directly: that would replace the scenario's own result and skip
        # `free.put(udid)`, the exact leak this item exists to close. So it stashes the defect here
        # instead and `shutdown()` raises it once the run's last release and every warm/collector
        # teardown are done — the same "swallow to finish the work, surface once it's safe to" shape
        # `shutdown()`'s own sweep already uses. Without this, a teardown that is *structurally*
        # impossible (a coding bug, not a runner that happened to be gone) would warn once per scenario
        # forever and never fail a run — for a backend with no warm resident (web, adb), this is the
        # *only* teardown that ever runs, so nothing else could catch it (BE-0342). Concurrent releases
        # across leases (BE-0009: the pool serves `ThreadPoolExecutor` workers) write this under a lock;
        # `shutdown()` reads it only after every worker has joined, so it needs none there.
        self.lease_defect_lock = threading.Lock()
        self.lease_defect: Exception | None = None

    def _start_collectors(self) -> None:
        """Start one collector per device, stopping those already started if one fails."""
        try:
            for udid in self.udids:
                collector = NetworkCollector()
                # Only a backend whose bridge mirrors this number onto the device (Android's `adb
                # reverse`) constrains which port is usable; the reserved band is scoped to it so a
                # platform sharing the host's loopback keeps the OS-chosen port it always had.
                if self.pool_env.mirrors_collector_port_on_device():
                    collector.start_bridgeable()
                elif self.collector_host.bind == LOOPBACK:
                    collector.start()
                else:
                    collector.start(host=self.collector_host.bind)
                self.collectors[udid] = collector
        except Exception:
            # A socket already stopped for one device must not stop the rollback of the rest, or
            # replace the original bind failure the operator needs to see — the same reasoning as
            # every other collector-stop site this module guards (BE-0342). Each holds a port from
            # the reserved band, not an OS ephemeral one, so a socket left open here is held for the
            # rest of this (possibly long-lived `serve`) process.
            for started_udid, started_collector in self.collectors.items():
                guarded_teardown(
                    started_collector.stop,
                    mid_run=True,
                    what=f"stopping the collector on {started_udid} after a failed start",
                )
            raise

    def record_lease_defect(self, udid: str, exc: Exception) -> None:
        """Hold the first wiring defect a lease's end hit, for `shutdown` to raise."""
        with self.lease_defect_lock:
            if self.lease_defect is None:
                self.lease_defect = exc
            else:
                _logger.error(
                    "tearing down the environment on %s at the lease's end failed",
                    udid,
                    exc_info=exc,
                )

    def lease(self, eff: Effective, scenario: Scenario) -> Lease:
        """Lease a free device for one scenario, blocking until one frees up."""
        return _DeviceLease(self, eff, scenario).open()

    def shutdown(self) -> None:
        """Stop every warm resident and collector the pool kept across leases."""
        # The run set is over: terminate every warm resident the pool kept across leases (BE-0291 Unit
        # 3 — ownership moved from the lease to the pool). An expected teardown failure on one device
        # (the app already gone, xcrun unreachable) is logged and skipped so the rest — and the
        # collector sockets below — still come down. A wiring defect must still fail loudly, but not
        # before the rest of the sweep and the collector sockets have come down: `mid_run=False`'s
        # usual immediate propagation would otherwise leak every later device's runner and every
        # collector socket. Only the *first* such defect is what `raise defect` below reports; a
        # later one is not silently dropped either — it gets its own log line (BE-0342).
        defect: Exception | None = None
        for udid, (_actuator, env, driver) in self.warm.items():

            def _tear_warm(env: RunEnvironment = env, driver: base.Driver = driver) -> None:
                env.teardown(driver, self.eff)

            try:
                guarded_teardown(
                    _tear_warm,
                    mid_run=False,
                    what=f"tearing down the warm runner on {udid}",
                )
            except Exception as exc:
                if defect is None:
                    defect = exc
                else:
                    _logger.exception(
                        "tearing down the warm runner on %s failed", udid, exc_info=exc
                    )
        self.warm.clear()
        # A collector socket failing to stop is the same risk as a device's teardown failing: it must
        # not stop the sweep, and it must not silently swallow a defect already held from above. Also
        # routed through `guarded_teardown`, so an expected process failure here (the socket already
        # gone) is warned like the device loop's, not treated as a defect of its own.
        for udid, collector in self.collectors.items():
            try:
                guarded_teardown(
                    collector.stop,
                    mid_run=False,
                    what=f"stopping the collector on {udid}",
                )
            except Exception as exc:
                if defect is None:
                    defect = exc
                else:
                    _logger.exception("stopping the collector on %s failed", udid, exc_info=exc)
        # A lease's own end-of-lease wiring defect happened before any of this sweep — `release()`
        # stashed it instead of raising it, so it is this run's *first* defect even though it is
        # checked last here; anything this sweep found is a later one, logged rather than dropped.
        if self.lease_defect is not None:
            if defect is not None:
                _logger.error("tearing down a warm runner or collector failed", exc_info=defect)
            defect = self.lease_defect
        if defect is not None:
            raise defect


class _DeviceLease:
    """One scenario's hold on one device: what it launched, and how to give it back."""

    def __init__(self, pool: _DevicePool, eff: Effective, scenario: Scenario) -> None:
        self.pool = pool
        self.eff = eff
        self.scenario = scenario
        self.udid = pool.free.get()
        # `open`'s `try` is not yet in force, so a failure while preparing returns the device here;
        # otherwise it stays out of `free` and a later lease blocks forever.
        try:
            self._prepare()
        except BaseException:
            pool.free.put(self.udid)
            raise

    def _prepare(self) -> None:
        """Resolve what this lease will run on, and reset its per-lease resources."""
        # Resolve the actuator for *this* scenario — the cheapest one its own steps can run on
        # (BE-0240). The single-actuator-per-device rule is unchanged; its unit
        # narrows from "one CLI invocation" to "one scenario execution" — still exactly one actuator
        # on the leased device at any instant, never a mid-scenario swap.
        self.actuator = select_actuator_for_scenario(
            self.pool.backends, self.scenario, self.pool.available
        )
        # Reuse this device's warm resident when the scenario resolves to the same actuator; on an
        # actuator switch, tear the warm one down before the new actuator's environment starts (the
        # pool now owns that teardown — BE-0291 Unit 3). A cache miss builds a fresh environment.
        cached = self.pool.warm.get(self.udid)
        if cached is not None and cached[0] != self.actuator:
            _cached_actuator, cached_env, cached_driver = self.pool.warm.pop(self.udid)
            # Guarded like every other teardown site this module shares through `guarded_teardown`
            # (the failed-resume eviction in `_abort`, `_release`'s own sites, and `shutdown()`'s loops):
            # if the cached runner already crashed between leases, `_discard_runner()`'s `terminate()`
            # can raise `ProcessLookupError` (an `OSError`). A runner that happened to be gone must
            # not fail the lease (`mid_run=True`), the same reasoning as the failed-resume eviction
            # there (BE-0342).
            guarded_teardown(
                lambda: cached_env.teardown(cached_driver, self.eff),
                mid_run=True,
                what=f"tearing down the warm runner on {self.udid} for an actuator switch",
            )
            cached = None
        # A fresh env built for a udid already brought up once this run is a respawn (a prior warm
        # resume failed and evicted the resident), so it gets the tighter respawn readiness ceiling. A
        # cache hit reuses the warm env, which self-detects an in-place respawn (`_cold_spawned_before`),
        # so `respawn` there is moot — this signal is only for the fresh-env eviction path.
        is_respawn = cached is None and self.udid in self.pool.ever_spawned
        self.lease_env: RunEnvironment = (
            cached[1]
            if cached is not None
            else environment_for(
                self.actuator,
                self.udid,
                self.pool.env_run,
                provision=self.pool.provision,
                respawn=is_respawn,
            )
        )
        # A same-platform, read-only provider for an evidence kind this actuator can't supply
        # (BE-0020), resolved per scenario now that the actuator is. Today `network` is covered by web
        # (native) and both iOS actuators (the app-side `BAJUTSU_COLLECTOR`), so this resolves to
        # nothing in production; it activates when a platform gains a network-native actuator.
        # Judged against the route's own capabilities, so a real iOS device names the simctl
        # evidence it cannot record (BE-0467).
        providers, self.skipped = self.pool.evidence_providers(
            self.pool.backends,
            self.actuator,
            self.pool.available,
            capabilities_for_run(self.actuator, self.eff, self.udid),
        )
        self.network_provider = providers.get("network") if self.pool.network else None
        # Only a kind this scenario asked for is a gap worth disclosing. `network` never is: a run
        # that collects it gets it natively or from the app-side collector the pool started above,
        # which supplies it without the actuator advertising the capability.
        wanted = set(requested_intervals(self.scenario, self.eff.capture))
        # Grows as each lease in this device group claims a gap, so a later member repeats neither
        # the anchor's disclosure nor a sibling's.
        self.disclosed = set(wanted)
        self.skipped_captures = [
            SkippedCapture(kind=kind, reason=reason)
            for kind, reason in self.skipped.items()
            if kind in wanted
        ]
        # The collector to stop on release (the web page hook, or a BE-0020 fallback) — not the
        # pre-started HTTP receivers, which are reused and stopped in shutdown(). Released on a setup
        # failure too, so one launch failure neither leaks a socket nor starves later leases.
        self.release_collector: Collector | None = None

        # Teardown for the device-side collector bridge (Android's `adb reverse`, BE-0283); a no-op on
        # platforms that need none. Released on failure too, so a failed launch never leaks a tunnel.
        self.release_bridge: Callable[[], None] = _no_bridge

        # The environment/driver this attempt launched, remembered so `_abort` can tear it
        # down even on a backend that keeps no warm resident (`warm[udid]` only ever holds one for
        # XCUITest) — a failure raised after `launch_driver` returns but before `Lease` is built
        # (`_adopt_replacement`'s own `device_catalog()` shelling out, `hook_collector`, `relauncher`,
        # `controller`, the `FileSink` construction) would otherwise leak it, with `free.put(udid)`
        # handing the lane to the next lease on top of it (BE-0342).
        self.launched: tuple[RunEnvironment, base.Driver] | None = None

        # This lease's own video-start confirmation outcome (BE-0354), reported by the sink below and
        # read back by the crash retry on the `Lease`. Local to the lease like every other per-lease
        # resource here, so a `workers > 1` run never reads one scenario's stall on another's retry.
        self.video_start_stalled = False
        # The log streams that wrote nothing when they started (BE-0586), for the result to disclose.
        self.missed_log_starts: set[str] = set()
        # This lease's own copy of whatever crash evidence its environment captured, taken off that
        # environment at the end of `release` (BE-0421). Lease-local for the reason
        # `video_start_stalled` is: the environment is kept warm per device, so evidence left on it
        # would be readable — and clearable — by whichever scenario leases the device next.
        self.crash_evidence: Callable[[], list[tuple[str, bytes]]] = _no_crash_artifacts
        # Set by `open`, before anything reads them.
        self.driver: base.Driver
        self.readiness: ReadinessResult
        self.extra_env: dict[str, str] = {}
        self.collector: Collector | None = None
        self.collector_provider = "collector"
        self.webview_bridge: DomSource | None = None

    def _note_video_start_stall(self) -> None:
        self.video_start_stalled = True

    def _adopt_replacement(self) -> None:
        """Follow the environment onto a device it had to replace, re-keying what this pool holds.

        The XCUITest Simulator lifecycle creates a replacement when CoreSimulator stops listing
        the leased device, and when a crash retry escalates to one because the device could not be
        recovered in place (BE-0354). Everything the pool keys by udid — the per-device collector, the
        warm-resident cache, the evidence sink's simctl captures, the result's device
        attribution, and which udid returns to the free queue — would otherwise keep naming a
        device that no longer exists. The old udid is deliberately never freed again: the
        replacement takes its place in the pool, which is what quarantines the dead one.

        Idempotent, because it is reached from both the success and the failure path: once `udid`
        is the replacement, the environment reports no further change.
        """
        replacement = self.lease_env.replaced_device()
        if replacement is None or replacement == self.udid:
            return
        # Cause-neutral: the environment has already logged which rung replaced the device, and
        # naming one of them here would point an operator at the wrong failure class whenever the
        # other ran.
        _logger.warning(
            "device %s was replaced mid-lease; this run continues on %s", self.udid, replacement
        )
        # The collector is a host-side receiver the device reaches over the loopback, so it needs
        # no restart — only the key a later lease on this device looks it up by. Writing to
        # `collectors` / `catalog` here needs no lock for the same reason `warm` doesn't: this
        # lease exclusively holds the old udid, and the replacement was minted moments ago, so no
        # other lease can be touching either key.
        if (moved := self.pool.collectors.pop(self.udid, None)) is not None:
            self.pool.collectors[replacement] = moved
        # Anything cached under the dead udid can never be resumed; drop it before the key moves.
        self.pool.warm.pop(self.udid, None)
        self.pool.ever_spawned.discard(self.udid)
        # Move `udid` before the catalog re-fetch, which shells out and can itself fail (BE-0342):
        # a caller that guards this whole function against that failure must still see the *live*
        # replacement in `udid` afterwards, even missing its catalog metadata, rather than the dead
        # device this lease started on — the difference between a queue that hands the next lease
        # a working device and one that hands it a device that no longer exists.
        self.udid = replacement
        self.pool.catalog[replacement] = self.lease_env.device_catalog().get(replacement, {})

    def open(self) -> Lease:
        """Launch the app on this lease's device and return the `Lease`, undoing it on failure."""
        try:
            record_video_dir = self._video_dir()
            self._wire_network()
            self._launch(record_video_dir)
            return self._build_lease()
        except BaseException:
            self._abort()
            raise

    def _video_dir(self) -> Path | None:
        """The staging directory for a video recorded from before the app launches."""
        # Film the whole scenario only when its capture policy asks for video, and only where
        # capture is wired before launch (so the app's cold start is recorded): web binds it to
        # the browser context at creation, Android starts recording before the app
        # launches. Either way the temp dir must exist before the driver is built.
        # `eff.capture` is BE-0028's third source (the config's `defaults.capture` baseline) —
        # omitting it here left a scenario that requests video only through config defaults
        # (never its own `capturePolicy` or an inline step `capture:`) recording nothing on an
        # up-front recorder, unlike the interval path below, which already threads it through.
        record_video_dir: Path | None = None
        if self.lease_env.records_video_up_front() and "video" in requested_intervals(
            self.scenario, self.eff.capture
        ):
            # The recorder writes into this staging dir itself, so the sink reserves it; the
            # finished recording crosses redaction when the sink finalizes it (BE-0331).
            record_video_dir = RunArtifactWriter(
                self.pool.run_dir,
                Redactor(
                    self.eff.redact.extended_by(self.scenario.redact),
                    values=self.pool.secret_values,
                ),
            ).reserve("_video_tmp")
            record_video_dir.mkdir(parents=True, exist_ok=True)
        return record_video_dir

    def _wire_network(self) -> None:
        """Point the app at its collector and the other host-side channels, through launch env."""
        # A device backend points the app at its pre-started HTTP collector via launch env; a
        # driver-observed platform has no such env (it observes natively) and hooks its collector
        # from the live page after launch. A read-only fallback provider (BE-0020), when resolved,
        # supplies the collector instead — its own driver observes the same app.
        if not self.lease_env.observes_network_via_driver():
            if self.network_provider is not None:
                fallback = _fallback_collector(
                    self.pool.make_driver, self.network_provider, self.udid
                )
                self.collector = self.release_collector = fallback
                self.collector_provider = f"{self.network_provider} (fallback)"
            else:
                self.collector = self.pool.collectors.get(self.udid)
        else:
            self.collector = None  # resolved after launch from the live page
        if isinstance(self.collector, NetworkCollector):
            self.extra_env["BAJUTSU_COLLECTOR"] = self.pool.collector_host.collector_env(
                self.collector.port
            )
            self.extra_env["BAJUTSU_COLLECTOR_TOKEN"] = self.collector.token
            # Announce the signed scheme on every route (BE-0459): BajutsuKit signs only when
            # told to, so a newer kit still talks bearer to an older Bajutsu that names nothing.
            # It travels beside the token, so nothing on the network route can strip it.
            self.extra_env["BAJUTSU_COLLECTOR_AUTH"] = "hmac"
            # Make the host collector reachable from the leased device before launch (Android
            # tunnels the port with `adb reverse`; iOS shares the loopback and no-ops) — BE-0283.
            self.release_bridge = self.lease_env.bridge_collector(self.collector.port)
        webview = self.lease_env.webview_source(self.eff)
        self.webview_bridge, release_webview = webview.source, webview.release
        # Joined to the collector's teardown, so every path that releases one releases both.
        self.release_bridge = _chain(self.release_bridge, release_webview)
        self.extra_env.update(webview.launch_env())
        zorder = _alloc_zorder(self.lease_env)
        if zorder is not None:
            self.extra_env["BAJUTSU_ZORDER_PORT"] = str(zorder[0])
            self.extra_env["BAJUTSU_ZORDER_TOKEN"] = zorder[1]

    def _launch(self, record_video_dir: Path | None) -> None:
        """Launch the app, move onto a replacement device if one appeared, and keep it warm."""
        # Resolved before any prestart is requested, so a scenario it rejects leaves no request
        # behind on a warm environment.
        preconditions = resolve_preconditions(self.eff, self.scenario.preconditions)
        prestart_kinds = tuple(
            kind
            for kind in requested_intervals(self.scenario, self.eff.capture)
            if kind in self.eff.prestart and kind not in self.skipped
        )
        if prestart_kinds:
            staging = RunArtifactWriter(
                self.pool.run_dir,
                Redactor(
                    self.eff.redact.extended_by(self.scenario.redact),
                    values=self.pool.secret_values,
                ),
            ).reserve("_prestart_tmp")
            staging.mkdir(parents=True, exist_ok=True)
            self.lease_env.request_prestart(
                Prestart(staging, prestart_kinds, self.pool.log_predicate, self.pool.log_level)
            )
        self.driver, self.readiness = launch_driver(
            self.udid,
            self.eff,
            self.actuator,
            preconditions,
            self.pool.env_run,
            self.extra_env,
            record_video_dir,
            # Start on the same environment we tear down: a stateful backend (XCUITest's resident
            # runner) must be terminated by the instance that spawned it (BE-0240).
            environment=self.lease_env,
            permissions=self.scenario.permissions,
            # The screen-transition signal (BE-0310): only the app-side collector receives it (an
            # app linking BajutsuKit's observer reports to it), so a driver-observed platform or a
            # scenario with no collector keeps the default (no signal, tree-diff fallback).
            transitions=(
                self.collector.transitions_snapshot_timed
                if isinstance(self.collector, NetworkCollector)
                else _no_transitions
            ),
        )
        # Before anything else is keyed by it: `start` may have moved this lease onto a
        # replacement device, and every udid-keyed structure below must name the device that
        # actually ran. Remember what this attempt launched first, so `_abort` can tear
        # it down even when `_adopt_replacement()` itself is what raises.
        self.launched = (self.lease_env, self.driver)
        self._adopt_replacement()
        # This device has now been brought up at least once this run, so a later cache-miss lease
        # on it (after a crash evicts the warm resident) is a respawn — see `is_respawn` above.
        self.pool.ever_spawned.add(self.udid)
        # Keep this device's resident warm for the next lease when the environment holds one
        # (the Simulator XCUITest runner); the next same-actuator lease resumes it instead of
        # spawning a fresh runner (BE-0291). Every other backend reports False and is not cached.
        if self.lease_env.has_reusable_resident():
            self.pool.warm[self.udid] = (self.actuator, self.lease_env, self.driver)

    def _sink(self) -> FileSink:
        """This lease's evidence sink, bound to the leased device and the launched driver."""
        return FileSink(
            self.pool.run_dir,
            udid=self.udid,
            log_predicate=self.pool.log_predicate,
            log_subsystem=self.pool.log_subsystem,
            log_level=self.pool.log_level,
            redact=self.eff.redact.extended_by(self.scenario.redact),
            secrets=self.pool.secret_values,
            pattern_counter=self.pool.pattern_counter,
            unavailable=frozenset(self.skipped),
            webcam=self.eff.webcam,
            # A web or Android lane supplies its own interval evidence (Playwright console / page
            # errors; adb logcat — Android's video now takes the prestart/adopt path below); the
            # iOS backend has no such method, so this is None there and the simctl path is used.
            driver_interval=getattr(self.driver, "driver_interval", None),
            # Video the environment already began before the app launched (Android, so
            # the cold start is recorded); the sink adopts it instead of starting one on demand.
            prestarted_intervals=self.lease_env.prestarted_intervals(),
            # The container the driver's recorder actually writes (default mp4 for
            # simctl/adb's ISO base media; Playwright overrides it to webm — its native
            # container), so the reserved filename never lies about the bytes behind it.
            video_extension=getattr(self.driver, "video_extension", "mp4"),
            # Carried so a first-wait timeout diagnostic can state whether the readiness gate had
            # passed and on which signal, stamped with this scenario's BE-0049 provenance so the
            # evidence survives a rerun-to-green (BE-0231 Unit 1). The `scenarioHash` here
            # fingerprints this one scenario, without the file-level `description` the run
            # manifest's hash folds in when present, so it can diverge from the manifest's hash
            # even for a single-scenario run (see docs/guides/evidence.md).
            readiness=self.readiness,
            provenance=run_provenance(
                dump_scenario_file([redact_totp_secrets(self.scenario)]),
                git_revision=self.pool.git_rev,
                identity=self.pool.identity,
                fixtures=fixture_digests([self.scenario]),
            ),
            on_video_start_stall=self._note_video_start_stall,
            on_log_start_miss=self.missed_log_starts.add,
        )

    def _build_lease(self) -> Lease:
        """Wire the launched driver to its sink, controls, and release."""
        sink = self._sink()
        # A driver-observed platform hooks its collector to the live page now (and fulfils this
        # scenario's mocks); a fresh context per lease scopes its traffic, mirroring the device's
        # per-scenario collector clear. It is stopped on release.
        if self.lease_env.observes_network_via_driver() and self.pool.network:
            self.collector = self.release_collector = self.lease_env.hook_collector(
                self.driver, self.scenario
            )
            # Native observation by the selected actuator, not the app-side receiver. Naming the
            # actuator keeps provenance accurate if another driver-observed actuator is added;
            # today this is "playwright".
            self.collector_provider = self.actuator
        relaunch: RelaunchFn = self.lease_env.relauncher(
            self.eff, self.scenario, self.driver, extra_env=self.extra_env
        )
        control: DeviceControl | None = self.lease_env.controller(self.eff)
        meta = self.pool.catalog.get(self.udid, {})
        return Lease(
            driver=self.driver,
            sink=sink,
            relaunch=relaunch,
            control=control,
            collector=self.collector,
            release=self._release,
            udid=self.udid,
            device_name=meta.get("name", ""),
            device_runtime=meta.get("runtime", ""),
            collector_provider=self.collector_provider,
            # A member lease repeats none of these: it shares this device (`_join`).
            skipped_captures=self.skipped_captures,
            webview_bridge=self.webview_bridge,
            # Both are read by the crash retry after this lease has already been released: the
            # request lands on the environment the pool keeps warm for this device, so the *next*
            # lease's `start` serves it, and `_adopt_replacement` then re-keys everything
            # this pool holds onto the device it created (BE-0354).
            request_device_replacement=self.lease_env.request_device_replacement,
            video_start_stalled=lambda: self.video_start_stalled,
            missed_log_starts=lambda: sorted(self.missed_log_starts),
            # Read after release, like the two above, but out of this lease's own copy rather than
            # off the shared environment — `_release` moved it there (BE-0421).
            # The lambda is load-bearing: `crash_evidence` is rebound by `_release`, so binding
            # the name directly would freeze this lease on the no-op it starts at.
            crash_artifacts=lambda: self.crash_evidence(),  # noqa: PLW0108
            # Read off the live environment rather than a released copy, unlike the three above:
            # both are called while this lease is still held — the first from inside the step loop
            # at the moment the crash is confirmed, the second from `pipeline.py` once
            # `run_scenario` has returned — so there is no later lease to protect them from
            # (BE-0424).
            app_crash_artifacts=self.lease_env.app_crash_artifacts,
            app_crash_tombstone=self.lease_env.app_crash_tombstone,
            readiness=self.readiness,
            join=self._join,
            install=self._install,
        )

    def _release(self) -> None:
        # Runs from `run_one`'s `finally`, so a teardown hiccup anywhere below (an
        # already-gone tunnel, socket, app, or device) must not replace the scenario's own
        # result or skip `free.put(udid)` — the same reasoning as the actuator switch in `__init__`
        # and the failed-lease site in `_abort` (`shutdown()`'s two loops take `mid_run=False`
        # instead — they own the deferred `raise defect` that finishes the cleanup first).
        guarded_teardown(
            self.release_bridge,  # tear the device-side collector tunnel down first (BE-0283)
            mid_run=True,
            what=f"tearing down the collector bridge on {self.udid} at the lease's end",
        )
        if self.release_collector is not None:
            guarded_teardown(
                self.release_collector.stop,
                mid_run=True,
                what=f"stopping the collector on {self.udid} at the lease's end",
            )
        # Keep a warm resident alive for the next lease (`end_lease` terminates only the app);
        # otherwise the ordinary full teardown. This is the same predicate the pool cached the
        # env on above, so a kept-warm env is exactly one still held in `warm` (BE-0291).
        reusable = self.lease_env.has_reusable_resident()
        ended = False

        def _end_lease() -> None:
            nonlocal ended
            if reusable:
                self.lease_env.end_lease(self.driver, self.eff)
            else:
                self.lease_env.teardown(self.driver, self.eff)
            ended = True

        try:
            # `mid_run=False` here, unlike every other site in this function: an expected
            # process failure is still just warned (that branch of `guarded_teardown` runs
            # regardless of `mid_run`), but a *wiring* defect re-raises instead of warning, so
            # it can be caught below and stashed in `lease_defect` rather than lost to a log
            # line no one is watching (BE-0342).
            guarded_teardown(
                _end_lease,
                mid_run=False,
                what=f"tearing down the environment on {self.udid} at the lease's end",
            )
        except Exception as exc:  # noqa: BLE001  # a teardown wiring defect is stashed as the lease defect, not lost
            self.pool.record_lease_defect(self.udid, exc)
        if reusable and not ended:
            # `end_lease` only kills the app; a resident whose `end_lease` did not finish
            # must not be resumed, so drop it from `warm` (the next lease then cold-spawns
            # instead of inheriting an app whose teardown never completed) — and fall back to
            # the full teardown so the runner process it still owns doesn't leak, since a
            # dropped `warm` entry is invisible to `shutdown()`'s own sweep (BE-0342).
            self.pool.warm.pop(self.udid, None)
            guarded_teardown(
                lambda: self.lease_env.teardown(self.driver, self.eff),
                mid_run=True,
                what=f"discarding the runner on {self.udid} after a failed end-of-lease teardown",
            )

        def _take_crash_snapshot() -> None:
            self.crash_evidence = self.lease_env.take_crash_snapshot()

        # After every teardown above, because those are what let the environment observe a
        # crashed runner, and before `free.put` hands the device to the next lease (BE-0421).
        # Guarded like every other site here, even though today's implementation cannot raise:
        # this call sits ahead of `free.put`, so a hiccup in a future implementation that does
        # real work here (the protocol explicitly allows it) must not skip it and strand the
        # device on the next lease's `free.get()`.
        guarded_teardown(
            _take_crash_snapshot,
            mid_run=True,
            what=f"capturing the crash snapshot on {self.udid} at the lease's end",
        )
        self.pool.free.put(self.udid)

    def _install(self, member_eff: Effective, keep_data: bool) -> None:
        self.lease_env.install_member(member_eff, keep_data=keep_data)

    def _join(self, member_eff: Effective, member: Scenario, fresh: bool) -> Lease:
        """One more device-group member on this lease's device (BE-0447).

        The member reuses this lease's collector and launch env (one device, one receiver),
        and gets its own sink so its evidence carries its own redaction. Its release stops
        its app alone; the device returns to the pool only through this lease's `release`.
        """
        member_driver = self.lease_env.start_member(
            member_eff,
            resolve_preconditions(member_eff, member.preconditions),
            extra_env=self.extra_env,
            permissions=member.permissions,
            install=fresh,
        )

        def end_member() -> None:
            guarded_teardown(
                lambda: self.lease_env.end_member(member_driver, member_eff),
                mid_run=True,
                what=f"stopping a device-group member's app on {self.udid}",
            )

        try:
            # The member's own namespaces and the device's transition signal, as the lease's
            # own readiness gate reads them: without them a member with no `startWhen`
            # could pass on the tree of the app that was in front before it.
            member_readiness = await_ready(
                member_driver,
                ready_sel=member_eff.start_when,
                id_namespaces=member_eff.id_namespaces,
                transitions=(
                    self.collector.transitions_snapshot_timed
                    if isinstance(self.collector, NetworkCollector)
                    else _no_transitions
                ),
            )
            member_sink = FileSink(
                self.pool.run_dir,
                udid=self.udid,
                log_predicate=self.pool.log_predicate,
                log_subsystem=self.pool.log_subsystem,
                log_level=self.pool.log_level,
                redact=member_eff.redact.extended_by(member.redact),
                secrets=self.pool.secret_values,
                pattern_counter=self.pool.pattern_counter,
                # The member shares the primary's device and driver, so the same route gaps.
                unavailable=frozenset(self.skipped),
                driver_interval=getattr(member_driver, "driver_interval", None),
                video_extension=getattr(member_driver, "video_extension", "mp4"),
                readiness=member_readiness,
                provenance=run_provenance(
                    dump_scenario_file([redact_totp_secrets(member)]),
                    git_revision=self.pool.git_rev,
                    identity=self.pool.identity,
                    fixtures=fixture_digests([member]),
                ),
                # The device's one stall flag, which the member lease also forwards.
                on_video_start_stall=self._note_video_start_stall,
                on_log_start_miss=self.missed_log_starts.add,
            )
            member_gaps = set(requested_intervals(member, member_eff.capture)) - self.disclosed
            self.disclosed.update(member_gaps)
            return Lease(
                driver=member_driver,
                sink=member_sink,
                relaunch=self.lease_env.relauncher(
                    member_eff, member, member_driver, extra_env=self.extra_env
                ),
                control=self.lease_env.controller(member_eff),
                collector=self.collector,
                release=end_member,
                udid=self.udid,
                device_name=self.pool.catalog.get(self.udid, {}).get("name", ""),
                device_runtime=self.pool.catalog.get(self.udid, {}).get("runtime", ""),
                collector_provider=self.collector_provider,
                readiness=member_readiness,
                # Only the kinds no lease on this device has disclosed yet: the rest share
                # this device's gap, which an earlier lease already names once.
                skipped_captures=[
                    SkippedCapture(kind=kind, reason=reason)
                    for kind, reason in self.skipped.items()
                    if kind in member_gaps
                ],
                # Device-scoped, so a member reads its group's device the way the lease that
                # holds it does: a crash retry judged on a member (the group's primary is
                # one whenever another member starts with it) must still escalate to a
                # replacement device and find the runner's crash evidence. The app-scoped
                # crash sweeps stay at their no-op defaults: each backend's sweep reads the
                # lease's own app, and attributing a member's crash to the member is a
                # recorded gap of BE-0447.
                request_device_replacement=self.lease_env.request_device_replacement,
                video_start_stalled=lambda: self.video_start_stalled,
                missed_log_starts=lambda: sorted(self.missed_log_starts),
                crash_artifacts=lambda: self.crash_evidence(),  # noqa: PLW0108
                install=self._install,
            )
        except BaseException:
            end_member()
            raise

    def _abort(self) -> None:
        """Undo a lease that failed part-way, and return its device to the pool."""
        # A failed launch must not leak the collector tunnel (BE-0283) or the collector itself —
        # and, same as the teardown below, a hiccup tearing either down must not replace the
        # *original* launch error that has to propagate via `open`'s `raise` (BE-0342).
        guarded_teardown(
            self.release_bridge,
            mid_run=True,
            what=f"tearing down the collector bridge on {self.udid} after a failed lease",
        )
        if self.release_collector is not None:
            guarded_teardown(
                self.release_collector.stop,
                mid_run=True,
                what=f"stopping the collector on {self.udid} after a failed lease",
            )
        # A warm resident whose resume failed must not be reused next lease: drop it and tear it
        # down so the retry respawns cold rather than reusing a half-broken runner (BE-0291). This
        # is best-effort cleanup on the failure path — the *original* launch error is what must
        # propagate (via `open`'s `raise`), so a teardown hiccup is logged, never re-raised. It
        # runs before the replacement is adopted below, because a resident cached by an earlier
        # lease is keyed by the udid this lease started on.
        stale = self.pool.warm.pop(self.udid, None)
        # A backend that keeps no warm resident (web / Android / adb / fake) never populates
        # `warm[udid]`, so a failure raised after `launch_driver` returned falls back to what this
        # attempt itself launched — the same environment `stale` would have named had this backend
        # cached one (BE-0342).
        doomed = (stale[1], stale[2]) if stale is not None else self.launched
        if doomed is not None:
            dead_env, dead_driver = doomed
            # A leaked runner is the same risk here as at this module's other teardown sites
            # (the actuator switch in `__init__`, `_release`'s own sites, and `shutdown()`'s loops); the
            # original launch error still propagates via `open`'s `raise`, so a teardown hiccup
            # (mid_run=True) must not mask it (BE-0342).
            guarded_teardown(
                lambda: dead_env.teardown(dead_driver, self.eff),
                mid_run=True,
                what=f"tearing down the environment on {self.udid} after a failed lease",
            )
        # A replacement made before the failure is still adopted, so the queue gets the live device
        # back for the next lease instead of the one that vanished. This call can itself shell out
        # via `device_catalog()` and fail the same way the one after `launch_driver` did — guarded
        # so a second failure here doesn't replace the *original* launch error, or skip
        # `free.put`/`open`'s `raise` and strand the device: a hang forever on the next lease's
        # `free.get()` rather than a lost device (BE-0342).
        guarded_teardown(
            self._adopt_replacement,
            mid_run=True,
            what=f"adopting {self.udid}'s replacement after a failed lease",
        )
        self.pool.free.put(self.udid)
