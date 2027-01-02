"""The XCUITest lifecycle: prepare the device, then bring up a resident runner on it."""

from __future__ import annotations

import contextlib
import dataclasses
import math
import os
import secrets
import shutil
import signal
import subprocess
import tempfile
import time
from collections import deque
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import IO, TYPE_CHECKING, Literal, cast

from bajutsu.common import backends, stall_diagnostics
from bajutsu.common.backend_cli import simctl
from bajutsu.common.capability.settings_support import enforce_settings, route_for
from bajutsu.common.config import Effective, IosConfig, require_ios
from bajutsu.common.config.preconditions import ResolvedPreconditions
from bajutsu.common.crawl_seams import Reset
from bajutsu.common.devices import os as device_os
from bajutsu.common.devices.os import DeviceOS
from bajutsu.common.drivers import base
from bajutsu.common.drivers.xcuitest.touch_monitor import TouchMonitor, stream_command
from bajutsu.common.drivers.xcuitest.touch_monitor_error import TouchMonitorError
from bajutsu.common.drivers.xcuitest.xcuitest_route_missing_error import XcuitestRouteMissingError
from bajutsu.common.drivers.zorder import ZOrderResponder, ZOrderSource
from bajutsu.common.evidence import intervals
from bajutsu.common.orchestrator import DeviceControl, RelaunchFn
from bajutsu.common.orchestrator.waits.orientation_settle import ORIENTATION_SETTLE_TIMEOUT_S
from bajutsu.common.platform_lifecycle import readiness
from bajutsu.common.platform_lifecycle.device_control import device_control
from bajutsu.common.platform_lifecycle.environments._bundled_runner import _products_digest
from bajutsu.common.platform_lifecycle.environments.ios import _DeviceEnvironment
from bajutsu.common.platform_lifecycle.posture_strategy import (
    PostureStrategy,
    select_posture_strategy,
)
from bajutsu.common.platform_lifecycle.prestart import Prestart, abandon_captures, start_captures
from bajutsu.common.platform_lifecycle.protocols import CollectorHost, ProvisionProfile
from bajutsu.common.scenario import Relaunch, Scenario

from . import _data_wipe
from ._attempt_failure import _AttemptFailure

if TYPE_CHECKING:
    from bajutsu.common.drivers.xcuitest import RunnerTarget, XcuitestDriver
from bajutsu.common.config.schema.xcuitest_config import (
    DEFAULT_STEP_EXECUTION,
    DEFAULT_TAP_SYNTHESIS,
    StepExecution,
)

from ._functions import (
    _allocate_port,
    _app_crash_reports,
    _bundle_executable,
    _declared_url_schemes,
    _destination,
    _device_set_args,
    _diagnostic_reports_dir,
    _forwarded_launch,
    _forwarded_scroll_velocity,
    _forwarded_tap_synthesis,
    _in_app_tap_env,
    _max_warm_reuses,
    _never_ended,
    _no_recovery,
    _patch_xctestrun_env,
    _read_report,
    _recovery_timeout,
    _reported_pid,
    _reports_since,
    _resolve_runner,
    _respawn_timeout,
    _run_ended_probe,
    _runner_host_bundle_ids,
    _runner_process_env,
    _runner_startup_timeout,
    _scroll_velocity_of,
    _spawn_cold_with_retry,
    _step_execution_of,
    _tap_synthesis_of,
    _terminate_process_group,
    _zorder_client,
    effective_device_type,
)
from ._host_address import HOST_ADDRESS_ENV, HostAddressError, host_candidates
from ._recovery import _Recovery
from ._shared import _logger
from ._spawned import _Spawned
from ._usbmux import UsbmuxForwarder

# How often the pre-launch orientation reset re-reads the device (BE-0585).
_RESET_POLL_S = 0.1

# Overrides the directory the runner subprocess's combined stdout/stderr is captured into, one file
# per cold spawn. Capture is on by default (BE-0319 unit 1): a startup failure or mid-run crash is
# diagnosable without a human pre-arming this, so the variable now only redirects the capture
# directory. A default (env-unset) capture goes to `_DEFAULT_RUNNER_LOG_DIR` and is pruned on
# teardown; an explicit directory is kept, since the operator asked for it.
_RUNNER_LOG_ENV = "BAJUTSU_XCUITEST_RUNNER_LOG"

# Where a default (env-unset) capture goes — a run-scoped temporary area teardown can prune, so a
# passing run leaves nothing behind while a failing one is still diagnosable.
_DEFAULT_RUNNER_LOG_DIR = Path(tempfile.gettempdir()) / "bajutsu-xcuitest-runner"

# Lines of captured runner output to fold into the crash warning and the startup-failure error —
# enough to show the tail of an `xcodebuild` failure without dumping the whole (verbose) log.
_RUNNER_LOG_TAIL_LINES = 20

# Names the directory `xcodebuild` writes its XCTest result bundle into, one per spawn (BE-0361
# unit 1). The bundle records what testmanagerd itself saw — the precise XCTest failure, its
# timestamps, and any attachments — which the captured stdout above only paraphrases. Unset (the
# default) leaves the spawn argv exactly as it was, so this costs nothing until CI opts in; set, the
# variable *is* the operator asking for the bundles, so every one is kept (unlike the runner log
# above, whose env-unset default capture teardown prunes).
_RESULT_BUNDLE_ENV = "BAJUTSU_XCUITEST_RESULT_BUNDLES"

# Lines of captured runner output copied into the failed scenario's own evidence directory (BE-0421).
# Deliberately far above `_RUNNER_LOG_TAIL_LINES`: this artifact exists precisely because the 20-line
# hint folded into the crash warning was too short to diagnose from, and it is read the same streaming
# way, so the larger cap costs a longer `deque` and nothing else.
_CRASH_LOG_TAIL_LINES = 500

# Reports one crash episode may copy, mirroring BE-0361's own per-capture caps: a runner that
# crash-loops on one host leaves a report per fault, and one scenario's evidence must stay bounded
# regardless. The name-and-time match below usually leaves exactly one, so this only bounds the case
# where several concurrent workers' `xcodebuild` processes faulted within the same window.
_MAX_CRASH_REPORTS = 3

# How long the app's own `.ips` sweep waits for `ReportCrash` to finish writing, and how often it
# re-looks (BE-0424). A condition wait, not a fixed sleep: it returns the instant a matching report
# appears, so a generous bound costs nothing where the report lands. It was raised 5s → 15s → 30s on
# PR #2012 on the theory that a contended CI host wrote the report late; the job's own listing later
# showed the GitHub-hosted runner writes none at all for a Simulator app, which is what the
# unified-log fallback (`_app_log_excerpt`) exists for.
_APP_CRASH_REPORT_TIMEOUT_S = 30.0
_APP_CRASH_REPORT_POLL = 0.2

# The unified-log fallback's file name and size bound (BE-0424). Bounded like the report count above:
# one scenario's evidence must stay small whatever the app logged across its launch window.
_APP_LOG_EXCERPT_NAME = "unified-log.txt"
_APP_LOG_EXCERPT_BYTES = 256 * 1024


# Probing a *warm* runner before reuse (BE-0291): a live runner answers /health at once, so this only
# bounds the wedged case — a runner that crashed after repeated app.launch() cycles must be detected
# quickly and respawned, not waited on for the cold ceiling.
_WARM_HEALTH_TIMEOUT_S = 10.0


def _touch_journal_path(runner_log: Path) -> Path:
    """The touch monitor's journal, kept and pruned beside the runner log it explains."""
    return runner_log.with_suffix(".touch.log")


class XcuitestEnvironment(_DeviceEnvironment):
    """The XCUITest lifecycle: simctl device prep then a resident runner on the Simulator, or the
    same runner without simctl prep on a real device (BE-0019, real-device targeting BE-0238).

    The simctl sequence (erase / boot / install) is the standard iOS Simulator prep. The difference from
    the previous coordinate-CLI approach is how the app is driven: instead of launching the app via
    simctl and actuating over a coordinate CLI, we start an
    `xcodebuild test-without-building` subprocess that runs the BajutsuRunner XCTest target — the
    runner launches the app, starts an HTTP server on localhost, and Python drives it through the
    `XcuitestDriver` channel.
    """

    def __init__(
        self,
        actuator: str,
        udid: str,
        env_run: simctl.RunFn = simctl.real_run,
        *,
        provision: ProvisionProfile | None = None,
        respawn: bool = False,
    ) -> None:
        super().__init__(actuator, udid, env_run)
        # A device provider that hands over a Simulator it booted and installed the app on (BE-0557)
        # also owns that Simulator: the run skips that bring-up and never erases, reboots, or
        # replaces it.
        self._provision = provision or ProvisionProfile()
        # This *fresh* environment was built by the pool for a mid-run respawn — the pool already
        # cold-spawned this device once this run and had to build a new environment for it (the
        # failed-resume eviction path, `cached is None`). A cold start here gets the tighter respawn
        # readiness ceiling. The far more common crash path keeps the *same* environment (a mid-run
        # crash leaves the dead resident warm-cached, so the retry reuses this instance and respawns
        # cold in place) — `_cold_spawned_before` below catches that. See `_respawn_timeout` /
        # `_spawn_cold`. Both default False for a genuine first bring-up, which keeps the cold ceiling.
        self._respawn = respawn
        # True once this instance has cold-spawned at least once: a *second* `_spawn_cold` on the same
        # environment is an in-place respawn (its warm resident died, so `start` discards it and
        # re-spawns cold), so it too takes the respawn ceiling — the ceiling must not depend only on
        # `_respawn`, which a reused instance built at first bring-up never has set.
        self._cold_spawned_before = False
        self._runner_proc: subprocess.Popen[bytes] | None = None
        # Wall-clock seconds at which `_runner_proc` was spawned (BE-0421). `Popen` exposes no start
        # time of its own, and a crash report's modification time is what tells this run's report apart
        # from an unrelated `xcodebuild` invocation's left on the same host. Wall clock, not monotonic,
        # because it is compared against a file's `st_mtime`.
        self._runner_spawned_at: float = 0.0
        self._runner_port: int = 0
        # The secret the spawned runner requires on its channel, minted per spawn beside the port:
        # the runner drives the whole device, and loopback is shared with every co-resident process.
        self._runner_token: str = ""
        # The host→device port bridge a real-device runner is reached through; None on the Simulator,
        # whose loopback the host already shares (`_spawn_runner`).
        self._forwarder: UsbmuxForwarder | None = None
        # The same bridge for the app's `nativeZ` responder on a real device (BE-0355), held per
        # lease rather than per spawn attempt: the responder lives in the app, not the runner.
        self._zorder_forwarder: UsbmuxForwarder | None = None
        self._patched_runner: Path | None = None
        # Where the current runner's captured output went; a mid-run-crash warning and a startup
        # failure both point at it (`_runner_log_hint`). Capture is on by default (BE-0319 unit 1).
        self._runner_log: Path | None = None
        # True when `_runner_log` is a default (env-unset) capture teardown should prune; False when
        # it is an explicit `BAJUTSU_XCUITEST_RUNNER_LOG` directory the operator asked to keep.
        self._runner_log_ephemeral = False
        # The current spawn's run-ended probe over that capture, shared by the cold-spawn gate and the
        # mid-run liveness predicate (BE-0354); the neutral probe until a spawn wires a real one.
        self._run_ended: Callable[[], str | None] = _never_ended
        # BE-0291: True once a Simulator `start` has left a runner the pool should keep warm across
        # leases. A real-device start (BE-0238) never sets it — warm reuse targets only the Simulator
        # runner's cold startup — so the pool tears such an environment down per lease, unchanged.
        self._reusable = False
        # The locale this device's SpringBoard is currently pinned to (BE-0320), or None when nothing
        # has pinned it yet. Set only by a cold `_prepare_simulator` that verified the write landed,
        # and compared before a warm reuse — a scenario running under a different locale must not be
        # served by a runner whose SpringBoard is still rendering the previous one.
        self._pinned_locale: str | None = None
        # The tap synthesis the live runner was spawned with. The runner reads it from its launch
        # environment once, so a warm reuse under a different value would keep the old behavior.
        self._spawned_tap_synthesis: str = DEFAULT_TAP_SYNTHESIS
        # The scroll speed the live runner was spawned with, read once like the tap synthesis.
        self._spawned_scroll_velocity: float | None = None
        # Where the current lease's taps resolve (BE-0409), read per `start`.
        self._step_execution: StepExecution = DEFAULT_STEP_EXECUTION
        # The `inApp` channel's port and token for the live runner's app, keyed by that app's bundle
        # id (BE-0409). Every launch of that app re-applies them, since the runner holds them for its
        # whole life and the app opens the channel only when its launch env asks.
        self._in_app_tap: tuple[str, dict[str, str]] | None = None
        # The digest of the app bundle last installed on this device (BE-0407 Unit 14), or None
        # when nothing tracked is known to be there — a fresh environment, right after an erase, or
        # right after an explicit uninstall. Compared before a `reinstall: overwrite` install to skip
        # a no-op reinstall of an unchanged binary; `reinstall: clean` never reads it; it always
        # uninstalls first, which already requires a fresh install regardless of digest.
        self._installed_app_digest: str | None = None
        # `reinstall: data`'s container paths by bundle id (BE-0592), so a steady run of wipes pays
        # no `get_app_container` calls. Dropped by every install, uninstall, and erase.
        self._containers: dict[str, _data_wipe.Containers] = {}
        # How many times the current runner has been reused warm (BE-0287): reset on a cold spawn,
        # incremented on each warm resume, and capped by `_max_warm_reuses()` so the runner is
        # respawned cold before it accumulates enough app.launch() cycles to crash mid-scenario.
        self._warm_reuses = 0
        # Whether a step since the runner's last reset could have turned the device (a `setOrientation`
        # or a `setPosture`), so a warm resume resets only after a scenario that may have rotated it.
        self._orientation_dirty = False
        # The app the runner launches, remembered on the Simulator path so a discard can terminate it
        # (`_terminate_app_under_test`). None until the first spawn, and on a real device, where
        # simctl does not apply.
        self._bundle_id: str | None = None
        # Whether this lease's own `start` asked to wipe the Simulator, which a device-group member
        # shares (BE-0473): a member that asks for `erase` the lead did not ask for cannot have it.
        self._lead_erases = False
        # The installed app bundle this environment prepped, for the `CFBundleExecutable` read that
        # builds the `.ips` sweep's own match pattern — `app_crash_artifacts()` takes no arguments, so
        # it has no `eff` in scope to reach `ios.app_path` through (BE-0424). None on a target that
        # configures no `appPath`, which scopes that capture out up front.
        self._app_path: str | None = None
        # Whether this drives a real iPhone rather than a Simulator, set by `start` before either
        # branch and read only by the driver's BE-0424 app-crash signal, which scopes itself out on
        # one. False until the first `start`.
        self._is_real_device = False
        # The lease's own app and its configured build, on either route, for the URL schemes an
        # `openUrl` checks (BE-0487). Kept apart from `_bundle_id` / `_app_path` above, which are
        # None on a real device because what they feed runs through simctl.
        self._own_app: tuple[str, str | None] | None = None
        # The device-clock instant the app under test was last launched at, the lower bound the
        # `.ips` sweep matches reports against (BE-0424). Stamped immediately *before* each of the
        # four launch sites — the cold spawn, a `relaunch` step, a crawl's frontier reset, and a warm
        # cross-lease resume — never after: a marker stamped too early can only over-collect, which
        # the udid and executable-name checks already narrow, while one stamped too late rejects the
        # report of an app that crashed during the very launch it names.
        self._app_launched_at: float | None = None
        # The XCTRunner apps of the .xctestrun this environment spawned, read out of its plist so a
        # discard can terminate the runner app itself (`_terminate_runner_app`). Empty until the
        # first spawn, and on a real device, where simctl does not apply.
        self._runner_bundle_ids: tuple[str, ...] = ()
        # This device's `deviceTypeIdentifier` and runtime identifier, captured while it is healthy
        # so a replacement can be cloned from it after it vanishes (`_replace_vanished_device`).
        self._device_type_id: str | None = None
        self._device_runtime_id: str | None = None
        # The udid this environment started on, once a vanished device forced a replacement — the flag
        # `replaced_device()` reports the swap by, so the pool can re-key what it holds per device.
        self._replaced_from: str | None = None
        # Set by `request_device_replacement` when the run pipeline escalates a crash retry above the
        # forced erase (BE-0354); consumed by the next `start`, which swaps the device before it preps.
        self._replacement_requested = False
        # The in-app `nativeZ` responder client for the launch this environment last started
        # (BE-0355); None until a `start` sees a port in its launch env.
        self._zorder: ZOrderSource | None = None
        # The log stream that judges the current Simulator runner's touches (BE-0462). One per
        # runner, so a reboot between runners never leaves a dead stream behind.
        self._touch_monitor: TouchMonitor | None = None
        # What the last observed mid-run crash captured, for the failed scenario's own evidence
        # directory (BE-0421): the runner log's tail, read eagerly at the moment of the crash, and the
        # criteria that identify the crashed process's macOS crash report, frozen at that same moment.
        # Both are snapshots rather than live reads, because the crashed lease is released back to the
        # pool before the retry loop gives up — so a later lease on this same device can have respawned
        # a runner, and cleared `_runner_log` / `_runner_proc`, before anyone reads these back.
        self._last_crash_artifacts: list[tuple[str, bytes]] = []
        # `(spawn timestamp, pid)` of the crashed runner, or None when no crash has been observed.
        self._last_crash_report_match: tuple[float, int] | None = None
        # Whether the current spawn's crash has already been captured. Reset per spawn, so each crash
        # is snapshotted once however many sites observe it: `end_lease` sees a crash first, and the
        # next bring-up's discard would otherwise re-capture the same dead runner — regenerating
        # evidence the releasing lease has already taken ownership of, for a later scenario to inherit.
        self._crash_snapshotted = False
        # A device group on this Simulator (BE-0447): the lease's own driver, every member's driver
        # by bundle id, the shared runner's current target (None until a second member joins), and
        # the launch inputs `start` was given, so a member's `foreground` launches it the way
        # `relaunch` would.
        self._lease_driver: base.Driver | None = None
        self._member_drivers: dict[str, base.Driver] = {}
        self._group: RunnerTarget | None = None
        self._launch_inputs: tuple[ResolvedPreconditions, Mapping[str, str]] = (
            ResolvedPreconditions(),
            {},
        )
        # `repl --attach` (BE-0455): set by `request_attach` before `start`, which then drives the
        # app the operator already has open instead of preparing the device; `attach_outcome` says
        # whether that app was running (`attached`) or had to be launched (`launched`). The app is
        # never this environment's to terminate in either case, so every discard keeps it.
        self._attach = False
        self._attach_outcome: Literal["attached", "launched"] | None = None
        # Captures to start ahead of the next warm launch (BE-0586), and the ones running for the
        # sink to adopt.
        self._prestart_request: Prestart | None = None
        self._prestarted: list[intervals.Interval] = []

    def request_prestart(self, request: Prestart) -> None:
        """Start *request*'s captures before the app launches, on the next warm `start` (BE-0586).

        A cold spawn launches the app inside the `xcodebuild` test runner, whose boot shows nothing
        worth recording, so it keeps the on-demand start.
        """
        self._prestart_request = request

    def prestarted_intervals(self) -> list[intervals.Interval]:
        return list(self._prestarted)

    def _abandon_prestart(self) -> None:
        captures, self._prestarted = self._prestarted, []
        abandon_captures(captures)

    def request_attach(self) -> None:
        """Make the next `start` attach to the target app's running process (BE-0455).

        The attach start touches nothing device-wide — no erase, boot, install, locale pin,
        permission grant, or deeplink — and spawns the runner once, with no recovery ladder, because
        every retry or repair path terminates the app or reboots the device it runs on. When the app
        is not running it is launched instead, still without any device prep. Exiting goes through
        `release_runner`, and `teardown` routes there too, so nothing terminates the app.
        """
        self._attach = True

    @property
    def attach_outcome(self) -> Literal["attached", "launched"] | None:
        """What the attach `start` found: `attached`, `launched`, or None before one ran."""
        return self._attach_outcome

    def start(
        self,
        eff: Effective,
        pre: ResolvedPreconditions,
        *,
        extra_env: Mapping[str, str] | None = None,
        record_video_dir: Path | None = None,
        permissions: Mapping[str, str] | None = None,
    ) -> base.Driver:
        # The route's settings table decides what this launch may apply (BE-0467): an unsupported
        # setting the target does not ignore raises, and an ignored one is dropped before any branch.
        try:
            pre, permissions = enforce_settings(self._actuator, eff, pre, permissions, self._udid)
        except BaseException:
            # The request belongs to the start it was made for; `_start` is what normally clears it.
            self._prestart_request = None
            raise
        self._abandon_prestart()
        stale = self._group
        try:
            driver = self._start(
                eff,
                pre,
                extra_env=extra_env,
                record_video_dir=record_video_dir,
                permissions=permissions,
            )
            if self._is_real_device and not self._attach:
                self._reset_device_location(driver)
        except BaseException:
            self._abandon_prestart()
            # No driver comes back, so no teardown will close the lease's `nativeZ` bridge, which
            # `_start` opens before any precondition can refuse the lease.
            self._close_zorder_forwarder()
            raise
        bundle_id = require_ios(eff).bundle_id
        if stale is not None and stale.current != bundle_id:
            # A warm runner a previous lease's device group retargeted still addresses that lease's
            # last member; point it back at this lease's own app before any step reads (BE-0447).
            _retarget(driver, bundle_id)
        self._lease_driver = driver
        self._member_drivers = {}
        self._group = None
        self._launch_inputs = (pre, dict(extra_env or {}))
        return driver

    def _start(
        self,
        eff: Effective,
        pre: ResolvedPreconditions,
        *,
        extra_env: Mapping[str, str] | None = None,
        record_video_dir: Path | None = None,  # noqa: ARG002  # Environment shape
        permissions: Mapping[str, str] | None = None,
    ) -> base.Driver:
        ios = require_ios(eff)
        xcfg = ios.xcuitest
        device_type = effective_device_type(xcfg)
        # Recorded here, before either branch, so every `make_driver` call below — the cold spawn's
        # and the warm resume's alike — reaches it. BE-0424's app-crash signal scopes itself out on a
        # real device: `notRunning` there can be an OS memory-pressure kill, and its crash reports
        # never land in this host's own `DiagnosticReports` to be attached.
        self._is_real_device = device_type == "device"
        # Host-side alone, so a warm runner serves either value and needs no respawn for it.
        self._step_execution = _step_execution_of(xcfg)
        self._own_app = (ios.bundle_id, ios.app_path)
        # The app answers `nativeZ` on the port this run injected, so the client is built from the
        # same launch env the app will read (BE-0355). Held on the environment rather than threaded
        # through the spawn path, so a warm resume reuses the responder its own launch set up.
        self._zorder = self._zorder_channel(_zorder_client(extra_env), device_type)
        # Read once and cleared here rather than where it is honored, so no `start` can leave a stale
        # escalation behind for a later lease — including the real-device route below, which returns
        # before the rung and has no simctl to mint a device through anyway.
        replace_device = self._replacement_requested
        self._replacement_requested = False
        # Cleared here too, so no cold or attach start leaves it for a later lease.
        prestart, self._prestart_request = self._prestart_request, None
        self._lead_erases = pre.erase

        if self._attach:
            return self._start_attached(eff, pre, device_type, extra_env, permissions)

        if device_type == "device":
            # A real device is not managed through simctl: it is already powered on and its build is
            # installed out of band. `enforce_settings` in `start` already refused the erase, the
            # install, and the permission grants this route cannot apply, unless the target ignores them.
            return self._spawn_cold(eff, pre, device_type, extra_env, permissions)

        # A pending escalation (BE-0354) is served before anything else touches the device: the run
        # pipeline asked for a replacement because an erase was already tried on this one and did not
        # clear the degradation, so preparing or reusing the degraded device first would only spend
        # the remedy the escalation exists to skip. The swap leaves the environment on a device that
        # has never run anything, which is a cold spawn by construction — no warm runner to reuse.
        if replace_device and self._provision.boot_ready:
            raise simctl.DeviceError(
                f"Simulator {self._udid} is managed by its device provider; it cannot be replaced"
            )
        if replace_device:
            # The discard's `terminate` is bounded now (BE-0363), and on *this* device the wedge it
            # would report is the reason the escalation exists — so raising here would consume the
            # one remedy left, with no second chance: `_replacement_requested` was already cleared
            # above, so the retry lease would take the ordinary path below and fail the same way.
            # The swap itself keeps every other timeout loud, and `_replace_degraded_device` makes
            # the same call for its own shutdown two lines down. Logged rather than suppressed, like
            # every other caller that absorbs this timeout: `terminate` and `shutdown` are different
            # commands, so the one below is not guaranteed to wedge too, and swallowing this one
            # silently would lose the very diagnosis BE-0363 exists to produce.
            try:
                self._discard_runner()
            except simctl.DeviceTimeout as exc:
                _logger.warning(
                    "discarding the runner on Simulator %s: %s; replacing it anyway",
                    self._udid,
                    exc,
                )
            self._replace_degraded_device(eff)
            # The erase is dropped *here*, where the swap actually happened, rather than by the
            # caller that asked for it: a device this method just created has nothing to erase, and
            # honoring the precondition would pay a second shutdown-and-boot cycle on it for no state
            # change. Deciding it caller-side would mean predicting this branch — and a request that
            # never reached this instance (a lease whose environment the pool had already evicted)
            # would then leave the retry with neither remedy.
            return self._spawn_cold(
                eff,
                dataclasses.replace(pre, reinstall="clean"),
                device_type,
                extra_env,
                permissions,
            )

        # Simulator: reuse a healthy warm runner across leases (BE-0291). `erase` shuts the Simulator
        # down (killing the runner), so a scenario that erases forces a cold respawn; a wedged runner
        # is a cache miss too (Unit 4), costing one extra cold start rather than the run. A scenario
        # under a different locale than the one this device's SpringBoard is pinned to forces a cold
        # respawn for the same reason (BE-0320): only a cold spawn re-pins and reboots, so reusing
        # the warm runner would run the scenario against the previous scenario's language. The reuse
        # budget (`_max_warm_reuses`) forces a cold respawn *before* the runner accumulates enough
        # app.launch() cycles to crash mid-scenario (BE-0287) — a proactive refresh, checked before the
        # health probe so a spent runner skips straight to a cold spawn.
        if (
            not pre.erase
            # A provisioned Simulator is never pinned, so its locale cannot go stale under a runner.
            and (
                self._provision.boot_ready or self._pinned_locale == pre.resolved_locale(eff.locale)
            )
            and self._spawned_tap_synthesis == _tap_synthesis_of(require_ios(eff).xcuitest)
            and self._spawned_scroll_velocity == _scroll_velocity_of(require_ios(eff).xcuitest)
            and self._warm_reuses < _max_warm_reuses()
            and (driver := self._healthy_resident_driver()) is not None
        ):
            return self._resume_warm(eff, pre, extra_env, permissions, driver, prestart)
        self._discard_runner()  # drop any dead / lingering / reuse-spent runner before a fresh spawn
        return self._spawn_cold(eff, pre, device_type, extra_env, permissions)

    def _start_attached(
        self,
        eff: Effective,
        pre: ResolvedPreconditions,
        device_type: str,
        extra_env: Mapping[str, str] | None,
        permissions: Mapping[str, str] | None,
    ) -> base.Driver:
        """Bring the runner up over the app the operator left running, or launch it bare (BE-0455)."""
        # The CLI rejects these combinations before any device is touched; repeated here so no other
        # caller can reach a path that would wipe or miss the device the operator is looking at.
        if device_type == "device":
            raise simctl.DeviceError("attach is only supported on the local iOS Simulator")
        if pre.erase:
            raise simctl.DeviceError("attach never erases the device it attaches to")
        # Neither is applied on attach, so a caller asking for one is refused rather than left to run
        # against an app whose deeplink never opened or whose grant never landed.
        if pre.deeplink is not None:
            raise simctl.DeviceError("attach never opens a deeplink in the app it attaches to")
        if permissions:
            raise simctl.DeviceError(
                "attach never changes the permissions of the app it attaches to"
            )
        # Attach never boots a device, because booting is device-wide. The listing is read first so a
        # wedged CoreSimulator is not reported as "nothing booted": `resolve_udid` leaves the `booted`
        # alias unresolved on both, and only a listing that did answer tells them apart.
        booted = simctl.device_booted(self._udid, self._run)
        if booted is None:
            raise simctl.DeviceError(f"could not read whether Simulator {self._udid} is booted")
        if self._udid == "booted":
            raise simctl.DeviceError("no booted Simulator; boot one first")
        if not booted:
            raise simctl.DeviceError(f"Simulator {self._udid} is not booted; boot it first")
        ios = require_ios(eff)
        e = simctl.Env(self._udid, run=self._run)
        try:
            running = e.is_app_running(ios.bundle_id)
            # `XCUIApplication.launch()` does not fail cleanly on a bundle id with nothing installed,
            # so the fallback launch checks first.
            if not running and not e.app_container_exists(ios.bundle_id):
                raise simctl.DeviceError(
                    f"{ios.bundle_id} is not installed on Simulator {self._udid}; install it first"
                )
        except subprocess.CalledProcessError as exc:
            raise simctl.device_error(exc) from exc
        self._bundle_id = ios.bundle_id
        self._app_path = ios.app_path
        forwarded_base: dict[str, str] = {"BAJUTSU_BUNDLE_ID": ios.bundle_id}
        forwarded_base.update(_forwarded_tap_synthesis(ios.xcuitest))
        forwarded_base.update(_forwarded_scroll_velocity(ios.xcuitest))
        if running:
            # An attached app already started with whatever env it has; there is nothing to forward.
            # Under `inApp` the runner then refuses the mode at startup, since the app never got the
            # channel's port and token (BE-0409).
            forwarded_base["BAJUTSU_ATTACH"] = "1"
        else:
            # The fallback launch is bajutsu's own, so it carries the `inApp` channel like any other.
            in_app_env = _in_app_tap_env(ios.xcuitest)
            self._in_app_tap = (ios.bundle_id, in_app_env) if in_app_env else None
            launch_env, launch_args = self._launch_params(eff, pre, extra_env)
            forwarded_base.update(_forwarded_launch(launch_env, launch_args))
            self._app_launched_at = time.time()
        runner_path = _resolve_runner(ios.xcuitest, device_type, build_cwd=eff.base_dir)

        def spawn() -> _Spawned:
            return self._spawn_runner(runner_path, forwarded_base, device_type)

        # One attempt and no recovery: the retry's discard and the ladder's reboot would each destroy
        # the app this start exists to keep, so a failed spawn fails once, with the runner's log tail.
        spawned = _spawn_cold_with_retry(
            spawn, timeout=_runner_startup_timeout(), recover=_no_recovery, attempts=1
        )
        self._await_touch_monitor()
        self._cold_spawned_before = True
        # Warm reuse terminates and relaunches the app, so an attached runner is never offered to it.
        self._reusable = False
        self._attach_outcome = "attached" if running else "launched"
        return spawned.driver

    def release_runner(self) -> None:
        """Stop the runner and leave the app under test running — the attach session's exit (BE-0455).

        `xcodebuild` runs in its own session (`_spawn_runner`), so a shell that merely exits would
        leave it behind, still holding the device's automation session.
        """
        self._discard_runner()

    def _spawn_cold(
        self,
        eff: Effective,
        pre: ResolvedPreconditions,
        device_type: str,
        extra_env: Mapping[str, str] | None,
        permissions: Mapping[str, str] | None,
    ) -> base.Driver:
        """Bring the runner up from cold: simctl prep (Simulator only), then spawn `xcodebuild`.

        The simctl device prep runs once on the healthy path; only the `xcodebuild` spawn is retried
        (BE-0319 unit 4). `_spawn_cold_with_retry` awaits readiness with a liveness check (unit 3),
        retries a one-off cold-start blip once, discards every failed attempt (no leaked subprocess —
        the leak BE-0290 prevents), and on a repeatable failure fails loudly with each attempt's
        captured tail. Between attempts on a Simulator it also repairs the device
        (`_recover_between_attempts`), which is the one path that runs the prep a second time.
        """
        ios = require_ios(eff)
        self._bundle_id = ios.bundle_id if device_type != "device" else None
        self._app_path = ios.app_path if device_type != "device" else None
        if device_type != "device":
            self._prepare_simulator(eff, pre, permissions, cold=True)

        # The runner launches the app via XCUIApplication.launch(). The resolved preconditions are
        # forwarded through env vars: the runner sets BAJUTSU_ENCODED_LAUNCH_ENV on launchEnvironment
        # and BAJUTSU_ENCODED_LAUNCH_ARGS as launchArguments, falling back to BAJUTSU_LAUNCH_ENV_* /
        # BAJUTSU_LAUNCH_ARGS only for a runner older than the encoded pair (`_forwarded_launch`);
        # the plain form's URLs arrive with `//` collapsed, so it is not the one to inspect.
        in_app_env = _in_app_tap_env(ios.xcuitest)
        self._in_app_tap = (ios.bundle_id, in_app_env) if in_app_env else None
        launch_env, launch_args = self._launch_params(eff, pre, extra_env)
        runner_path = _resolve_runner(ios.xcuitest, device_type, build_cwd=eff.base_dir)
        forwarded_base = {
            # One generic runner drives whatever app the run targets, so it launches this
            # bundle id via XCUIApplication(bundleIdentifier:) rather than its own target app.
            "BAJUTSU_BUNDLE_ID": ios.bundle_id,
            **_forwarded_launch(launch_env, launch_args),
            **_forwarded_tap_synthesis(ios.xcuitest),
            **_forwarded_scroll_velocity(ios.xcuitest),
        }
        if pre.deeplink is not None:
            forwarded_base["BAJUTSU_DEEPLINK"] = pre.deeplink
        if _can_rotate(eff):
            forwarded_base["BAJUTSU_RESET_ORIENTATION"] = "1"

        def spawn() -> _Spawned:
            return self._spawn_runner(runner_path, forwarded_base, device_type)

        # A cold `xcodebuild test-without-building` spins up the XCTest host and launches the app
        # before the runner's server answers /health; on a loaded CI runner that first start well
        # exceeds the 10s default, so give it generous headroom (a warm start still returns at once).
        # A respawn (the Simulator already booted, the app installed) gets the tighter respawn ceiling
        # when the lane sets one, so a dead runner surfaces fast instead of paying the full cold budget.
        # A respawn is either a fresh env the pool built for one (`_respawn`) or *this* env cold-spawning
        # a second time in place — its warm resident died, `start` discarded it, and we are re-spawning
        # (`_cold_spawned_before`), the common mid-run-crash path a reused instance takes. But `erase`
        # shuts the Simulator down (this method's `_prepare_simulator` then reboots and reinstalls), so a
        # post-erase spawn is a genuine first-boot cold start — not a respawn onto a live Simulator — and
        # must keep the full cold ceiling even though this instance has cold-spawned before.
        is_respawn = (self._respawn or self._cold_spawned_before) and not pre.erase
        respawn_ceiling = _respawn_timeout() if is_respawn else None
        timeout = respawn_ceiling if respawn_ceiling is not None else _runner_startup_timeout()

        # A real device has no simctl to recover through — it is powered on out of band — so it keeps
        # the plain retry. Only the Simulator gets the recovery ladder.
        def recover(failure: _AttemptFailure) -> _Recovery | None:
            return self._recover_between_attempts(failure, eff, pre, permissions)

        # Stamped *before* the spawn, not after it returns (BE-0424). The app itself is launched
        # inside the runner, by its own `XCUIApplication.launch()`, so there is no Python-side launch
        # call to stamp beside — and a marker taken once `_spawn_cold_with_retry` has returned would
        # already be later than the launch it names, rejecting the `.ips` of an app that crashed
        # during that very launch. Stamping early can only widen a window the udid and
        # executable-name checks already narrow.
        self._app_launched_at = time.time()
        spawned = _spawn_cold_with_retry(
            spawn,
            timeout=timeout,
            # A provisioned Simulator is not this run's to reboot or replace, which is what the
            # ladder's two repairing rungs do; the probe's own notes go with them (BE-0557).
            recover=_no_recovery
            if device_type == "device" or self._provision.boot_ready
            else recover,
        )
        self._await_touch_monitor()
        # A later cold spawn on this same instance is an in-place respawn, so tighten its ceiling too.
        self._cold_spawned_before = True
        # Only the Simulator runner is kept warm; a real-device runner is torn down per lease.
        self._reusable = device_type != "device"
        self._warm_reuses = 0  # a fresh XCTest session: the app.launch()-cycle count starts over
        self._orientation_dirty = False  # the runner reset the device itself before launching
        self._spawned_tap_synthesis = _tap_synthesis_of(ios.xcuitest)
        self._spawned_scroll_velocity = _scroll_velocity_of(ios.xcuitest)
        return spawned.driver

    def _recover_between_attempts(
        self,
        failure: _AttemptFailure,
        eff: Effective,
        pre: ResolvedPreconditions,
        permissions: Mapping[str, str] | None,
    ) -> _Recovery:
        """Repair the Simulator a failed cold attempt leaves behind, so the retry spawns onto a live device.

        Times the repair proper and checks it against `_recovery_timeout()` once the rung returns — a
        bound on a *slow* recovery, not a hard ceiling: the budget is consulted only between rungs,
        and a rung whose call itself wedges (the exact CoreSimulator degradation this ladder exists
        to recover from) is interrupted by the per-call `simctl` deadline instead, surfacing as a
        device fault rather than a hang (BE-0363). Covers every rung that does return promptly,
        including the two that deliberately change nothing: the probe that opens the ladder is itself a
        subprocess, so a host slow enough to blow the bound merely answering `simctl list` is a host the
        run must give up on, whatever the rung then decided.

        Deliberately excludes the re-prep (`_finish_repair`) that a reboot or replacement earns: that
        prep is the same erase/locale-pin/install work the first bring-up already runs with no bound
        of its own, so a device that demonstrably came back should not fail the run over how long its
        reinstall took.

        Raises:
            DeviceError: if the device cannot be repaired — no replacement can be created, or the repair
                overran `_recovery_timeout()`. A device that will not come back is a device fault, not a
                flaky spawn, so it fails the run rather than funding another doomed attempt.
        """
        started = time.monotonic()
        recovery = self._recovery_rung(failure, eff)
        self._check_recovery_budget(started, recovery.note)
        if recovery.fresh_budget is not None:
            # Only a reboot or a replacement earns a fresh budget, and both leave the device
            # freshly booted but not yet re-prepared — the state the caller's own cold spawn
            # is about to run `xcodebuild` against.
            self._finish_repair(eff, pre, permissions)
        return recovery

    def _recovery_rung(
        self,
        failure: _AttemptFailure,
        eff: Effective,
    ) -> _Recovery:
        """Probe the device and run the one rung its state and this failure call for.

        The rung is chosen by what the attempt failed *on*, because the failures differ in what they
        say about the device. A device simctl no longer lists has to be replaced outright; an
        `xcodebuild` that exited on its own says nothing about the device, so the app it may have left
        running is all there is to clean up; an app-launch timeout or a wait that reached its ceiling
        says the device stopped honouring automation, which only a reboot clears.

        Both repairs that actually change the device earn the same fresh ceiling. A **reboot** ends with
        the device booted (`bootstatus` waited for it) and `_finish_repair` about to reinstall onto it; a
        **replacement** is a device that has never run anything. Either way `_finish_repair`'s reinstall
        is about to run `xcodebuild test-without-building` against a device in a genuine first-boot
        state — fresh CoreSimulator caches, a restarted SpringBoard, no prior XCTest host this boot — the
        same state `_spawn_cold` already gives the full cold ceiling on its own erase path regardless of
        this instance's respawn history (see the `is_respawn` comment above). Handing a rebooted respawn
        only the tighter respawn ceiling it started on would size that first bring-up for a warm reuse it
        is not. A reboot that could not even confirm the device left `Booted` earns neither: nothing
        changed, so it carries a note and no fresh budget like the two do-nothing rungs below.

        Returns the note and fresh readiness ceiling `_spawn_cold_with_retry` folds into its diagnostics
        and budget; a rung that changed nothing about the device carries a note and no fresh budget.
        """
        probe = simctl.device_available(self._udid, self._run)
        if probe is False:
            note = self._replace_vanished_device(eff)
            return _Recovery(note, fresh_budget=_runner_startup_timeout())
        if probe is None:
            # The listing itself failed, so nothing is known about the device. Repairing on a guess
            # could reboot a healthy device — or replace one that never vanished — so this rung
            # deliberately does nothing beyond what the discard already did.
            return _Recovery("could not probe the device; left it as it is")
        if failure.kind == "process-exit":
            # `xcodebuild` gave up by itself and fast, which is the transient blip BE-0319's retry was
            # written for. The discard has already terminated the app, so the device needs nothing.
            return _Recovery("xcodebuild exited on its own; device left booted")
        return self._reboot_device()

    def _check_recovery_budget(self, started: float, note: str) -> None:
        """Fail the run when a recovery rung overran its wall bound.

        Checked after the rung rather than inside it: the simctl steps are blocking calls this cannot
        preempt, so the bound catches a device that took absurdly long to come back rather than
        cutting a boot short. A rung that overran has spent the budget the retry would need anyway.

        Raises:
            DeviceError: if the rung took longer than `_recovery_timeout()`.
        """
        spent = time.monotonic() - started
        if spent > _recovery_timeout():
            raise simctl.DeviceError(
                f"Simulator recovery exceeded {_recovery_timeout()}s (spent {spent:.1f}s): {note}"
            )

    def _await_boot(self) -> None:
        """Block until the device this environment holds has finished booting (BE-0359).

        `simctl boot` returns once the boot has been *requested*, so every caller that boots a device
        and then uses it needs this: installing an app or starting `xcodebuild` against a SpringBoard
        that is still coming up is what produces the `Timed out attempting to launch app` signature
        the recovery ladder above exists to repair after the fact. The wait is deliberately unbounded,
        like the install and permission steps beside it — a device that takes 80 seconds to come up
        has not failed, and BE-0363 owns the question of a deadline for `simctl` calls as a whole.

        Private to this class because `Env.boot()` suppresses its own failure: a future caller that
        boots outside these call sites stays outside the wait, the same boundary the recovery ladder's
        two rungs already lived within.

        Raises:
            DeviceError: if `bootstatus` itself fails — a device that will not finish booting.
        """
        try:
            self._run(simctl.bootstatus_cmd(self._udid), None)
        except subprocess.CalledProcessError as exc:
            raise simctl.device_error(exc) from exc

    def _reboot_device(self) -> _Recovery:
        """Shut the Simulator down and boot it back up. `_finish_repair` re-establishes scenario state.

        `Env.shutdown()` suppresses its own failure — though no longer a deadline it exceeded, which
        BE-0363 lets out so this rung raises rather than reporting a reboot it never performed —
        right for the benign "already shutting down"
        case it was written for, but a CoreSimulator wedged enough to stop honouring automation is
        exactly where `simctl shutdown` itself fails. Left unchecked, that failure is invisible: `boot`
        no-ops on a device that never left `Booted`, `bootstatus -b` sees it already booted and returns
        at once, and the retry would spawn onto the same still-wedged device with a fresh ceiling
        instead of the exhausted shared one — the pre-recovery stall, plus one extra ceiling of wall
        time. Reading the device's booted state back after `shutdown` is what tells a real reboot from
        a no-op, the same read-back `_pin_system_locale` already does for a `defaults write` that can
        exit 0 without surviving the shutdown. The read-back is itself three-valued, like
        `device_available`: the same wedged host that makes `shutdown` no-op can also make `simctl
        list devices booted` fail outright, and an unreadable listing confirms a reboot no more than
        a listing that still shows the device up does.
        """
        e = simctl.Env(self._udid, run=self._run)
        e.shutdown()
        if simctl.device_booted(self._udid, self._run) is not False:
            _logger.warning(
                "Simulator %s did not shut down; the reboot rung had no effect", self._udid
            )
            return _Recovery(f"{self._udid} would not shut down; left as it is")
        e.boot()
        self._await_boot()
        _logger.warning("rebooted Simulator %s after a failed cold runner spawn", self._udid)
        return _Recovery(f"rebooted {self._udid}", fresh_budget=_runner_startup_timeout())

    def _finish_repair(
        self, eff: Effective, pre: ResolvedPreconditions, permissions: Mapping[str, str] | None
    ) -> None:
        """Re-prepare the device a reboot or replacement just brought back, outside the recovery bound.

        The erase / locale-pin / install cycle this runs is exactly what the first cold bring-up
        already pays with no timeout of its own (`_spawn_cold`), so holding the repaired device to
        the same policy here — rather than folding it into `_check_recovery_budget` — keeps a device
        that genuinely recovered from failing the run over a slow but successful reinstall.
        """
        try:
            self._prepare_simulator(eff, pre, permissions, cold=True)
        except subprocess.CalledProcessError as exc:
            raise simctl.device_error(exc) from exc

    def request_device_replacement(self) -> None:
        """Escalate the next `start` to a replacement device (BE-0354).

        The run pipeline calls this when a crash retry that already forced an erase crashed again, or
        when the attempt's video-start confirmation stalled — both say the degradation lives in the
        device's services rather than its data, which an erase resets and a replacement does not
        inherit. Recorded rather than acted on: the swap belongs to the next bring-up, where
        `replaced_device` then reports it and the pool re-keys everything it holds by udid.
        """
        self._replacement_requested = True

    def _replace_degraded_device(self, eff: Effective) -> None:
        """Move this environment onto a fresh Simulator, quarantining the degraded one (BE-0354).

        The rung above the crash retry's forced erase. An erase resets the device's data, so it
        recovers the app-data corruption class; the failure this serves is the other one — a Simulator
        whose capture services have wedged under a runner whose HTTP server still answers, which the
        erase was measured not to clear. A device that has never run anything cannot inherit that
        state, and the machinery to mint one already exists for the vanished-device rung.

        The degraded device is shut down and, because the pool follows `replaced_device` onto the
        replacement, never freed back to the queue — the same quarantine a vanished device gets today.
        The shutdown is best effort (`Env.shutdown` suppresses its own failure, and a deadline it
        exceeded is suppressed here, since BE-0363 deliberately lets that one out of the module): a
        CoreSimulator wedged enough to refuse or to hang on it is exactly why the run is leaving this
        device, so failing here would only replace one loud failure with a less useful one — and
        would abandon a replacement already confirmed creatable. Unlike `_reboot_device`, which keeps
        the timeout because the ladder still has a rung to choose, this site is past that decision.
        It runs only once a replacement is known to be
        creatable, so a host that cannot mint one leaves the degraded device up for the caller's
        fallback rather than turned off on the way to a loud failure.

        Raises:
            DeviceError: as `_replacement_target` does, before anything about the device changes.
        """
        old = self._udid
        # Trigger-neutral wording: the escalation also fires on a stalled video start, from the
        # *first* crash, where no erase was ever forced — and this clause reaches the operator on the
        # path where no replacement could be made, so it must not claim one was.
        device_type = self._replacement_target(eff, why="needs replacing after a crash")
        try:
            simctl.Env(old, run=self._run).shutdown()
        except simctl.DeviceTimeout as exc:
            _logger.warning("quarantining Simulator %s: %s; replacing it anyway", old, exc)
        note = self._create_replacement(device_type)
        # The spawn that follows is a genuine first bring-up — a device just created and booted, with
        # no app installed and no XCTest host this boot — so it earns the full cold readiness ceiling,
        # not the tighter respawn one this environment's history would otherwise select. Exactly the
        # reasoning `_spawn_cold`'s own erase path already applies.
        self._respawn = self._cold_spawned_before = False
        _logger.warning(
            # Which signal selected this rung is the pipeline's to log; saying "after a forced erase"
            # here would misreport the stall-triggered path, which escalates from the first crash.
            "Simulator %s could not be recovered in place; shut it down and %s",
            old,
            note,
        )

    def _replace_vanished_device(self, eff: Effective) -> str:
        """Create a Simulator to take the place of one simctl no longer lists. `_finish_repair` preps it.

        Observed on CI as an `xcodebuild` exiting with "Unable to find a device matching the provided
        destination specifier" while the host's whole iOS device set had gone. Retrying onto a device
        that no longer exists cannot work, so the run continues on a replacement — and `bootstatus`
        runs here so a fresh device's first boot is paid before `_finish_repair`'s prep rather than
        inside the next attempt's readiness ceiling.

        Raises:
            DeviceError: as `_replacement_target` does — no device type to clone, or no `appPath`.
        """
        old = self._udid
        note = self._create_replacement(self._replacement_target(eff, why="is gone"))
        _logger.warning("Simulator %s vanished from CoreSimulator; %s", old, note)
        return f"{old} vanished; {note}"

    def _replacement_target(self, eff: Effective, *, why: str) -> str:
        """The device type a replacement would be cloned from, or a loud failure. Changes nothing.

        Held apart from `_create_replacement` so both rungs can find out whether a replacement is
        possible *before* they touch the device they are leaving: the crash-retry rung shuts the
        degraded device down, and turning it off on the way to a failure would leave the caller's
        fallback worse off than no escalation at all. `why` names the caller's case, since an operator
        reading either message needs to know which rung ran.

        Raises:
            DeviceError: if no replacement can be created — chiefly a host that lost its iOS runtimes
                along with the device, where there is nothing left to run on — or if the target
                configures no `subject.path`, since a blank replacement would have no app to install.
        """
        old = self._udid
        # A replacement is a blank device, so without a `subject.path` to install onto it the retry has
        # nothing to launch: say so here rather than spending the create, the boot and a full cold
        # ceiling proving it.
        if require_ios(eff).app_path is None:
            raise simctl.DeviceError(
                f"Simulator {old} {why} and this target configures no subject.path, so a replacement "
                "device would have no app to launch; set subject.path so the recovery can install it, "
                "or bring a fresh Simulator up with the app installed and re-run"
            )
        if self._device_type_id is None or self._device_runtime_id is None:
            # A replacement of another model or OS would change what the run observes, so one that
            # cannot keep the vanished device's own type and runtime fails rather than guesses
            # (BE-0452).
            raise simctl.DeviceError(
                f"Simulator {old} {why} and its device type and runtime were never read, so no "
                "replacement of the same model and OS can be created; bring a fresh Simulator up "
                "and re-run"
            )
        return self._device_type_id

    def _create_replacement(self, device_type: str) -> str:
        """Create, boot, and adopt a fresh Simulator of `device_type`; the diagnostic note.

        Shared by both rungs that replace a device — the vanished-device rung of a failed cold spawn
        (BE-0344) and the crash retry's escalation above the forced erase (BE-0354) — so the naming,
        the runtime cloning, and the `replaced_device` bookkeeping the pool re-keys on cannot drift
        between them. `bootstatus` runs here so a fresh device's first boot is paid before the
        caller's prep rather than inside a readiness ceiling.

        The replacement **outlives the run**: nothing here or in the pool's teardown deletes it. That is
        deliberate on two counts. It is a healthy device a later run can simply lease, where deleting it
        would make the next run pay another creation on a host that has already shown it loses devices;
        and it is the evidence that this happened at all, which a run that deleted its own replacement
        would leave only in a log line. The cost is one new `bajutsu-recovered-*` device per *run* that
        replaces a device — not one per loss, since nothing here or later adopts an
        existing replacement: the `booted` alias self-heals (a replacement is left booted, so it resolves
        next time), but a config or `--udid` pinned to a permanently-vanished device mints a fresh,
        identically-named replacement on every run instead of converging on the one already created.
        That residue is also why the crash-retry rung is scoped to an unpinned run (see
        `bajutsu/common/backends.py`'s `device_replacement_supported`).
        Cleared by `xcrun simctl delete unavailable`, by deleting the `bajutsu-recovered-*` devices —
        which the name below makes greppable — or by re-pointing the pinned config at the replacement.

        Raises:
            DeviceError: if the fresh device's first boot never completes.
        """
        old = self._udid
        # The model comes first because two consumers read a device's name as its human model: the
        # report's device row, and `serve`'s capability inventory, which takes the `iphone` / `ipad`
        # class token out of it by substring. The `bajutsu-recovered-<udid>` suffix is what lets an
        # operator reading `simctl list` afterwards tell which recovery minted which device.
        name = f"{simctl.device_type_label(device_type)} (bajutsu-recovered-{old})"
        # Pinning the replaced device's own runtime keeps the replacement on the same iOS version a
        # scenario was written against; when that runtime is itself gone, the create fails the run.
        requested_runtime = self._device_runtime_id
        replacement = simctl.create_device(
            device_type, self._run, name=name, runtime=requested_runtime
        )
        self._udid = replacement
        self._replaced_from = old
        self._pinned_locale = None  # a fresh device: nothing has pinned its SpringBoard yet
        self._installed_app_digest = None  # a fresh device: nothing is installed on it yet
        self._containers.clear()
        # Cleared, not set: `_finish_repair`'s prep re-reads both from the replacement itself, so the
        # recorded facts come from the device rather than from what was asked for.
        self._device_type_id = self._device_runtime_id = None
        self._await_boot()
        return f"created replacement {replacement} ({device_type}, runtime {requested_runtime})"

    def _spawn_runner(
        self, runner_path: Path, forwarded_base: Mapping[str, str], device_type: str
    ) -> _Spawned:
        """Spawn one `xcodebuild test-without-building` runner and hand back its liveness handles.

        Allocates a fresh port per attempt (so successive respawns leave separate capture files),
        patches the .xctestrun with the forwarded env, captures the runner's output, and builds the
        channel driver. Returns a `_Spawned` reading from this environment's just-set state — the
        surviving attempt's state is the environment's, which warm reuse and teardown then own.
        """
        self._runner_port = self._runner_channel_port(device_type)
        self._runner_token = secrets.token_urlsafe(32)
        try:
            return self._spawn_on_port(runner_path, forwarded_base, device_type)
        except BaseException:
            # The retry loop discards only an attempt that spawned; one that failed before then
            # would otherwise leave the bridge's listener and accept thread running.
            self._close_forwarder()
            self._stop_touch_monitor()
            raise

    def _spawn_on_port(
        self, runner_path: Path, forwarded_base: Mapping[str, str], device_type: str
    ) -> _Spawned:
        """`_spawn_runner`'s body once `_runner_port` is set: patch, spawn, and build the driver."""
        # The passthrough excludes the BAJUTSU_ namespace itself; listing it first is the second guard.
        forwarded = {
            **_runner_process_env(os.environ),
            "BAJUTSU_RUNNER_PORT": str(self._runner_port),
            "BAJUTSU_RUNNER_TOKEN": self._runner_token,
            **forwarded_base,
        }
        # `xcodebuild` does not pass its own environment through to the test-runner process
        # inside the Simulator, so the runner reads these from the .xctestrun's per-target
        # TestingEnvironmentVariables instead. Patch a private copy and run that.
        self._patched_runner = _patch_xctestrun_env(runner_path, forwarded)
        # Read the runner app's own bundle id off the same plist while it is resolved, so a discard
        # can terminate the guest process `xcodebuild`'s process group cannot reach. Scoped to the
        # Simulator like `_bundle_id`: a real device has no simctl to terminate through.
        self._runner_bundle_ids = (
            _runner_host_bundle_ids(runner_path) if device_type != "device" else ()
        )
        runner_out = self._open_runner_output()
        # One probe per spawn over this attempt's capture (the port keys the file), so a retry starts
        # from an empty offset on its own log. Built before the driver below, which reads it through
        # `_runner_alive`, and shared with the cold gate — a second instance would race this one for
        # the marker (BE-0354).
        self._run_ended = _run_ended_probe(self._runner_log)
        bundle = self._result_bundle_path()
        # Started before the runner, so the stream already listens when the runner announces itself.
        self._start_touch_monitor(device_type)
        try:
            proc = subprocess.Popen(
                [  # noqa: S607 — xcodebuild resolved on PATH; requires Xcode
                    "xcodebuild",
                    "test-without-building",
                    "-xctestrun",
                    str(self._patched_runner),
                    "-destination",
                    # Simulator vs real device (BE-0238); `_destination` validates the udid inline
                    # before it lands on the argv, the same defense-in-depth simctl applies.
                    _destination(device_type, self._udid),
                    *_device_set_args(device_type),
                    *(
                        (
                            "-resultBundlePath",
                            str(bundle),
                            # `-collect-test-diagnostics` defaults to `on-failure`, and on a failure
                            # that means `xcodebuild` embeds a whole sysdiagnose — a Simulator
                            # `system.logarchive` — under the bundle's `Staging/…/Diagnostics/`.
                            # Measured at 163 MB for one spawn, which is both the artifact size and a
                            # disk write on a host that had 189 MB of memory left. BE-0361 rejected
                            # exactly that collection in favour of targeted extracts, so asking for a
                            # bundle must not smuggle it back in: the runner log here plus the CI
                            # action's own bounded `simctl diagnose` already cover the failure.
                            "-collect-test-diagnostics",
                            "never",
                        )
                        if bundle is not None
                        else ()
                    ),
                ],
                env={**os.environ, **forwarded},
                stdout=runner_out,
                # Fold stderr into the same sink so a crash's cause is captured in order.
                stderr=subprocess.STDOUT,
                # Own process group, so teardown reaches the XCTest-host plumbing `xcodebuild`
                # spawned rather than only `xcodebuild` itself — a signal that stops at the parent
                # leaves children holding the device's automation session (`_discard_runner`). The
                # trade: this also takes the runner out of the CLI's foreground process group, so a
                # terminal Ctrl-C no longer reaches `xcodebuild` directly — cleanup then depends on
                # Python's own exception handling (`_spawn_cold_with_retry`'s and `lease()`'s
                # `except BaseException`, `run.py`'s `finally: shutdown()`), which still runs
                # `_discard_runner`'s sweep on a single interrupt or any other exception, covering the
                # common case. A bare `SIGTERM` is covered as of BE-0370: `bajutsu run` answers it
                # by asking the run to stop at its next safe boundary, so the same Python cleanup
                # runs and this teardown happens. What remains uncovered is a second interrupt
                # landing mid-teardown, a `SIGKILL`, and a `SIGTERM` that outlives the grace period
                # BE-0370's handler enforces — each would orphan `xcodebuild` and its children in
                # their own session, a narrower version of the wedged-Simulator failure this unit
                # exists to clear, left as a known gap rather than closed with signal-handling
                # machinery this module does not otherwise need.
                start_new_session=True,
            )
        except OSError as exc:
            raise simctl.DeviceError(f"failed to start xcodebuild: {exc}") from exc
        finally:
            # `Popen` dups the fd into the child at spawn, so the parent's copy is no longer needed;
            # closing on the error path too means a failed spawn never leaks the log handle.
            runner_out.close()
        self._runner_proc = proc
        self._runner_spawned_at = time.time()
        self._crash_snapshotted = False
        _logger.info("xcuitest runner output → %s", self._runner_log)

        driver = backends.make_driver(
            self._actuator,
            self._udid,
            backends.XcuitestDeps(
                runner_port=self._runner_port,
                runner_token=self._runner_token,
                runner_alive=self._runner_alive,
                on_stall=self._capture_stall,
                device_os=self._device_os(),
                is_real_device=self._is_real_device,
                zorder=self._zorder,
                url_schemes=self._url_schemes,
                touch_monitor=self._touch_monitor,
                step_execution=self._step_execution,
            ),
        )
        # `log_tail` / `discard` reach live environment state (`self._runner_log` / `self._runner_proc`);
        # they are valid only until the next `spawn()` overwrites it, which the strictly sequential
        # retry loop (spawn → await → log_tail → discard → next spawn) guarantees. A failed cold
        # attempt keeps its log (`keep_log`) and skips the mid-run-crash warning (its reason is
        # already in the raised error).
        return _Spawned(
            driver=driver,
            ready=cast(base.BackendLifecycle, driver).health_ready,
            poll=proc.poll,
            log_tail=self._runner_log_hint,
            discard=lambda: self._discard_runner(warn_on_crash=False, keep_log=True),
            run_ended=self._run_ended,
        )

    def _start_touch_monitor(self, device_type: str) -> None:
        """Stream the Simulator's log for the runner about to spawn (BE-0462).

        A real device gets none: its unified log does not reach the host the same way.

        Raises:
            DeviceError: The stream could not be started.
        """
        self._stop_touch_monitor()
        if device_type == "device":
            return
        journal = None if self._runner_log is None else _touch_journal_path(self._runner_log)
        monitor = TouchMonitor(stream_command(self._udid), journal=journal)
        try:
            monitor.start()
        except TouchMonitorError as exc:
            raise simctl.DeviceError(f"Simulator {self._udid}: {exc}") from exc
        self._touch_monitor = monitor

    def _await_touch_monitor(self) -> None:
        """Fail a runner whose startup marker the monitor never saw, rather than run unprotected.

        Raises:
            DeviceError: The marker did not arrive; the runner is discarded first.
        """
        if self._touch_monitor is None:
            return
        try:
            self._touch_monitor.await_serving()
        except TouchMonitorError as exc:
            self._discard_runner(warn_on_crash=False, keep_log=True)
            raise simctl.DeviceError(f"Simulator {self._udid}: {exc}") from exc

    def _stop_touch_monitor(self) -> None:
        if self._touch_monitor is not None:
            self._touch_monitor.stop()
            self._touch_monitor = None

    def _runner_channel_port(self, device_type: str) -> int:
        """The port the runner binds and the driver dials, bridged to the device when it is real.

        The runner binds its server on its own loopback. A Simulator shares the host's, so a free
        host port is enough; a real device does not, so the port is the host end of a usbmuxd
        bridge to the same number on the device — the iOS counterpart of the resident Android
        channel's `adb forward`.
        """
        self._close_forwarder()  # a previous attempt's bridge, should a discard have missed it
        if device_type != "device":
            return _allocate_port()
        forwarder = UsbmuxForwarder(self._udid)
        try:
            port = forwarder.start()
        except OSError as exc:  # usbmuxd unreachable or silent, the device unlisted, or no bind
            forwarder.close()
            raise simctl.DeviceError(
                f"cannot bridge to the runner on device {self._udid}: {exc}"
            ) from exc
        self._forwarder = forwarder
        return port

    def _resume_warm(
        self,
        eff: Effective,
        pre: ResolvedPreconditions,
        extra_env: Mapping[str, str] | None,
        permissions: Mapping[str, str] | None,
        driver: base.Driver,
        prestart: Prestart | None = None,
    ) -> base.Driver:
        """Reuse the live runner: re-prep the device and relaunch the app, skipping the spawn (BE-0291).

        The same app-only restart `device_relauncher` does within a lease — terminate, relaunch with
        this scenario's env / args / locale, and open its deeplink — now applied across leases, so the
        runner (which drives whatever app is launched and holds no scenario state) is reused. The
        caller has already confirmed the runner is healthy (and `_reusable` is already set) and that the
        scenario does not erase, so the per-scenario device reset (`reinstall` / permissions) still runs
        before the app launches and a reused runner never weakens the isolation a cold lease gives
        (Unit 2). `driver` is the channel the health probe already built on the runner's port, returned
        as-is; the app-readiness wait is launch_driver's, the same as the cold path. *prestart*'s
        captures spawn once the old app has ended, so they hold this scenario's own launch and
        neither the reinstall nor the previous app's teardown (BE-0586).
        """
        ios = require_ios(eff)
        # The lease's own app, as `_spawn_cold` records it: a device group's next lease can own a
        # different app than the one this runner was spawned for, and a stale id would seed the
        # group's runner target with the wrong app (BE-0447).
        self._bundle_id = ios.bundle_id
        self._app_path = ios.app_path
        stopped = self._prepare_simulator(eff, pre, permissions, cold=False)
        launch_env, launch_args = self._launch_params(eff, pre, extra_env)
        e = simctl.Env(self._udid, run=self._run)
        try:
            # An uninstall or a wipe already stopped the app, so a terminate has nothing to do;
            # `launch` passes --terminate-running-process for anything that relaunched it since
            # (#3092). A `clean` target with no `subject.path` never uninstalls, so it still needs it.
            if not stopped:
                e.terminate(ios.bundle_id)
            if _can_rotate(eff) and self._orientation_dirty:
                self._reset_orientation(driver)
                self._orientation_dirty = False
            if prestart is not None:
                self._prestarted = start_captures(self._udid, prestart, self._run)
            # The cross-lease warm-reuse launch (BE-0291), and the fourth site this marker is stamped
            # at. Without it the marker would stay frozen at the original cold launch, so a scenario
            # resuming warm on this device would sweep back far enough to match an *earlier*
            # scenario's `.ips` — which passes both the executable-name and the udid check, being the
            # same app on the same Simulator (BE-0424).
            self._app_launched_at = time.time()
            e.launch(ios.bundle_id, launch_args, launch_env)
            if pre.deeplink is not None:
                e.openurl(pre.deeplink)
        except subprocess.CalledProcessError as exc:
            self._abandon_prestart()
            raise simctl.device_error(exc) from exc
        except BaseException:
            self._abandon_prestart()
            raise
        self._warm_reuses += (
            1  # one more app.launch() cycle on this runner (toward the reuse budget)
        )
        return driver

    def _prepare_simulator(
        self,
        eff: Effective,
        pre: ResolvedPreconditions,
        permissions: Mapping[str, str] | None,
        *,
        cold: bool,
    ) -> bool:
        """The simctl device prep shared by the cold spawn and the warm resume.

        Returns whether it stopped the app, by uninstalling it or ahead of a wipe.

        `cold` runs the full device reset (erase → boot); a warm resume skips it — the Simulator is
        already booted under the live runner, and `erase` would shut it down (so a warm resume never
        carries erase). Both reinstall the app and (re)apply permissions, so a reused runner starts
        each scenario from the same known state a cold lease does (BE-0291 Unit 2).
        """
        ios = require_ios(eff)
        e = simctl.Env(self._udid, run=self._run)
        stopped = False
        level = pre.reinstall
        fell_back = False
        try:
            if cold:
                self._reset_simulator(e, eff, pre)
            if level == "data":
                # Before the wipe, so the app cannot write back what is being deleted.
                e.terminate(ios.bundle_id)
                stopped = True
                self._install_build(e, ios, level)
                if (why := self._wipe_data(e, ios.bundle_id)) is not None:
                    if not ios.app_path and not self._provision.app_preinstalled:
                        raise simctl.DeviceError(
                            f"reinstall: data could not wipe {ios.bundle_id}, and there is no"
                            f" subject.path to reinstall it from: {why}"
                        )
                    level = "clean"
                    fell_back = True
            if level != "data":
                installed = self._installed_app_digest
                stopped = self._install_build(e, ios, level) or stopped
                if fell_back:
                    # The same build went back on, so the next `data` start need not install it
                    # again: an app that always falls back would otherwise install twice.
                    self._installed_app_digest = installed
                if level == "clean" and self._provision.app_preinstalled:
                    self._containers.clear()
                    self._reinstall_provisioned(e, ios.bundle_id)
                    stopped = True
            if level in ("clean", "data"):
                # Neither `uninstall`, `install`, nor the wipe touches TCC.db — verified on-device,
                # only `erase` above does — so these levels must reset permissions themselves, the
                # same way `adb.Env.clear` resets grants on the equivalent Android path. A target
                # with no `appPath` here (an already-installed build a provider handed over) still
                # needs this: `clean` and `data` promise a known permission state for it.
                e.reset_permissions(ios.bundle_id)
            # Set permission state after install (the grant targets an installed bundle) but before
            # the app launches, so a prompt never blocks it (BE-0276). `clean` resets TCC itself just
            # above; `reinstall: overwrite` never resets permissions on its own (nor does `erase`
            # re-grant anything, nor does the digest skip above change this) — a scenario that must
            # start from a known state under `overwrite` names every service it cares about here.
            if permissions:
                e.apply_permissions(ios.bundle_id, permissions)
            # A simulated location outlives the runner, so without this a scenario would start at
            # one an earlier scenario set (BE-0475). Cleared before the app launches, so a launch-time
            # location request never sees it either; the runner's `XCUIDevice.location` writes the
            # same device-wide value, so this one call clears both routes (the BE-0475 Unit 1 spike).
            e.clear_location()
        except subprocess.CalledProcessError as exc:
            raise simctl.device_error(exc) from exc
        return stopped

    def _install_build(self, e: simctl.Env, ios: IosConfig, level: str) -> bool:
        """Put `subject.path` on the device as *level* asks; True when it uninstalled first."""
        if not ios.app_path or self._provision.app_preinstalled:
            return False
        app_path = Path(ios.app_path)
        if not app_path.exists():
            raise simctl.DeviceError(
                f"subject.path not found: {ios.app_path} (build the app first)"
            )
        uninstalled = False
        if level == "clean":
            self._containers.clear()
            e.uninstall(ios.bundle_id)
            uninstalled = True
            # The uninstall above always requires a fresh install right after it, whatever was
            # tracked before — nothing survives to compare against.
            self._installed_app_digest = None
        # `overwrite` and `data` keep the install (BE-0407 Unit 14, BE-0592): if the bundle put
        # there is byte-identical to what this environment already installed, `install` would
        # rewrite the same binary over itself for nothing. `clean` never reads this — it always
        # installs fresh right after the uninstall above, so computing a digest for it would only
        # pay a tree hash that buys nothing.
        digest = _products_digest(app_path) if level in ("overwrite", "data") else None
        if digest is None or digest != self._installed_app_digest:
            self._containers.clear()
            e.install(ios.app_path)
            self._installed_app_digest = digest
        return uninstalled

    def _wipe_data(self, e: simctl.Env, bundle_id: str) -> str | None:
        """Wipe *bundle_id*'s containers in place; the reason when the caller has to reinstall."""
        try:
            containers = self._containers.get(bundle_id)
            if containers is None or not containers.exist():
                containers = _data_wipe.resolve_containers(e, bundle_id)
                self._containers[bundle_id] = containers
            _data_wipe.wipe(containers)
            e.flush_preferences()
        except (
            _data_wipe.WipeUnavailable,
            OSError,
            subprocess.CalledProcessError,
            simctl.DeviceError,
        ) as exc:
            _logger.warning("reinstall: data falls back to clean for %s: %s", bundle_id, exc)
            self._containers.pop(bundle_id, None)
            return str(exc)
        return None

    def _reset_simulator(self, e: simctl.Env, eff: Effective, pre: ResolvedPreconditions) -> None:
        """The cold half of `_prepare_simulator`: erase, boot, and pin the locale.

        A provisioned Simulator gets none of it: its provider booted it, and it is not this run's to
        erase (BE-0557).
        """
        if self._provision.boot_ready:
            if pre.erase:
                raise simctl.DeviceError(
                    f"Simulator {self._udid} is managed by its device provider; it cannot be erased"
                )
            return
        if pre.erase:
            e.shutdown()
            self._containers.clear()
            e.erase()
            # The device just lost every app it had; nothing tracked survives to compare
            # against (BE-0407 Unit 14).
            self._installed_app_digest = None
        e.boot()
        # Both the cold bring-up and the ladder's re-preparation pass through here, so this
        # one wait covers every caller that boots and then installs onto the device.
        self._await_boot()
        # Remember what kind of device this is while it is still listed: a replacement is
        # cloned from this type and runtime, and by the time one is needed the device is gone.
        if self._device_type_id is None:
            resolved = simctl.device_type_of(self._udid, self._run)
            self._device_type_id, self._device_runtime_id = resolved or (None, None)
        self._pin_system_locale(e, pre.resolved_locale(eff.locale))
        # A merged `seedPhotos` requires an effective `reinstall: erase` (`check_preconditions`), so
        # this reuses the same wipe that already guarantees a known-empty library — never runs on
        # a warm resume (which skips this method) or seeds twice into the same device lease.
        if pre.erase and pre.seed_photos:
            e.add_media(pre.seed_photos)

    def _pin_system_locale(self, e: simctl.Env, locale: str) -> None:
        """Force the Simulator's *system* language to `locale`, so SpringBoard renders it too (BE-0320).

        `locale` reaches the app through its own launch arguments (`simctl.locale_args`), but
        SpringBoard — which owns the permission prompts `handleSystemAlert` taps by label — is a
        separate process those arguments never reach. Writing the device's global domain needs a
        booted device (`simctl spawn`), and a running SpringBoard does not pick the value up live,
        so a write is followed by one more boot cycle before the caller installs and launches. The
        common case (already pinned) costs one read and no extra boot.

        The read-back after the reboot is what makes the pin a fact rather than a hope: a `defaults
        write` can exit 0 and still not survive the shutdown. Only a confirmed pin is remembered —
        `_pinned_locale` gates warm reuse, so recording an unconfirmed one would carry the doubt
        across every later lease instead of re-checking on the next cold spawn.

        One failure that read-back cannot see is a reboot that never happened, which is why the
        shutdown is confirmed separately (BE-0359). `Env.shutdown()` suppresses its own failure, so a
        CoreSimulator wedged enough to refuse it leaves SpringBoard on the old language while the
        plist reads back exactly what was written — the value the write changed, not the one
        SpringBoard loaded. Reading the device's booted state back is the only thing that separates
        the two, three-valued as `_reboot_device` reads it, and a device that did not go down leaves
        the pin unrecorded. It only ever downgrades a confirmation: a definite *mis*match still fails
        the run below, since a device reading back another locale is wrong however it got there. The
        boot and its wait run either way, because an unreadable listing may well be a device that
        *did* shut down, and the caller is about to install onto it.

        Raises:
            DeviceError: if the reboot demonstrably left the device on another locale — the run would
                otherwise proceed against an alert language nothing predicts.
        """
        self._pinned_locale = None  # not pinned until the write below is confirmed
        if not e.pin_system_locale(locale):
            self._pinned_locale = locale  # the read already confirmed it; nothing was written
            return
        # The only line that says the pin fired. Without it a CI log cannot answer whether a job even
        # reaches the reboot below, which is what decides how much of this path applies there.
        _logger.info(
            "pinning Simulator %s's system locale to %r; rebooting so SpringBoard renders it "
            "(BE-0320)",
            self._udid,
            locale,
        )
        e.shutdown()
        # Read back before the boot, while a refused shutdown is still distinguishable: `boot` is
        # about to make the device booted either way.
        went_down = simctl.device_booted(self._udid, self._run) is False
        e.boot()
        self._await_boot()
        confirmed = e.system_locale_matches(locale)
        if confirmed is False:
            raise simctl.DeviceError(
                f"failed to pin the Simulator's system locale to {locale!r}; "
                "system-alert button labels would not be deterministic (BE-0320)"
            )
        if confirmed is None:
            # Nothing was observed to be wrong, so the run proceeds — but the pin is unconfirmed, so
            # it is not recorded: the next lease cold-spawns and re-checks rather than reusing a
            # runner on the strength of a write we could not read back.
            _logger.warning(
                "could not read the Simulator's global domain back after pinning it to %r; "
                "the run continues, but warm-runner reuse is disabled until a spawn confirms it "
                "(BE-0320)",
                locale,
            )
            return
        if not went_down:
            # The read-back just passed on a device whose restart was never confirmed: it reads the
            # value the write changed, not the one SpringBoard loaded, so it confirms the write
            # rather than the pin. Nothing is known to be wrong, so the run proceeds — but an
            # unconfirmed pin is not recorded, exactly as an unreadable one above is not. The wording
            # below says "could not confirm" rather than "did not", because `went_down` folds an
            # unreadable listing in with a refused shutdown and only the latter is a wedged device.
            _logger.warning(
                "could not confirm Simulator %s shut down after its system locale was pinned to "
                "%r, so SpringBoard may still render the previous language; the run continues, but "
                "warm-runner reuse is disabled until a spawn confirms the pin (BE-0359)",
                self._udid,
                locale,
            )
            return
        self._pinned_locale = locale

    def _launch_params(
        self, eff: Effective, pre: ResolvedPreconditions, extra_env: Mapping[str, str] | None
    ) -> tuple[dict[str, str], list[str]]:
        """The launch env and args for this scenario (scenario locale overrides the config default)."""
        launch_env = {
            **eff.launch_env,
            **pre.launch_env,
            **(extra_env or {}),
            **self._in_app_tap_env_for(eff),
        }
        launch_args = [
            *eff.launch_args,
            *pre.launch_args,
            *simctl.locale_args(pre.resolved_locale(eff.locale)),
        ]
        return launch_env, launch_args

    def _in_app_tap_env_for(self, eff: Effective) -> dict[str, str]:
        """The `inApp` channel env when *eff* launches the runner's own app, else nothing."""
        if self._in_app_tap is None or require_ios(eff).bundle_id != self._in_app_tap[0]:
            return {}
        return dict(self._in_app_tap[1])

    def _runner_alive(self) -> bool:
        """Whether the runner can still answer on its port: its process runs *and* its test run has not ended.

        The crash-recovery layer reads this to split a recoverable blip from a dead runner: a runner
        that cannot come back will never answer `/health` again on its port, so recovery fails fast
        instead of polling it for the whole window (a runner merely unreachable but alive stays
        BE-0287's recoverable case). `poll()` is `None` while the process runs, an exit code once it
        has ended.

        The process handle alone is not enough (BE-0354). `xcodebuild` outlives its own test run by a
        long way: after a mid-run crash, XCTest restarts the in-Simulator host and re-runs zero tests,
        so the suite reports its result and the parent lives on — the blind spot BE-0305's
        fault-injection measurements recorded, where every recovery episode waits out its full window
        on a runner whose port will never bind again. The capture already names that state, and the
        cold-spawn gate has string-matched the same markers since BE-0319, so the probe reading it
        answers here too. It is the *same* probe instance the gate uses, latched: this predicate is
        re-asked throughout each recovery episode — once when the crash is declared and then once a
        second while the recovery wait runs (BE-0360) — while the probe advances a private offset and
        reports a marker only from the window that first contains it. A future Xcode that rewords the
        markers degrades this to the process-only check it replaces, never to a false "gone".
        """
        if self._runner_proc is None or self._runner_proc.poll() is not None:
            return False
        return self._run_ended() is None

    def _capture_stall(self) -> None:
        """Let the channel's crash declaration capture the device state behind it (BE-0361 unit 2).

        The environment supplies this rather than the driver reaching for it, because the udid the
        capture screenshots is here and deliberately never reaches the channel — the same shape
        `_runner_alive` already uses. Naming the trigger is this side's business too, so the channel
        never passes a string that becomes a directory. Opt-in and bounded on the other side; unset,
        it does nothing.
        """
        stall_diagnostics.capture("runner-crash", stall_diagnostics.simulator_probes(self._udid))

    def _device_os(self) -> DeviceOS | None:
        """The parsed OS version of the device this environment drives, for the driver (BE-0358).

        Derived from the runtime identifier the cold prep already captures for device cloning, so it
        costs no extra `simctl` call and follows a device replacement (which clears it, and whose
        `_finish_repair` re-reads it from the replacement). None on a real device, and before the
        first cold prep has read one: the driver then reports no OS rather than a guessed one.
        """
        if self._device_runtime_id is None:
            return None
        return device_os.parse(simctl.runtime_label(self._device_runtime_id))

    def _url_schemes(self, bundle_id: str | None) -> frozenset[str] | None:
        """The URL schemes *bundle_id*'s build declares, or None when no build can be read (BE-0487).

        None for *bundle_id* means the lease's own app. The Simulator answers for any installed app,
        from the bundle that is on the device now, so an `installApp` step is followed. A real device
        exposes no bundle to this host: there the configured build stands in, for the lease's own app
        alone.
        """
        if self._own_app is None:
            return None
        own_id, own_path = self._own_app
        target = bundle_id or own_id
        if not self._is_real_device:
            path = simctl.Env(self._udid, run=self._run).app_container(target)
        else:
            path = own_path if target == own_id else None
        return _declared_url_schemes(path, target) if path else None

    def _healthy_resident_driver(self) -> base.Driver | None:
        """The driver for the warm runner if it is up and answering `/health`, else None (BE-0291 Unit 4).

        A dead process, or a live one that fails a bounded `/health` probe, returns None: the caller
        respawns cold. The known failure is the runner crashing after repeated `app.launch()` cycles
        (docs/internals/drivers.md), so this stays cheap and never waits the cold ceiling. The probed driver
        is returned (not rebuilt) so a warm resume reuses this same channel on the runner's port.
        """
        if self._runner_proc is None or self._runner_proc.poll() is not None:
            return None
        if self._touch_monitor is not None and not self._touch_monitor.alive:
            return None  # a runner nothing can judge is respawned with a fresh stream (BE-0462)
        from bajutsu.common.drivers.xcuitest import XcuitestChannelError

        driver = backends.make_driver(
            self._actuator,
            self._udid,
            backends.XcuitestDeps(
                runner_port=self._runner_port,
                runner_token=self._runner_token,
                runner_alive=self._runner_alive,
                on_stall=self._capture_stall,
                device_os=self._device_os(),
                is_real_device=self._is_real_device,
                zorder=self._zorder,
                url_schemes=self._url_schemes,
                touch_monitor=self._touch_monitor,
                step_execution=self._step_execution,
            ),
        )
        try:
            cast(base.BackendLifecycle, driver).await_ready(timeout=_WARM_HEALTH_TIMEOUT_S)
        except XcuitestChannelError:
            return None  # wedged / unreachable — treat as a cache miss and respawn
        return driver

    def _open_runner_output(self) -> IO[bytes]:
        """Open the sink for the runner subprocess's combined output, capturing by default (BE-0319 unit 1).

        A cold spawn always captures, so the first CI flake is diagnosable without a human pre-arming
        `BAJUTSU_XCUITEST_RUNNER_LOG`; that variable now only *overrides the directory*. An env-unset
        capture goes to `_DEFAULT_RUNNER_LOG_DIR` and is marked ephemeral (teardown prunes it), while
        an explicit directory is kept. Sets `_runner_log` to the file it opened and returns it as the
        sink for `Popen`'s `stdout`.
        """
        log_dir_env = os.environ.get(_RUNNER_LOG_ENV)
        self._runner_log_ephemeral = not log_dir_env
        log_dir = Path(log_dir_env) if log_dir_env else _DEFAULT_RUNNER_LOG_DIR
        log_dir.mkdir(parents=True, exist_ok=True)
        # Port keys the file to this spawn (a fresh ephemeral port each cold start), so successive
        # respawns on one device leave separate logs rather than overwriting the crashed one.
        self._runner_log = log_dir / f"runner-{self._udid}-{self._runner_port}.log"
        return self._runner_log.open("wb")

    def _result_bundle_path(self) -> Path | None:
        """Where this spawn's XCTest result bundle goes, or `None` when the operator didn't ask (BE-0361).

        Keyed like the runner log above — a fresh ephemeral port per spawn — so a respawn never
        overwrites the crashed predecessor's bundle. `xcodebuild` refuses to start at all when the
        path already exists ("Result bundle at path ... already exists"), which would turn a
        diagnostics feature into a spawn failure the one time an ephemeral port is recycled onto the
        same device, so a leftover at this exact key is cleared first. That is not the retention
        policy leaking: it can only ever remove a bundle whose spawn is long gone.
        """
        bundle_dir_env = os.environ.get(_RESULT_BUNDLE_ENV)
        if not bundle_dir_env:
            return None
        # Validated here, not only on the `-destination` argv below: this is a *new* boundary where the
        # udid composes a path that feeds a recursive delete, and the real-device path never runs the
        # simctl prep that would otherwise have vetted it.
        udid = simctl.validated_udid(self._udid)
        bundle = Path(bundle_dir_env) / f"result-{udid}-{self._runner_port}.xcresult"
        try:
            bundle.parent.mkdir(parents=True, exist_ok=True)
            shutil.rmtree(bundle, ignore_errors=True)
            if bundle.exists():
                # `ignore_errors` also hides a removal that did not happen — a plain file at this key,
                # or a tree `xcodebuild` wrote that is no longer removable. `xcodebuild` then refuses to
                # start at all, which is the spawn failure this clearing exists to prevent, so degrade
                # to "no bundles" rather than hand it an argv it will reject.
                _logger.warning("xcuitest: cannot clear the stale result bundle at %s", bundle)
                return None
        except OSError as exc:
            # An opt-in diagnostic must never be what fails a spawn — an operator typo naming a file
            # or a read-only mount degrades to "no bundles", the way the stall capture already does.
            _logger.warning("xcuitest: cannot prepare a result bundle at %s (%s)", bundle, exc)
            return None
        _logger.info("xcuitest runner result bundle → %s", bundle)
        return bundle

    def _runner_log_hint(self) -> str:
        """A trailer for the crash warning and the startup-failure error: the captured log's path and tail."""
        if self._runner_log is None:
            return ""
        tail = ""
        try:
            # Keep only the last N lines without materializing the whole (high-volume) capture: deque
            # streams the file line by line and drops all but its tail.
            with self._runner_log.open(errors="replace") as fh:
                tail = "".join(deque(fh, maxlen=_RUNNER_LOG_TAIL_LINES)).rstrip("\n")
        except OSError:
            pass  # the log may not exist yet on a spawn that failed before writing
        return f"; see {self._runner_log}" + (f"\n{tail}" if tail else "")

    def _runner_crashed(self) -> bool:
        """Whether the runner this environment holds died on its own, rather than at our request.

        The same two signals `_runner_alive` declares a mid-run crash on, asked from the teardown side:
        the `xcodebuild` leader exited, *or* its capture carries the marker saying the XCTest run
        ended while the process lingers. The second is the shape a stalled screenshot service
        produces — the dominant one in CI — and it leaves `poll()` answering `None` throughout, so a
        check that only looked at the process would miss exactly the crash this capture exists for.
        The run-ended probe latches (BE-0354), so asking it here does not consume the answer
        `_runner_alive` already read.
        """
        if self._runner_proc is None:
            return False
        return self._runner_proc.poll() is not None or self._run_ended() is not None

    def _capture_crash_if_observed(self) -> None:
        """Snapshot this spawn's crash, at most once however many sites observe it (BE-0421).

        Two do: the lease's own release, which is where a crashed runner is first let go, and any
        discard that later finds one. Capturing twice would regenerate evidence the releasing lease has
        already taken ownership of, leaving it on this environment for the next scenario on the device
        to be handed under its own id.
        """
        if not self._crash_snapshotted and self._runner_crashed():
            self._snapshot_crash_artifacts()

    def _snapshot_crash_artifacts(self) -> None:
        """Capture the just-crashed runner's evidence, at the moment the crash is observed (BE-0421).

        Called where a crashed runner is first let go — the lease's own release, and any discard that
        finds one — so the capture is already taken before the pipeline puts this device back in the
        pool. A `crash_artifacts()` that read the live fields lazily would race a concurrent worker
        whose next lease reuses this same environment instance (the pool keys its warm cache by udid)
        and respawns a runner on it, clearing both fields before the crashed scenario's retry loop
        ever gives up and asks.

        The two pieces have different windows, so they are captured differently. The runner log is
        read *here*, as a bounded tail, because the file it names can be pruned and the field
        re-pointed within milliseconds. Pruned genuinely: BE-0319's retention keeps an ephemeral
        capture only for the *exited* crash, so for a runner that lingers past its ended test run the
        copy taken here is the only thing that survives the next bring-up. The macOS crash report is
        only *identified* here —
        `ReportCrash` writes and symbolicates it asynchronously, after the faulting process is gone,
        so listing for it now would usually find nothing. Freezing the criteria is what lets the
        lookup wait: by the time `crash_artifacts()` runs, the live spawn timestamp and process handle
        may belong to a later spawn, but the frozen pair still names the one that crashed.
        """
        self._crash_snapshotted = True
        artifacts: list[tuple[str, bytes]] = []
        if self._runner_log is not None:
            try:
                with self._runner_log.open("r", errors="replace") as fh:
                    tail = "".join(deque(fh, maxlen=_CRASH_LOG_TAIL_LINES))
            except OSError as exc:
                # Best-effort throughout: a capture that failed to start writing, or a log already
                # gone, costs this one entry — never the failure being diagnosed.
                _logger.debug("xcuitest: cannot read the crashed runner's capture (%s)", exc)
            else:
                artifacts.append((self._runner_log.name, tail.encode()))
        self._last_crash_artifacts = artifacts
        self._last_crash_report_match = (
            (self._runner_spawned_at, self._runner_proc.pid)
            if self._runner_proc is not None
            else None
        )

    def take_crash_snapshot(self) -> Callable[[], list[tuple[str, bytes]]]:
        """Move the last observed crash's evidence to the releasing lease (BE-0421).

        Taken, not read: this environment is kept warm per device, so a snapshot left here would be
        visible to the next scenario that leases the device, and cleared by it. Handing ownership over
        at release makes the evidence lease-local, which is what keeps a `workers > 1` run from
        crossing one scenario's crash with another's — the same rule `video_start_stalled` follows.

        The thunk closes over the values taken here and still defers the `.ips` lookup to its own
        call, which is the whole reason the criteria were frozen rather than the bytes read: the
        pipeline asks after the retry loop has given up, which is the delay `ReportCrash` needs. The
        deferral is safe precisely because the frozen pair is now the thunk's, not the environment's.
        """
        artifacts, match = self._last_crash_artifacts, self._last_crash_report_match
        self._last_crash_artifacts, self._last_crash_report_match = [], None
        if match is None:
            return lambda: list(artifacts)
        return lambda: [*artifacts, *self._crash_reports(*match)]

    def _crash_reports(self, spawned_at: float, pid: int) -> list[tuple[str, bytes]]:
        """The `.ips` reports macOS wrote for the crashed `xcodebuild`, newest first and bounded.

        Matched on name and modification time, so an unrelated `xcodebuild` invocation's report left
        on the same host is not swept up. A report whose own JSON names a `pid` is additionally
        matched against the crashed one, which separates the several concurrent `xcodebuild` processes
        a multi-worker host runs; one that cannot be parsed is still taken on name and time alone,
        since a report format this cannot read is exactly when the raw file is worth having.
        """
        # A store that cannot be located, is missing — every platform but macOS — or is unreadable on a
        # sandboxed CI runner all read as empty rather than raising: no report is a first-class answer.
        reports_dir = _diagnostic_reports_dir()
        if reports_dir is None:
            return []
        reports: list[tuple[str, bytes]] = []
        for path in _reports_since(reports_dir, "xcodebuild-*.ips", spawned_at):
            try:
                content = path.read_bytes()
            except OSError as exc:
                _logger.debug("xcuitest: cannot read the crash report %s (%s)", path, exc)
                continue
            reported = _reported_pid(content)
            if reported is not None and reported != pid:
                continue
            reports.append((path.name, content))
            if len(reports) == _MAX_CRASH_REPORTS:
                break
        return reports

    def start_member(
        self,
        eff: Effective,
        pre: ResolvedPreconditions,
        *,
        extra_env: Mapping[str, str] | None = None,
        permissions: Mapping[str, str] | None = None,
        install: bool = True,
    ) -> base.Driver:
        """One more device-group member on this Simulator, driven through the lease's own runner.

        `start` already ran the device-wide part (erase, boot, locale pin, seeded photos), so this
        installs the member's app under its own reinstall mode, applies its permissions, and
        launches it with its own launch env. Its driver shares the runner's port and retargets the
        runner to its own app before each request; it is the second member that turns the front
        check on for every member, the lease's own driver included (BE-0447).
        """
        ios = require_ios(eff)
        if self._lease_driver is None or self._is_real_device or self._bundle_id is None:
            raise base.UnsupportedAction("device groups need a Simulator this environment started")
        # A member launches its own app under its own target's declarations, so it reads the table
        # exactly as `start` does (BE-0467).
        pre, permissions = enforce_settings(self._actuator, eff, pre, permissions, self._udid)
        if install and pre.erase and not self._lead_erases:
            # Each target merges its own `subject.reinstall`, so two targets on one Simulator can
            # disagree; wiping it now would destroy the lead's app, and skipping it would ignore
            # what the member declared. The run preflight refuses this before any lease
            # (`_group_erase_problem`); this is the backstop for any other caller. A later member
            # (`install=False`) was installed by the scenario itself, so it asks for no wipe here.
            raise simctl.DeviceError(
                f"target {eff.target!r} sets subject.reinstall: erase, but it shares this Simulator "
                "with a target that does not erase it; give both targets the same reinstall"
            )
        e = simctl.Env(self._udid, run=self._run)
        try:
            if install:
                self._install_member_build(e, ios.bundle_id, ios.app_path, pre)
            if permissions:
                e.apply_permissions(ios.bundle_id, permissions)
            launch_env, launch_args = self._launch_params(eff, pre, extra_env)
            e.launch(ios.bundle_id, launch_args, launch_env)
        except subprocess.CalledProcessError as exc:
            raise simctl.device_error(exc) from exc
        group = self._group_target()
        driver = backends.make_driver(
            self._actuator,
            self._udid,
            backends.XcuitestDeps(
                runner_port=self._runner_port,
                runner_token=self._runner_token,
                runner_alive=self._runner_alive,
                on_stall=self._capture_stall,
                device_os=self._device_os(),
                # The `nativeZ` responder lives in the lease's own app, never in a member's.
                zorder=None,
                url_schemes=self._url_schemes,
                touch_monitor=self._touch_monitor,
                step_execution=self._step_execution,
            ),
        )
        _bind_member(driver, ios.bundle_id, group)
        self._member_drivers[ios.bundle_id] = driver
        return driver

    def _group_target(self) -> RunnerTarget:
        # The runner was seeded with the lease's own app, so that is the target until a member
        # retargets it; the lease's own driver joins the group here, with its own front check.
        if self._group is None:
            from bajutsu.common.drivers.xcuitest import RunnerTarget

            assert self._bundle_id is not None and self._lease_driver is not None
            self._group = RunnerTarget(current=self._bundle_id)
            _bind_member(self._lease_driver, self._bundle_id, self._group)
            self._member_drivers[self._bundle_id] = self._lease_driver
        return self._group

    def _install_member_build(
        self, e: simctl.Env, bundle_id: str, app_path: str | None, pre: ResolvedPreconditions
    ) -> None:
        # The member's own reinstall mode. `erase` wipes the whole device, which `start` already did
        # (`start_member` refuses a member that erases on a lead that does not), so here it resets
        # the member's app as `clean` does.
        if not app_path:
            return
        if not Path(app_path).exists():
            raise simctl.DeviceError(f"subject.path not found: {app_path} (build the app first)")
        fresh = pre.reinstall != "overwrite"
        if fresh:
            e.uninstall(bundle_id)
        self._containers.clear()
        e.install(app_path)
        if fresh:
            e.reset_permissions(bundle_id)

    def install_member(self, eff: Effective, *, keep_data: bool) -> None:
        """Install *eff*'s build for an `installApp` step: terminate, then install over (BE-0447).

        Explicit, so the digest that lets a precondition skip a byte-identical install never applies
        here, and is reset afterwards: the next lease's `reinstall: overwrite` must not skip putting
        its own build back over the one this step installed.
        """
        ios = require_ios(eff)
        if not ios.app_path or not Path(ios.app_path).exists():
            raise simctl.DeviceError(
                f"subject.path not found: {ios.app_path} (build the app first)"
            )
        e = simctl.Env(self._udid, run=self._run)
        try:
            e.terminate(ios.bundle_id)
            self._containers.clear()
            if not keep_data:
                e.uninstall(ios.bundle_id)
            e.install(ios.app_path)
        except subprocess.CalledProcessError as exc:
            raise simctl.device_error(exc) from exc
        self._installed_app_digest = None

    def end_member(self, driver: base.Driver, eff: Effective) -> None:
        bundle_id = require_ios(eff).bundle_id
        # Two builds of one app share a bundle id, so only this member's own driver leaves the map.
        if self._member_drivers.get(bundle_id) is driver:
            del self._member_drivers[bundle_id]
        super().end_member(driver, eff)

    def controller(self, eff: Effective) -> DeviceControl | None:
        posture = select_posture_strategy(
            eff.posture.strategy,
            driver=lambda: self._lease_driver,
            device_os=self._device_os,
            config=eff.posture,
            udid=self._udid,
        )
        return device_control(
            self._udid,
            require_ios(eff).bundle_id,
            self._run,
            foreground=lambda: self._foreground(eff),
            set_location=self._set_location,
            set_posture=lambda angle: self._set_posture(posture, angle),
            get_posture=posture.get,
            posture_strategy=posture.name,
            posture_settle_timeout_s=eff.posture.settle_timeout_s,
            set_orientation=self._set_orientation,
            get_orientation=self._get_orientation,
        )

    def _set_posture(self, posture: PostureStrategy, angle: float) -> None:
        """Pose the hinge, and remember that a foldable's posture can turn the device."""
        # Marked first: a pose that fails midway may still have moved the device.
        self._orientation_dirty = True
        posture.set(angle)

    def _set_orientation(self, orientation: str) -> None:
        """`setOrientation` through the lease's runner (BE-0585)."""
        self._orientation_dirty = True
        _orientation_driver(self._lease_driver).set_orientation(orientation)
        # The device turned for every group member, and each member's driver caches its own size.
        self._forget_member_viewports()

    def _get_orientation(self) -> base.OrientationReading:
        reading = _orientation_driver(self._lease_driver).get_orientation()
        self._forget_member_viewports()
        return reading

    def _forget_member_viewports(self) -> None:
        for member in self._member_drivers.values():
            if isinstance(member, base.ViewportCache):
                member.forget_viewport()

    def _reset_orientation(self, driver: base.Driver) -> None:
        """Turn a warm runner's device back to `portrait` before the next app launch (BE-0585).

        A cold spawn does this inside the runner, which launches the app itself. A runner build
        without the route skips the reset: failing here would stop every scenario, including those
        that never rotate, while a `setOrientation` step still fails with the rebuild hint.
        """
        if not callable(getattr(driver, "set_orientation", None)):
            return
        runner = _orientation_driver(driver)
        try:
            reading = runner.set_orientation("portrait")
            for _ in base.deadline_ticks(
                ORIENTATION_SETTLE_TIMEOUT_S, _RESET_POLL_S, _RESET_POLL_S
            ):
                if reading.orientation == "portrait":
                    return
                reading = runner.get_orientation()
        except XcuitestRouteMissingError as exc:
            _logger.debug("skipping the orientation reset: %s", exc)
            return
        raise simctl.DeviceError(
            f"the device did not return to portrait before the scenario (it reads "
            f"{reading.orientation})"
        )

    def _set_location(self, lat: float, lon: float) -> None:
        """`setLocation` through the runner's `XCUIDevice.location`, on any device (BE-0475).

        The location is device-wide, so the lease's own driver serves every group member: they share
        its runner. Read at call time, since `controller(eff)` is built before a lease has a driver.
        A Simulator whose runtime or runner predates the property, or whose runner build predates
        the route, falls back to `simctl location set`, as before the runner route existed. A real
        device has no such fallback, so the driver's error, which names the iOS / Xcode floor or
        the rebuild, fails the step.
        """
        set_via_runner = _runner_set_location(self._lease_driver)
        if set_via_runner is not None:
            try:
                set_via_runner(lat, lon)
            except (base.UnsupportedAction, XcuitestRouteMissingError) as exc:
                if self._is_real_device:
                    raise
                _logger.debug("setLocation falls back to simctl: %s", exc)
            else:
                return
        elif self._is_real_device:
            raise base.UnsupportedAction("setLocation on a real device needs the XCUITest runner")
        try:
            simctl.Env(self._udid, run=self._run).set_location(lat, lon)
        except subprocess.CalledProcessError as exc:
            raise simctl.device_error(exc) from exc

    def _reset_device_location(self, driver: base.Driver) -> None:
        """Clear a real device's simulated location when its lease starts (BE-0475).

        A Simulator clears it in `_prepare_simulator`, before the app launches. A real device has no
        simctl, so the runner's `DELETE /location` clears it here, after the runner has launched the
        app; whether a real device keeps the value past the previous runner at all is the open half
        of the Unit 1 spike. A runner that cannot reset never set a location either. Any other reply
        discards the runner and fails the lease: a runner build that predates the route fails every
        lease until it is rebuilt, which its message says.
        """
        clear_via_runner = _runner_clear_location(driver)
        if clear_via_runner is None:
            return
        try:
            clear_via_runner()
        except base.UnsupportedAction:
            return
        except BaseException:
            # No driver reaches the caller, so no teardown would stop this runner.
            self._discard_runner(warn_on_crash=False)
            raise

    def _foreground(self, eff: Effective) -> None:
        """Bring *eff*'s app to the front, launching it the way `relaunch` would if it is not running.

        A running app (or one no driver can report on) is resumed with `simctl launch`, as before.
        One that is not running gets `relaunch`'s launch without the terminate: its launch env and
        args, and a fresh launch marker for the lease's own app. On a device a group shares, the
        step then waits until the app's own tree is the one in front, and fails by name if it never
        is (BE-0447).
        """
        bundle_id = require_ios(eff).bundle_id
        driver = self._member_drivers.get(bundle_id) or (
            self._lease_driver if bundle_id == self._bundle_id else None
        )
        e = simctl.Env(self._udid, run=self._run)
        launched = False
        try:
            if driver is None or _app_state(driver) != "notRunning":
                e.foreground(bundle_id)
            else:
                launched = True
                pre, extra_env = self._launch_inputs
                launch_env, launch_args = self._launch_params(eff, pre, extra_env)
                if bundle_id == self._bundle_id:
                    self._app_launched_at = time.time()  # before the launch, per `_spawn_cold`
                e.launch(bundle_id, launch_args, launch_env)
        except subprocess.CalledProcessError as exc:
            raise simctl.device_error(exc) from exc
        # A launch waits for the app to be ready, as `relaunch` does; a resumed app on a device no
        # group shares keeps the old behaviour, with no wait at all.
        if driver is None or (self._group is None and not launched):
            return
        # `startWhen` names the app's launch screen, so it gates a launch alone: a resumed app comes
        # back on whatever screen it left, and waiting there for the launch screen would time out.
        result = readiness.await_ready(
            driver,
            ready_sel=eff.start_when if launched else None,
            id_namespaces=eff.id_namespaces,
        )
        if not result.ready and self._group is not None:
            raise base.AppNotInFront(f"foreground: {bundle_id} did not come to the front in time")

    def relauncher(
        self,
        eff: Effective,
        scenario: Scenario,
        driver: base.Driver,
        *,
        extra_env: Mapping[str, str] | None = None,
    ) -> RelaunchFn:
        """`_DeviceEnvironment`'s relauncher, wrapped to re-stamp the launch marker (BE-0424).

        A `relaunch` step's own launch runs through `device_relauncher`'s closure over
        `(udid, run, extra_env)`, which has no `XcuitestEnvironment` in scope to update. Left alone,
        the marker would stay at the lease's cold launch, so a crash after a mid-scenario `relaunch`
        would sweep back far enough to attach an `.ips` that `relaunch` itself already superseded.
        Stamped *before* the call, the same ordering `_spawn_cold` uses and for the same reason.
        """
        extra_env = {**(extra_env or {}), **self._in_app_tap_env_for(eff)}
        inner = super().relauncher(eff, scenario, driver, extra_env=extra_env)
        # The marker bounds the lease's own app; a device-group member's relaunch must not move it.
        own = self._bundle_id is None or require_ios(eff).bundle_id == self._bundle_id

        def relaunch(step: Relaunch) -> None:
            if own:
                self._app_launched_at = time.time()
            inner(step)

        return relaunch

    def crawl_reset(self, eff: Effective) -> Reset:
        """`_DeviceEnvironment`'s crawl reset, wrapped to re-stamp the launch marker (BE-0424).

        A crawl's own per-frontier-revisit relaunch is a third launch site, reached through neither
        `relauncher()` nor the spawn path. It matters because a crawl records several crashes in one
        run and keeps walking, so an unstamped marker would make the second crash's sweep reach back
        past its own reset and attach the *first* crash's report instead.

        `crawl_reset` is a factory — `_build_lane` calls it once and keeps the `Reset` — so the wrap
        goes around the returned callable rather than beside the factory call.
        """
        # The crawl's relaunch reads the app's launch env off *eff* alone.
        if in_app := self._in_app_tap_env_for(eff):
            eff = dataclasses.replace(eff, launch_env={**eff.launch_env, **in_app})
        inner = super().crawl_reset(eff)

        def reset(driver: base.Driver) -> None:
            self._app_launched_at = time.time()
            inner(driver)

        return reset

    def app_crash_artifacts(self) -> list[tuple[str, bytes]]:
        """The `.ips` report macOS wrote for the app under test's own crash (BE-0424).

        Called synchronously from the step loop at the moment a driver confirms the crash, so the
        launch marker it matches against is still the one the crashed app was running under. The whole
        body is wrapped: a failure anywhere in the directory scan, the plist read, or the report read
        is exactly as unable to change the app's own crash verdict as a missing report is.
        """
        try:
            return self._collect_app_crash_reports()
        except Exception as exc:  # noqa: BLE001  # crash evidence is optional and cannot change the verdict
            _logger.debug("xcuitest: the app-crash report sweep failed (%s)", exc, exc_info=True)
            return []

    def _collect_app_crash_reports(self) -> list[tuple[str, bytes]]:
        """The name-, time- and udid-matched `.ips` reports for this launch (BE-0424)."""
        reports_dir = _diagnostic_reports_dir()
        # Each of these is a named, up-front scope rather than a failure: a non-macOS host has no
        # report store; a real device's reports never reach this host; a target configuring no
        # `appPath` gives no `Info.plist` to read the executable name from, and with no PID accessor
        # on `XCUIApplication` there is no fallback pattern to build instead.
        # A provisioned target's `appPath` names a build the package left out, so the installed one wins.
        app_path = self._provisioned_app_path() or self._app_path
        if reports_dir is None or self._is_real_device or app_path is None:
            return []
        if self._app_launched_at is None:
            return []
        executable = _bundle_executable(app_path)
        if executable is None:
            return []
        paths = _app_crash_reports(
            reports_dir,
            f"{executable}-*.ips",
            self._app_launched_at,
            self._udid,
            base.deadline_ticks(_APP_CRASH_REPORT_TIMEOUT_S, _APP_CRASH_REPORT_POLL),
        )
        reports = [(path.name, content) for path in paths if (content := _read_report(path))][
            :_MAX_CRASH_REPORTS
        ]
        return reports or self._app_log_excerpt(executable)

    def _reinstall_provisioned(self, e: simctl.Env, bundle_id: str) -> None:
        """Clear a provisioned app's data by reinstalling the provider's own bundle (BE-0557).

        `clean` promises a real reinstall, and the package carries no build of its own to install.

        Raises:
            DeviceError: if the installed bundle cannot be read, or cannot be copied or reinstalled.
        """
        installed = e.app_container(bundle_id)
        if installed is None:
            # Lenient on purpose: an absent app and a device that cannot answer both read as no path,
            # and a retry after a failed reinstall below finds the app this run removed. So the fault
            # is named without blaming the provider.
            raise simctl.DeviceError(
                f"could not read {bundle_id}'s installed bundle on Simulator {self._udid} "
                "to reinstall it for `reinstall: clean`"
            )
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / Path(installed).name
            try:
                shutil.copytree(installed, copy, symlinks=True)
            except OSError as exc:
                raise simctl.DeviceError(
                    f"could not copy {bundle_id} to reinstall it: {exc}"
                ) from exc
            e.uninstall(bundle_id)
            try:
                e.install(str(copy))
            except subprocess.CalledProcessError as exc:
                # The uninstall above already ran, so the run, not the provider, removed the app.
                raise simctl.DeviceError(
                    f"{bundle_id} was uninstalled for `reinstall: clean` and did not reinstall"
                ) from exc

    def _provisioned_app_path(self) -> str | None:
        """The bundle a device provider installed, which a target with no `appPath` cannot name."""
        if not self._provision.app_preinstalled or self._bundle_id is None:
            return None
        return simctl.Env(self._udid, run=self._run).app_container(self._bundle_id)

    def _app_log_excerpt(self, executable: str) -> list[tuple[str, bytes]]:
        """The Simulator's own unified log for the crashed app, when no `.ips` report exists (BE-0424).

        Measured on PR #2012: on the GitHub-hosted macOS runner, `ReportCrash` writes no report at
        all for a Simulator app's fault — every host and device report store came back empty an hour
        after it — so the sweep above has nothing to find there however long it waits. The guest's
        log still carries the app's last lines and the system's record of its termination, and is
        readable the moment the crash is confirmed, unlike the xcresult, which only exists once
        `xcodebuild` exits. The tail is kept, bounded, since the fault is at the end of the window.
        """
        if self._bundle_id is None or self._app_launched_at is None:
            return []
        minutes = math.ceil((time.time() - self._app_launched_at) / 60) + 1
        try:
            text = self._run(
                simctl.app_log_cmd(self._udid, executable, self._bundle_id, minutes), None
            )
        except (OSError, subprocess.CalledProcessError, simctl.DeviceTimeout, ValueError) as exc:
            _logger.debug("xcuitest: the app's unified-log excerpt failed (%s)", exc)
            return []
        excerpt = text.encode()[-_APP_LOG_EXCERPT_BYTES:]
        return [(_APP_LOG_EXCERPT_NAME, excerpt)] if excerpt.strip() else []

    def _discard_runner(self, *, warn_on_crash: bool = True, keep_log: bool = False) -> None:
        """Terminate the runner process and remove its patched .xctestrun (kills the warm resident).

        `warn_on_crash` logs the mid-run-crash diagnostic when the process had already exited on its
        own — right for a resident runner that vanished mid-run (the known app.launch()-cycle crash),
        but wrong for a cold-spawn startup failure, whose reason is already folded into the raised
        error, so `_spawn_cold_with_retry` clears it. `keep_log` leaves the capture on disk for a
        failed cold attempt (the evidence a loud failure points at); teardown of a healthy runner
        prunes it (BE-0319). A mid-run crash keeps its capture too — `warn_on_crash`'s hint tells the
        operator to "see <path>", so pruning that same file in this call would point at evidence that
        no longer exists.

        Teardown reaches the whole process group, then the app under test, then the runner app,
        because what this discards is handed straight to another spawn on the same device: a runner
        whose children survived, an app left mid-launch, or an XCTRunner still holding the device's
        automation session is state the next attempt inherits. That includes a
        leader that already exited on its own: `start_new_session` (`_spawn_runner`) makes it its own
        process group leader, so an XCTest-host child can outlive it and keep holding the device's
        automation session even though `xcodebuild` is gone — exactly the state a following spawn
        attempt would then have to spawn onto. The sweep runs unconditionally, even though `poll()`
        here may not be the call that first reaped the leader (`_runner_alive`, the warm-resume health
        check, and `start()`'s own reuse probe all poll the same handle, and each is the dominant path
        into this branch) — while any XCTest-host child outlives the leader, POSIX keeps the leader's
        pid reserved as that child's process-group id, so it cannot have been recycled regardless of
        who reaped it or when; only once the group is *empty* — the case where the sweep has nothing
        left to reach anyway — is the pid free to be reused, the same narrow window the `else` branch
        below already accepts unconditionally via `_terminate_process_group`.
        """
        # Before any of the teardown below moves the state a capture reads. Gated on `warn_on_crash`
        # rather than on the `crashed` flag computed further down: a cold-spawn-failure discard is
        # explicitly not a mid-run crash, and must not overwrite a real crash's evidence with its own
        # mid-retry-loop — while a runner that lingers past its ended test run, which that flag does
        # not see at all, is the very shape this capture exists for (BE-0421).
        if warn_on_crash:
            self._capture_crash_if_observed()
        crashed = False
        if self._runner_proc is not None:
            exited = self._runner_proc.poll()
            if exited is not None:
                # The leader is already gone — it exited on its own, not at our request. For a
                # resident runner that is the known app.launch()-cycle crash (see `_MAX_WARM_REUSES`
                # above for what this repeatedly surfaced in CI); log it (with the captured output)
                # so a run that died on a `Connection refused` shows *why* the channel vanished.
                crashed = warn_on_crash
                if warn_on_crash:
                    _logger.warning(
                        "xcuitest runner exited on its own (code %s) — a mid-run crash%s",
                        exited,
                        self._runner_log_hint(),
                    )
                # No terminate() — the leader's pid is already reaped — but `start_new_session` made it
                # its own group leader, so that pid is still a valid pgid for as long as any child
                # survives it: sweep whatever XCTest-host children outlived the leader. A sweep of an
                # already-empty group raises ProcessLookupError, suppressed like every other discard step.
                with contextlib.suppress(OSError):
                    os.killpg(self._runner_proc.pid, signal.SIGKILL)
            else:
                _terminate_process_group(self._runner_proc)
            self._runner_proc = None
        # The capture this probe reads may be pruned below, and the next spawn wires its own.
        self._run_ended = _never_ended
        # A `finally`, because the two terminates now let a `simctl` timeout through (BE-0363): this
        # discard's own bookkeeping — the capture, the patched .xctestrun, the reuse flag — must
        # still complete, or surfacing a wedged device would cost a leaked temp file each time.
        try:
            # An attach session's app is the operator's, not this run's (BE-0455): keyed on the mode
            # rather than passed per call, so no discard reached in attach mode can terminate it.
            if not self._attach:
                self._terminate_app_under_test()
            self._terminate_runner_app()
        finally:
            self._release_log(keep=keep_log or crashed)  # after the hint above has read the tail
            if self._patched_runner is not None:
                self._patched_runner.unlink(missing_ok=True)
                self._patched_runner = None
            self._reusable = False
            self._close_forwarder()
            self._stop_touch_monitor()

    def _zorder_channel(
        self, client: ZOrderResponder | None, device_type: str
    ) -> ZOrderResponder | None:
        """`client` as the driver should reach it: through a usbmuxd bridge on a real device.

        The app's responder binds the device's loopback (`BajutsuZOrder.swift`), which the host
        does not share. A bridge that cannot be opened leaves `nativeZ` absent rather than failing
        the run: it is diagnostic, the same honest absence an app without a responder reports.
        """
        self._close_zorder_forwarder()  # a previous lease's, should its teardown have missed it
        if client is None or device_type != "device":
            return client
        forwarder = UsbmuxForwarder(self._udid, device_port=client.port)
        try:
            port = forwarder.start()
        except OSError as exc:
            forwarder.close()
            _logger.warning("nativeZ unavailable: cannot bridge to device %s: %s", self._udid, exc)
            return None
        self._zorder_forwarder = forwarder
        return ZOrderResponder(port=port, token=client.token)

    def _close_zorder_forwarder(self) -> None:
        """Close the lease's real-device `nativeZ` bridge, if one is open."""
        if self._zorder_forwarder is not None:
            self._zorder_forwarder.close()
            self._zorder_forwarder = None

    def _close_forwarder(self) -> None:
        """Close the real-device port bridge, if one is open; a no-op on the Simulator."""
        if self._forwarder is not None:
            self._forwarder.close()
            self._forwarder = None

    def _terminate_app_under_test(self) -> None:
        """Best-effort `simctl terminate` of the app the runner launched (Simulator only).

        The Swift runner `_exit`s on a pre-serving failure rather than unwinding XCTest, so nothing
        else brings the app down: an app left mid-launch by the timeout that failed one attempt is
        exactly what the next attempt would call `launch()` on again. Failures here are ignored —
        the common case is an app that is not running, and a discard must never fail — except a
        `simctl` call that exceeded its own deadline, which says the device is wedged rather than
        the app absent, and so is exactly what this teardown must not swallow (BE-0363).
        """
        if self._bundle_id is None:
            return
        try:
            simctl.Env(self._udid, run=self._run).terminate(self._bundle_id)
        except simctl.DeviceTimeout:
            raise
        except (subprocess.CalledProcessError, simctl.DeviceError, OSError):
            pass  # not running, or the device is already gone — a discard must not fail on either

    def _terminate_runner_app(self) -> None:
        """Best-effort `simctl terminate` of the XCTRunner app itself (Simulator only).

        The process-group sweep above cannot reach this one: `launchd_sim` starts the runner app
        inside the Simulator, so it is a guest process in no host process group, and it survives the
        `xcodebuild` that asked for it — still holding the automation session `testmanagerd` handed
        it. Every cold spawn that leaves one behind narrows what the next spawn can obtain, which is
        one way a device reaches the state where the runner never comes up at all. The ids come from
        the resolved `.xctestrun` (`_runner_host_bundle_ids`) rather than the bundled runner's known
        id, so an explicit `driver.runner.testRunner` is cleaned up just as readily. Failures are ignored
        for the same reason as the app under test: the common case is one that is not running — and
        a deadline exceeded is excluded for that same reason, being a wedged device rather than an
        absent app (BE-0363).
        """
        for bundle_id in self._runner_bundle_ids:
            try:
                simctl.Env(self._udid, run=self._run).terminate(bundle_id)
            except simctl.DeviceTimeout:
                raise
            except (subprocess.CalledProcessError, simctl.DeviceError, OSError):
                continue

    def _release_log(self, *, keep: bool) -> None:
        """Drop the reference to the current capture, pruning a default (env-unset) one unless kept.

        A default capture exists only to diagnose a flake — its tail is folded into the crash warning
        / startup error before this runs — so a healthy run prunes it and leaves nothing behind. A
        failed cold attempt, and a mid-run crash (`_discard_runner`'s `keep_log or crashed`), both keep
        it, so the full log survives as evidence past the 20-line tail already shown; an explicit
        `BAJUTSU_XCUITEST_RUNNER_LOG` directory is always kept, since the operator asked for it
        (BE-0319 unit 1).

        A kept default capture is logged here at the moment it is kept: `_spawn_cold_with_retry`
        folds a failed attempt's path into the raised error only when *every* attempt fails: a retry
        that then succeeds raises nothing, so without this line that attempt's file becomes untracked
        the instant this environment's `_runner_log` moves on to the next attempt — orphaned in
        `_DEFAULT_RUNNER_LOG_DIR` with nothing pointing at it.
        """
        if self._runner_log is not None and self._runner_log_ephemeral:
            if keep:
                _logger.info(
                    "xcuitest runner: kept a failed attempt's capture → %s", self._runner_log
                )
            else:
                self._runner_log.unlink(missing_ok=True)
                _touch_journal_path(self._runner_log).unlink(missing_ok=True)
        self._runner_log = None

    def collector_host(self, eff: Effective) -> CollectorHost:
        """Loopback on the Simulator; on a real device, every interface and the host's addresses.

        A real device shares no loopback with the host, and usbmuxd carries no connection the device
        opens, so the app is offered the host addresses it might route to and probes them itself.
        """
        xcfg = require_ios(eff).xcuitest
        if effective_device_type(xcfg) != "device":
            return CollectorHost()
        try:
            found = host_candidates(xcfg.host_address if xcfg is not None else None)
        except HostAddressError as exc:
            raise simctl.DeviceError(str(exc)) from exc
        if not found.addresses:
            raise simctl.DeviceError(
                "the network collector needs a host address a real device can reach, and none was "
                f"found ({found.source}); set driver.runner.hostAddress or {HOST_ADDRESS_ENV}"
            )
        return CollectorHost(bind="::", advertised=found.addresses)

    def reach_device_port(self, eff: Effective, port: int) -> tuple[int, Callable[[], None]]:
        """`port` itself on the Simulator; on a real device, the host end of a usbmuxd bridge to it.

        Raises:
            DeviceError: usbmuxd is unreachable or does not list the device.
        """
        if effective_device_type(require_ios(eff).xcuitest) != "device":
            return port, lambda: None
        forwarder = UsbmuxForwarder(self._udid, device_port=port)
        try:
            host_port = forwarder.start()
        except OSError as exc:
            forwarder.close()
            raise simctl.DeviceError(
                f"cannot bridge to port {port} on device {self._udid}: {exc}"
            ) from exc
        return host_port, forwarder.close

    def has_reusable_resident(self) -> bool:
        return self._reusable  # BE-0291: a Simulator start left a warm runner the pool should keep

    def replaced_device(self) -> str | None:
        # The udid this environment is on now, once a vanished device forced a replacement. Reported
        # unconditionally after the swap (not cleared per lease): the pool compares it against the
        # udid it leased, so a pool that has already adopted the replacement reads no further change.
        return self._udid if self._replaced_from is not None else None

    def end_lease(self, driver: base.Driver, eff: Effective) -> None:
        # A crashed runner's evidence is captured *here*, because this is the last moment it is still
        # this scenario's: the pool frees the device right after, and the next lease can reuse this
        # same environment and respawn over the crashed runner's state before the crashed scenario's
        # retry loop has even given up and asked for it (BE-0421). The discard that would otherwise
        # notice runs at that next bring-up, which is already too late.
        self._capture_crash_if_observed()
        # A lease that ended before its scenario started never adopted them.
        self._abandon_prestart()
        # Nothing to clear on the healthy path: the pool takes the snapshot off this environment right
        # after this returns (`take_crash_snapshot`), so a lease never inherits a previous one's.
        # Keep the warm runner alive for the next lease on this device; terminate only the app, the
        # same per-scenario cleanup a cold lease does (BE-0291). The pool tears the runner down later
        # (run-set end / actuator switch) via teardown.
        super().teardown(driver, eff)

    def teardown(self, driver: base.Driver, eff: Effective) -> None:
        self._abandon_prestart()
        if self._attach:
            # The base teardown terminates the app, which an attach session must never do (BE-0455).
            self.release_runner()
            return
        self._discard_runner()
        self._close_zorder_forwarder()
        super().teardown(driver, eff)


def _bind_member(driver: base.Driver, bundle_id: str, target: RunnerTarget) -> None:
    """Point *driver* at *bundle_id* on the runner a device group shares (BE-0447)."""
    bind = getattr(driver, "bind_to_member", None)
    if callable(bind):
        bind(bundle_id, target)


def _retarget(driver: base.Driver, bundle_id: str) -> None:
    """Point a warm runner's base app back at *bundle_id*, where *driver* can (BE-0447)."""
    retarget = getattr(driver, "retarget", None)
    if callable(retarget):
        retarget(bundle_id)


def _can_rotate(eff: Effective) -> bool:
    """Whether this route advertises `setOrientation`, so a scenario starts it in portrait (BE-0585)."""
    route = route_for("xcuitest", eff)
    return route is not None and base.Capability.DC_ORIENTATION in backends.capabilities_for_route(
        route
    )


def _orientation_driver(driver: base.Driver | None) -> XcuitestDriver:
    if not callable(getattr(driver, "set_orientation", None)):
        raise base.UnsupportedAction("setOrientation needs the XCUITest runner")
    return cast("XcuitestDriver", driver)


def _runner_set_location(driver: base.Driver | None) -> Callable[[float, float], None] | None:
    """*driver*'s runner `setLocation`, or None where it has none (a non-XCUITest fake, BE-0475)."""
    call = getattr(driver, "set_location", None)
    return cast("Callable[[float, float], None]", call) if callable(call) else None


def _runner_clear_location(driver: base.Driver | None) -> Callable[[], None] | None:
    """*driver*'s runner location reset, or None where it has none (a non-XCUITest fake, BE-0475)."""
    call = getattr(driver, "clear_location", None)
    return cast("Callable[[], None]", call) if callable(call) else None


def _app_state(driver: base.Driver) -> str:
    """*driver*'s app's process state, or "unknown" where it cannot report one."""
    state = getattr(driver, "app_state", None)
    return str(state()) if callable(state) else "unknown"
