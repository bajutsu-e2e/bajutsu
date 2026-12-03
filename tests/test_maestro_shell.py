"""The `adb shell` side channel sends allowlisted commands and nothing that takes UI automation."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from bajutsu.common.backend_cli import adb
from bajutsu.common.drivers.maestro import readiness, shell
from bajutsu.common.drivers.maestro.errors import MaestroUnavailable

SERIAL = "emulator-5554"


class _Recorder:
    def __init__(self, replies: dict[str, str] | None = None) -> None:
        self.calls: list[list[str]] = []
        self._replies = replies or {}

    def __call__(self, argv: list[str]) -> str:
        self.calls.append(argv)
        line = " ".join(argv)
        return next((out for key, out in self._replies.items() if key in line), "")


def test_every_channel_method_passes_the_allowlist() -> None:
    run = _Recorder(
        {
            "resolve-activity": "com.p/.Main\n",
            "dumpsys activity": "  topResumedActivity=ActivityRecord{1 u0 com.p/.Main t1}\n",
            "am start -W --activity-single-top": "Status: ok\n",
        }
    )
    channel = shell.ShellChannel(SERIAL, run=run)
    channel.keyevents([66, 66])
    channel.keycombination([adb.KEYCODE_CTRL_LEFT, adb.KEYCODE_A])
    assert channel.view_intent("https://x?a=1&b=2", "com.p") is None
    assert channel.launcher_component("com.p") == "com.p/.Main"
    channel.launch("com.p/.Main")
    assert "com.p" in channel.resumed_packages()
    channel.display_size()
    channel.stop_maestro_driver()
    assert len(run.calls) == 8
    assert run.calls[-1] == ["adb", "-s", SERIAL, "shell", "am", "force-stop", "dev.mobile.maestro"]


@pytest.mark.parametrize(
    "argv",
    [
        adb.dump_cmd(SERIAL),
        ["adb", "-s", SERIAL, "shell", "uiautomator", "dump"],
        ["adb", "-s", SERIAL, "shell", "am", "instrument", "-w", "x"],
        ["adb", "-s", SERIAL, "shell", "am", "force-stop", adb.RESIDENT_SERVER_PACKAGE],
        ["adb", "-s", SERIAL, "shell", "input", "tap", "1", "2"],
        ["adb", "-s", SERIAL, "shell", "pm", "clear", "com.p"],
        ["adb", "-s", SERIAL, "install", "x.apk"],
        ["adb", "shell", "input", "keyevent", "4"],
        ["adb", "-s", SERIAL, "shell"],
        ["adb", "-s", SERIAL, "shell", "wm", "size", "1x1"],
        ["adb", "-s", SERIAL, "shell", "wm", "size", "reset"],
        ["adb", "-s", SERIAL, "shell", "am", "force-stop", "dev.mobile.maestro.other"],
    ],
)
def test_the_allowlist_refuses_everything_else(argv: list[str]) -> None:
    with pytest.raises(shell.ShellRefused):
        shell.check_shell(argv)


def test_the_channel_addresses_its_own_device_alone() -> None:
    run = _Recorder()
    with pytest.raises(shell.ShellRefused, match="not this channel"):
        shell.ShellChannel(SERIAL, run=run).run(adb.wm_size_cmd("emulator-5556"))
    assert run.calls == []


def test_a_refused_command_never_runs() -> None:
    run = _Recorder()
    with pytest.raises(shell.ShellRefused):
        shell.ShellChannel(SERIAL, run=run).run(adb.dump_cmd(SERIAL))
    assert run.calls == []


def test_the_screenshot_goes_through_screencap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: list[list[str]] = []
    monkeypatch.setattr(
        adb.Env, "_run_capture", staticmethod(lambda cmd, path: captured.append(cmd))
    )
    shell.ShellChannel(SERIAL, run=_Recorder()).screenshot(str(tmp_path / "s.png"))
    assert captured == [adb.screencap_cmd(SERIAL)]


def test_serials_on_the_default_server_keep_ready_devices_alone() -> None:
    out = "List of devices attached\nemulator-5554\tdevice\n127.0.0.1:5555\toffline\nx\tunauthorized\n"
    run = _Recorder({"devices": out})
    assert shell.serials_on_default_server(run) == ["emulator-5554"]
    assert run.calls == [["adb", "-P", "5037", "devices"]]


def test_the_default_server_run_drops_the_port_override(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake_run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.update(kwargs)
        return subprocess.CompletedProcess(argv, 0, stdout="ok", stderr="")

    monkeypatch.setenv("ANDROID_ADB_SERVER_PORT", "5038")
    monkeypatch.setattr(subprocess, "run", fake_run)
    assert shell.default_server_run(["adb", "devices"]) == "ok"
    env = seen["env"]
    assert isinstance(env, dict)
    assert "ANDROID_ADB_SERVER_PORT" not in env


def test_readiness_needs_maestro_on_path() -> None:
    with pytest.raises(MaestroUnavailable, match="mobile-dev-inc/tap"):
        readiness.require_ready(SERIAL, run=_Recorder(), which=lambda _: None)


def test_readiness_needs_the_serial_on_the_default_server() -> None:
    run = _Recorder({"devices": "List of devices attached\nother\tdevice\n"})
    with pytest.raises(MaestroUnavailable, match="port 5037"):
        readiness.require_ready(SERIAL, run=run, which=lambda _: "/bin/maestro")


def test_readiness_reports_an_unreachable_server() -> None:
    def broken(argv: list[str]) -> str:
        raise subprocess.CalledProcessError(1, argv)

    with pytest.raises(MaestroUnavailable, match="could not list devices"):
        readiness.require_ready(SERIAL, run=broken, which=lambda _: "/bin/maestro")


def test_readiness_returns_the_executable() -> None:
    run = _Recorder({"devices": f"List of devices attached\n{SERIAL}\tdevice\n"})
    assert readiness.require_ready(SERIAL, run=run, which=lambda _: "/bin/maestro") == (
        "/bin/maestro"
    )
