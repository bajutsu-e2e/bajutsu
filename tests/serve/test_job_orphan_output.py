"""A job ends once its process exits, whatever a child it left behind does with the output."""

from __future__ import annotations

import os
import signal
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from bajutsu import serve as srv
from bajutsu.serve import jobs

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="needs process groups")


@pytest.fixture(autouse=True)
def _short_drain(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(jobs, "_DRAIN_SECONDS", 0.5)


def _register(tmp_path: Path, script: str, **fields: Any) -> tuple[srv.ServeState, srv.Job]:
    path = tmp_path / "job.sh"
    path.write_text(f"#!/bin/sh\ncd {tmp_path}\n{script}\n", encoding="utf-8")
    path.chmod(0o755)
    state = srv.ServeState(runs_dir=tmp_path / "runs", cwd=tmp_path)
    return state, state.register(srv.Job(cmd=[str(path)], **fields))


def _run(tmp_path: Path, script: str) -> srv.Job:
    state, job = _register(tmp_path, script)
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
    state, job = _register(tmp_path, "echo line\nsleep 60")
    with pytest.raises(RuntimeError, match="bus down"):
        srv.run_job(state, job)
    assert (job.status, job.proc) == ("done", None)


class _Bus(srv.InMemoryLogBus):
    """A bus whose publish of *line* fails, or blocks until `release` is set."""

    def __init__(self, line: str, *, block: bool = False) -> None:
        super().__init__()
        self.line, self.block = line, block
        self.release = threading.Event()

    def publish(self, job_id: str, line: str) -> None:
        if line == self.line:
            if not self.block:
                raise RuntimeError("bus down")
            self.release.wait(30)
        super().publish(job_id, line)


class _BusAfterExit(_Bus):
    """Raises only once the job's process has exited, so stopping it cannot change its exit code."""

    def __init__(self, job: srv.Job, line: str) -> None:
        super().__init__(line)
        self.job = job

    def publish(self, job_id: str, line: str) -> None:
        if line == self.line:
            proc = self.job.proc
            assert proc is not None
            proc.wait(30)
        super().publish(job_id, line)


def test_an_error_while_taking_a_build_line_ends_the_job_and_keeps_the_record(
    tmp_path: Path,
) -> None:
    state, job = _register(tmp_path, "true", rebuild=True, build="echo built")
    job.bus = _BusAfterExit(job, "built")
    with pytest.raises(RuntimeError, match="bus down"):
        srv.run_job(state, job)
    assert (job.status, job.proc, job.exit_code) == ("done", None, 1)
    assert len(job.command_records) == 1


def test_an_error_while_a_build_is_still_running_stops_it_and_keeps_no_record(
    tmp_path: Path,
) -> None:
    state, job = _register(
        tmp_path, "true", rebuild=True, build="sh -c 'echo built; exec sleep 60'"
    )
    job.bus = _Bus("built")
    with pytest.raises(RuntimeError, match="bus down"):
        srv.run_job(state, job)
    assert (job.status, job.proc, job.exit_code) == ("done", None, -signal.SIGTERM)
    assert not job.command_records


def test_a_run_id_in_a_blocked_publish_is_recorded_before_the_job_ends(tmp_path: Path) -> None:
    line = "PASS  runs/r1/manifest.json"
    state, job = _register(tmp_path, f"echo '{line}'")
    job.bus = bus = _Bus(line, block=True)
    try:
        srv.run_job(state, job)
        assert (job.status, job.run_id) == ("done", "r1")
    finally:
        bus.release.set()
