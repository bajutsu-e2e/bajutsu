"""`subject.build` is bounded, so a hung app build fails the run instead of blocking it."""

from __future__ import annotations

import os
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from bajutsu.common.runner.build import BuildError, build_app

HANG = f"{shlex.quote(sys.executable)} -c 'import time; time.sleep(30)'"

# Waits forever on a child of its own, whose pid it leaves behind for the test to watch.
SPAWN_AND_WAIT = "sh -c 'sleep 30 & echo $! > pid; wait'"


def _assert_dies(pid: int) -> None:
    for _ in range(50):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.1)
    raise AssertionError("the build's child survived")


def test_hung_build_times_out(tmp_path: Path) -> None:
    with pytest.raises(BuildError, match=r"timed out after 0\.2s.*subject\.buildTimeout"):
        build_app(HANG, str(tmp_path / "Demo.app"), cwd=tmp_path, timeout=0.2)


@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGHUP])
def test_stopping_the_run_stops_the_build(tmp_path: Path, signum: signal.Signals) -> None:
    # The build sits in its own session, so a stop sent to the run's group no longer reaches it.
    # An ignored SIGHUP (`nohup make check`) is inherited, and an ignored signal stops nothing.
    code = (
        "import signal; from pathlib import Path; "
        "from bajutsu.common.runner.build import build_app; "
        f"signal.signal({int(signum)}, signal.SIG_DFL); "
        f"build_app({SPAWN_AND_WAIT!r}, None, cwd=Path.cwd(), force=True)"
    )
    proc = subprocess.Popen([sys.executable, "-c", code], cwd=tmp_path)
    pidfile = tmp_path / "pid"
    try:
        deadline = time.monotonic() + 30
        while not (pidfile.exists() and pidfile.read_text().strip()):
            assert time.monotonic() < deadline, "the build never started"
            time.sleep(0.05)
        proc.send_signal(signum)
        assert proc.wait(timeout=10) == -signum
    finally:
        proc.kill()
    _assert_dies(int(pidfile.read_text()))
