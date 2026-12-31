"""Host build subprocesses are bounded, so a hung xcodebuild fails with a diagnostic."""

from __future__ import annotations

import os
import shlex
import shutil
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from bajutsu.common import bounded_process
from bajutsu.common.backend_cli import simctl
from bajutsu.common.platform_lifecycle.environments import _bundled_runner
from bajutsu.common.platform_lifecycle.environments.xcuitest import _functions

HANG = f"{shlex.quote(sys.executable)} -c 'import time; time.sleep(30)'"


def test_runner_build_times_out(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(_functions, "_RUNNER_BUILD_TIMEOUT_SECONDS", 0.2)
    with pytest.raises(simctl.DeviceError, match=r"timed out after 0\.2s"):
        _functions._build_runner(HANG, "runner", tmp_path)


def test_timeout_kills_the_grandchild_too(tmp_path: Path) -> None:
    # `subprocess.run(timeout=)` kills only the direct child; the process group must die together.
    from bajutsu.common.bounded_process import run_bounded

    pidfile = tmp_path / "pid"
    script = f"sleep 30 & echo $! > {pidfile}; wait"
    with pytest.raises(subprocess.TimeoutExpired):
        run_bounded(["sh", "-c", script], timeout=0.5)
    pid = int(pidfile.read_text())
    for _ in range(50):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.1)
    raise AssertionError("grandchild survived the timeout")


def test_bundle_rebuild_times_out(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(_bundled_runner, "_REBUILD_TIMEOUT_SECONDS", 0.2)
    monkeypatch.setattr(shutil, "which", lambda _n: "/bin/true")
    (tmp_path / "Makefile").write_text("runner-bundle:\n\tsleep 30\n")
    monkeypatch.setattr(_bundled_runner, "repo_root", lambda: tmp_path)
    with pytest.raises(simctl.DeviceError, match=r"timed out after 0\.2s"):
        _bundled_runner._rebuild_bundle()


def test_timeout_on_native_windows_kills_the_process_tree(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Windows has no process groups, so the whole tree is ended through the Windows helper.
    killed: list[int] = []

    def _kill_tree(pid: int) -> None:
        killed.append(pid)
        os.kill(pid, signal.SIGKILL)

    monkeypatch.setattr(bounded_process, "is_native_windows", lambda: True)
    monkeypatch.setattr(bounded_process, "kill_process_tree", _kill_tree)
    with pytest.raises(subprocess.TimeoutExpired):
        bounded_process.run_bounded(["sleep", "30"], timeout=0.2)
    assert len(killed) == 1


def test_a_worker_thread_runs_without_installing_handlers() -> None:
    # Only the main thread may set a signal handler; a pooled caller must still get its output.
    with ThreadPoolExecutor(max_workers=1) as pool:
        out = pool.submit(
            bounded_process.run_bounded, ["echo", "ok"], timeout=5, capture=True
        ).result()
    assert out == "ok\n"


def test_a_stop_kills_the_group_and_is_then_raised_again(monkeypatch: pytest.MonkeyPatch) -> None:
    raised: list[int] = []
    monkeypatch.setattr(signal, "raise_signal", raised.append)
    previous = signal.signal(signal.SIGHUP, signal.SIG_DFL)
    proc = subprocess.Popen(["sleep", "30"], text=True, start_new_session=True)
    try:
        with bounded_process._stopping_with_caller() as spawned:
            spawned(proc)
            handler = signal.getsignal(signal.SIGHUP)
            assert callable(handler)
            handler(signal.SIGHUP, None)
        assert proc.wait(timeout=10) == -signal.SIGKILL
        assert raised == [signal.SIGHUP]
    finally:
        proc.kill()
        signal.signal(signal.SIGHUP, previous)


def test_the_given_environment_reaches_the_command() -> None:
    # `subject.build` relies on it for the venv's `bin` on PATH.
    env = {"MARKER": "x", "PATH": os.environ["PATH"]}
    out = bounded_process.run_bounded(
        ["sh", "-c", "echo $MARKER"], timeout=5, capture=True, env=env
    )
    assert out == "x\n"
