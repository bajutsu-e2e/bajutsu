"""A job ends once its process exits, whatever a child it left behind does with the output."""

from __future__ import annotations

import os
import signal
import sys
import time
from pathlib import Path

import pytest

from bajutsu import serve as srv
from bajutsu.serve import jobs

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="needs process groups")


@pytest.fixture(autouse=True)
def _short_drain(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(jobs, "_DRAIN_SECONDS", 0.5)


def _run(tmp_path: Path, script: str) -> srv.Job:
    path = tmp_path / "job.sh"
    path.write_text(f"#!/bin/sh\ncd {tmp_path}\n{script}\n", encoding="utf-8")
    path.chmod(0o755)
    state = srv.ServeState(runs_dir=tmp_path / "runs", cwd=tmp_path)
    job = state.register(srv.Job(cmd=[str(path)]))
    srv.run_job(state, job)
    return job


def _gone(pid: int) -> bool:
    for _ in range(200):
        try:
            # A killed orphan can linger as a zombie where nothing reaps it.
            if "State:\tZ" in Path(f"/proc/{pid}/status").read_text():
                return True
            os.kill(pid, 0)
        except (ProcessLookupError, FileNotFoundError):
            if sys.platform == "linux" or not _alive(pid):
                return True
        time.sleep(0.05)
    return False


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_a_grandchild_holding_the_output_does_not_hold_the_job(tmp_path: Path) -> None:
    started = time.monotonic()
    job = _run(tmp_path, "sleep 60 &\necho $! > child.pid\necho done-line\nexit 3")
    assert time.monotonic() - started < 15
    assert (job.status, job.exit_code) == ("done", 3)
    assert "done-line" in job.lines
    assert _gone(int((tmp_path / "child.pid").read_text()))


def test_a_child_outside_the_group_cannot_hold_the_job(tmp_path: Path) -> None:
    (tmp_path / "escape.py").write_text(
        "import subprocess\n"
        "child = subprocess.Popen(['sleep', '30'], start_new_session=True)\n"
        "open('child.pid', 'w').write(str(child.pid))\n",
        encoding="utf-8",
    )
    try:
        started = time.monotonic()
        job = _run(tmp_path, f"{sys.executable} escape.py\nexit 0")
        assert time.monotonic() - started < 15
        assert (job.status, job.exit_code) == ("done", 0)
        assert any("stopped reading" in line for line in job.lines)
    finally:
        os.kill(int((tmp_path / "child.pid").read_text()), signal.SIGKILL)


def test_an_error_while_taking_a_line_still_fails_the_job_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("bus down")

    monkeypatch.setattr(jobs, "_take_line", broken)
    with pytest.raises(RuntimeError, match="bus down"):
        _run(tmp_path, "echo line\nsleep 60")
