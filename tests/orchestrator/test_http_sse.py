"""The `http` step's `stream` block: the SSE parser, the bounded reader, and its load checks (BE-0540)."""

from __future__ import annotations

import threading
import time
from typing import Any

import pytest
from _sse_server import Script, events, serving
from pydantic import ValidationError

from bajutsu.common.cancellation import RunCancelled
from bajutsu.common.drivers import base
from bajutsu.common.orchestrator.actions.handlers import http as http_handler
from bajutsu.common.orchestrator.actions.handlers.http_sse import (
    RawEvent,
    SseParser,
    media_type,
    until_label,
)
from bajutsu.common.orchestrator.step_exchanges import StepExchangeRecorder, recording
from bajutsu.common.scenario import HttpRequest, Scenario
from bajutsu.common.scenario.models.actions.http_stream import StreamUntil


def _stream(url: str, **stream: object) -> dict[str, object]:
    return {"kind": "sse", "timeout": 5, **stream}


def _http(url: str, stream: dict[str, object] | None = None, **fields: object) -> HttpRequest:
    return HttpRequest.model_validate(
        {"url": url, "stream": stream if stream is not None else _stream(url), **fields}
    )


def _run(
    http: HttpRequest, bindings: dict[str, str] | None = None
) -> tuple[StepExchangeRecorder, dict[str, str]]:
    recorder = StepExchangeRecorder()
    out: dict[str, str] = {} if bindings is None else bindings
    with recording(recorder):
        http_handler._do_http(http, out)
    return recorder, out


def _fails(http: HttpRequest, match: str) -> StepExchangeRecorder:
    recorder = StepExchangeRecorder()
    with recording(recorder), pytest.raises(base.SelectorError, match=match):
        http_handler._do_http(http, {})
    return recorder


# --- the parser ---------------------------------------------------------------------------------


def _parse(*chunks: bytes) -> list[RawEvent]:
    parser = SseParser()
    out: list[RawEvent] = []
    for chunk in chunks:
        out.extend(parser.feed(chunk))
    return out


def test_parser_reads_fields_and_defaults_the_name() -> None:
    got = _parse(b"event: start\ndata: a\nid: 7\n\ndata: b\n\n")
    # The last `id` carries over until another one replaces it.
    assert got == [RawEvent("start", "a", "7"), RawEvent("message", "b", "7")]


def test_parser_joins_data_lines_and_drops_comments_and_retry() -> None:
    got = _parse(b": hello\nretry: 10\ndata: one\ndata: two\nunknown: x\n\n")
    assert got == [RawEvent("message", "one\ntwo", None)]


def test_parser_handles_every_line_ending_and_split_chunks() -> None:
    got = _parse(b"data: a\r\n\r", b"\ndata: b\r", b"\rdata:c\n", b"\n")
    assert [e.data for e in got] == ["a", "b", "c"]


def test_parser_ends_a_cr_only_line_at_once_and_drops_a_split_lf() -> None:
    assert _parse(b"event: done\rdata: [DONE]\r\r") == [RawEvent("done", "[DONE]", None)]
    # A CR that ends one chunk and an LF that starts the next are one CRLF, not a blank line.
    assert _parse(b"data: a\r", b"\n\r\n") == [RawEvent("message", "a", None)]
    assert _parse(b"data: a\r", b"\ndata: b\r\n\r\n") == [RawEvent("message", "a\nb", None)]


def test_parser_strips_one_space_only_and_a_leading_bom() -> None:
    got = _parse("﻿data:  two spaces\n\n".encode())
    assert got == [RawEvent("message", " two spaces", None)]


def test_parser_dispatches_nothing_for_an_event_without_data() -> None:
    assert _parse(b"event: ping\n\n") == []
    # A field with no colon is a name with an empty value.
    assert _parse(b"data\n\n") == [RawEvent("message", "", None)]


def test_parser_holds_an_unfinished_event_until_its_blank_line() -> None:
    parser = SseParser()
    assert parser.feed(b"data: a\n") == []
    assert parser.feed(b"\n") == [RawEvent("message", "a", None)]


def test_parser_ignores_an_id_with_a_null() -> None:
    assert _parse(b"id: a\0b\ndata: x\n\n") == [RawEvent("message", "x", None)]


def test_media_type_and_until_label() -> None:
    assert media_type({"content-type": "Text/Event-Stream; charset=utf-8"}) == "text/event-stream"
    assert media_type({}) == ""
    assert until_label(StreamUntil(event="done")) == "`done`"
    assert until_label(StreamUntil(event="done", data="x")) == "`done` with the until data"
    assert until_label(StreamUntil(data="secret")) == "the until data marker"


# --- the load checks ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fields", "match"),
    [
        ({"stream": {"kind": "sse", "timeout": 5, "until": {}}}, "needs event, data, or both"),
        ({"stream": {"kind": "sse"}}, "timeout"),
        ({"stream": {"kind": "ws", "timeout": 5}}, "kind"),
        ({"stream": {"kind": "sse", "timeout": 5}, "saveBody": "b"}, "cannot go with saveBody"),
        ({"stream": {"kind": "sse", "timeout": 5}, "timeout": 3, "status": 200}, "timeout"),
        ({"stream": {"kind": "sse", "timeout": 5}, "requestTimeout": 3}, "requestTimeout"),
        ({"stream": {"kind": "sse", "timeout": 5}, "status": 404}, "only 2xx"),
        ({"saveEvents": "chat"}, "saveEvents requires a stream block"),
        (
            {"saveEventData": {"event": "done", "which": "last", "var": "v"}},
            "saveEventData requires a stream block",
        ),
        (
            {
                "stream": {"kind": "sse", "timeout": 5},
                "saveEventData": {"event": "done", "var": "v"},
            },
            "which",
        ),
        (
            {
                "stream": {"kind": "sse", "timeout": 5},
                "saveStatus": "v",
                "saveEventData": {"event": "done", "which": "last", "var": "v"},
            },
            "different variables",
        ),
    ],
)
def test_load_refuses(fields: dict[str, object], match: str) -> None:
    with pytest.raises(ValidationError, match=match):
        HttpRequest.model_validate({"url": "http://x", **fields})


def test_parallel_refuses_a_stream_child() -> None:
    child = {"http": {"url": "http://x", "stream": {"kind": "sse", "timeout": 5}}}
    with pytest.raises(ValidationError, match="stream is not supported inside parallel"):
        Scenario.model_validate(
            {
                "name": "s",
                "steps": [{"parallel": {"steps": [child, {"http": {"url": "http://y"}}]}}],
            }
        )


def test_idle_limit_defaults_to_the_timeout() -> None:
    http = _http("http://x", _stream("", timeout=7))
    assert http.stream is not None and http.stream.idle_limit == 7
    http = _http("http://x", _stream("", timeout=7, idleTimeout=2))
    assert http.stream is not None and http.stream.idle_limit == 2


# --- the reader: each row of the outcome table ----------------------------------------------------


def test_until_event_passes_and_closes_the_connection() -> None:
    script = Script(events("data: 1\n\n", "event: done\ndata: end\n\n"), hold=True)
    with serving(script) as url:
        recorder, _ = _run(_http(url, _stream(url, until={"event": "done"})))
        assert script.client_left.wait(2)
    saved = recorder.latest_stream("", 0)
    assert saved is not None and saved.complete
    assert [e.name for e in saved.events] == ["message", "done"]
    assert saved.until_position == 2 and saved.marker is None
    ex = recorder.snapshot_timed()[0][0]
    assert ex.status == 200 and ex.response_body is None and ex.error is None


def test_until_data_records_the_marker() -> None:
    script = Script(events("data: 1\n\n", "data: [DONE]\n\n"), hold=True)
    with serving(script) as url:
        recorder, _ = _run(_http(url, _stream(url, until={"data": "[DONE]"})))
    saved = recorder.latest_stream("", 0)
    assert saved is not None and saved.until_position == 2 and saved.marker == 2


def test_until_with_both_keys_needs_both_to_match() -> None:
    script = Script(events("event: done\ndata: no\n\n", "event: done\ndata: yes\n\n"), hold=True)
    with serving(script) as url:
        recorder, _ = _run(_http(url, _stream(url, until={"event": "done", "data": "yes"})))
    saved = recorder.latest_stream("", 0)
    assert saved is not None and saved.until_position == 2


def test_server_close_without_until_passes() -> None:
    with serving(Script(events("data: 1\n\n", "data: 2\n\n"))) as url:
        recorder, _ = _run(_http(url))
    saved = recorder.latest_stream("", 0)
    assert saved is not None and saved.complete and len(saved.events) == 2


def test_server_close_before_until_fails_and_keeps_the_events() -> None:
    with serving(Script(events("data: 1\n\n"))) as url:
        recorder = _fails(
            _http(url, _stream(url, until={"event": "done"})), "stream ended before `done`"
        )
    saved = recorder.latest_stream("", 0)
    assert saved is not None and not saved.complete and len(saved.events) == 1


def test_idle_timeout_fails() -> None:
    with serving(Script(events("data: 1\n\n"), hold=True)) as url:
        started = time.monotonic()
        _fails(_http(url, _stream(url, timeout=30, idleTimeout=0.3)), "no bytes arrived for 0.3s")
        assert time.monotonic() - started < 10  # well under the stream's own 30 s timeout


def test_keepalives_reset_idle_but_not_the_whole_timeout() -> None:
    script = Script(events("data: 1\n\n"), hold=True, keepalive_every=0.1)
    with serving(script) as url:
        started = time.monotonic()
        _fails(_http(url, _stream(url, timeout=2.5, idleTimeout=1.5)), "within its timeout of 2.5s")
        assert time.monotonic() - started < 30


def test_wrong_status_fails_before_reading() -> None:
    with serving(Script(events("data: 1\n\n"), status=500)) as url:
        recorder = _fails(_http(url), "expected a 2xx status for a stream, got 500")
    assert recorder.latest_stream("", 0) is None
    assert recorder.snapshot_timed()[0][0].status == 500


def test_configured_status_must_match() -> None:
    with serving(Script(events("data: 1\n\n"), status=200)) as url:
        _fails(_http(url, status=201), r"expected status 201, got 200")
    with serving(Script(events("data: 1\n\n"), status=202)) as url:
        _run(_http(url, status=[201, 202]))


def test_wrong_media_type_fails() -> None:
    with serving(Script(events("data: 1\n\n"), content_type="application/json")) as url:
        _fails(_http(url), "expected media type text/event-stream, got application/json")


def test_media_type_ignores_case_and_parameters() -> None:
    script = Script(events("data: 1\n\n"), content_type="Text/Event-Stream; charset=utf-8")
    with serving(script) as url:
        _run(_http(url))


def test_max_events_fails_and_keeps_what_fit() -> None:
    with serving(Script(events("data: 1\n\ndata: 2\n\ndata: 3\n\n"))) as url:
        recorder = _fails(_http(url, _stream(url, maxEvents=2)), r"crossed maxEvents \(2\)")
    saved = recorder.latest_stream("", 0)
    assert saved is not None and len(saved.events) == 2


def test_max_bytes_fails() -> None:
    with serving(Script(events("data: 1234567890\n\n"))) as url:
        _fails(_http(url, _stream(url, maxBytes=5)), r"crossed maxBytes \(5\)")


def test_cancellation_raises_run_cancelled() -> None:
    flag = threading.Event()
    with serving(Script(events("data: 1\n\n"), hold=True)) as url:
        threading.Timer(0.2, flag.set).start()
        started = time.monotonic()
        with pytest.raises(RunCancelled):
            http_handler._do_http(_http(url, _stream(url, timeout=60)), {}, None, flag.is_set)
        assert time.monotonic() - started < 30  # well under the stream's own 60 s timeout


def test_connection_refused_fails_with_an_exchange() -> None:
    with serving(Script()) as url:
        pass  # the port is free again once the server stops
    recorder = _fails(_http(url), "stream failed")
    ex = recorder.snapshot_timed()[0][0]
    assert ex.status is None and ex.error is not None
    assert recorder.latest_stream("", 0) is None


def test_post_body_and_headers_are_sent() -> None:
    script = Script(events("data: 1\n\n"))
    with serving(script) as url:
        _run(
            _http(
                url,
                method="POST",
                headers={"Accept": "text/event-stream"},
                body='{"m": 1}',
            )
        )
    assert script.requests[0]["accept"] == "text/event-stream"
    assert "last-event-id" not in script.requests[0]


def test_save_status_holds_the_stream_status() -> None:
    with serving(Script(events("data: 1\n\n"))) as url:
        _, out = _run(_http(url, saveStatus="st"))
    assert out == {"vars.st": "200"}


def test_events_carry_offsets_and_ids() -> None:
    with serving(Script(events("id: 1\ndata: a\n\n", "id: 2\ndata: b\n\n"), pause=0.05)) as url:
        recorder, _ = _run(_http(url))
    saved = recorder.latest_stream("", 0)
    assert saved is not None
    assert [e.id for e in saved.events] == ["1", "2"]
    assert [e.position for e in saved.events] == [1, 2]
    assert 0 < saved.events[0].offset_ms <= saved.events[1].offset_ms


def test_no_recorder_still_runs() -> None:
    with serving(Script(events("data: 1\n\n"))) as url:
        http_handler._do_http(_http(url, saveEvents="x"), {})


def test_disallowed_protocol_fails() -> None:
    recorder = _fails(_http("ftp://x"), "only http/https")
    assert recorder.snapshot_timed()[0][0].error is not None


# --- saveEventData --------------------------------------------------------------------------------


def _with_data(url: str, which: str, until: dict[str, str] | None = None) -> HttpRequest:
    stream = _stream(url) if until is None else _stream(url, until=until)
    return _http(url, stream, saveEventData={"event": "message", "which": which, "var": "got"})


_THREE = events("data: one\n\n", "event: other\ndata: x\n\n", "data: two\n\n", "data: [DONE]\n\n")


@pytest.mark.parametrize(("which", "want"), [("first", "one"), ("last", "[DONE]")])
def test_save_event_data_picks_first_or_last(which: str, want: str) -> None:
    with serving(Script(_THREE)) as url:
        _, out = _run(_with_data(url, which))
    assert out == {"vars.got": want}


def test_save_event_data_skips_the_until_data_marker() -> None:
    with serving(Script(_THREE, hold=True)) as url:
        _, out = _run(_with_data(url, "last", until={"data": "[DONE]"}))
    assert out == {"vars.got": "two"}


def test_save_event_data_keeps_an_until_event_match() -> None:
    wire = events("data: one\n\n", "event: done\ndata: final\n\n")
    with serving(Script(wire, hold=True)) as url:
        http = _http(
            url,
            _stream(url, until={"event": "done"}),
            saveEventData={"event": "done", "which": "last", "var": "got"},
        )
        _, out = _run(http)
    assert out == {"vars.got": "final"}


def test_save_event_data_fails_on_a_missing_event_and_still_saves_the_list() -> None:
    with serving(Script(events("event: other\ndata: x\n\n"))) as url:
        http = _http(
            url,
            _stream(url),
            saveEvents="chat",
            saveEventData={"event": "done", "which": "first", "var": "got"},
        )
        recorder = _fails(http, "saveEventData found no 'done' event")
    saved = recorder.streams.get("chat")
    assert saved is not None and len(saved.events) == 1


def test_save_event_data_with_no_bindings_stores_nothing() -> None:
    with serving(Script(_THREE)) as url:
        http_handler._do_http(_with_data(url, "first"), None)


def test_a_secret_bearing_stream_marks_its_data_and_variable_secret() -> None:
    from bajutsu.common.evidence.stream_events import SavedStream, StreamEvent
    from bajutsu.common.orchestrator.actions.handlers.http import record_http_secret
    from bajutsu.common.orchestrator.types import DerivedSecrets

    spec = _http(
        "http://x",
        headers={"Authorization": "${secrets.TOKEN}"},
        saveEventData={"event": "message", "which": "last", "var": "got"},
    )
    derived = DerivedSecrets()
    saved = SavedStream([StreamEvent(1, "message", "fixture-received-value", None, 0.0)])
    record_http_secret(
        spec, None, {"vars.got": "fixture-received-value"}, derived, completed=True, events=saved
    )
    assert "got" in derived.secret_vars and "got" in derived.unquotable
    assert "fixture-received-value" in derived.values
    # A later step without a secret clears the marks it set.
    plain = _http("http://x", saveEventData={"event": "message", "which": "last", "var": "got"})
    record_http_secret(plain, None, {}, derived, completed=True)
    assert "got" not in derived.secret_vars and "got" not in derived.unquotable


def test_a_failed_step_keeps_earlier_marks_and_skips_an_unbound_variable() -> None:
    from bajutsu.common.orchestrator.actions.handlers.http import (
        flag_saved_body,
        record_http_secret,
    )
    from bajutsu.common.orchestrator.types import DerivedSecrets

    data = {"event": "message", "which": "last", "var": "got"}
    derived = DerivedSecrets()
    derived.unquotable.add("got")
    derived.secret_vars.add("got")
    plain = _http("http://x", saveEventData=data)
    # Only a completed step clears an earlier mark, so a failed one leaves it.
    flag_saved_body(plain, derived, completed=False)
    record_http_secret(plain, None, {}, derived, completed=False)
    assert "got" in derived.unquotable and "got" in derived.secret_vars
    # A secret-bearing step that failed before binding its variable marks nothing new.
    secret = _http("http://x", headers={"Authorization": "${secrets.TOKEN}"}, saveEventData=data)
    fresh = DerivedSecrets()
    record_http_secret(secret, None, {}, fresh, completed=False)
    assert "got" not in fresh.secret_vars


# --- the reader's race handling -----------------------------------------------------------------


class _RaisingResponse:
    def read1(self, _n: int) -> bytes:
        raise RuntimeError("closed mid-read")

    def close(self) -> None:
        pass


def _read_with_a_raising_response(
    monkeypatch: pytest.MonkeyPatch, *, stopped: bool
) -> list[tuple[str, Any]]:
    import queue
    import urllib.request

    from bajutsu.common.orchestrator.actions.handlers import http_open, http_sse

    monkeypatch.setattr(http_open, "open_url", lambda *a, **k: _RaisingResponse())
    out: queue.Queue[tuple[str, Any]] = queue.Queue()
    stop = threading.Event()
    if stopped:
        # Set only once the response is open, as the step does when it leaves mid-read.
        real_put = out.put

        def put(item: tuple[str, Any]) -> None:
            real_put(item)
            if item[0] == "open":
                stop.set()

        monkeypatch.setattr(out, "put", put)
    http_sse._reader(urllib.request.Request("http://x.invalid/"), 1.0, out, stop)
    return list(out.queue)


def test_reader_reports_an_unexpected_read_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    msgs = _read_with_a_raising_response(monkeypatch, stopped=False)
    assert [m[0] for m in msgs] == ["open", "error"]


def test_reader_stays_quiet_about_a_failure_after_the_step_left(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    msgs = _read_with_a_raising_response(monkeypatch, stopped=True)
    assert [m[0] for m in msgs] == ["open"]
