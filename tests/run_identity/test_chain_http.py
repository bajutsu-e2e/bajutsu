"""BE-0581 unit 3: a CI job's own `bajutsu run` posts its step hashes to serve under its session."""

from __future__ import annotations

import json
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest

from bajutsu.common.run_identity import chain_http
from bajutsu.common.run_identity.chain_http import COOKIE_ENV, SERVER_ENV, HttpChainReporter
from bajutsu.common.run_identity.step_chain import (
    REPORT_ENV,
    ChainReporter,
    StdoutChainReporter,
    reporter_from_env,
)

HASH = "a" * 64


class _Serve:
    """A stand-in for serve that records each post and answers a fixed status."""

    def __init__(self, status: int = 200) -> None:
        self.posts: list[dict[str, Any]] = []
        self.cookies: list[str] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                outer.posts.append(json.loads(self.rfile.read(length)))
                outer.cookies.append(self.headers.get("Cookie", ""))
                self.send_response(status)
                self.end_headers()

            def log_message(self, *args: Any) -> None:
                return

        self.httpd = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_port}"

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture(autouse=True)
def _no_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("http_proxy", "HTTP_PROXY", "https_proxy", "HTTPS_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")


@pytest.fixture
def serve() -> Any:
    s = _Serve()
    yield s
    s.close()


def test_records_are_posted_in_order_under_the_session_cookie(serve: _Serve) -> None:
    reporter = HttpChainReporter(serve.url, "sid=abc", interval=60)
    send = reporter.bind("20260101-1")
    send("/a", -1, HASH)
    send("/a", 0, HASH)
    reporter.close()

    assert serve.cookies == ["sid=abc"]
    assert serve.posts == [
        {
            "runId": "20260101-1",
            "records": [{"key": "/a", "i": -1, "h": HASH}, {"key": "/a", "i": 0, "h": HASH}],
        }
    ]


def test_each_run_is_posted_under_its_own_id(serve: _Serve) -> None:
    reporter = HttpChainReporter(serve.url, "sid=abc", interval=60)
    reporter.bind("r1")("/a", 0, HASH)
    reporter.bind("r2")("/a", 0, HASH)
    reporter.close()
    assert [p["runId"] for p in serve.posts] == ["r1", "r2"]


def test_a_refused_session_stops_the_posting_without_raising() -> None:
    refusing = _Serve(status=401)
    try:
        reporter = HttpChainReporter(refusing.url, "sid=old", interval=60)
        reporter.bind("r1")("/a", 0, HASH)
        reporter.flush()
        reporter.bind("r1")("/a", 1, HASH)
        reporter.flush()
        assert len(refusing.posts) == 1
    finally:
        refusing.close()


def test_an_unreachable_server_never_raises_and_the_batch_is_kept() -> None:
    reporter = HttpChainReporter("http://127.0.0.1:9", "sid=x", interval=60)
    reporter.bind("r1")("/a", 0, HASH)
    reporter.flush()
    assert len(reporter._pending) == 1


def test_a_restart_marker_whose_post_failed_is_sent_again_before_later_records() -> None:
    reporter = HttpChainReporter("http://127.0.0.1:9", "sid=x", interval=60)
    send = reporter.bind("r1")
    send("/a", -1, HASH)
    reporter.flush()  # the server is down: the marker stays first in line
    send("/a", 0, HASH)
    assert [rec["i"] for _, rec in reporter._pending] == [-1, 0]
    server = _Serve()
    try:
        reporter._url = server.url + "/api/runs/chain"
        reporter.flush()
        assert [r["i"] for r in server.posts[0]["records"]] == [-1, 0]
    finally:
        server.close()


def test_the_environment_picks_the_reporter(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (REPORT_ENV, SERVER_ENV, COOKIE_ENV):
        monkeypatch.delenv(name, raising=False)
    assert reporter_from_env() is None

    monkeypatch.setenv(SERVER_ENV, "https://serve.example")
    assert reporter_from_env() is None  # a server alone carries no session

    monkeypatch.setenv(COOKIE_ENV, "sid=abc")
    assert isinstance(reporter_from_env(), HttpChainReporter)

    monkeypatch.setenv(REPORT_ENV, "1")  # a supervising worker wins
    assert isinstance(reporter_from_env(), StdoutChainReporter)


def test_a_server_that_is_not_http_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SERVER_ENV, "file:///etc/passwd")
    monkeypatch.setenv(COOKIE_ENV, "sid=abc")
    assert chain_http.from_env() is None


def test_the_queue_cap_drops_ordinary_records_and_keeps_restart_markers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(chain_http, "_MAX_PENDING", 3)
    reporter = HttpChainReporter("http://127.0.0.1:9", "sid=x", interval=60)
    send = reporter.bind("r1")
    send("/a", -1, HASH)
    for index in range(4):
        send("/a", index, HASH)
    assert [rec["i"] for _, rec in reporter._pending] == [-1, 2, 3]
    reporter.close()


def test_a_server_error_is_retried_and_a_bad_request_is_not() -> None:
    erroring = _Serve(status=503)
    try:
        reporter = HttpChainReporter(erroring.url, "sid=x", interval=60)
        reporter.bind("r1")("/a", 0, HASH)
        reporter.flush()
        assert len(reporter._pending) == 1
    finally:
        erroring.close()
    throttling = _Serve(status=429)
    try:
        reporter = HttpChainReporter(throttling.url, "sid=x", interval=60)
        reporter.bind("r1")("/a", 0, HASH)
        reporter.flush()
        assert len(reporter._pending) == 1
    finally:
        throttling.close()
    rejecting = _Serve(status=400)
    try:
        reporter = HttpChainReporter(rejecting.url, "sid=x", interval=60)
        reporter.bind("r1")("/a", 0, HASH)
        reporter.flush()
        assert reporter._pending == []
    finally:
        rejecting.close()


def test_a_cookie_that_cannot_be_sent_is_dropped_without_raising(serve: _Serve) -> None:
    reporter = HttpChainReporter(serve.url, "sid=a\r\nX: y", interval=60)
    reporter.bind("r1")("/a", 0, HASH)
    reporter.flush()
    assert reporter._pending == [] and serve.posts == []


def test_the_background_flush_posts_without_a_call_to_close(serve: _Serve) -> None:
    reporter = HttpChainReporter(serve.url, "sid=a", interval=0.05)
    reporter.bind("r1")("/a", 0, HASH)
    for _ in range(100):
        if serve.posts:
            break
        threading.Event().wait(0.05)
    assert len(serve.posts) == 1  # the thread posted on its own, with no `close`
    reporter.close()


def test_a_malformed_reply_keeps_the_batch_and_the_loop_alive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import http.client

    reporter = HttpChainReporter("http://127.0.0.1:9", "sid=x", interval=60)

    def bad(*args: Any, **kwargs: Any) -> Any:
        raise http.client.BadStatusLine("nonsense")

    monkeypatch.setattr(urllib.request, "urlopen", bad)
    reporter.bind("r1")("/a", 0, HASH)
    reporter.flush()
    assert len(reporter._pending) == 1


def test_an_unexpected_flush_error_does_not_end_the_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    reporter = HttpChainReporter("http://127.0.0.1:9", "sid=x", interval=0.01)
    calls = threading.Event()

    def boom() -> None:
        calls.set()
        raise RuntimeError("unexpected")

    monkeypatch.setattr(reporter, "flush", boom)
    reporter._thread = threading.Thread(target=reporter._loop, daemon=True)
    reporter._thread.start()
    assert calls.wait(2)
    calls.clear()
    assert calls.wait(2)  # flushed again after the raise: the error did not end the loop
    reporter._stop.set()


def test_the_protocols_own_bind_fails_loudly_for_a_reporter_that_inherits_it() -> None:
    with pytest.raises(NotImplementedError):
        ChainReporter.bind(StdoutChainReporter(), "r1")
