"""adb subprocesses run under a per-subcommand deadline and raise `DeviceTimeout` (the BE-0363 peer)."""

from __future__ import annotations

import subprocess
import threading
from typing import Any

import pytest

from bajutsu.common.backend_cli import adb
from bajutsu.common.devices import errors as device_errors


def _capture(monkeypatch: pytest.MonkeyPatch, seen: list[dict[str, Any]]) -> None:
    def fake(args: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        seen.append({"args": args, **kw})
        return subprocess.CompletedProcess(args, 0, stdout="ok", stderr="")

    monkeypatch.setattr(subprocess, "run", fake)


def test_default_commands_carry_the_short_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, Any]] = []
    _capture(monkeypatch, seen)
    assert adb.real_run(["adb", "-s", "emulator-5554", "shell", "wm", "size"]) == "ok"
    assert seen[0]["timeout"] == adb.ADB_TIMEOUT_S


@pytest.mark.parametrize("sub", ["install", "wait-for-device", "push", "pull"])
def test_blocking_subcommands_get_the_long_deadline(
    monkeypatch: pytest.MonkeyPatch, sub: str
) -> None:
    seen: list[dict[str, Any]] = []
    _capture(monkeypatch, seen)
    adb.real_run(["adb", "-s", "emulator-5554", sub])
    assert seen[0]["timeout"] > adb.ADB_TIMEOUT_S


def test_timeout_raises_device_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    def hang(args: list[str], **kw: Any) -> Any:
        raise subprocess.TimeoutExpired(args, kw["timeout"])

    monkeypatch.setattr(subprocess, "run", hang)
    with pytest.raises(adb.DeviceTimeout) as ei:
        adb.real_run(["adb", "-s", "emulator-5554", "shell", "input", "tap", "1", "1"])
    assert isinstance(ei.value, adb.DeviceError)
    assert isinstance(ei.value, device_errors.DeviceTimeout)
    assert "timed out" in str(ei.value)


def test_screenshot_capture_is_bounded(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    seen: list[dict[str, Any]] = []

    def fake(args: list[str], **kw: Any) -> subprocess.CompletedProcess[bytes]:
        seen.append(kw)
        return subprocess.CompletedProcess(args, 0, stdout=b"png", stderr=b"")

    monkeypatch.setattr(subprocess, "run", fake)
    out = tmp_path / "s.png"
    adb.Env._run_capture(["adb", "-s", "emulator-5554", "exec-out", "screencap", "-p"], str(out))
    assert out.read_bytes() == b"png"
    assert seen[0]["timeout"] == adb.ADB_TIMEOUT_S


def test_text_entry_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    from bajutsu.common.drivers.adb.adb_driver import AdbDriver

    seen: list[dict[str, Any]] = []
    _capture(monkeypatch, seen)
    AdbDriver._run_text(["adb", "-s", "emulator-5554", "shell"], "input text x")
    assert seen[0]["timeout"] == adb.ADB_TIMEOUT_S


def test_background_screenshot_join_does_not_block_forever(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from bajutsu.common.drivers.adb.adb_driver import AdbDriver

    release = threading.Event()
    drv = AdbDriver.__new__(AdbDriver)
    monkeypatch.setattr(AdbDriver, "screenshot", lambda self, path: release.wait(5))
    monkeypatch.setattr(adb, "ADB_TIMEOUT_S", -4.9)
    try:
        join = drv.screenshot_in_background("x.png")
        with pytest.raises(adb.DeviceTimeout):
            join()
    finally:
        release.set()


def test_await_front_surfaces_device_timeout_not_element_not_found() -> None:
    from bajutsu.common.drivers.adb.adb_driver import AdbDriver

    def wedged(args: list[str]) -> str:
        raise adb.DeviceTimeout("wedged")

    drv = AdbDriver.__new__(AdbDriver)
    drv.serial = "emulator-5554"
    drv._run = wedged
    with pytest.raises(adb.DeviceTimeout):
        drv._await_front("com.example.app")


def test_posture_errors_lets_device_timeout_through() -> None:
    from bajutsu.common.platform_lifecycle.device_control import _posture_errors

    with pytest.raises(adb.DeviceTimeout), _posture_errors():
        raise adb.DeviceTimeout("wedged")


def _wedged_driver() -> Any:
    from bajutsu.common.drivers.adb.adb_driver import AdbDriver

    def wedged(args: list[str]) -> str:
        raise adb.DeviceTimeout("wedged")

    drv = AdbDriver.__new__(AdbDriver)
    drv.serial = "emulator-5554"
    drv._run = wedged
    drv._multi_display = None
    return drv


def test_driver_rotation_and_display_reads_let_device_timeout_through() -> None:
    drv = _wedged_driver()
    with pytest.raises(adb.DeviceTimeout):
        drv._read_rotation()
    with pytest.raises(adb.DeviceTimeout):
        drv._capture_display()


def test_android_environment_lets_device_timeout_through(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from bajutsu.common.platform_lifecycle.environments.android.android_environment import (
        AndroidEnvironment,
    )

    class WedgedEnv:
        def display_rotation(self) -> Any:
            raise adb.DeviceTimeout("wedged")

        def home(self) -> None:
            raise adb.DeviceTimeout("wedged")

    env = AndroidEnvironment.__new__(AndroidEnvironment)
    env._natural_landscape = None
    monkeypatch.setattr(AndroidEnvironment, "_can_rotate", lambda self, eff: True)
    with pytest.raises(adb.DeviceTimeout):
        env._reset_orientation(WedgedEnv(), None)  # type: ignore[arg-type]

    env._serial = "emulator-5554"
    env._run = lambda args: ""
    monkeypatch.setattr(adb, "Env", lambda *a, **k: WedgedEnv())
    monkeypatch.setattr(
        "bajutsu.common.platform_lifecycle.environments.android.android_environment.require_android",
        lambda eff: type("A", (), {"package": "com.example"})(),
    )
    with pytest.raises(adb.DeviceTimeout):
        env._background(None)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "args",
    [
        ["adb", "-d", "install", "a.apk"],
        ["adb", "-e", "install", "a.apk"],
        ["adb", "-t", "3", "install", "a.apk"],
        ["adb", "-d", "-s", "emulator-5554", "install", "a.apk"],
    ],
)
def test_global_options_do_not_hide_the_subcommand(args: list[str]) -> None:
    assert adb._functions.timeout_for(args) == adb._functions.ADB_BLOCKING_TIMEOUT_S


def test_an_argv_with_only_global_options_names_no_subcommand() -> None:
    assert adb._functions._subcommand_of(["adb", "-d"]) == ""
    assert adb._functions.timeout_for(["adb", "-s", "emulator-5554"]) == adb.ADB_TIMEOUT_S
