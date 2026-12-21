"""Host build subprocesses are bounded, so a hung xcodebuild fails with a diagnostic."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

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
    from bajutsu.common.platform_lifecycle.environments._bounded import run_bounded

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
