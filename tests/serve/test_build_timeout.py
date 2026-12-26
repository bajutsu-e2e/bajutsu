"""Tests for `subject.buildTimeout` on the build `serve` and `worker` run themselves (#3312)."""

from __future__ import annotations

import os
import signal
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from _shared import FakeProc

from bajutsu import serve as srv
from bajutsu.serve import jobs
from bajutsu.serve import operations as ops
from bajutsu.serve.helpers import target_build_timeout
from bajutsu.serve.jobs import _build_app, _build_deadline
from bajutsu.serve.server import one_shot
from bajutsu.serve.server.worker_job import _spec_build_timeout, execute_job_spec, job_spec

_CONFIG = (
    "targets:\n"
    "  demo:\n"
    "    platform: android\n"
    "    subject: {id: com.example.demo, path: ./demo.apk, build: make apk, buildTimeout: 7}\n"
    "    paths: {scenarios: ./scenarios}\n"
)


class _Recorder:
    def __init__(self) -> None:
        self.jobs: list[srv.Job] = []

    def dispatch(self, state: srv.ServeState, job: srv.Job) -> None:
        self.jobs.append(job)


@pytest.fixture(autouse=True)
def _short_drain(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(jobs, "_BUILD_DRAIN_SECONDS", 0.5)


def _build(tmp_path: Path, script: str, *, timeout: float) -> tuple[bool, srv.Job]:
    path = tmp_path / "build.sh"
    path.write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8")
    path.chmod(0o755)
    state = srv.ServeState(runs_dir=tmp_path / "runs", cwd=tmp_path)
    job = state.register(
        srv.Job(cmd=["x"], app_path="Missing.app", build=str(path), build_timeout=timeout)
    )
    return _build_app(state, job), job


def _gone(pid: int) -> bool:
    for _ in range(200):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


def test_a_hung_build_is_stopped_with_its_children(tmp_path: Path) -> None:
    # The child holds the output pipe, so only a group-wide kill ends the read.
    ok, job = _build(tmp_path, "sleep 60 &\necho $! > child.pid\nwait", timeout=1)
    assert ok is False
    assert (job.status, job.exit_code) == ("done", 2)
    assert any("did not finish within 1s" in line for line in job.lines)
    assert _gone(int((tmp_path / "child.pid").read_text()))


def test_a_child_left_holding_the_output_does_not_fail_a_finished_build(tmp_path: Path) -> None:
    ok, job = _build(tmp_path, "sleep 60 &\necho $! > child.pid\nexit 0", timeout=1)
    assert ok is True
    assert "build ok" in job.lines
    assert _gone(int((tmp_path / "child.pid").read_text()))


def test_a_left_child_delays_a_finished_build_by_the_drain_window_only(tmp_path: Path) -> None:
    started = time.monotonic()
    ok, job = _build(tmp_path, "sleep 60 &\necho $! > child.pid\nexit 0", timeout=60)
    assert time.monotonic() - started < 15
    assert ok is True
    assert "build ok" in job.lines
    assert _gone(int((tmp_path / "child.pid").read_text()))


def test_a_failing_build_within_the_limit_keeps_its_exit_code(tmp_path: Path) -> None:
    ok, job = _build(tmp_path, "exit 3", timeout=60)
    assert ok is False
    assert job.exit_code == 3
    assert not any("did not finish" in line for line in job.lines)


@pytest.mark.parametrize(
    "start",
    [
        lambda state: ops.start_run(state, {"scenario": "s.yaml", "target": "demo"}),
        lambda state: ops.start_record(state, {"target": "demo", "goal": "g", "name": "n"}),
        lambda state: ops.start_crawl(state, {"target": "demo"}),
    ],
    ids=["run", "record", "crawl"],
)
def test_dispatch_carries_the_configured_limit_on_the_job(tmp_path: Path, start: Any) -> None:
    (tmp_path / "scenarios").mkdir()
    (tmp_path / "scenarios" / "s.yaml").write_text("- name: a\n  steps: []\n", encoding="utf-8")
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(_CONFIG, encoding="utf-8")
    state = srv.ServeState(runs_dir=tmp_path / "runs", config=cfg, cwd=tmp_path)
    recorder = _Recorder()
    state.executor = recorder
    _resp, code = start(state)
    assert code == 200
    assert recorder.jobs[-1].build_timeout == 7


def test_a_worker_applies_the_limit_in_the_job_spec(tmp_path: Path) -> None:
    spec = job_spec(srv.Job(cmd=["bajutsu", "run"], build="make", build_timeout=7))
    assert spec["build_timeout"] == 7
    job = execute_job_spec(
        {**spec, "job_id": "1"},
        cwd=tmp_path,
        bus=srv.InMemoryLogBus(),
        popen=lambda *_a, **_kw: FakeProc([], 0),
    )
    assert job.build_timeout == 7


@pytest.mark.parametrize("value", [None, 0, -1, float("inf"), float("nan"), True, "60"])
def test_a_spec_without_a_usable_limit_is_still_bounded(value: object) -> None:
    assert _spec_build_timeout({"build_timeout": value}) == 3600
    assert _spec_build_timeout({}) == 3600


def test_a_one_shot_spec_with_a_bad_limit_is_refused() -> None:
    spec = {**one_shot.local_run_spec([]), "build_timeout": "60"}
    assert "build_timeout" in str(one_shot.refusal(spec))


@pytest.mark.parametrize("target", ["nope", "site"])
def test_a_target_with_no_native_build_reads_the_default_limit(tmp_path: Path, target: str) -> None:
    cfg = tmp_path / "c.yaml"
    cfg.write_text(
        "targets:\n  site:\n    platform: web\n    subject: {url: 'http://127.0.0.1:8/'}\n",
        encoding="utf-8",
    )
    assert target_build_timeout(cfg, target) == 3600


def test_a_process_with_no_pid_is_killed_itself() -> None:
    expired = threading.Event()
    killed = threading.Event()

    class _Proc:
        def kill(self) -> None:
            killed.set()

    with _build_deadline(_Proc(), 0.01, expired):
        assert killed.wait(timeout=5)
    assert expired.is_set()


# Starts a child in a session of its own, which the group kill cannot reach, holding the output.
_ESCAPE = """
import subprocess
child = subprocess.Popen(["sleep", "30"], start_new_session=True)
with open("child.pid", "w") as f:
    f.write(str(child.pid))
"""


@pytest.mark.parametrize(("then", "ok", "code"), [("exit 0", True, None), ("exit 3", False, 3)])
def test_a_child_outside_the_group_cannot_hold_the_job(
    tmp_path: Path, then: str, ok: bool, code: int | None
) -> None:
    (tmp_path / "escape.py").write_text(_ESCAPE, encoding="utf-8")
    try:
        started = time.monotonic()
        built, job = _build(tmp_path, f"{sys.executable} escape.py\n{then}", timeout=30)
        assert time.monotonic() - started < 15
        assert (built, job.exit_code) == (ok, code)
        assert any("stopped reading" in line for line in job.lines)
        assert not any("did not finish" in line for line in job.lines)
    finally:
        os.kill(int((tmp_path / "child.pid").read_text()), signal.SIGKILL)


def test_a_build_of_an_already_cancelled_job_is_stopped(tmp_path: Path) -> None:
    state = srv.ServeState(runs_dir=tmp_path / "runs", cwd=tmp_path)
    job = state.register(srv.Job(cmd=["x"], app_path="Missing.app", build="sleep 60"))
    job.cancelled = True
    assert _build_app(state, job) is False
    assert job.status == "done"
