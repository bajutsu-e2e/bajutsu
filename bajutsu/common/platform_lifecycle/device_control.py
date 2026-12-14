"""The `DeviceControl` factories for the device platforms (iOS via simctl, Android via adb).

These wrap a `simctl.Env` / `adb.Env` handle in the `DeviceControl` protocol the runner drives; they
share nothing with the environment classes beyond that handle, so they live beside each other here
rather than in the per-platform environment modules.
"""

from __future__ import annotations

import logging
import subprocess
from collections.abc import Callable

from bajutsu.common.backend_cli import adb, simctl
from bajutsu.common.drivers import base
from bajutsu.common.evidence import intervals
from bajutsu.common.orchestrator import DeviceControl

_logger = logging.getLogger(__name__)

# How long `overrideStatusBar` waits for System UI to register its Wi-Fi icon (issue #2555). The
# registration lands within a second of `wifi show`; a System UI that never registers one (an older
# icon pipeline) cannot draw the duplicate, so the wait ends without failing the step.
_WIFI_ICON_TIMEOUT = 5.0
_WIFI_ICON_POLL = 0.1
_WIFI_ICON_POLL_MAX = 0.5


class _IosPosture:
    """The iOS control's `setPosture` pair, backed by the environment's strategy (BE-0582)."""

    def __init__(
        self, set_: Callable[[float], None] | None, get: Callable[[], float] | None
    ) -> None:
        self._set = set_
        self._get = get

    def set(self, angle: float) -> None:
        if self._set is None:
            raise base.UnsupportedAction("setPosture needs the XCUITest runner")
        self._set(angle)

    def get(self) -> float:
        if self._get is None:
            raise base.UnsupportedAction("setPosture needs the XCUITest runner")
        return self._get()


class _IosOrientation:
    """The iOS control's `setOrientation` pair, backed by the runner (BE-0585)."""

    def __init__(
        self,
        set_: Callable[[str], None] | None,
        get: Callable[[], base.OrientationReading] | None,
    ) -> None:
        self._set = set_
        self._get = get

    def set(self, orientation: str) -> None:
        if self._set is None:
            raise base.UnsupportedAction("setOrientation needs the XCUITest runner")
        self._set(orientation)

    def get(self) -> base.OrientationReading:
        if self._get is None:
            raise base.UnsupportedAction("setOrientation needs the XCUITest runner")
        return self._get()


def _follow_display(udid: str) -> None:
    # Evidence only: a recording that cannot move is a warning, never a failed step.
    try:
        intervals.follow_lit_display(udid)
    except (OSError, subprocess.SubprocessError, simctl.DeviceError) as exc:
        _logger.warning("the recording could not follow the lit display: %s", exc)


def device_control(
    udid: str,
    bundle_id: str,
    env_run: simctl.RunFn = simctl.real_run,
    *,
    foreground: Callable[[], None] | None = None,
    set_location: Callable[[float, float], None] | None = None,
    set_posture: Callable[[float], None] | None = None,
    get_posture: Callable[[], float] | None = None,
    posture_strategy: str | None = None,
    posture_settle_timeout_s: float | None = None,
    set_orientation: Callable[[str], None] | None = None,
    get_orientation: Callable[[], base.OrientationReading] | None = None,
) -> DeviceControl:
    """A `DeviceControl` bound to one device.

    Backs the `setLocation` / `push` / `clearKeychain` / `clearClipboard` / `setClipboard` /
    `background` / `foreground` / `overrideStatusBar` / `clearStatusBar` steps and the `clipboard`
    assertion (read-back) via simctl.

    Args:
        udid: The target device.
        bundle_id: The app the control acts on (e.g. for `push` / `foreground`).
        env_run: The subprocess runner for simctl, injectable for tests.
        foreground: The environment's own `foreground` (BE-0447), which launches the app when it
            is not running; None resumes it with `simctl launch`, as before.
        set_location: The environment's own `setLocation`, which goes through the XCUITest runner
            (BE-0475); None sets it with `simctl location set`.
        set_posture: The environment's strategy for posing a foldable's hinge (BE-0582); None
            leaves `setPosture` unsupported, since simctl has no hinge control.
        get_posture: The matching read-back, in degrees.
        posture_strategy: The name of that strategy, which the step's evidence records (BE-0582).
        posture_settle_timeout_s: The target's bound on the settle after posing; None keeps the default.
        set_orientation: The environment's rotation through the XCUITest runner (BE-0585); None
            leaves `setOrientation` unsupported, since simctl cannot rotate.
        get_orientation: The matching read-back.
    """
    e = simctl.Env(udid, run=env_run)
    bring_forward = foreground or (lambda: e.foreground(bundle_id))
    locate = set_location or e.set_location
    posture = _IosPosture(set_posture, get_posture)
    orientation = _IosOrientation(set_orientation, get_orientation)

    class _Control:
        def set_location(self, lat: float, lon: float) -> None:
            locate(lat, lon)

        set_posture = posture.set
        get_posture = posture.get
        set_orientation = orientation.set
        get_orientation = orientation.get

        def follow_display(self) -> None:
            _follow_display(udid)

        # Read by the run loop, never by the step: the strategy is the host's fact, not the scenario's.
        posture_strategy_name: str | None = posture_strategy
        posture_settle_timeout: float | None = posture_settle_timeout_s

        def push(self, payload: dict[str, object]) -> None:
            e.push(bundle_id, payload)

        def clear_keychain(self) -> None:
            e.clear_keychain()

        def clear_clipboard(self) -> None:
            e.clear_clipboard()

        def set_clipboard(self, text: str) -> None:
            e.set_clipboard(text)

        def get_clipboard(self) -> str:
            return e.get_clipboard()

        def home(self) -> None:
            e.home()

        def foreground(self) -> None:
            bring_forward()

        def override_status_bar(self, **kwargs: str | int) -> None:
            e.override_status_bar(**kwargs)

        def clear_status_bar(self) -> None:
            e.clear_status_bar()

    return _Control()


def _android_push(e: adb.Env, package: str, payload: dict[str, object]) -> None:
    """Deliver *payload* through the app's push receiver, failing the step (not the run) on error.

    Converted here, not in the backend-agnostic `_do_push`: a catch of the base `DeviceError` there
    would also turn iOS's `simctl.DeviceTimeout` into a failing step, where BE-0363 lets it propagate.
    No message quotes the payload (see `adb.Env.push`).
    """
    try:
        e.push(package, payload)
    except adb.DeviceError as exc:
        raise base.SelectorError(str(exc)) from None


class _NoPosture:
    """The Android control's `setPosture` pair: the emulator has no hinge to pose (BE-0582).

    Preflight rejects the step up front from the adb backend's advertised subset, so the raise is
    the runtime backstop, never a silent no-op.
    """

    posture_strategy_name: str | None = None
    posture_settle_timeout: float | None = None

    def set_posture(self, angle: float) -> None:
        del angle
        raise base.UnsupportedAction("setPosture is not supported on Android")

    def get_posture(self) -> float:
        raise base.UnsupportedAction("setPosture is not supported on Android")

    def follow_display(self) -> None:
        """Nothing to follow: a control that cannot pose never changes the lit display."""


def android_device_control(
    serial: str,
    package: str,
    env_run: adb.RunFn = adb.real_run,
    *,
    foreground: Callable[[], None] | None = None,
    background: Callable[[], None] | None = None,
    record_mock_location: Callable[[float, float], None] | None = None,
    on_rotate: Callable[[], None] | None = None,
) -> DeviceControl:
    """A `DeviceControl` for an Android emulator or device, backing only the operations it can honor.

    `setLocation` takes one of two routes, chosen at its first call and cached for the control's
    lease (BE-0481): a local emulator keeps the console's `emu geo fix`; every other target — a real
    device, or an emulator reached with `adb connect` — mocks the location through the app's in-app
    BajutsuAndroid receiver. The clipboard operations also run over an ordered `am broadcast` to the
    app (BE-0233) — hence `package`, to address both broadcasts at the app under test. `background`
    presses Home and the status-bar pair drives the System UI demo mode (BE-0478). `push` reaches
    BajutsuAndroid's in-app push receiver over the same kind of broadcast (BE-0498); its
    `adb.DeviceError` becomes a `SelectorError`, so a failed delivery fails its step rather than the
    run. Android has no keychain for `clearKeychain` to clear, so that alone raises
    `UnsupportedAction`. Preflight (BE-0212) rejects the step up front from the adb backend's
    advertised subset, so this raise is the runtime backstop, never a silent no-op.

    Args:
        serial: The target emulator/device serial.
        package: The app under test's package, addressed by the in-app broadcasts.
        env_run: The subprocess runner for adb, injectable for tests.
        foreground: The environment's own `foreground` (BE-0447), which launches the app when it
            is not running and waits for it; None leaves `foreground` unsupported.
        background: The environment's own `background`, which presses Home and waits for the app
            to leave the front (BE-0478); None presses Home without waiting.
        record_mock_location: Told the coordinates before the in-app route grants the mock-location
            app-op, so the environment can re-send them after a relaunch and undo them at teardown
            even when the broadcast that follows fails; None records nothing.
        on_rotate: Told after every `setOrientation` set or read, so the environment can drop the
            screen size its drivers cache (BE-0585); None tells nobody.
    """
    e = adb.Env(serial, run=env_run)

    def _unsupported(op: str) -> base.UnsupportedAction:
        return base.UnsupportedAction(f"{op} is not supported on Android")

    bring_forward = _android_foreground(foreground)
    send_home = background or e.home
    set_location = _AndroidLocation(e, package, record_mock_location)
    orientation = _AndroidOrientation(e, on_rotate)
    # The status bar fields pinned since the last clear, which a demo mode re-entry has to restore.
    pinned: dict[str, str | int] = {}

    class _Control(_NoPosture):
        def set_location(self, lat: float, lon: float) -> None:
            set_location(lat, lon)

        set_orientation = orientation.set
        get_orientation = orientation.get

        def set_clipboard(self, text: str) -> None:
            e.set_clipboard(package, text)

        def get_clipboard(self) -> str:
            return e.get_clipboard(package)

        def clear_clipboard(self) -> None:
            e.clear_clipboard(package)

        def push(self, payload: dict[str, object]) -> None:
            _android_push(e, package, payload)

        def clear_keychain(self) -> None:
            raise _unsupported("clearKeychain")

        def home(self) -> None:
            send_home()

        def foreground(self) -> None:
            bring_forward()

        def override_status_bar(self, **kwargs: str | int) -> None:
            _require_showable_status_bar(kwargs)
            pinned.update(kwargs)
            _android_override_status_bar(e, kwargs, pinned)

        def clear_status_bar(self) -> None:
            pinned.clear()
            e.clear_status_bar()

    return _Control()


class _AndroidLocation:
    """`setLocation`'s route on Android, probed at the first call and kept for the lease (BE-0481)."""

    def __init__(
        self, e: adb.Env, package: str, record: Callable[[float, float], None] | None
    ) -> None:
        self._e = e
        self._package = package
        self._record = record
        # The target does not change kind within a lease, so the probe's answer is read once.
        self._console: bool | None = None

    def __call__(self, lat: float, lon: float) -> None:
        if self._console is None:
            self._console = self._e.has_emulator_console()
        if self._console:
            self._e.set_location(lat, lon)
            return
        if self._record is not None:
            self._record(lat, lon)
        self._e.set_mock_location(self._package, lat, lon)


class _AndroidOrientation:
    """`setOrientation` on Android: pin `user_rotation`, then read the window manager (BE-0585).

    The read-back is the applied rotation, not the requested one, so an app locked to another
    orientation keeps the device short of the target and the step fails.
    """

    def __init__(self, e: adb.Env, on_rotate: Callable[[], None] | None) -> None:
        self._e = e
        self._on_rotate = on_rotate
        # The display's natural orientation does not change within a lease.
        self._natural_landscape: bool | None = None

    def set(self, orientation: str) -> None:
        if self._natural_landscape is None:
            self._natural_landscape = self._e.display_rotation().natural_landscape
        self._e.lock_rotation(
            adb.rotation_for(orientation, natural_landscape=self._natural_landscape)
        )
        self._turned()

    def get(self) -> base.OrientationReading:
        display = self._e.display_rotation()
        self._natural_landscape = display.natural_landscape
        # Told on every read too: the rotation can still be running when an earlier read returns.
        self._turned()
        return base.OrientationReading(
            display.orientation, float(display.app[0]), float(display.app[1])
        )

    def _turned(self) -> None:
        if self._on_rotate is not None:
            self._on_rotate()


def _require_showable_status_bar(fields: dict[str, str | int]) -> None:
    """The backstop to the Android preflight check (BE-0478).

    `am broadcast` reports success for a value System UI then ignores, so the step fails here rather
    than passing with the status bar unpinned.
    """
    if problems := adb.status_bar_problems(fields):
        raise base.UnsupportedAction(f"overrideStatusBar: {'; '.join(problems)}")


def _android_override_status_bar(
    e: adb.Env, fields: dict[str, str | int], pinned: dict[str, str | int]
) -> None:
    """Enter the demo mode, then enter it again if the first entry doubled the Wi-Fi icon.

    System UI draws a second Wi-Fi icon when it registers the real one during the demo mode (see
    `adb.wifi_icon_unregistered`, issue #2555). Leaving the demo mode drops both, and the icon stays
    registered, so a second entry draws one. Leaving also drops what earlier steps pinned, so the
    second entry sends all of *pinned*, not this step's *fields* alone.
    """
    may_double = "wifi_bars" in fields and e.wifi_icon_unregistered()
    e.override_status_bar(**fields)
    if not may_double:
        return
    for _ in base.deadline_ticks(_WIFI_ICON_TIMEOUT, _WIFI_ICON_POLL, _WIFI_ICON_POLL_MAX):
        if not e.wifi_icon_unregistered():
            e.clear_status_bar()
            e.override_status_bar(**pinned)
            return
    _logger.warning(
        "overrideStatusBar: System UI registered no Wi-Fi icon within %gs, so the demo mode was "
        "not re-entered; a registration after this would draw the icon twice",
        _WIFI_ICON_TIMEOUT,
    )


def _android_foreground(foreground: Callable[[], None] | None) -> Callable[[], None]:
    """The Android control's `foreground`: the environment's own, else an `UnsupportedAction`."""
    if foreground is not None:
        return foreground

    def unsupported() -> None:
        raise base.UnsupportedAction(
            "foreground is not supported on Android without its environment"
        )

    return unsupported
