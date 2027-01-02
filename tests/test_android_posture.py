"""`setPosture` on a foldable Android emulator (BE-0584).

Reply parsing, the settle condition, the restore at a lease's end, cache invalidation, and the choice
of display to capture, all over an injected `adb` runner with no emulator.
"""

from __future__ import annotations

import importlib
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from bajutsu.common.backend_cli import adb
from bajutsu.common.capability import version_floors
from bajutsu.common.config import AndroidConfig, Effective
from bajutsu.common.drivers import base
from bajutsu.common.drivers.adb import AdbDriver
from bajutsu.common.orchestrator.types import DeviceControl
from bajutsu.common.platform_lifecycle import AndroidEnvironment
from bajutsu.common.platform_lifecycle.device_control import android_device_control
from bajutsu.common.scenario import Redact

_SERIAL = "emulator-5554"


def _state_dump(name: str, *, pending: bool = False) -> str:
    wanted = "Optional[DeviceState{identifier=0, name='CLOSED'}]" if pending else "Optional.empty"
    return (
        f"  mCommittedState=Optional[DeviceState{{identifier=2, name='{name}', app_accessible=true}}]\n"
        f"  mPendingState={wanted}\n"
    )


class _Emulator:
    """An `adb` runner holding a hinge angle, a fold state, and one system setting."""

    def __init__(
        self,
        *,
        angle: float = 180,
        console: bool = True,
        hinge: bool = True,
        behavior: str = "null",
        states: list[str] | None = None,
        rotation: int = 3,
        applied: int | None = None,
        recording: bool = False,
    ) -> None:
        self.angle = angle
        self.console = console
        self.hinge = hinge
        self.behavior = behavior
        self.states = states
        self.rotation = rotation
        # An app that locks its orientation holds the screen off the requested rotation.
        self.applied = applied
        self.recording = recording
        self.calls: list[str] = []

    def _window(self) -> str:
        # Folded, the outer screen is naturally portrait; opened, the inner one is landscape.
        folded = self.angle <= 30
        natural = (1080, 2092) if folded else (2208, 1840)
        applied = self.rotation if self.applied is None else self.applied
        w, h = natural[::-1] if applied % 2 else natural
        return (
            f"  init={natural[0]}x{natural[1]} 420dpi cur={w}x{h} app={w}x{h}\n"
            f"    mCurrentRotation=ROTATION_{applied * 90}\n"
            f"    mUserRotation=ROTATION_{self.rotation * 90}\n"
        )

    def _setting(self, cmd: str, value: str) -> str:
        if cmd.startswith("shell settings get"):
            return self.behavior + "\n"
        if "user_rotation" in cmd:
            self.rotation = int(value)
        elif adb.FOLD_LOCK_KEY in cmd:
            self.behavior = "null" if " delete " in cmd else value
        return ""

    def __call__(self, argv: list[str]) -> str:
        cmd = " ".join(argv[3:])
        self.calls.append(cmd)
        if cmd.startswith("shell dumpsys window"):
            return self._window()
        if cmd.startswith("shell settings"):
            return self._setting(cmd, argv[-1])
        if cmd.startswith("shell getprop"):
            return "1\n" if self.console else "\n"
        if cmd.startswith("emu sensor"):
            if not self.hinge:
                return "KO: 'hinge-angle0' sensor is disabled.\r\n"
            if " set " in cmd:
                self.angle = float(argv[-1])
                return "OK\r\n"
            return f"hinge-angle0 = {self.angle:g}\r\nOK\r\n"
        if cmd == "shell dumpsys device_state":
            if self.states:
                return _state_dump(self.states.pop(0))
            return _state_dump(sorted(adb.posture_states(self.angle))[0])
        if cmd.startswith("shell pgrep"):
            return "4242\n" if self.recording else ""
        return ""


def _control(
    emulator: _Emulator,
    *,
    posed: list[int] | None = None,
    restores: list[Callable[[], None]] | None = None,
) -> DeviceControl:
    return android_device_control(
        _SERIAL,
        "com.demo",
        emulator,
        on_posed=None if posed is None else lambda: posed.append(1),
        record_posture_restore=None if restores is None else restores.append,
    )


def test_the_console_reply_parses_to_the_angle() -> None:
    assert adb.parse_hinge_angle("hinge-angle0 = 128.7\r\nOK\r\n") == 128.7


@pytest.mark.parametrize(
    ("reply", "message"),
    [("KO: 'hinge-angle0' sensor is disabled.\r\n", "refused"), ("OK\r\n", "no hinge angle")],
)
def test_a_reply_without_an_angle_is_an_error(reply: str, message: str) -> None:
    with pytest.raises(adb.DeviceError, match=message):
        adb.parse_hinge_angle(reply)


def test_the_device_state_dump_parses_name_and_pending() -> None:
    assert adb.parse_device_state(_state_dump("OPENED")) == ("OPENED", False)
    assert adb.parse_device_state(_state_dump("OPENED", pending=True)) == ("OPENED", True)
    with pytest.raises(adb.DeviceError):
        adb.parse_device_state("DEVICE STATE MANAGER")


@pytest.mark.parametrize(
    ("angle", "states"),
    [
        (0, {"CLOSED"}),
        (30, {"CLOSED"}),
        (30.5, {"HALF_OPENED"}),
        (128, {"HALF_OPENED"}),
        (150, {"HALF_OPENED", "OPENED"}),
        (151, {"OPENED"}),
        (180, {"OPENED"}),
    ],
)
def test_the_expected_state_follows_the_measured_boundaries(angle: float, states: set[str]) -> None:
    assert adb.posture_states(angle) == states


def test_a_pose_waits_for_the_guest_then_wakes_it_once() -> None:
    emulator = _Emulator(states=["OPENED", "CLOSED", "CLOSED"])
    posed: list[int] = []
    control = _control(emulator, posed=posed)
    control.set_posture(0)
    assert control.get_posture() == 0
    assert control.posture_pending(0) == "the device state is OPENED"
    assert control.posture_pending(0) == "the screen has not taken the previous orientation"
    assert control.posture_pending(0) is None
    assert emulator.calls.count("shell wm dismiss-keyguard") == 1
    assert len(posed) == 2


def test_a_fold_keeps_the_orientation_on_the_other_screen() -> None:
    # Portrait on the naturally landscape inner screen is a quarter turn back; on the outer, none.
    emulator = _Emulator(rotation=3)
    control = _control(emulator)
    control.set_posture(0)
    assert control.posture_pending(0) == "the screen has not taken the previous orientation"
    assert control.posture_pending(0) is None
    assert emulator.rotation == 0


def test_a_fold_keeps_the_requested_rotation_not_the_apps() -> None:
    # The lease holds portrait while a landscape-locked app draws the screen unrotated.
    emulator = _Emulator(rotation=3, applied=0)
    control = _control(emulator)
    control.set_posture(0)
    control.posture_pending(0)
    assert control.posture_pending(0) is None
    assert emulator.rotation == 0


def test_a_dump_naming_no_display_keeps_the_last_lit_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    captured: list[list[str]] = []
    monkeypatch.setattr(
        adb.Env, "_run_capture", staticmethod(lambda cmd, path: captured.append(cmd))
    )
    dumps = [_TWO, ""]
    driver = AdbDriver(_SERIAL, run=lambda argv: dumps.pop(0))
    for name in "ab":
        driver.screenshot(str(tmp_path / f"{name}.png"))
    assert [cmd[-1] for cmd in captured] == ["22", "22"]


def test_a_pending_change_is_not_applied_yet() -> None:
    def run(argv: list[str]) -> str:
        return _state_dump("CLOSED", pending=True)

    control = android_device_control(_SERIAL, "com.demo", run)
    assert control.posture_pending(0) == "the device state is CLOSED and changing"


def test_the_first_pose_saves_what_the_lease_end_restores() -> None:
    emulator = _Emulator(angle=180)
    restores: list[Callable[[], None]] = []
    control = _control(emulator, restores=restores)
    control.set_posture(90)
    control.set_posture(0)
    assert emulator.behavior == adb.FOLD_LOCK_STAY_AWAKE
    assert len(restores) == 1
    restores[0]()
    assert emulator.angle == 180
    assert emulator.behavior == "null"


def test_a_stored_fold_lock_setting_is_put_back() -> None:
    emulator = _Emulator(behavior="sleep_on_fold_key")
    restores: list[Callable[[], None]] = []
    _control(emulator, restores=restores).set_posture(0)
    restores[0]()
    assert emulator.behavior == "sleep_on_fold_key"


def test_a_failed_restore_only_warns(caplog: pytest.LogCaptureFixture) -> None:
    emulator = _Emulator()
    restores: list[Callable[[], None]] = []
    _control(emulator, restores=restores).set_posture(0)
    emulator.hinge = False
    restores[0]()
    assert "could not restore the hinge angle" in caplog.text


@pytest.mark.parametrize(
    ("emulator", "message"),
    [(_Emulator(console=False), "console"), (_Emulator(hinge=False), "sensor is disabled")],
)
def test_a_target_that_cannot_pose_is_unsupported(emulator: _Emulator, message: str) -> None:
    with pytest.raises(base.UnsupportedAction, match=message):
        _control(emulator).set_posture(90)
    assert not any("settings put" in c for c in emulator.calls)


def test_a_failing_adb_call_fails_the_step() -> None:
    def run(argv: list[str]) -> str:
        raise subprocess.CalledProcessError(1, argv, stderr="device offline")

    with pytest.raises(base.UnsupportedAction, match="setPosture"):
        android_device_control(_SERIAL, "com.demo", run).set_posture(0)


def test_a_pose_during_a_recording_warns(caplog: pytest.LogCaptureFixture) -> None:
    control = _control(_Emulator(recording=True))
    control.follow_display()
    assert "recording" not in caplog.text
    control.set_posture(0)
    control.follow_display()
    assert "does not follow a fold" in caplog.text


def _failing_on(emulator: _Emulator, fragment: str) -> Callable[[list[str]], str]:
    def run(argv: list[str]) -> str:
        if fragment in " ".join(argv):
            raise subprocess.CalledProcessError(1, argv, stderr="boom")
        return emulator(argv)

    return run


def test_a_fold_lock_write_that_fails_only_warns(caplog: pytest.LogCaptureFixture) -> None:
    emulator = _Emulator()
    run = _failing_on(emulator, "settings put system fold_lock")
    android_device_control(_SERIAL, "com.demo", run).set_posture(0)
    assert emulator.angle == 0
    assert "could not change the fold lock setting" in caplog.text


def test_an_unreadable_recording_check_stays_quiet() -> None:
    control = android_device_control(_SERIAL, "com.demo", _failing_on(_Emulator(), "pgrep"))
    control.set_posture(0)
    control.follow_display()


def test_a_restore_the_guest_never_applies_warns(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    emulator = _Emulator()
    restores: list[Callable[[], None]] = []
    _control(emulator, restores=restores).set_posture(0)
    emulator.states = ["CLOSED"] * 100
    # The package re-exports a `device_control` function under the module's name.
    module = importlib.import_module("bajutsu.common.platform_lifecycle.device_control")
    monkeypatch.setattr(module, "_POSTURE_RESTORE_TIMEOUT_S", 0.01)
    restores[0]()
    assert "did not return to its starting posture" in caplog.text


def test_an_unlistable_display_falls_back_to_the_default_capture(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    captured: list[list[str]] = []
    monkeypatch.setattr(
        adb.Env, "_run_capture", staticmethod(lambda cmd, path: captured.append(cmd))
    )
    AdbDriver(_SERIAL, run=_failing_on(_Emulator(), "dumpsys display")).screenshot(
        str(tmp_path / "a.png")
    )
    assert captured == [adb.screencap_cmd(_SERIAL)]


def test_the_environment_restores_at_teardown_and_drops_cached_geometry() -> None:
    emulator = _Emulator()
    env = AndroidEnvironment("adb", _SERIAL, adb_run=emulator)
    eff = Effective(
        target="demo",
        platform_config=AndroidConfig(package="com.demo"),
        backend=["android"],
        locale="en_US",
        launch_env={},
        launch_args=[],
        id_namespaces=[],
        capture=[],
        redact=Redact(),
    )
    driver = AdbDriver(_SERIAL, run=emulator)
    env._drivers["com.demo"] = driver
    control = env.controller(eff)
    assert control is not None
    driver._screen, driver._display_scale = (100.0, 200.0), 2.0
    control.set_posture(0)
    assert driver._screen is None and driver._display_scale is None
    # A later control of the same lease must not overwrite the starting posture with a posed one.
    later = env.controller(eff)
    assert later is not None
    later.set_posture(90)
    env.teardown(driver, eff)
    assert emulator.angle == 180


_TWO = (
    '  DisplayDeviceInfo{"Built-in Screen": uniqueId="local:11", 2208 x 1840, state OFF, committedState OFF}\n'
    '  DisplayDeviceInfo{"Built-in Screen": uniqueId="local:22", 1080 x 2092, state ON, committedState ON}\n'
)
_ONE = '  DisplayDeviceInfo{"Built-in Screen": uniqueId="local:11", 1768 x 2208, state ON, committedState ON}\n'


@pytest.mark.parametrize(("dump", "expected"), [(_TWO, ["-d", "22"]), (_ONE, [])])
def test_the_screenshot_names_the_lit_display_only_when_there_are_several(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, dump: str, expected: list[str]
) -> None:
    captured: list[list[str]] = []
    monkeypatch.setattr(
        adb.Env, "_run_capture", staticmethod(lambda cmd, path: captured.append(cmd))
    )
    calls: list[list[str]] = []

    def run(argv: list[str]) -> str:
        calls.append(argv)
        return dump

    driver = AdbDriver(_SERIAL, run=run)
    driver.screenshot(str(tmp_path / "a.png"))
    driver.screenshot(str(tmp_path / "b.png"))
    assert captured[0] == adb.screencap_cmd(_SERIAL) + expected
    # A single display is asked about once; two are asked each time, since the lit one moves.
    assert len(calls) == (2 if expected else 1)


def test_a_two_display_device_always_names_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    captured: list[list[str]] = []
    monkeypatch.setattr(
        adb.Env, "_run_capture", staticmethod(lambda cmd, path: captured.append(cmd))
    )
    dark = _TWO.replace("state ON", "state OFF")
    dumps = [dark, _TWO, dark]
    driver = AdbDriver(_SERIAL, run=lambda argv: dumps.pop(0))
    for name in "abc":
        driver.screenshot(str(tmp_path / f"{name}.png"))
    assert [cmd[-1] for cmd in captured] == ["11", "22", "22"]


def test_posture_needs_the_api_level_of_device_state() -> None:
    floor = version_floors.FLOORS[base.Capability.DC_POSTURE][version_floors.Axis.ANDROID_API]
    assert floor.major == 31
