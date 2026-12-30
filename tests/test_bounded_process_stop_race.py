"""A stop that lands while the bounded child is being started still kills the child's group."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from bajutsu.common import bounded_process

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="needs process groups")


def _assert_dies(pid: int) -> None:
    for _ in range(100):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.05)
    raise AssertionError("the child survived")


@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGHUP])
def test_a_stop_during_the_spawn_still_stops_the_child(
    tmp_path: Path, signum: signal.Signals
) -> None:
    # The signal is raised from inside `Popen`, the earliest a child can exist to be stranded.
    code = f"""
import signal, subprocess
from pathlib import Path
from bajutsu.common import bounded_process

signal.signal({int(signum)}, signal.SIG_DFL)

class Signalled(subprocess.Popen):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        Path("pid").write_text(str(self.pid))
        signal.raise_signal({int(signum)})

subprocess.Popen = Signalled
bounded_process.run_bounded(["sleep", "30"], timeout=30)
"""
    done = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, timeout=30, check=False)
    assert done.returncode == -signum
    _assert_dies(int((tmp_path / "pid").read_text()))


def test_a_stop_during_a_spawn_that_fails_still_ends_the_caller(tmp_path: Path) -> None:
    code = """
import signal, subprocess
from bajutsu.common import bounded_process

signal.signal(signal.SIGTERM, signal.SIG_DFL)

class Failing(subprocess.Popen):
    def __init__(self, *args, **kwargs):
        signal.raise_signal(signal.SIGTERM)
        raise OSError("no such command")

subprocess.Popen = Failing
try:
    bounded_process.run_bounded(["x"], timeout=30)
except OSError:
    pass
"""
    done = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, timeout=30, check=False)
    assert done.returncode == -signal.SIGTERM


def _stops(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record a stop's effects in place of performing them, so it can run inside the test process."""
    events: list[str] = []
    monkeypatch.setattr(bounded_process, "_kill_tree", lambda _proc: events.append("kill"))
    monkeypatch.setattr(signal, "raise_signal", lambda _signum: events.append("raise"))
    return events


def test_a_held_stop_runs_once_the_child_is_handed_over(monkeypatch: pytest.MonkeyPatch) -> None:
    events = _stops(monkeypatch)
    monkeypatch.setattr(signal, "getsignal", lambda _signum: signal.SIG_DFL)
    handlers: dict[int, object] = {}
    monkeypatch.setattr(signal, "signal", handlers.__setitem__)
    with bounded_process._stopping_with_caller() as spawned:
        stop = handlers[signal.SIGTERM]
        assert callable(stop)
        stop(signal.SIGTERM, None)
        assert events == []
        spawned(object())  # type: ignore[arg-type]  # only `_kill_tree` reads it, and it is faked
    assert events == ["kill", "raise"]


def test_a_stop_held_with_no_child_is_raised_on_the_way_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events = _stops(monkeypatch)
    monkeypatch.setattr(signal, "getsignal", lambda _signum: signal.SIG_DFL)
    handlers: dict[int, object] = {}
    monkeypatch.setattr(signal, "signal", handlers.__setitem__)
    with bounded_process._stopping_with_caller():
        stop = handlers[signal.SIGTERM]
        assert callable(stop)
        stop(signal.SIGTERM, None)
    assert events == ["raise"]
