"""The `http` step against hostile or unusual input: unsendable values, redirects, large bodies."""

from __future__ import annotations

import threading
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from bajutsu.common.drivers import base
from bajutsu.common.evidence.network import NetworkExchange
from bajutsu.common.orchestrator.actions.handlers import http as http_handler
from bajutsu.common.orchestrator.actions.handlers import http_open
from bajutsu.common.orchestrator.step_exchanges import StepExchangeRecorder, recording
from bajutsu.common.scenario import HttpRequest

_CAP = 1 << 20


@dataclass
class _Server:
    url: str = ""
    # (path, headers) of each request, header names lowercased.
    seen: list[tuple[str, dict[str, str]]] = field(default_factory=list)
    redirects: dict[str, str] = field(default_factory=dict)
    bodies: dict[str, bytes] = field(default_factory=dict)


@contextmanager
def _serving() -> Iterator[_Server]:
    state = _Server()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            state.seen.append((self.path, {k.lower(): v for k, v in self.headers.items()}))
            target = state.redirects.get(self.path)
            if target is not None:
                self.send_response(302)
                self.send_header("Location", target)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(state.bodies.get(self.path, b"ok"))

        def log_message(self, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
    ).start()
    state.url = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()


def _run(**fields: object) -> tuple[dict[str, str], NetworkExchange]:
    recorder = StepExchangeRecorder()
    bindings: dict[str, str] = {}
    with recording(recorder):
        http_handler._do_http(HttpRequest.model_validate(fields), bindings)
    return bindings, recorder.snapshot_timed()[0][0]


def _reason(**fields: object) -> str:
    with pytest.raises(base.SelectorError) as caught:
        http_handler._do_http(HttpRequest.model_validate(fields), {})
    return str(caught.value)


_STREAM = {"kind": "sse", "timeout": 5}


@pytest.mark.parametrize("stream", [None, _STREAM])
@pytest.mark.parametrize(
    "fields",
    [
        {"headers": {"X-Token": "sekret\nvalue"}},
        {"headers": {"X-Token": "sekretあ"}},
        {"headers": {"sekret name": "v", "sekret\n": "v"}},
        {"method": "sekret\nmethod"},
        {"url_suffix": "/sekret value"},
        {"body": "sekret\udcff"},
    ],
)
def test_an_unsendable_value_fails_the_step_without_being_quoted(
    fields: dict[str, object], stream: dict[str, object] | None
) -> None:
    with _serving() as server:
        given = dict(fields)
        url = server.url + str(given.pop("url_suffix", "/"))
        reason = _reason(url=url, stream=stream, **given)
    assert "cannot be sent over HTTP" in reason
    assert "sekret" not in reason


def test_an_unencodable_host_fails_the_step_without_being_quoted() -> None:
    reason = _reason(url="http://" + "a" * 70 + ".é/")
    assert "(UnicodeError" in reason or "(UnicodeEncodeError" in reason
    assert "aaaa" not in reason


def test_a_non_ascii_path_and_query_are_percent_encoded() -> None:
    with _serving() as server:
        _, exchange = _run(url=server.url + "/馬/%20?q=é&r=1", status=200)
    assert server.seen[0][0] == "/%E9%A6%AC/%20?q=%C3%A9&r=1"
    assert exchange.url.endswith("/馬/%20?q=é&r=1")


@pytest.mark.parametrize(
    ("url", "uri"),
    [
        ("https://例え.jp:8443/a", "https://xn--r8jz45g.jp:8443/a"),
        ("https://ü@bücher.example/", "https://%C3%BC@xn--bcher-kva.example/"),
        ("http://example.com/é#節", "http://example.com/%C3%A9#%E7%AF%80"),
        ("http://example.com/a b", "http://example.com/a b"),
    ],
)
def test_to_uri(url: str, uri: str) -> None:
    assert http_open.to_uri(url) == uri


_CREDENTIALS = {"Authorization": "Bearer t", "Cookie": "c=1", "X-Api-Key": "k"}


@pytest.mark.parametrize("stream", [None, _STREAM])
def test_a_redirect_to_another_origin_drops_the_step_headers(
    stream: dict[str, object] | None,
) -> None:
    with _serving() as first, _serving() as other:
        first.redirects["/go"] = other.url + "/there"
        # Back to the first origin: what was dropped stays dropped.
        other.redirects["/there"] = first.url + "/back"
        _run(url=first.url + "/go", headers=_CREDENTIALS, stream=stream)
    for _, headers in [other.seen[0], first.seen[1]]:
        assert not {"authorization", "cookie", "x-api-key"} & headers.keys()
        assert "user-agent" in headers


def test_a_redirect_within_the_origin_keeps_the_step_headers() -> None:
    with _serving() as server:
        server.redirects["/go"] = "/there"
        _run(url=server.url + "/go", headers=_CREDENTIALS)
    assert server.seen[1][1]["authorization"] == "Bearer t"
    assert server.seen[1][1]["x-api-key"] == "k"


@pytest.mark.parametrize("stream", [None, _STREAM])
@pytest.mark.parametrize("target", ["ftp://127.0.0.1:1/x", "file:///etc/hostname", "data:,x"])
def test_a_redirect_to_another_scheme_is_refused(
    target: str, stream: dict[str, object] | None
) -> None:
    with _serving() as server:
        server.redirects["/go"] = target
        reason = _reason(url=server.url + "/go", stream=stream)
    assert reason.endswith("refused a redirect to a URL that is not http or https")


def test_a_body_over_the_cap_is_cut_and_recorded_by_length_alone() -> None:
    with _serving() as server:
        server.bodies["/big"] = b"a" * (_CAP + 5)
        bindings, exchange = _run(url=server.url + "/big", saveBody="b")
    assert bindings["vars.b"] == "a" * _CAP
    assert exchange.response_body is None
    assert exchange.response_body_bytes == _CAP + 5
    assert exchange.body_truncated is True


def test_a_body_at_the_cap_is_kept_whole() -> None:
    with _serving() as server:
        server.bodies["/big"] = b"a" * _CAP
        bindings, exchange = _run(url=server.url + "/big", saveBody="b")
    assert len(bindings["vars.b"]) == _CAP
    assert exchange.response_body == "a" * _CAP
    assert exchange.body_truncated is None


def test_a_condition_never_judges_a_cut_body() -> None:
    with _serving() as server:
        server.bodies["/big"] = b"a" * (_CAP + 1)
        reason = _reason(url=server.url + "/big", timeout=0.1, until={"bodyMatches": "a"})
    assert "exceeded the 1048576-byte cap" in reason


@pytest.mark.parametrize("url", ["ftp://example.invalid/x", "file:///etc/hostname"])
def test_the_opener_refuses_another_scheme_on_the_first_request(url: str) -> None:
    with pytest.raises(ValueError, match="not an http or https URL"):
        http_open.open_url(urllib.request.Request(url), timeout=1.0)


def test_a_url_that_cannot_be_sent_still_records_the_multipart_parts() -> None:
    box = http_handler._SentBox()
    http_handler._BOX.box = box
    try:
        request = HttpRequest.model_validate(
            {
                "url": "http://" + "a" * 70 + ".é/",
                "method": "POST",
                "multipart": [{"name": "f", "value": "hello"}],
            }
        )
        with pytest.raises(http_handler._HttpError):
            http_handler._prepare(request)
    finally:
        del http_handler._BOX.box
    assert box.sent is not None
