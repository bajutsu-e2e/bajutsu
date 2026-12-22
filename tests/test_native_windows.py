"""What Bajutsu does on native Windows, checked on any host by faking `os.name` or missing modules."""

from __future__ import annotations

import io
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from bajutsu.common import native_windows
from bajutsu.common.config.effective.hook_phases import HookPhases
from bajutsu.common.config.schema.hook_command import HookCommand
from bajutsu.common.evidence.intervals import _subprocess_proc
from bajutsu.common.platform_lifecycle import posture_strategy

# The standard-library modules CPython leaves out on Windows, as the C modules behind them.
_POSIX_ONLY = ("termios", "fcntl", "pwd", "grp", "resource", "_curses", "readline", "syslog")


@pytest.fixture
def on_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    # The one predicate every branch reads. Faking `os.name` instead would switch `pathlib` too.
    for module in (native_windows, _subprocess_proc, posture_strategy):
        monkeypatch.setattr(module, "is_native_windows", lambda: True)


def test_every_command_loads_without_the_posix_only_modules() -> None:
    # A top-level `import pty` or `import curses` anywhere the CLI reaches breaks every command on
    # Windows, `--help` included. A fresh interpreter, because this one has already imported them.
    code = (
        "import sys\n"
        "import typer, yaml, pydantic\n"
        f"for name in {_POSIX_ONLY!r}:\n"
        "    sys.modules[name] = None\n"
        "for name in ('pty', 'tty', 'curses'):\n"
        "    sys.modules.pop(name, None)\n"
        "from bajutsu.cli import app\n"
        "app(['--help'], prog_name='bajutsu')\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    assert "doctor" in done.stdout


def test_nothing_is_refused_off_windows() -> None:
    assert native_windows.unsupported_on_windows("a hook command") is None


def test_the_refusal_names_the_feature_and_the_guide(on_windows: None) -> None:
    why = native_windows.unsupported_on_windows("`bajutsu serve`")
    assert why is not None
    assert why.startswith("`bajutsu serve` needs Linux or macOS")
    assert native_windows.WSL_GUIDE in why
    assert (Path(__file__).parents[1] / native_windows.WSL_GUIDE).is_file()


@pytest.mark.parametrize("command", ["serve", "worker"])
def test_the_server_and_the_worker_refuse_to_start(on_windows: None, command: str) -> None:
    from bajutsu.cli import app

    result = CliRunner().invoke(app, [command])
    assert result.exit_code == 2
    assert f"`bajutsu {command}` needs Linux or macOS" in result.output


def test_a_run_refuses_a_hook_command_before_any_device_work(on_windows: None) -> None:
    from bajutsu.common.capability import command_gate
    from bajutsu.common.runner.hook_commands import hook_refusal

    phases = HookPhases(before_run=[HookCommand.model_validate({"cmd": "echo hi", "timeout": 5})])
    why = hook_refusal({"demo": phases}, command_gate.current())
    assert why is not None
    assert "beforeRun[0]" in why
    assert "inside WSL2" in why


def test_a_command_without_scenarios_refuses_a_hook_command_too(
    on_windows: None, tmp_path: Path
) -> None:
    # `record`, `crawl`, `repl`, and `audit` start hooks through their own path.
    from bajutsu.cli import _shared
    from bajutsu.common.config import load_config, resolve

    config = load_config(
        "targets:\n"
        "  demo:\n"
        "    platform: web\n"
        "    subject: {url: http://localhost}\n"
        "    hooks: {beforeRun: [{cmd: echo hi, timeout: 5}]}\n"
    )
    released: list[str] = []
    with pytest.raises(typer.Exit) as caught:
        _shared._start_hooks_or_exit(
            resolve(config, "demo"),
            run_id="r",
            runs_dir=tmp_path,
            on_error=lambda: released.append("lease"),
        )
    assert caught.value.exit_code == 2
    assert released == ["lease"]
    assert not list(tmp_path.iterdir())


def test_output_is_utf8_whatever_the_code_page(
    on_windows: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))
    monkeypatch.setattr(sys, "stderr", io.StringIO())  # no encoding to change, and no error
    native_windows.use_utf8_output()
    print("✅ 自然言語", flush=True)
    assert raw.getvalue().decode("utf-8").strip() == "✅ 自然言語"


def test_output_is_left_alone_off_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", stream)
    native_windows.use_utf8_output()
    assert stream.encoding == "cp1252"


def test_a_recording_is_stopped_without_sigint(
    on_windows: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `Popen.send_signal(SIGINT)` raises `ValueError` on Windows.
    monkeypatch.setattr(
        subprocess.Popen, "send_signal", lambda *_a: pytest.fail("a signal Windows does not have")
    )
    monkeypatch.setattr(subprocess.Popen, "terminate", lambda self: os.kill(self.pid, 15))
    proc = _subprocess_proc._SubprocessProc(
        [sys.executable, "-c", "import time; time.sleep(60)"], None
    )
    proc.stop(signal.SIGINT, 10.0)
    assert proc._proc.returncode is not None


def test_a_timed_out_posture_command_ends_its_process_tree(
    on_windows: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    killed: list[int] = []

    def kill(pid: int) -> None:
        killed.append(pid)
        os.kill(pid, signal.SIGKILL)

    monkeypatch.setattr(posture_strategy, "kill_process_tree", kill)
    with pytest.raises(subprocess.TimeoutExpired):
        posture_strategy._run_argv([sys.executable, "-c", "import time; time.sleep(60)"], 0.2, None)
    assert len(killed) == 1


def test_a_process_tree_is_ended_with_taskkill(monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[list[str]] = []
    monkeypatch.setattr(subprocess, "run", lambda argv, **_kw: ran.append(argv))
    native_windows.kill_process_tree(4242)
    assert ran == [["taskkill", "/F", "/T", "/PID", "4242"]]
