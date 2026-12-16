"""`_post_result` and `_post_lease` retry or bound a flaky control plane instead of dropping it."""

from __future__ import annotations

import time
from typing import Any, cast
from urllib.error import URLError

import pytest

from bajutsu.serve.cli import worker as worker_mod


def _script(monkeypatch: pytest.MonkeyPatch, replies: list[Any]) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(time, "sleep", lambda _s: None)

    def post(url: str, body: dict[str, Any], **kw: Any) -> tuple[int, Any]:
        calls.append({"url": url, **kw})
        r = replies[min(len(calls) - 1, len(replies) - 1)]
        if isinstance(r, Exception):
            raise r
        return cast(tuple[int, Any], r)

    monkeypatch.setattr(worker_mod, "_post_json", post)
    return calls


def test_result_retries_5xx_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _script(monkeypatch, [(503, "down"), URLError("reset"), (200, {})])
    assert worker_mod._post_result("http://s", "1", "w", {"ok": True}, None) is True
    assert len(calls) == 3
    assert all(c["timeout"] == worker_mod._RESULT_TIMEOUT_SECONDS for c in calls)


def test_result_gives_up_after_bounded_attempts(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    calls = _script(monkeypatch, [(503, "down")])
    assert worker_mod._post_result("http://s", "1", "w", {}, None) is False
    assert len(calls) == worker_mod._RESULT_ATTEMPTS
    assert "result post failed for job 1" in caplog.text


def test_result_409_is_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _script(monkeypatch, [(409, {"error": "lease lost"})])
    assert worker_mod._post_result("http://s", "1", "w", {}, None) is False
    assert len(calls) == 1


def test_lease_post_carries_a_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _script(monkeypatch, [(204, {})])
    assert worker_mod._post_lease("http://s", None, {}) is None
    assert calls[0]["timeout"] == worker_mod._LEASE_TIMEOUT_SECONDS
