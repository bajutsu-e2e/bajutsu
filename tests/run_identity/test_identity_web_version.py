"""The web version reader (BE-0532): one bounded same-origin request, or a hook's output."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from bajutsu.common.config.effective import WebVersionSource
from bajutsu.common.run_identity import web_version
from bajutsu.common.run_identity.gap import Gap, Reason
from bajutsu.common.run_identity.web_version import read_hook_version, read_url_version

Reply = tuple[int, bytes, dict[str, str]]


@pytest.fixture
def site() -> Iterator[Callable[[Callable[[str], Reply]], str]]:
    """Serves whatever the given function answers per path; returns the server's base URL."""
    servers: list[HTTPServer] = []

    def start(answer: Callable[[str], Reply]) -> str:
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                status, body, headers = answer(self.path)
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: object) -> None:
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{server.server_port}"

    yield start
    for s in servers:
        s.shutdown()
        s.server_close()


def _src(url: str, path: str = "version", commit: str | None = None) -> WebVersionSource:
    return WebVersionSource(source="url", url=url, json_path=path, commit_path=commit)


def _json(body: str) -> Callable[[str], Reply]:
    return lambda _p: (200, body.encode(), {})


def test_reads_version_and_commit(site) -> None:  # type: ignore[no-untyped-def]
    base = site(_json('{"version": "2026.11.3", "build": {"commit": " abc123 "}}'))
    assert read_url_version(_src(base, commit="build.commit")) == ("2026.11.3", "abc123")


def test_commit_gap_keeps_the_version(site) -> None:  # type: ignore[no-untyped-def]
    base = site(_json('{"version": "1"}'))
    version, commit = read_url_version(_src(base, commit="commit"))
    assert version == "1" and commit == Gap(Reason.JSON_PATH_MISSING)


def test_number_keeps_its_digits(site) -> None:  # type: ignore[no-untyped-def]
    base = site(_json('{"version": 1.10}'))
    assert read_url_version(_src(base)) == ("1.10", None)


def test_closed_port_is_a_fetch_failure(site) -> None:  # type: ignore[no-untyped-def]
    base = site(_json("{}"))
    # Stop reusing the server's port by pointing at a port nothing listens on.
    dead = base.rsplit(":", 1)[0] + ":1"
    assert read_url_version(_src(dead))[0] == Gap(Reason.VERSION_FETCH_FAILED)


def test_error_status(site) -> None:  # type: ignore[no-untyped-def]
    base = site(lambda _p: (500, b"{}", {}))
    assert read_url_version(_src(base))[0] == Gap(Reason.VERSION_HTTP_ERROR)


@pytest.mark.parametrize(
    "body",
    [
        "not json",
        '{"version": true}',
        '{"version": {"a": 1}}',
        '{"version": [1]}',
        '{"version": NaN}',
        "[" * 100000,
        '{"version": "' + "x" * 70000 + '"}',
    ],
)
def test_unparsable_bodies(site, body: str) -> None:  # type: ignore[no-untyped-def]
    base = site(_json(body))
    assert read_url_version(_src(base))[0] == Gap(Reason.VERSION_BODY_UNPARSABLE)


@pytest.mark.parametrize("body", ["{}", '{"version": null}', '{"version": "  "}', '{"v": 1}', "[]"])
def test_missing_or_empty_path(site, body: str) -> None:  # type: ignore[no-untyped-def]
    base = site(_json(body))
    assert read_url_version(_src(base))[0] == Gap(Reason.JSON_PATH_MISSING)


def test_follows_a_same_origin_redirect(site) -> None:  # type: ignore[no-untyped-def]
    base = site(
        lambda p: (
            (302, b"", {"Location": "/v.json"}) if p == "/" else (200, b'{"version": "7"}', {})
        )
    )
    assert read_url_version(_src(base + "/")) == ("7", None)


def test_redirect_off_the_origin_is_refused(site) -> None:  # type: ignore[no-untyped-def]
    other = site(_json('{"version": "x"}'))
    base = site(lambda _p: (302, b"", {"Location": other + "/"}))
    assert read_url_version(_src(base))[0] == Gap(Reason.VERSION_FETCH_FAILED)


def test_redirect_loop_is_a_fetch_failure(site) -> None:  # type: ignore[no-untyped-def]
    base = site(lambda p: (302, b"", {"Location": "/b" if p == "/a" else "/a"}))
    assert read_url_version(_src(base + "/a"))[0] == Gap(Reason.VERSION_FETCH_FAILED)


def test_deadline_bounds_a_slow_read(site, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # The socket timeout stays at its default, so only the wall-clock bound can end this read.
    import threading
    import time

    release = threading.Event()

    def slow(_p: str) -> Reply:
        release.wait(30)
        return 200, b'{"version": "1"}', {}

    base = site(slow)
    monkeypatch.setattr(web_version, "TIMEOUT_SECONDS", 0.3)
    started = time.monotonic()
    try:
        assert read_url_version(_src(base))[0] == Gap(Reason.VERSION_FETCH_FAILED)
        # The server never answers on its own, so only the deadline can end the read well before 30 s.
        assert time.monotonic() - started < 20
    finally:
        release.set()


def _hook(commit_key: str | None = None) -> WebVersionSource:
    return WebVersionSource(source="hook", hook="env", key="v", commit_key=commit_key)


def test_hook_values_are_trimmed() -> None:
    assert read_hook_version(_hook("c"), {"v": " 1.2 ", "c": "abc"}) == ("1.2", "abc")


@pytest.mark.parametrize("values", [None, {}, {"v": ""}, {"v": "  "}])
def test_hook_output_missing(values: dict[str, str] | None) -> None:
    assert read_hook_version(_hook(), values) == (Gap(Reason.HOOK_OUTPUT_MISSING), None)
