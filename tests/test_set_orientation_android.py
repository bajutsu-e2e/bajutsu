"""`setOrientation` on Android (BE-0585): the rotation numbers, the control, the viewport, the reset."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from _adb_fakes import FIXTURE, GETEVENT_LP

from bajutsu.codegen.uiautomator import _emit_step
from bajutsu.common import backends
from bajutsu.common.backend_cli import adb
from bajutsu.common.config import AndroidConfig, Effective, ResolvedPreconditions
from bajutsu.common.drivers import base
from bajutsu.common.drivers.adb import AdbDriver
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.orchestrator import run_scenario
from bajutsu.common.platform_lifecycle import AndroidEnvironment
from bajutsu.common.platform_lifecycle.device_control import android_device_control
from bajutsu.common.scenario import Redact, Scenario, Step


def _dump(
    *,
    natural: tuple[int, int] = (1080, 2424),
    rotation: int = 0,
    user_rotation: int | None = None,
    app: tuple[int, int] | None = None,
) -> str:
    """A `dumpsys window displays` excerpt, shaped as API 35 prints it."""
    w, h = natural
    cur = (h, w) if rotation % 2 else (w, h)
    aw, ah = app or cur
    user = rotation if user_rotation is None else user_rotation
    return (
        "WINDOW MANAGER DISPLAY CONTENTS (dumpsys window displays)\n"
        "  Display: mDisplayId=0 rootTasks=1\n"
        f"    init={w}x{h} 420dpi mMinSizeOfResizeableTaskDp=220 cur={cur[0]}x{cur[1]} "
        f"app={aw}x{ah} rng=1080x1080-2424x2424\n"
        f"    mRotation={rotation} mDeferredRotationPauseCount=0\n"
        f"      mCurrentRotation=ROTATION_{rotation * 90}\n"
        f"    mUserRotationMode=USER_ROTATION_LOCKED mUserRotation=ROTATION_{user * 90} "
        "mCameraRotationMode=0\n"
    )


_PHONE = [
    ("portrait", 0),
    ("landscapeLeft", 1),
    ("portraitUpsideDown", 2),
    ("landscapeRight", 3),
]
_TABLET = [
    ("portrait", 3),
    ("landscapeLeft", 0),
    ("portraitUpsideDown", 1),
    ("landscapeRight", 2),
]


@pytest.mark.parametrize(
    ("natural_landscape", "orientation", "rotation"),
    [(False, o, r) for o, r in _PHONE] + [(True, o, r) for o, r in _TABLET],
)
def test_each_value_maps_to_a_rotation_and_back(
    natural_landscape: bool, orientation: str, rotation: int
) -> None:
    assert adb.rotation_for(orientation, natural_landscape=natural_landscape) == rotation
    assert adb.orientation_for(rotation, natural_landscape=natural_landscape) == orientation


def test_the_lock_turns_off_auto_rotation_before_it_pins_the_rotation() -> None:
    assert adb.lock_rotation_cmds("S", 3) == [
        ["adb", "-s", "S", "shell", "settings", "put", "system", "accelerometer_rotation", "0"],
        ["adb", "-s", "S", "shell", "settings", "put", "system", "user_rotation", "3"],
    ]


def test_the_dump_reads_the_natural_size_the_app_area_and_both_rotations() -> None:
    display = adb.parse_display_rotation(_dump(rotation=1, user_rotation=3, app=(2424, 1036)))
    assert display == adb.DisplayRotation(
        natural=(1080, 2424), app=(2424, 1036), rotation=1, user_rotation=3
    )
    assert display.orientation == "landscapeLeft"
    assert not display.natural_landscape


def test_a_dump_without_the_fields_fails_by_name() -> None:
    with pytest.raises(adb.DeviceError, match="mCurrentRotation"):
        adb.parse_display_rotation("Physical size: 1080x2424\n")


class _Device:
    """An adb `run` holding one display: `user_rotation` turns it unless *locked* holds it."""

    def __init__(self, *, natural: tuple[int, int] = (1080, 2424), locked: int | None = None):
        self.natural = natural
        self.locked = locked
        self.user_rotation = 0
        self.calls: list[list[str]] = []

    def __call__(self, args: list[str]) -> str:
        self.calls.append(args)
        if args[-2:] == ["window", "displays"]:
            applied = self.user_rotation if self.locked is None else self.locked
            return _dump(natural=self.natural, rotation=applied, user_rotation=self.user_rotation)
        if args[-2] == "user_rotation":
            self.user_rotation = int(args[-1])
        if args[-1] == "size":
            return f"Physical size: {self.natural[0]}x{self.natural[1]}\n"
        return ""


def test_the_control_pins_the_rotation_and_reads_the_app_area_back() -> None:
    device = _Device()
    told: list[str] = []
    control = android_device_control("S", "com.demo", device, on_rotate=lambda: told.append("x"))
    control.set_orientation("landscapeRight")
    assert device.user_rotation == 3
    assert control.get_orientation() == base.OrientationReading("landscapeRight", 2424.0, 1080.0)
    assert told == ["x", "x"]


def test_the_control_counts_from_a_landscape_natural_display() -> None:
    device = _Device(natural=(2560, 1600))
    control = android_device_control("S", "com.demo", device)
    control.set_orientation("portrait")
    assert device.user_rotation == 3
    assert control.get_orientation().orientation == "portrait"


_ROTATE = Scenario(name="s", steps=[Step(setOrientation="landscapeLeft")])


def test_the_step_settles_once_the_display_turns() -> None:
    control = android_device_control("S", "com.demo", _Device())
    assert run_scenario(FakeDriver([]), _ROTATE, control=control).ok


def test_an_app_locked_to_portrait_holds_the_display_and_fails_the_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from bajutsu.common.orchestrator.waits import orientation_settle

    monkeypatch.setattr(orientation_settle, "ORIENTATION_SETTLE_TIMEOUT_S", 0.0)
    control = android_device_control("S", "com.demo", _Device(locked=0))
    result = run_scenario(FakeDriver([]), _ROTATE, control=control)
    assert not result.ok
    assert "device never reached it" in str(result)


@pytest.mark.parametrize(("rotation", "viewport"), [(0, (1080, 2424)), (1, (2424, 1080))])
def test_the_viewport_follows_the_applied_rotation(
    rotation: int, viewport: tuple[int, int]
) -> None:
    device = _Device(locked=rotation)
    assert AdbDriver("S", run=device).viewport() == viewport


def test_forgetting_the_viewport_reads_the_rotated_size() -> None:
    device = _Device()
    driver = AdbDriver("S", run=device)
    assert driver.viewport() == (1080, 2424)
    device.user_rotation = 1
    assert driver.viewport() == (1080, 2424)  # cached until told
    driver.forget_viewport()
    assert driver.viewport() == (2424, 1080)


def _eff(device_kind: str) -> Effective:
    return Effective(
        target="t",
        platform_config=AndroidConfig(package="com.demo", device_kind=device_kind),
        backend=["android"],
        locale="en_US",
        launch_env={},
        launch_args=[],
        id_namespaces=[],
        capture=[],
        redact=Redact(),
    )


class _LaunchingDevice(_Device):
    """Also answers what `start` asks before and during the launch."""

    def __init__(self, *, emulator: bool = True, **kwargs: object) -> None:
        super().__init__(**kwargs)  # type: ignore[arg-type]
        self.emulator = emulator

    def __call__(self, args: list[str]) -> str:
        if "sys.boot_completed" in args:
            return "1\n"
        if "ro.kernel.qemu" in args or "ro.boot.qemu" in args:
            return "1\n" if self.emulator else "\n"
        if "resolve-activity" in args:
            return "com.demo/.Main\n"
        return super().__call__(args)


def _joined(device: _Device) -> list[str]:
    return [" ".join(c) for c in device.calls]


def test_an_emulator_scenario_starts_in_portrait_before_its_app_launches() -> None:
    device = _LaunchingDevice()
    device.user_rotation = 1
    AndroidEnvironment("adb", "emulator-5554", adb_run=device).start(
        _eff("emulator"), ResolvedPreconditions()
    )
    joined = _joined(device)
    lock = joined.index("adb -s emulator-5554 shell settings put system user_rotation 0")
    launch = next(i for i, j in enumerate(joined) if "am start -W -n" in j)
    assert joined[lock - 1].endswith("accelerometer_rotation 0")
    assert lock < launch
    assert device.user_rotation == 0


def test_the_reset_ignores_an_app_that_holds_the_display() -> None:
    # The launcher in front may lock the display, so the reset reads the requested rotation.
    device = _LaunchingDevice(locked=1)
    AndroidEnvironment("adb", "emulator-5554", adb_run=device).start(
        _eff("emulator"), ResolvedPreconditions()
    )
    assert device.user_rotation == 0


def test_a_physical_device_keeps_its_rotation() -> None:
    device = _LaunchingDevice(emulator=False)
    AndroidEnvironment("adb", "S", adb_run=device).start(_eff("device"), ResolvedPreconditions())
    assert not any("user_rotation" in j for j in _joined(device))


class _StuckDevice(_LaunchingDevice):
    def __call__(self, args: list[str]) -> str:
        if args[-2:] == ["user_rotation", "0"]:
            self.calls.append(args)
            return ""
        return super().__call__(args)


class _LaggingDevice(_LaunchingDevice):
    """The window manager picks up `user_rotation` one dump after the setting is written."""

    def __init__(self) -> None:
        super().__init__()
        self.pending: int | None = None

    def __call__(self, args: list[str]) -> str:
        if args[-2:] == ["window", "displays"] and self.pending is not None:
            out = _dump(rotation=self.user_rotation)
            self.user_rotation, self.pending = self.pending, None
            self.calls.append(args)
            return out
        if len(args) > 1 and args[-2] == "user_rotation":
            self.calls.append(args)
            self.pending = int(args[-1])
            return ""
        return super().__call__(args)


def test_the_reset_waits_for_the_window_manager_to_take_the_rotation() -> None:
    device = _LaggingDevice()
    device.user_rotation = 1
    AndroidEnvironment("adb", "emulator-5554", adb_run=device).start(
        _eff("emulator"), ResolvedPreconditions()
    )
    assert device.user_rotation == 0


def test_a_device_that_refuses_the_rotation_fails_the_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from bajutsu.common.platform_lifecycle.environments.android import android_environment

    monkeypatch.setattr(android_environment, "_ROTATION_RESET_TIMEOUT_S", 0.0)
    device = _StuckDevice()
    device.user_rotation = 1
    with pytest.raises(adb.DeviceError, match="portrait"):
        AndroidEnvironment("adb", "emulator-5554", adb_run=device).start(
            _eff("emulator"), ResolvedPreconditions()
        )


def test_an_unreadable_dump_skips_the_reset() -> None:
    def run(args: list[str]) -> str:
        if "sys.boot_completed" in args or "ro.kernel.qemu" in args:
            return "1\n"
        if "resolve-activity" in args:
            return "com.demo/.Main\n"
        return ""

    calls: list[list[str]] = []

    def recording(args: list[str]) -> str:
        calls.append(args)
        return run(args)

    AndroidEnvironment("adb", "emulator-5554", adb_run=recording).start(
        _eff("emulator"), ResolvedPreconditions()
    )
    assert not any("user_rotation" in " ".join(c) for c in calls)


def test_a_rotation_drops_the_drivers_cached_screen_size() -> None:
    device = _LaunchingDevice()
    env = AndroidEnvironment("adb", "emulator-5554", adb_run=device)
    eff = _eff("emulator")
    driver = env.start(eff, ResolvedPreconditions())
    assert isinstance(driver, AdbDriver)
    driver._screen = (1080.0, 2424.0)
    control = env.controller(eff)
    assert control is not None
    control.set_orientation("landscapeLeft")
    assert driver._screen is None


@pytest.mark.parametrize(("kind", "advertised"), [("emulator", True), ("device", False)])
def test_a_run_advertises_it_on_an_emulator_alone(kind: str, advertised: bool) -> None:
    caps = backends.capabilities_for_run("adb", _eff(kind))
    assert (base.Capability.DC_ORIENTATION in caps) is advertised


@pytest.mark.parametrize(
    ("value", "constant"),
    [
        ("portrait", "ROTATION_FREEZE_0"),
        ("landscapeLeft", "ROTATION_FREEZE_90"),
        ("portraitUpsideDown", "ROTATION_FREEZE_180"),
        ("landscapeRight", "ROTATION_FREEZE_270"),
    ],
)
def test_the_uiautomator_output_freezes_the_matching_rotation(value: str, constant: str) -> None:
    step = Step.model_validate({"setOrientation": value})
    assert _emit_step(step) == [f"uiAutomation().setRotation(android.app.UiAutomation.{constant})"]


def _rooted_run(calls: list[list[str]], rotation: int) -> Callable[[list[str]], str]:
    """A rooted device with a touchscreen node and no resident channel, at *rotation*."""

    def run(args: list[str]) -> str:
        if "dump" in args:
            return FIXTURE
        if args[-2:] == ["id", "-u"]:
            return "0\n"
        if "getevent" in args:
            return GETEVENT_LP
        if args[-2:] == ["window", "displays"]:
            return _dump(natural=(1080, 2400), rotation=rotation)
        if args[-1] == "size":
            return "Physical size: 1080x2400\n"
        calls.append(args)
        return ""

    return run


@pytest.mark.parametrize(("rotation", "raw"), [(0, True), (1, False)])
def test_a_rooted_double_tap_leaves_sendevent_off_rotation_0(rotation: int, raw: bool) -> None:
    calls: list[list[str]] = []
    AdbDriver("U", run=_rooted_run(calls, rotation)).double_tap({"id": "stable_refresh"})
    (cmd,) = calls
    assert ("sendevent" in " ".join(cmd)) is raw
    if not raw:
        assert "input tap" in " ".join(cmd)


def test_a_rooted_two_finger_gesture_fails_on_a_rotated_display() -> None:
    calls: list[list[str]] = []
    driver = AdbDriver("U", run=_rooted_run(calls, 1))
    with pytest.raises(base.UnsupportedAction, match="rotated or unreadable"):
        driver.pinch({"id": "stable_refresh"}, 2.0)
    assert not any("sendevent" in " ".join(c) for c in calls)


def test_a_rotation_reaches_a_driver_a_newer_build_displaced() -> None:
    env = AndroidEnvironment("adb", "emulator-5554", adb_run=_Device())
    displaced, current = AdbDriver("U", run=_Device()), AdbDriver("U", run=_Device())
    displaced._screen = current._screen = (1080.0, 2424.0)
    env._group_drivers = [displaced]
    env._drivers = {"com.demo": current}
    env._forget_viewports()
    assert displaced._screen is None
    assert current._screen is None


@pytest.mark.parametrize("gesture", ["double_tap", "pinch"])
def test_an_unreadable_rotation_keeps_raw_touches_off(gesture: str) -> None:
    calls: list[list[str]] = []
    rooted = _rooted_run(calls, 0)

    def run(args: list[str]) -> str:
        return "" if args[-2:] == ["window", "displays"] else rooted(args)

    driver = AdbDriver("U", run=run)
    if gesture == "double_tap":
        driver.double_tap({"id": "stable_refresh"})
        assert "input tap" in " ".join(calls[0])
    else:
        with pytest.raises(base.UnsupportedAction, match="unreadable"):
            driver.pinch({"id": "stable_refresh"}, 2.0)
    assert not any("sendevent" in " ".join(c) for c in calls)
