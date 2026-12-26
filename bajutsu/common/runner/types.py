"""Shared types for the run pipeline: the per-scenario device Lease and the injected callables.

No run logic here, so launch / pool / pipeline can all import it without a cycle.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from bajutsu.common.config import Effective
from bajutsu.common.drivers import base
from bajutsu.common.drivers.webview import DomSource
from bajutsu.common.evidence import EvidenceSink
from bajutsu.common.evidence.network import Collector
from bajutsu.common.orchestrator import AlertGuardConfig, DeviceControl, RelaunchFn, SkippedCapture
from bajutsu.common.platform_lifecycle.protocols import ReadinessResult
from bajutsu.common.scenario import Scenario

# Builds the in-scenario relaunch function for a scenario (given its live driver).
RelaunchFactory = Callable[[Effective, Scenario, base.Driver], RelaunchFn]

# Selects the alert-guard config for one scenario (None = no guard for it). The CLI sets this so
# each scenario's `systemAlert` interrupts entries over the target's (BE-0473) decide
# whether — and how — the guard runs; the orchestrator stays oblivious to the per-scenario choice.
AlertGuardFor = Callable[[Scenario], AlertGuardConfig | None]


def _no_replacement() -> None:
    """The neutral replacement request: a lease whose platform cannot mint a device (BE-0354)."""
    return


def _never_stalled() -> bool:
    """The neutral video-start signal: a lease that recorded no video, so none could stall (BE-0354)."""
    return False


def _no_crash_artifacts() -> list[tuple[str, bytes]]:
    """The neutral crash capture: a lease whose platform captures nothing for a crash (BE-0421)."""
    return []


@dataclass
class Lease:
    """A leased device for one scenario run.

    It bundles the live driver with the per-device resources bound to that device. `release()`
    terminates the app and returns the device to the pool.

    `collector` is None when network collection is off; otherwise it observes the leased
    device's traffic (iOS: the app POSTs to an HTTP receiver; web: Playwright events),
    cleared per scenario by the run loop.
    """

    driver: base.Driver
    sink: EvidenceSink
    relaunch: RelaunchFn | None
    control: DeviceControl | None
    collector: Collector | None
    release: Callable[[], None]
    udid: str = ""  # the leased device, recorded on each RunResult (parallel-split attribution)
    # The leased device's model / OS runtime, recorded on the result for the report's
    # Environment tab (empty when the simulator catalog couldn't be read).
    device_name: str = ""
    device_runtime: str = ""
    # Provenance for the network artifact: "collector" (the actuator's own app-side receiver) or
    # "<backend> (fallback)" when a same-platform read-only provider supplied it (BE-0020).
    collector_provider: str = "collector"
    # Evidence kinds no eligible backend could supply, disclosed per scenario (BE-0020).
    skipped_captures: list[SkippedCapture] = field(default_factory=list)
    # WebView bridge for hybrid apps (BE-0037). None when the app has no WebView or the platform
    # doesn't support the bridge (e.g. web/Playwright — it already has DOM access).
    webview_bridge: DomSource | None = None
    # Ask this lease's environment to bring the *next* lease up on a replacement device (BE-0354). The
    # crash retry calls it when an erase has already been tried and did not clear the degradation, so
    # the next attempt lands on a device that cannot have inherited it. A no-op on every platform that
    # cannot mint a device, which is why the pipeline can call it without branching on the backend.
    request_device_replacement: Callable[[], None] = _no_replacement
    # Whether this lease's video capture never confirmed it started writing (BE-0354). The earliest
    # symptom of the wedged capture pipeline, and advisory only: it selects the crash retry's recovery
    # rung and never fails an attempt on its own. Always False where no video was recorded.
    video_start_stalled: Callable[[], bool] = _never_stalled
    # The log stream kinds that wrote nothing when they started (BE-0586), so their logs may miss
    # the opening lines. Disclosure only: unlike the video flag, no recovery rung reads it.
    missed_log_starts: Callable[[], list[str]] = list
    # The files this lease's environment captured for a backend crash it could not recover from
    # (BE-0421), as `(artifact name, bytes)` pairs. Read once, after the crash retry loop has given up,
    # and written into the failed scenario's own evidence directory — so a scenario that recovered
    # never asks, and a platform that captures nothing returns `[]` and leaves the write a no-op.
    crash_artifacts: Callable[[], list[tuple[str, bytes]]] = _no_crash_artifacts
    # The platform's own report for a crash of the *app under test* (BE-0424), as `(name, bytes)`
    # pairs. Threaded into the step loop, not read here: it is called the moment a driver confirms the
    # crash, before any later step in the same scenario can move the launch marker it matches against.
    app_crash_artifacts: Callable[[], list[tuple[str, bytes]]] = _no_crash_artifacts
    # The same crash's root-gated Android tombstone, called instead from `pipeline.py` once
    # `run_scenario` has returned: the `adb root` it needs restarts `adbd` and kills the resident
    # server, so it is unsafe anywhere a later step still actuates through that channel (BE-0424).
    app_crash_tombstone: Callable[[], list[tuple[str, bytes]]] = _no_crash_artifacts
    # How this lease's post-launch readiness gate ended (BE-0231), carried through so the step loop can
    # tell "the app never reached the foreground" from "the app was running and then crashed" on a
    # scenario's very first failing step, which has no earlier step to have observed it running
    # (BE-0424). `None` where no gate ran.
    readiness: ReadinessResult | None = None
    # Bring another member of this lease's device group up on the same device (BE-0447): it
    # installs and launches that member's app through the environment's `start_member` and returns
    # a lease whose `release()` stops only that app. The device itself stays with this lease and
    # returns to the pool on this lease's own `release()`, so every member lease must be released
    # first. The third argument is `start_member`'s `install`: False for a later member, whose build
    # an `installApp` step already put there. `None` on a lease that cannot host a second app (a
    # caller-built test lease).
    join: Callable[[Effective, Scenario, bool], Lease] | None = None
    # Install a device-group member's build on this lease's device for an `installApp` step
    # (BE-0447): `(eff, keep_data)`. Every lease on a shared device carries it, so the step can run
    # against any member of the group. `None` on a lease that cannot install mid-scenario.
    install: Callable[[Effective, bool], None] | None = None


# Leases a free device for one scenario (blocking until one frees up): launches the app
# and returns the Lease the run loop drives, then release()s.
LeaseFn = Callable[[Effective, Scenario], Lease]


@dataclass(frozen=True)
class TargetPool:
    """How one target a scenario declares is resolved, leased, and preflighted (BE-0428).

    The caller that owns device bring-up — `run`'s CLI — fills one of these per declared name and
    hands the pipeline the whole map, so the pipeline never needs the config file, the device
    provider, or the actuator registry to bring a second target up.

    `lease` is the pool serving this target's *platform*: two targets on the same platform share one
    pool and are told apart by the `eff` each hands it, which is what decides the app that lease
    launches. `actuator` and `udid_spec` are this target's own, so the capability preflight judges
    each target's steps against the backend that will actually run them.
    """

    eff: Effective
    lease: LeaseFn
    actuator: str
    udid_spec: str = "booted"
