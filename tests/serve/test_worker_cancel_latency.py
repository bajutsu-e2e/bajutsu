"""A cancel or a lost lease reaches a leased run on its next log post, not its next heartbeat."""

from __future__ import annotations

import threading
from typing import Any

import pytest

from bajutsu.serve import jobs
from bajutsu.serve.cli import worker as worker_mod
from bajutsu.serve.server.worker_job import CancelRelay
from bajutsu.serve.state import Job


def _relayed(monkeypatch: pytest.MonkeyPatch, code: int, body: Any) -> tuple[bool, bool]:
    """Whether one log post answered *code* and *body* cancelled the run, and marked it lost."""
    monkeypatch.setattr(worker_mod, "_post_json", lambda *_a, **_k: (code, body))
    relay, lost = CancelRelay(), threading.Event()
    worker_mod._post_log("http://cp", "w1", "j1", None, [], relay=relay, lost=lost)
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
    monkeypatch.setattr(worker_mod, "_post_json", lambda *_a, **_k: (409, {}))
    relay, lost = CancelRelay(), threading.Event()
    assert worker_mod._heartbeat("http://cp", "w1", "j1", None, 30.0, relay, lost) == 409
    assert (relay.requested, lost.is_set()) == (True, True)


def test_a_quiet_run_still_asks_about_cancel(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(worker_mod, "_LOG_IDLE_POLL", 0.02)
    asked = threading.Event()

    def post(lines: list[str]) -> int:
        if not lines:
            asked.set()
        return 200

    streamer = worker_mod._LogStreamer(post)
    streamer.start(0.01)
    try:
        assert asked.wait(5.0)
    finally:
        streamer.stop(flush=False)


def test_a_409_on_the_idle_poll_marks_the_lease_lost(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(worker_mod, "_LOG_IDLE_POLL", 0.02)
    asked = threading.Event()

    def post(lines: list[str]) -> int:
        asked.set()
        return 409

    streamer = worker_mod._LogStreamer(post)
    streamer.start(0.01)
    try:
        assert asked.wait(5.0)
    finally:
        streamer.stop(flush=False)
    assert streamer.lost is True


def test_a_409_on_a_log_post_with_no_run_to_stop_is_only_reported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(worker_mod, "_post_json", lambda *_a, **_k: (409, {}))
    assert worker_mod._post_log("http://cp", "w1", "j1", None, []) == 409


def test_a_relay_post_that_cannot_reach_the_control_plane_never_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unreachable(*_a: Any, **_k: Any) -> tuple[int, Any]:
        raise OSError("connection refused")

    monkeypatch.setattr(worker_mod, "_post_json", unreachable)
    reply = worker_mod._post_relay("http://cp", "w1", "j1", None, "/api/worker/handoff", {})
    assert reply == (None, None)


def test_a_cloud_batch_run_is_left_to_the_new_holder_of_a_lost_lease() -> None:
    job = Job(cmd=["x"], lease_lost=threading.Event())
    assert job.lease_lost is not None
    job.lease_lost.set()
    job.cancelled = True
    assert jobs._batch_interrupt(job) == "leave"
