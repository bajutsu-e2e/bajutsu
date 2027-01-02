"""Backend selection and driver construction.

A backend token names either a **platform** (`ios` / `android` / `web` / `fake`) or a
concrete **actuator** (e.g. `xcuitest`). A platform expands to its actuators in stability order;
the chosen actuator is the first one that is implemented and available in this environment.

So `--backend ios` (or `backend: [ios]` in config) resolves to `xcuitest` — without the scenario
or config changing. A platform not yet backed by any actuator (declared in `KNOWN_ACTUATORS` but
not `IMPLEMENTED`, e.g. a future Flutter bridge) can still be requested; it fails with a clear
"not implemented yet" instead of a generic error. Unknown tokens are skipped (forward-compat: an
older build can run a config that lists a future backend).

See `docs/reference/platform-support.md` for the per-platform actuator/environment/id design.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from bajutsu.common.capability.version_floors import FloorMiss, ToolchainEnv, narrow_by_toolchain
from bajutsu.common.config.schema.xcuitest_config import DEFAULT_STEP_EXECUTION, StepExecution
from bajutsu.common.devices.browsers import browser_launch
from bajutsu.common.drivers import base
from bajutsu.common.drivers.dom import DEFAULT_ID_ATTRIBUTES
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.scenario.models.web_context import WebContext

if TYPE_CHECKING:
    from bajutsu.common.config import Effective
    from bajutsu.common.devices.os import DeviceOS
    from bajutsu.common.devices.toolchain import ToolchainFacts
    from bajutsu.common.drivers.adb import (
        ActFn,
        ChannelRecovery,
        ClockFetch,
        GestureFn,
        HierarchyFetch,
        KeysFn,
        PickerFn,
        RenderGridFn,
        TypeFn,
    )
    from bajutsu.common.drivers.xcuitest import TouchVerdictSource, UrlSchemeSource
    from bajutsu.common.drivers.zorder import ZOrderSource
    from bajutsu.common.scenario import Scenario

# Platform token -> its actuators, most-stable-first. `--backend` / config `backend` accept
# either a platform token (these keys) or a bare actuator name (the values below).
PLATFORMS: dict[str, tuple[str, ...]] = {
    "ios": ("xcuitest",),  # XCUITest is the sole iOS backend (BE-0290; idb retired)
    "android": ("adb",),
    "web": ("playwright",),
    "fake": ("fake",),
}

# Platform token -> its actuators, cheapest-first (BE-0240). The *cost* order — which actuator is
# cheapest to run (fewest dependencies, no resident runner) — answers a different question than
# `PLATFORMS`' *stability* order (which is most capable), so it is its own explicit table rather
# than a `reversed(PLATFORMS[...])`: a future platform with 3+ actuators need not have the two be
# exact reverses. Only platforms whose cost order differs from their stability order need an entry;
# `select_actuator_for_scenario` falls back to the resolved order for any platform absent here.
# Empty since BE-0290 retired idb: iOS now has one actuator, so no platform's cost order differs
# from its stability order. A future multi-actuator platform re-populates this table.
COST_ORDER: dict[str, tuple[str, ...]] = {}

# Every actuator the registry knows about (implemented or planned), de-duplicated in order.
KNOWN_ACTUATORS: tuple[str, ...] = tuple(
    dict.fromkeys(a for actuators in PLATFORMS.values() for a in actuators)
)

# Actuators with a driver today. Requesting a planned-but-absent one gives a
# "not implemented yet" error instead of a generic failure.
IMPLEMENTED: frozenset[str] = frozenset({"fake", "playwright", "xcuitest", "adb"})

# Which executable backs each actuator (the coarse availability check). `fake` needs none;
# `playwright` is a Python package (probed by import), not a PATH executable; `xcuitest` is gated
# on `xcodebuild` in `default_available`.
_EXECUTABLE = {"adb": "adb"}


def _playwright_available() -> bool:
    """Whether the `playwright` package is installed.

    Checked without importing it, so the default import path stays free of the heavy
    dependency; see tests/serve/test_import_guard.py.
    """
    import importlib.util

    return importlib.util.find_spec("playwright") is not None


def default_available(actuator: str) -> bool:
    """Whether the actuator is implemented and its backing tool is present.

    `fake` is always available; `playwright` is gated on the python package, every other
    actuator on a PATH executable.
    """
    if actuator not in IMPLEMENTED:
        return False
    if actuator == "fake":
        return True
    if actuator == "playwright":
        return _playwright_available()
    if actuator == "xcuitest":
        return shutil.which("xcodebuild") is not None
    exe = _EXECUTABLE.get(actuator)
    return exe is not None and shutil.which(exe) is not None


def _expand(token: str) -> tuple[str, ...]:
    """A platform token expands to its actuators; a bare actuator stands for itself."""
    return PLATFORMS.get(token, (token,))


def resolve_actuators(backends: list[str]) -> list[str]:
    """Expand each backend token (platform alias or actuator) to actuator names, in order."""
    return [a for token in backends for a in _expand(token)]


def backend_override(override: str, target_backend: list[str]) -> list[str]:
    """The backend list a command drives a target with: the target's own, or a checked override.

    A target names one platform (BE-0452), so `--backend` is a check rather than a fallback list: it
    accepts the target's platform, that platform's actuator name (such as `xcuitest`), or `fake`,
    which runs any target on the fake driver. The same rule holds for a serve request body's
    `backend`.

    Args:
        override: The `--backend` value; empty keeps the target's own list.
        target_backend: The target's resolved backend, `[platform]`.

    Returns:
        The backend list in force, one token long.

    Raises:
        ValueError: *override* names anything else, or a comma list; the message names what the
            target accepts.
    """
    token = override.strip()
    if not token:
        return list(target_backend)
    platform = target_backend[0] if target_backend else ""
    accepted = list(dict.fromkeys([platform, *PLATFORMS.get(platform, ()), "fake"]))
    if token not in accepted:
        raise ValueError(
            f"--backend {override!r} does not match the target's platform {platform!r}: "
            f"use one of {', '.join(accepted)}"
        )
    return [token]


def select_actuator(
    backends: list[str], available: Callable[[str], bool] = default_available
) -> str:
    """First implemented + available actuator for the requested platforms/actuators."""
    actuators = resolve_actuators(backends)
    for a in actuators:
        if a in KNOWN_ACTUATORS and available(a):
            return a
    # Distinguish "recognized but not built yet" from "available but absent" for a useful error.
    planned = sorted({a for a in actuators if a in KNOWN_ACTUATORS and a not in IMPLEMENTED})
    if planned:
        raise RuntimeError(
            f"backend(s) {planned} are recognized but not implemented yet "
            f"(see docs/reference/platform-support.md); requested {backends}"
        )
    raise RuntimeError(f"no available actuator among {actuators} (requested {backends})")


def ensure_web_runtime(backends: list[str], browser: str = "chromium") -> None:
    """Provision the web backend (and the requested browser kind's bundled engine) on demand.

    When a `web`/`playwright` backend is requested but the Playwright package is absent
    (e.g. the venv carries only the base install), install it *additively* — `uv pip install` so it
    doesn't evict another backend's extra. Then, whether or not the package was just added, install
    the bundled engine this run needs (`playwright install <browser>`). `playwright install` is
    idempotent — a present browser is a fast no-op and a missing one is fetched — so a `firefox` /
    `webkit` run pulls its binary on first use without disturbing Chromium (BE-0076). Chrome and
    Edge are the host's own installs, launched on a channel, so they are never fetched (BE-0468).

    A no-op unless web is requested; mirrors how `make serve` provisions a backend's deps on demand.
    The deterministic run/CI gate drives the fake backend and never reaches this.
    """
    if "playwright" not in resolve_actuators(backends):
        return
    import importlib
    import subprocess
    import sys

    pkg_missing = not _playwright_available()
    bundled = browser_launch(browser)[1] is None
    try:
        if pkg_missing:
            sys.stderr.write(
                "bajutsu: web backend requested but Playwright is not installed — installing it "
                "now (uv pip install playwright). This runs once per environment.\n"
            )
            sys.stderr.flush()
            subprocess.run(["uv", "pip", "install", "playwright"], check=True)
            importlib.invalidate_caches()  # so find_spec() in select_actuator sees the new package
        # Fetching Chrome or Edge would install a system browser, so a missing one fails when
        # Playwright launches it instead.
        if bundled:
            subprocess.run([sys.executable, "-m", "playwright", "install", browser], check=True)
    except (OSError, subprocess.CalledProcessError) as e:
        manual = (
            f"uv pip install playwright && uv run playwright install {browser}"
            if bundled
            else "uv pip install playwright"
        )
        host = ""
        if not bundled:
            # The host-install hint `doctor` gives, so the two never name different remedies.
            from bajutsu.common.provisioning import requirements

            host = f" Then {requirements.remedy(requirements.playwright_browser(browser).install)}."
        raise RuntimeError(
            "failed to auto-install the web backend (Playwright). Install it manually with "
            f"`{manual}`, or `uv sync --extra web`.{host}"
        ) from e


def capabilities_for(actuator: str) -> frozenset[str]:
    """The static capability set a backend advertises.

    Read without constructing a driver, so the preflight (BE-0082) needs no device (Simulator)
    or browser (playwright). Same source as `Driver.capabilities()`: each driver's
    `CAPABILITIES` class constant.
    """
    if actuator == "fake":
        return FakeDriver.CAPABILITIES
    if actuator == "playwright":
        # Lazy import (heavy optional dep) — only reached on a web run; reading the class constant
        # does not start a browser (only constructing PlaywrightDriver does).
        from bajutsu.common.drivers.playwright import PlaywrightDriver

        return PlaywrightDriver.CAPABILITIES
    if actuator == "xcuitest":
        # The iOS actuator's capabilities are readable without bringing its runner up: reading the
        # class constant constructs no driver and starts no runner.
        from bajutsu.common.drivers.xcuitest import XcuitestDriver

        return XcuitestDriver.CAPABILITIES
    if actuator == "adb":
        from bajutsu.common.drivers.adb import AdbDriver

        return AdbDriver.CAPABILITIES
    if actuator in KNOWN_ACTUATORS:
        raise NotImplementedError(
            f"backend {actuator!r} is planned but not implemented yet (see docs/reference/platform-support.md)"
        )
    raise ValueError(f"unknown backend: {actuator!r}")


def host_os_for(actuator: str) -> frozenset[str] | None:
    """The host operating systems an actuator's driver can run on, or None for any host (BE-0450).

    Read from each driver's `HOST_OS` class constant, beside `CAPABILITIES`, without constructing
    a driver — the same lazy-import shape as `capabilities_for`.

    Raises:
        ValueError: The actuator is unknown or has no driver yet.
    """
    if actuator == "fake":
        return FakeDriver.HOST_OS
    if actuator == "playwright":
        from bajutsu.common.drivers.playwright import PlaywrightDriver

        return PlaywrightDriver.HOST_OS
    if actuator == "xcuitest":
        from bajutsu.common.drivers.xcuitest import XcuitestDriver

        return XcuitestDriver.HOST_OS
    if actuator == "adb":
        from bajutsu.common.drivers.adb import AdbDriver

        return AdbDriver.HOST_OS
    raise ValueError(f"unknown or unimplemented backend: {actuator!r}")


def current_host_os(platform: str | None = None) -> str:
    """The operating system this process runs on, as a `HOST_OS` name (BE-0450).

    The host is a fact about the machine, read here and never declared in `worker.yaml`.

    Args:
        platform: A `sys.platform` value to map instead of the running one (for tests).
    """
    import sys

    p = sys.platform if platform is None else platform
    if p.startswith("linux"):
        return "linux"
    if p in ("win32", "cygwin"):
        return "windows"
    return p


@dataclass(frozen=True)
class RunCapabilities:
    """A run's capability set and why the toolchain removed each capability it removed (BE-0583)."""

    capabilities: frozenset[str]
    dropped: Mapping[str, FloorMiss]


def capabilities_for_run_report(
    actuator: str,
    eff: Effective,
    udid_spec: str = "booted",
    *,
    host: Callable[[], ToolchainFacts | None] | None = None,
) -> RunCapabilities:
    """`capabilities_for_run`, narrowed again by the Xcode the Mac and the runner build have (BE-0583).

    A capability whose Xcode floor (`version_floors.FLOORS`) the Mac or the runner build misses is
    removed, and the report says which floor and which version, for the preflight reason. The device
    axes cannot narrow here: no config field carries a device's iOS version, so they are checked from
    the declared range and from the device itself once the pool hands one out.

    Args:
        actuator: The run's actuator; only `xcuitest` has an Xcode.
        eff: The resolved target.
        udid_spec: The run's udid spec; a WebDriver endpoint drives a remote device, so the Mac's
            Xcode says nothing about it.
        host: Reads the Mac's toolchain, called only when it matters. None narrows nothing: lint and
            record pass none, so they stay pure and read the set no toolchain narrowed.
    """
    caps = _capabilities_for_target(actuator, eff, udid_spec)
    if actuator != "xcuitest" or host is None:
        return RunCapabilities(caps, {})
    from bajutsu.common.config import require_ios, xcuitest_targets_real_device
    from bajutsu.common.platform_lifecycle.environments.xcuitest import (
        effective_device_type,
        runner_build_xcode,
    )
    from bajutsu.common.platform_lifecycle.environments.xcuitest_live import (
        is_webdriver_endpoint,
    )

    provider = eff.device_provider
    spec = udid_spec
    if provider is not None and provider.kind == "appium" and provider.endpoint:
        spec = provider.endpoint.strip()
    if is_webdriver_endpoint(spec):
        return RunCapabilities(caps, {})
    facts = host()
    if facts is None:
        return RunCapabilities(caps, {})
    if eff.platform != "ios":
        # `doctor` asks every candidate actuator about one target, so a non-iOS target can reach here.
        return RunCapabilities(caps, {})
    xcfg = require_ios(eff).xcuitest
    env = ToolchainEnv(
        host_xcode=facts.xcode,
        runner_xcode=runner_build_xcode(xcfg, effective_device_type(xcfg), facts.xcode),
    )
    narrowed, dropped = narrow_by_toolchain(
        caps, env, real_device=xcuitest_targets_real_device(eff)
    )
    return RunCapabilities(narrowed, dropped)


def capabilities_for_run(
    actuator: str,
    eff: Effective,
    udid_spec: str = "booted",
    *,
    host: Callable[[], ToolchainFacts | None] | None = None,
) -> frozenset[str]:
    """The capability set for one run (`capabilities_for_run_report` without the drop report)."""
    return capabilities_for_run_report(actuator, eff, udid_spec, host=host).capabilities


def _capabilities_for_target(
    actuator: str, eff: Effective, udid_spec: str = "booted"
) -> frozenset[str]:
    """The capability set for one run, narrowing the static set to the run's device target (BE-0238).

    `capabilities_for` returns a backend's *static* capabilities. Three XCUITest device targets, an
    Android device target, and the web backend narrow it, each so preflight (BE-0082) skips an unrunnable scenario up front
    instead of failing late:

    - **A live WebDriver endpoint** drives a reserved device through Appium's XCUITest `mobile:`
      commands, not simctl and not the native text selection the local runner does — so it advertises
      exactly what that transport drives, the live driver's own `CAPABILITIES` (the single source of
      truth). This is the narrower of the two, dropping text selection and photo selection on top
      of the real-device narrowing below. The signal is `udid_spec` being a WebDriver URL — the *same*
      `is_webdriver_endpoint` check `environment_for` routes on, so preflight and routing can never
      disagree. The URL arrives from the `appium` provider's endpoint (BE-0452), which a target's
      `device_provider` carries before any device is acquired, so it is read from there first.
    - **A real device via `runsOn.ios.kind: device`** loses the simctl-backed `DeviceControl`
      family except `setLocation`, which the runner sets (BE-0475), the simctl-privacy permission
      grants, and the simctl interval evidence kinds (simctl
      cannot reach a physical device), the
      same fail-fast the permission preconditions already get in the XCUITest lifecycle (Unit 1). This
      keys on config (`deviceType`), which a udid spec cannot express, so it stays an `eff` check.
    - **A Simulator a `devicefarm-host` provider manages** (BE-0557) keeps the simctl families a
      proof of concept verified on Device Farm's host and loses the rest: `simctl pbcopy` crashed
      there, and the others no scenario has yet exercised.

    A web target that names a device preset in `runsOn.browser.emulate` loses `viewportResize`
    (BE-0528): a preset sets `is_mobile`, so the page's own viewport meta tag can set the layout
    width and the size a `setViewport` waits for may never be reported. The live driver's own
    `capabilities()` narrows the same way.

    A web target keeps `multiTouch` only on a Chromium-based browser kind (`PlaywrightDriver.MULTI_TOUCH_KINDS`):
    `pinch` and `rotate` need a CDP session, which WebKit and Firefox do not offer, so a step on one is
    refused at preflight instead of failing as a browser fault.

    A web target also keeps `fullPageScreenshot` only on a browser kind listed in
    `PlaywrightDriver.FULL_PAGE_SCREENSHOT_KINDS` (BE-0536): a kind whose full-page capture relays out
    the page or starts a lazy load, or one nothing measures (`chrome`, `edge`), cannot capture the
    image the assertion's tree describes.

    An adb target on `runsOn.android.kind: device` loses `setOrientation` (BE-0585), as the route
    table does. The fake backend is unchanged.
    """
    # Lazy import: `bajutsu.common.config` imports this module (`resolve` -> `platform_of`), so a top-level
    # import would close the cycle. By call time config is fully loaded.
    from bajutsu.common.capability.worker_capability import DEVICEFARM_HOST
    from bajutsu.common.config import xcuitest_targets_real_device
    from bajutsu.common.config.effective import WebConfig

    caps = capabilities_for(actuator)
    if actuator == "adb":
        from bajutsu.common.capability.settings_support import route_for

        route = route_for(actuator, eff, udid_spec)
        assert route is not None
        return capabilities_for_route(route)
    provider = eff.device_provider
    if provider is not None and provider.kind == "appium" and provider.endpoint:
        udid_spec = provider.endpoint.strip()
    if actuator == "xcuitest":
        # Route on the resolved udid spec with the very predicate `environment_for` uses, so the
        # advertised set and the environment actually chosen stay in lockstep — a capability the
        # WebDriver transport cannot drive can never be advertised here yet raise `UnsupportedAction`
        # at run time. Lazy import keeps this module clear of the platform-lifecycle layer at import.
        from bajutsu.common.platform_lifecycle.environments.xcuitest_live import (
            is_webdriver_endpoint,
        )

        if is_webdriver_endpoint(udid_spec):
            return capabilities_for_route("ios-live")
        if xcuitest_targets_real_device(eff):
            return capabilities_for_route("ios-device")
        if provider is not None and provider.kind == DEVICEFARM_HOST:
            return capabilities_for_route("ios-managed-simulator")
    web = eff.platform_config
    if actuator == "playwright" and isinstance(web, WebConfig):
        from bajutsu.common.drivers.playwright import PlaywrightDriver

        if web.device_mode != "desktop":
            caps -= {base.Capability.VIEWPORT_RESIZE}
        if web.browser not in PlaywrightDriver.FULL_PAGE_SCREENSHOT_KINDS:
            caps -= {base.Capability.FULL_PAGE_SCREENSHOT}
        if web.browser not in PlaywrightDriver.MULTI_TOUCH_KINDS:
            caps -= {base.Capability.MULTI_TOUCH}
    return caps


def capabilities_for_route(route: str) -> frozenset[str]:
    """The capability set of one environment route (BE-0467), with no target config to read.

    The routes are the columns of the settings table (`settings_support.Route`). serve's dispatch
    reads this to advertise what a worker's routes can run before any target is resolved.
    `capabilities_for_run` narrows a target to the same sets, with three exceptions that need the
    target's config a route does not carry: a web target with a device preset drops
    `viewportResize` (BE-0528), a web target on a browser kind outside
    `PlaywrightDriver.MULTI_TOUCH_KINDS` drops `multiTouch`, and a web target on a browser kind outside
    `PlaywrightDriver.FULL_PAGE_SCREENSHOT_KINDS` drops `fullPageScreenshot` (BE-0536). Such a job
    still routes to a web worker, whose run preflight refuses the step or assertion before the scenario
    starts. The route still advertises both tokens, so a `webkit` or `firefox` `pinch` job, a `chrome`
    or `edge` full-page job, or any kind before the Capture unit lands, reaches a worker and is refused
    there.

    Raises:
        ValueError: *route* is not a known route.
    """
    if route == "ios-simulator":
        return capabilities_for("xcuitest")
    if route == "ios-managed-simulator":
        # Each one a later manual run verifies on the host moves back in (BE-0557). The device and
        # its build belong to the provider, so it cannot share the device with a second build either.
        return capabilities_for("xcuitest") - {
            base.Capability.DC_CLIPBOARD,
            base.Capability.DC_BACKGROUND,
            base.Capability.DC_FOREGROUND,
            base.Capability.DC_CLEAR_KEYCHAIN,
            base.Capability.DC_ORIENTATION,
            base.Capability.DEVICE_GROUP,
        }
    if route == "ios-live":
        from bajutsu.common.drivers.xcuitest_live import XcuitestLiveDriver

        return XcuitestLiveDriver.CAPABILITIES
    if route == "ios-device":
        # simctl cannot reach a physical device, and nothing installs a second build on a real
        # iPhone, so it cannot share it either. `setLocation` stays: the runner sets it through
        # `XCUIDevice.location` (BE-0475). This set cannot know the device's iOS version, so a device
        # below the iOS 16.4 / Xcode 16.3 floor still advertises it; the version-floor checks
        # (`version_floors`) refuse it from the declared range, the Xcode, and the leased device.
        return (
            capabilities_for("xcuitest")
            - (base.DEVICE_CONTROL_ALL - {base.Capability.DC_SET_LOCATION})
            # The hinge belongs to the Simulator's foldable device types (BE-0582).
            - {base.Capability.DC_POSTURE}
            # Rotating a physical device would turn the screen nobody can see (BE-0585).
            - {base.Capability.DC_ORIENTATION}
            - base.IOS_PERMISSION_CAPABILITIES
            - base.SIMCTL_EVIDENCE_CAPABILITIES
            - {base.Capability.DEVICE_GROUP}
            # The render grid was measured on a Simulator only (BE-0547).
            - {base.Capability.RENDER_GRID}
            # The `press` keys were measured on a Simulator only (BE-0527); a physical device has
            # not shown them reaching an app, so it declares none until a measurement there does.
            - base.PRESS_KEY_CAPABILITIES
        )
    if route == "android-emulator":
        return capabilities_for("adb")
    if route == "android-device":
        # Rotating a physical device would turn the screen nobody can see (BE-0585), and only an
        # emulator has a console to move a hinge with (BE-0584).
        return capabilities_for("adb") - {
            base.Capability.DC_ORIENTATION,
            base.Capability.DC_POSTURE,
        }
    if route == "web":
        return capabilities_for("playwright")
    raise ValueError(f"unknown route: {route!r}")


def erase_precondition_supported(
    actuator: str | None, eff: Effective, udid_spec: str = "booted"
) -> bool:
    """Whether forcing an `erase` precondition is safe on this run's resolved route.

    A lookup in the BE-0467 settings table, which classifies each route the way `capabilities_for_run`
    narrows it: a live WebDriver endpoint and a real iOS device (`runsOn.ios.kind: device`) cannot
    erase, and a web run's fresh browser context already satisfies it.

    `bajutsu/common/runner/pipeline.py`'s crash-triggered retry is the one caller today: forcing `erase`
    where this returns `False` would raise past its `except BackendCrashError` and abort the whole
    run instead of retrying the one scenario.
    """
    from bajutsu.common.capability.settings_support import settings_support

    return settings_support(actuator, eff, udid_spec)["erase"] != "unsupported"


def device_replacement_supported(
    actuator: str | None, eff: Effective, udid_spec: str = "booted"
) -> bool:
    """Whether a crash retry may escalate to a replacement device on this run's resolved route (BE-0354).

    The rung above `erase_precondition_supported`'s, and narrower for three reasons. Only the
    Simulator XCUITest lifecycle can mint a device at all, so every other route ignores the request
    and keeps the strongest retry it has today. A run **pinned** to a concrete device (`--udid`) is
    excluded even on that route: a replacement would silently move the run off the device the operator
    named, and mint the per-run `bajutsu-recovered-*` residue BE-0344 documents for exactly the pinned
    case. That exclusion carries a second, load-bearing consequence, because this rung is the first
    whose remedy is bound to *one device* and deferred across a lease boundary: `booted` is also the
    only device spec that cannot name a comma list, so `_resolve_lanes` resolves it to a pool of one
    with `workers` capped to 1 (pinned by `tests/test_run_lanes.py`). The next lease is therefore
    necessarily the same device and the same worker — which is what makes deferring the request to it
    sound. Widening this predicate to a multi-device pool would need the request routed through the
    pool instead, so the retry re-leases the device that asked. And a target with no `appPath` is
    excluded because a replacement is a blank device with
    nothing to install onto it — `XcuitestEnvironment` refuses to create one there, so asking would
    spend the attempt on a `DeviceError` that degrades to a bare respawn, *below* the erase rung it
    displaced.

    Every exclusion is config-static, which is what lets a caller decide whether to ask without
    predicting what the environment would do with the request. Kept beside
    `erase_precondition_supported` for the reason its own docstring gives: a future XCUITest-adjacent
    route is then reviewed here, next to the capability narrowing, rather than in a caller that
    assumed a device can always be replaced.
    """
    if not (
        actuator == "xcuitest"
        and udid_spec == "booted"
        and erase_precondition_supported(actuator, eff, udid_spec)
    ):
        return False
    from bajutsu.common.config import require_ios

    return require_ios(eff).app_path is not None


def _cost_ordered(actuators: list[str]) -> list[str]:
    """Reorder *actuators* cheapest-first per each one's platform `COST_ORDER` (BE-0240).

    Stable: an actuator whose platform has no `COST_ORDER` entry (or that entry omits it) keeps its
    original relative position, so a single-platform ladder is reordered while anything unranked is
    left as resolved.
    """
    unranked = len(actuators)  # sorts any actuator with no cost rank after the ranked ones

    def key(item: tuple[int, str]) -> tuple[int, int]:
        i, a = item
        platform = platform_of(a)
        order = COST_ORDER.get(platform, ()) if platform is not None else ()
        return (order.index(a) if a in order else unranked, i)

    return [a for _, a in sorted(enumerate(actuators), key=key)]


def _cost_ordered_available(
    backends: list[str], available: Callable[[str], bool]
) -> list[str] | None:
    """The cost-ordered available candidates for *backends*, or None to defer to `select_actuator`.

    The shared prefix of both cost-first selectors (BE-0240 / BE-0267): resolve the requested
    backends to a deduped candidate list, cost-order it (cheapest first), and keep the ones that are
    both known and available. Returns `None` — meaning "delegate to `select_actuator(backends,
    available)`" — for the two cases both callers treat identically: a single resolved candidate (a
    hard pin, no reordering) and no available candidate at all (reuse `select_actuator`'s precise
    planned-vs-absent diagnostic, which raises). A non-empty list is otherwise never returned empty.
    """
    candidates = list(dict.fromkeys(resolve_actuators(backends)))
    if len(candidates) <= 1:
        return None
    avail = [a for a in _cost_ordered(candidates) if a in KNOWN_ACTUATORS and available(a)]
    return avail or None


def select_actuator_cost_first(
    backends: list[str],
    available: Callable[[str], bool] = default_available,
) -> str:
    """The cheapest available actuator among the requested backends, without a scenario (BE-0267).

    A live serve capture/enrich session drives one device and needs no capability escalation — only
    the cheapest actuator it can actually bring up. This is `select_actuator_for_scenario` without
    the scenario: cost order (cheapest first) over the resolved candidates, first available wins. With
    `COST_ORDER` empty (BE-0290 retired idb, so no platform has a cost order differing from stability),
    this now returns the first available candidate in the resolved order — `[ios]` selects XCUITest.

    A single resolved candidate is a hard pin: it delegates to `select_actuator`, keeping its
    planned/absent diagnostics and any explicit-actuator error (e.g. XCUITest's runner requirement),
    consistent with `select_actuator_for_scenario`'s single-actuator rule.
    """
    avail = _cost_ordered_available(backends, available)
    if avail is None:
        return select_actuator(backends, available)  # hard pin / none available (may raise)
    return avail[0]


def select_actuator_for_scenario(
    backends: list[str],
    scenario: Scenario,
    available: Callable[[str], bool] = default_available,
    caps: Callable[[str], frozenset[str]] = capabilities_for,
) -> str:
    """The cheapest available actuator that can run *scenario* (BE-0240).

    Reuses `capability_preflight.unsupported` — the pure `(scenario, capability set)` function
    BE-0082 already computes — against each candidate's capability set, in cost order (cheapest
    first), and returns the first candidate that is both available and sufficient; it escalates to a
    richer actuator only when the cheaper one can't run the scenario.

    An explicit single-actuator request (or a single-actuator platform) is a hard pin with no
    capability escalation, exactly like `select_actuator` and consistent with `--backend <one>`
    behaving like `--udid`: this scenario-aware selection only activates when the
    requested backends resolve to more than one candidate. Since BE-0290 retired idb, iOS is a single
    actuator and always takes the hard-pin path; the escalation logic stays for a future
    multi-actuator platform (`backend: [<a>, <b>]`).

    When candidates are available but none is sufficient, the **richest** available one is returned
    so the caller's preflight fails it with the fewest-gap (most informative) reasons; when none is
    available at all, `select_actuator`'s precise "planned vs absent" error is raised.
    """
    avail = _cost_ordered_available(backends, available)
    if avail is None:
        return select_actuator(backends, available)  # hard pin / none available (may raise)
    # Lazy import: keeps this module's import free of the scenario/preflight graph (used only here).
    from bajutsu.common.capability import capability_preflight

    for actuator in avail:
        if not capability_preflight.unsupported(scenario, caps(actuator)):
            return actuator
    return avail[-1]  # richest available (cost order, cheapest first); preflight names its gaps


@dataclass(frozen=True)
class AdbDeps:
    """What `make_driver` wires into the adb driver.

    It reads through `fetch_hierarchy` (the resident-server channel, BE-0245) when one is supplied,
    else via `uiautomator dump`, and takes a `fetch_clock` device-clock probe to anchor its read-lag
    barrier (BE-0332 Unit 3). `act` is that channel's actuation endpoint: with it a `tap` resolves its
    target on the device, so no host-computed coordinate is injected; without it the coordinate
    actuators stand in. `type_on_device` is its text endpoint, the route for text `input text` cannot
    carry, `keys_on_device` its key-event endpoint for the text it can (BE-0548), `gesture_on_device`
    its two-finger endpoint, the route for `pinch` / `rotate` that needs no root, `set_picker_value`
    its wheel endpoint (BE-0480), and `render_grid_on_device` its luminance-grid capture (BE-0547).

    `package`, `api_level` and `launched_at` are the inputs of BE-0424's app-crash signal, and all
    three default to the value that makes it answer "cannot confirm" up front: `dumpsys activity
    exit-info` with no package reports *every* package on the device, so a silently defaulted `None`
    would let it confirm some other process's crash as this app's. Every scenario-run `AdbDriver` is
    built where the package is in scope, but `make_driver` has callers that pass no deps
    (`serve/operations/_common.py`, `common/doctor/_functions.py`), and failing closed is what keeps
    one of those from inheriting the unsafe answer.
    """

    fetch_hierarchy: HierarchyFetch | None = None
    fetch_clock: ClockFetch | None = None
    act: ActFn | None = None
    type_on_device: TypeFn | None = None
    keys_on_device: KeysFn | None = None
    set_picker_value: PickerFn | None = None
    gesture_on_device: GestureFn | None = None
    render_grid_on_device: RenderGridFn | None = None
    channel_recovery: ChannelRecovery | None = None
    channel_start_failure: str | None = None
    package: str | None = None
    api_level: int | None = None
    launched_at: Callable[[], tuple[float, str] | None] | None = None


@dataclass(frozen=True)
class XcuitestDeps:
    """What `make_driver` wires into the xcuitest driver.

    `runner_alive` is the environment's `xcodebuild`-process liveness check, so crash recovery can
    fail fast on a runner whose process has exited, and `runner_token` the per-spawn secret that
    runner requires on its channel. `on_stall` is the environment's bounded diagnostics capture
    (BE-0361), called when that same layer declares a mid-run crash, and `device_os` the parsed OS
    version of the device it is driving (BE-0358), so a driver-level failure can name the OS it
    happened on. `zorder` is the in-app responder that measures each element's front-to-back position
    (BE-0355); without one, or with an app that never answers, every element keeps the `nativeZ: None`
    a backend with no such hook owes its reader. `url_schemes` names the URL schemes an app's build
    declares, for `openUrl` to check (BE-0487). `step_execution` is where its taps resolve (BE-0409).
    `is_real_device` scopes the app-crash signal (BE-0424) out on a real iPhone.

    `device_os` travels here rather than as a `Driver` member because that Protocol is
    `@runtime_checkable` with no shared base class: a data member there would be a declaration every
    backend and every inline test double has to repeat.
    """

    runner_port: int = 0
    runner_token: str | None = None
    runner_alive: Callable[[], bool] | None = None
    on_stall: Callable[[], None] | None = None
    device_os: DeviceOS | None = None
    is_real_device: bool = False
    zorder: ZOrderSource | None = None
    url_schemes: UrlSchemeSource | None = None
    touch_monitor: TouchVerdictSource | None = None
    step_execution: StepExecution = DEFAULT_STEP_EXECUTION


@dataclass(frozen=True)
class WebDeps:
    """What `make_driver` wires into the web (Playwright) driver.

    `base_url` has a `None` default only because `_deps_as` stands in an all-default value for a
    caller that passes no deps; the `playwright` branch raises `ValueError` when it is still unset.
    """

    base_url: str | None = None
    headless: bool = True
    browser: str = "chromium"
    device_mode: str = "desktop"
    viewport: tuple[int, int] | None = None
    device_scale_factor: float | None = None
    id_attributes: Sequence[str] = DEFAULT_ID_ATTRIBUTES
    record_video_dir: Path | None = None
    web_context: WebContext | None = None


DriverDeps = AdbDeps | XcuitestDeps | WebDeps


def _deps_as[D: (AdbDeps, XcuitestDeps, WebDeps)](
    actuator: str, deps: DriverDeps | None, kind: type[D]
) -> D:
    """*deps* as the actuator's own kind, its all-default value when the caller passed none."""
    if deps is None:
        return kind()
    if not isinstance(deps, kind):
        raise TypeError(f"backend {actuator!r} takes {kind.__name__}, not {type(deps).__name__}")
    return deps


def make_driver(actuator: str, udid: str, deps: DriverDeps | None = None) -> base.Driver:
    """Construct the driver for an actuator, wiring up its backend-specific dependencies.

    `deps` is the actuator's own `AdbDeps`, `XcuitestDeps`, or `WebDeps`, and None stands for that
    class's defaults. `fake` takes none and ignores whatever it is given.

    Raises:
        TypeError: `deps` belongs to another actuator.
        ValueError: The actuator is unknown, or a required dependency is missing.
        NotImplementedError: The actuator is planned but has no driver yet.
    """
    if actuator == "adb":
        from bajutsu.common.drivers.adb import AdbDriver

        adb = _deps_as(actuator, deps, AdbDeps)
        return AdbDriver(
            udid,
            fetch_hierarchy=adb.fetch_hierarchy,
            fetch_clock=adb.fetch_clock,
            act=adb.act,
            type_on_device=adb.type_on_device,
            keys_on_device=adb.keys_on_device,
            set_picker_value=adb.set_picker_value,
            gesture_on_device=adb.gesture_on_device,
            render_grid_on_device=adb.render_grid_on_device,
            channel_recovery=adb.channel_recovery,
            channel_start_failure=adb.channel_start_failure,
            package=adb.package,
            api_level=adb.api_level,
            launched_at=adb.launched_at,
        )
    if actuator == "fake":
        return FakeDriver([])
    if actuator == "xcuitest":
        xcuitest = _deps_as(actuator, deps, XcuitestDeps)
        if xcuitest.runner_port <= 0:
            raise ValueError(
                "xcuitest backend requires a runner_port (the runner must be started first)"
            )
        from bajutsu.common.drivers.xcuitest import XcuitestDriver

        return XcuitestDriver(
            host="127.0.0.1",
            port=xcuitest.runner_port,
            token=xcuitest.runner_token,
            runner_alive=xcuitest.runner_alive,
            on_stall=xcuitest.on_stall,
            device_os=xcuitest.device_os,
            is_real_device=xcuitest.is_real_device,
            zorder=xcuitest.zorder,
            url_schemes=xcuitest.url_schemes,
            touch_monitor=xcuitest.touch_monitor,
            step_execution=xcuitest.step_execution,
        )
    if actuator == "playwright":
        # Lazy: keep Playwright (a heavy optional dep) off the default import path.
        from bajutsu.common.drivers.playwright import PlaywrightDriver

        web = _deps_as(actuator, deps, WebDeps)
        if not web.base_url:
            raise ValueError("web backend requires base_url (set targets.<name>.subject.url)")
        return PlaywrightDriver(
            web.base_url,
            headless=web.headless,
            browser=web.browser,
            device_mode=web.device_mode,
            viewport=web.viewport,
            device_scale_factor=web.device_scale_factor,
            id_attributes=web.id_attributes,
            record_video_dir=web.record_video_dir,
            web_context=web.web_context,
        )
    if actuator in KNOWN_ACTUATORS:
        raise NotImplementedError(
            f"backend {actuator!r} is planned but not implemented yet (see docs/reference/platform-support.md)"
        )
    raise ValueError(f"unknown backend: {actuator!r}")


# Evidence *kind* -> the capability that supplies it natively (BE-0020). The interval kinds joined
# in BE-0467, so a route that cannot record one names the gap instead of the sink silently trying.
KIND_CAPABILITY: dict[str, str] = {
    "network": base.Capability.NETWORK,
    "video": base.Capability.VIDEO,
    "deviceLog": base.Capability.DEVICE_LOG,
    "appTrace": base.Capability.APP_TRACE,
}

# The kinds a same-platform read-only provider can fill: the pool wires a provider's collector into
# the lease, and nothing yet hands a provider's recorder to the sink, so the rest only skip.
_FALLBACK_KINDS = frozenset({"network"})


def _platform_of(actuator: str, platforms: dict[str, tuple[str, ...]]) -> str | None:
    """The platform whose actuator set contains *actuator* (reverse lookup)."""
    return next((p for p, acts in platforms.items() if actuator in acts), None)


def platform_of(actuator: str) -> str | None:
    """The platform an actuator belongs to (`xcuitest` -> `ios`, `playwright` -> `web`), or None if unknown.

    Lets config derive a target's platform from its backend (BE-0009 Slice 4).
    """
    return _platform_of(actuator, PLATFORMS)


def evidence_backends(
    backends: list[str],
    actuator: str,
    available: Callable[[str], bool] = default_available,
    platforms: dict[str, tuple[str, ...]] = PLATFORMS,
) -> list[str]:
    """The read-only evidence providers for *actuator* (BE-0020).

    Returns the remaining available actuators on the actuator's own platform, in `backends` order
    (deduped, the actuator excluded). Eligibility is *same system under test*: only a same-platform
    backend observes the
    same running app, so a cross-platform token (e.g. `web` for an iOS run) is never a provider.
    `platforms` is injectable so the resolver is unit-testable before a platform has two actuators.
    """
    platform = _platform_of(actuator, platforms)
    if platform is None:
        return []
    siblings = set(platforms.get(platform, ()))
    out: list[str] = []
    for token in backends:
        for a in platforms.get(token, (token,)):
            if a != actuator and a in siblings and available(a) and a not in out:
                out.append(a)
    return out


def resolve_evidence_providers(
    backends: list[str],
    actuator: str,
    available: Callable[[str], bool] = default_available,
    actuator_caps: frozenset[str] | None = None,
    caps: Callable[[str], frozenset[str]] = capabilities_for,
    platforms: dict[str, tuple[str, ...]] = PLATFORMS,
) -> tuple[dict[str, str], dict[str, str]]:
    """Resolve one read-only provider per evidence gap (BE-0020).

    For each kind the actuator lacks natively (its capabilities miss the kind's capability), pick
    the first eligible same-platform provider that advertises it, for a kind a provider can fill.
    `actuator_caps` is the actuator's set on this run's route, as `capabilities_for_run` narrows it
    (a real iOS device records no simctl evidence, BE-0467); it defaults to the static
    `caps(actuator)`. Returns ``(providers, skipped)``: ``providers`` maps a gap kind to its
    provider actuator; ``skipped`` maps a gap kind with no provider to a recorded reason (graceful
    degradation, never a run failure).
    """
    native = caps(actuator) if actuator_caps is None else actuator_caps
    providers = evidence_backends(backends, actuator, available, platforms)
    chosen: dict[str, str] = {}
    skipped: dict[str, str] = {}
    for kind, capability in KIND_CAPABILITY.items():
        if capability in native:
            continue  # the actuator supplies it natively — no fallback needed
        if kind not in _FALLBACK_KINDS:
            skipped[kind] = f"the {actuator} backend cannot record {kind} on this route"
            continue
        provider = next((b for b in providers if capability in caps(b)), None)
        if provider is not None:
            chosen[kind] = provider
        else:
            skipped[kind] = f"no same-platform backend provides {kind} ({capability})"
    return chosen, skipped
