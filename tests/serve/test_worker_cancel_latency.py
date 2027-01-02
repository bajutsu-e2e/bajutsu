"""A cancel or a lost lease reaches a leased run on its next log post, not its next heartbeat."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import pytest

from bajutsu.serve import jobs
from bajutsu.serve.cli import worker as worker_mod
from bajutsu.serve.cli import (
    worker_execution,
    worker_heartbeat,
    worker_http,
    worker_log,
    worker_slots,
    worker_workspace,
)
from bajutsu.serve.server.worker_job import CancelRelay
from bajutsu.serve.state import Job


def _relayed(monkeypatch: pytest.MonkeyPatch, code: int, body: Any) -> tuple[bool, bool]:
    """Whether one log post answered *code* and *body* cancelled the run, and marked it lost."""
    monkeypatch.setattr(worker_http, "post_json", lambda *_a, **_k: (code, body))
    relay, lost = CancelRelay(), threading.Event()
    worker_log._post_log("http://cp", "w1", "j1", None, [], relay=relay, lost=lost)
    return relay.requested, lost.is_set()


def test_a_log_reply_carrying_cancel_stops_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _relayed(monkeypatch, 200, {"ok": True, "cancel": True}) == (True, False)


def test_a_log_reply_without_cancel_leaves_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _relayed(monkeypatch, 200, {"ok": True}) == (False, False)


def test_a_409_on_the_log_route_stops_the_run_and_drops_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert _relayed(monkeypatch, 409, {}) == (True, True)


def test_a_409_on_the_heartbeat_stops_the_run_and_drops_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(worker_http, "post_json", lambda *_a, **_k: (409, {}))
    relay, lost = CancelRelay(), threading.Event()
    assert worker_heartbeat._heartbeat("http://cp", "w1", "j1", None, 30.0, relay, lost) == 409
    assert (relay.requested, lost.is_set()) == (True, True)


def test_a_quiet_run_still_asks_about_cancel(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(worker_log, "_LOG_IDLE_POLL", 0.02)
    asked = threading.Event()

    def post(lines: list[str], **_kwargs: object) -> int:
        if not lines:
            asked.set()
        return 200

    streamer = worker_log._LogStreamer(post)
    streamer.start(0.01)
    try:
        assert asked.wait(5.0)
    finally:
        streamer.stop(flush=False)


def test_a_409_on_the_idle_poll_marks_the_lease_lost(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(worker_log, "_LOG_IDLE_POLL", 0.02)
    asked = threading.Event()

    def post(lines: list[str], **_kwargs: object) -> int:
        asked.set()
        return 409

    streamer = worker_log._LogStreamer(post)
    streamer.start(0.01)
    try:
        assert asked.wait(5.0)
    finally:
        streamer.stop(flush=False)
    assert streamer.lost is True


@pytest.mark.parametrize("code", [401, 404, 405])
def test_the_idle_poll_turns_the_streamer_off_without_a_log_route(
    monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    monkeypatch.setattr(worker_log, "_LOG_IDLE_POLL", 0.02)
    asked = threading.Event()
    posts: list[list[str]] = []

    def post(lines: list[str], **_kwargs: object) -> int:
        posts.append(lines)
        asked.set()
        return code

    streamer = worker_log._LogStreamer(post)
    streamer.start(0.01)
    try:
        assert asked.wait(5.0)
        time.sleep(0.2)  # many idle-poll periods: a streamer still on would post again
    finally:
        streamer.stop(flush=False)
    assert posts == [[]]
    assert streamer.lost is False


def _cancel_on_the_log_route(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Stub a control plane that reports a cancel on the log route alone; the results posted to it."""
    results: list[dict[str, Any]] = []
    leases = [{"job_id": "j1", "spec": {"platform": "web"}}]

    def post(url: str, body: dict[str, Any], **_k: Any) -> tuple[int, Any]:
        if url.endswith("/api/worker/lease"):
            return (200, leases.pop()) if leases else (204, None)
        if url.endswith("/api/worker/log"):
            return 200, {"ok": True, "cancel": True}
        if url.endswith("/api/worker/result"):
            results.append(body)
        return 200, {"ok": True}

    def execute(_spec: Any, *, on_job: Any, **_k: Any) -> Job:
        job = Job(cmd=["x"])
        on_job(job)
        deadline = time.monotonic() + 5.0
        while not job.cancelled and time.monotonic() < deadline:
            time.sleep(0.01)
        return job

    monkeypatch.setattr(worker_http, "post_json", post)
    monkeypatch.setattr(worker_execution, "execute_job_spec", execute)
    monkeypatch.setattr(worker_log, "_LOG_IDLE_POLL", 0.02)
    return results


def test_the_lease_loop_cancels_a_run_from_the_log_route(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    results = _cancel_on_the_log_route(monkeypatch)
    give_up = time.monotonic() + 10.0
    worker_mod._serve_leases(
        url="http://server",
        auth_token=None,
        worker_id="w1",
        caps=[],
        work=tmp_path,
        poll_interval=0.01,
        heartbeat_interval=0.05,
        worker_file=None,
        current=worker_mod._CurrentJob(),
        stopped=lambda: bool(results) or time.monotonic() > give_up,
    )
    assert [r["result"]["cancelled"] for r in results] == [True]


def test_a_slot_cancels_a_run_from_the_log_route(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    results = _cancel_on_the_log_route(monkeypatch)
    worker_slots._run_slot(
        body={"job_id": "j1", "spec": {"platform": "web"}},
        dirs=worker_workspace._SlotDirs(tmp_path),
        groups=worker_workspace._GroupDirs(tmp_path),
        free=lambda: None,
        shutdown=worker_slots._SlotShutdown(),
        url="http://server",
        auth_token=None,
        worker_id="w1",
        heartbeat_interval=0.05,
        worker_file=None,
        environment="local",
    )
    assert [r["result"]["cancelled"] for r in results] == [True]


def test_a_409_on_a_log_post_with_no_run_to_stop_is_only_reported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(worker_http, "post_json", lambda *_a, **_k: (409, {}))
    assert worker_log._post_log("http://cp", "w1", "j1", None, []) == 409


def test_a_relay_post_that_cannot_reach_the_control_plane_never_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unreachable(*_a: Any, **_k: Any) -> tuple[int, Any]:
        raise OSError("connection refused")

    monkeypatch.setattr(worker_http, "post_json", unreachable)
    reply = worker_log._post_relay("http://cp", "w1", "j1", None, "/api/worker/handoff", {})
    assert reply == (None, None)


def test_a_cloud_batch_run_is_left_to_the_new_holder_of_a_lost_lease() -> None:
    job = Job(cmd=["x"], lease_lost=threading.Event())
    assert job.lease_lost is not None
    job.lease_lost.set()
    job.cancelled = True
    assert jobs._batch_interrupt(job) == "leave"
