"""`_post_result` and `_post_lease` retry or bound a flaky control plane instead of dropping it."""

from __future__ import annotations

import time
from typing import Any, cast
from urllib.error import URLError

import pytest

from bajutsu.serve.cli import worker_http, worker_lease


def _script(
    monkeypatch: pytest.MonkeyPatch, replies: list[Any], delays: list[float] | None = None
) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(time, "sleep", (delays if delays is not None else []).append)

    def post(url: str, body: dict[str, Any], **kw: Any) -> tuple[int, Any]:
        calls.append({"url": url, **kw})
        r = replies[min(len(calls) - 1, len(replies) - 1)]
        if isinstance(r, Exception):
            raise r
        return cast(tuple[int, Any], r)

    monkeypatch.setattr(worker_http, "post_json", post)
    return calls


def test_result_retries_5xx_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _script(monkeypatch, [(503, "down"), URLError("reset"), (200, {})])
    assert worker_lease._post_result("http://s", "1", "w", {"ok": True}, None) is True
    assert len(calls) == 3
    assert all(c["timeout"] == worker_lease._RESULT_TIMEOUT_SECONDS for c in calls)


def test_result_gives_up_after_bounded_attempts(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    calls = _script(monkeypatch, [(503, "down")])
    assert worker_lease._post_result("http://s", "1", "w", {}, None) is False
    assert len(calls) == worker_lease._RESULT_ATTEMPTS
    assert "result post failed for job 1" in caplog.text


def test_result_409_is_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _script(monkeypatch, [(409, {"error": "lease lost"})])
    assert worker_lease._post_result("http://s", "1", "w", {}, None) is False
    assert len(calls) == 1


def test_lease_post_carries_a_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _script(monkeypatch, [(204, {})])
    assert worker_lease._post_lease("http://s", None, {}) is None
    assert calls[0]["timeout"] == worker_lease._LEASE_TIMEOUT_SECONDS


def test_result_409_after_an_unanswered_try_counts_as_delivered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The first try most likely committed before its reply was lost.
    calls = _script(monkeypatch, [URLError("reset"), (409, {"error": "lease lost"})])
    assert worker_lease._post_result("http://s", "1", "w", {}, None) is True
    assert len(calls) == 2


def test_result_409_after_a_5xx_stays_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _script(monkeypatch, [(503, "down"), (409, {"error": "lease lost"})])
    assert worker_lease._post_result("http://s", "1", "w", {}, None) is False
    assert len(calls) == 2


def test_result_backoff_doubles_between_tries(monkeypatch: pytest.MonkeyPatch) -> None:
    delays: list[float] = []
    _script(monkeypatch, [(503, "down")], delays)
    assert worker_lease._post_result("http://s", "1", "w", {}, None) is False
    expected = [
        worker_lease._RESULT_RETRY_SECONDS * 2**i for i in range(worker_lease._RESULT_ATTEMPTS - 1)
    ]
    assert delays == expected == [1.0, 2.0]
