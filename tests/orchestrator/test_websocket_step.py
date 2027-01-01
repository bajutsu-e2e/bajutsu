"""The `websocket` step against a local WebSocket server (BE-0533 units 2 and 3).

Covers the match, the deadline, a refused handshake, a peer close, both caps, the saved values, and
the evidence entries, each against a real `websockets` server on the loopback interface.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http import HTTPStatus
from pathlib import Path
from typing import Any

import pytest

from bajutsu.common.cancellation import RunCancelled
from bajutsu.common.drivers import base
from bajutsu.common.orchestrator.actions.handlers.websocket import (
    EVIDENCE_CAP,
    MAX_UNMATCHED_FRAMES,
    _do_websocket,
    bound_entries,
)
from bajutsu.common.scenario import Websocket

server_mod = pytest.importorskip("websockets.sync.server")

Handler = Callable[[Any], None]


@contextmanager
def _serve(handler: Handler, process_request: Callable[..., Any] | None = None) -> Iterator[str]:
    with server_mod.serve(handler, "127.0.0.1", 0, process_request=process_request) as srv:
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"ws://127.0.0.1:{srv.socket.getsockname()[1]}"
        finally:
            srv.shutdown()
            thread.join(2)


def _step(url: str, **over: Any) -> Websocket:
    data: dict[str, Any] = {
        "url": url,
        "until": {"json": [{"path": "type", "equals": "ready"}]},
        "timeout": 5,
        **over,
    }
    return Websocket.model_validate(data)


def _run(ws: Websocket, bindings: dict[str, str] | None = None) -> list[dict[str, Any]]:
    seen: list[dict[str, Any]] = []
    _do_websocket(ws, bindings, on_exchange=seen.extend)
    return seen


def _hello_ready(conn: Any) -> None:
    assert json.loads(conn.recv())["type"] == "hello"
    conn.send(json.dumps({"type": "ready", "id": 7}))


def test_a_ready_reply_passes_and_both_directions_are_recorded() -> None:
    with _serve(_hello_ready) as url:
        entries = _run(_step(url, send=[{"json": {"type": "hello", "version": 1}}]))
    assert [(e["direction"], e["kind"]) for e in entries] == [
        ("sent", "text"),
        ("received", "text"),
    ]
    assert json.loads(entries[0]["payload"]) == {"type": "hello", "version": 1}
    assert entries[0]["time"] and entries[1]["time"]


def test_saved_values_hold_the_frames_and_the_match() -> None:
    def handler(conn: Any) -> None:
        conn.send("progress")
        conn.send(b"\x00\x01\x02")
        conn.send(json.dumps({"type": "ready"}))

    bindings: dict[str, str] = {}
    with _serve(handler) as url:
        _run(_step(url, saveMessages="all", saveMatched="hit"), bindings)
    all_frames = json.loads(bindings["vars.all"])
    assert all_frames == [
        "progress",
        {"size": 3, "sha256": hashlib.sha256(b"\x00\x01\x02").hexdigest()},
        '{"type": "ready"}',
    ]
    assert json.loads(bindings["vars.hit"]) == {"type": "ready"}


def test_an_error_with_an_agreed_code_matches_two_conditions() -> None:
    def handler(conn: Any) -> None:
        conn.send(json.dumps({"type": "error", "code": "OTHER"}))
        conn.send(json.dumps({"type": "error", "code": "INVALID_CONFIG"}))

    until = {
        "json": [
            {"path": "type", "equals": "error"},
            {"path": "code", "in": ["INVALID_CONFIG"]},
        ]
    }
    bindings: dict[str, str] = {}
    with _serve(handler) as url:
        _run(_step(url, until=until, saveMatched="m"), bindings)
    assert json.loads(bindings["vars.m"])["code"] == "INVALID_CONFIG"


def test_a_numeric_value_compares_as_json_text() -> None:
    def handler(conn: Any) -> None:
        conn.send(json.dumps({"n": 3, "ok": True}))

    with _serve(handler) as url:
        _run(
            _step(url, until={"json": [{"path": "n", "equals": 3}, {"path": "ok", "equals": True}]})
        )


def test_a_text_condition_matches_by_substring_and_by_pattern() -> None:
    with _serve(lambda c: c.send("hello world")) as url:
        _run(_step(url, until={"text": {"contains": "lo wo"}}))
        _run(_step(url, until={"text": {"matches": r"^hello \w+$"}}))


def test_a_token_in_until_substitutes_at_run_time() -> None:
    with _serve(lambda c: c.send(json.dumps({"id": "a.b"}))) as url:
        _run(
            _step(url, until={"json": [{"path": "id", "equals": "${vars.want}"}]}),
            {"vars.want": "a.b"},
        )


def test_an_unbound_token_fails_without_connecting() -> None:
    ws = _step("ws://127.0.0.1:1", until={"text": {"contains": "${vars.nope}"}})
    with pytest.raises(base.SelectorError, match=r"no value is bound for \$\{vars.nope\}"):
        _run(ws)


def test_a_send_file_goes_out_as_a_binary_frame(tmp_path: Path) -> None:
    got: list[bytes] = []

    def handler(conn: Any) -> None:
        got.append(conn.recv())
        conn.send("done")

    ws = _step("ws://x", until={"text": {"contains": "done"}}, send=[{"file": "f.bin"}])
    fixture = tmp_path / "f.bin"
    fixture.write_bytes(b"\x00\xffabc")
    assert ws.send is not None
    ws.send[0].set_resolved(fixture)
    with _serve(handler) as url:
        ws = ws.model_copy(update={"url": url})
        entries = _run(ws)
    assert got == [b"\x00\xffabc"]
    assert entries[0]["kind"] == "binary"
    assert entries[0]["payload"] == {
        "size": 5,
        "sha256": hashlib.sha256(b"\x00\xffabc").hexdigest(),
    }


def test_an_unresolved_send_file_fails() -> None:
    ws = _step("ws://127.0.0.1:1", send=[{"file": "f.bin"}])
    with pytest.raises(base.SelectorError, match="was not resolved"):
        _run(ws)


def test_headers_reach_the_server() -> None:
    seen: dict[str, str] = {}

    def handler(conn: Any) -> None:
        seen["origin"] = conn.request.headers["Origin"]
        conn.send(json.dumps({"type": "ready"}))

    with _serve(handler) as url:
        _run(_step(url, headers={"Origin": "https://app.example.test"}))
    assert seen["origin"] == "https://app.example.test"


def test_a_send_that_blocks_runs_into_the_deadline_and_is_unblocked() -> None:
    import time

    from bajutsu.common.orchestrator.actions.handlers.websocket import _Exchange, _send_all

    release = threading.Event()

    class _Socket:
        def shutdown(self, _how: int) -> None:
            release.set()

    class _Conn:
        socket = _Socket()

        def send(self, _payload: object) -> None:
            release.wait(10)  # a peer that stopped reading: the buffer is full

    start = time.monotonic()
    with pytest.raises(base.SelectorError, match="not all sent before the deadline"):
        _send_all(
            _Conn(),
            ["x"],
            _Exchange(),
            lambda: 0.3 - (time.monotonic() - start),
            lambda: False,
        )
    assert release.is_set() and time.monotonic() - start < 9  # under the peer's 10 s stall


def test_nothing_to_send_never_reports_a_send_failure() -> None:
    from bajutsu.common.orchestrator.actions.handlers.websocket import _Exchange, _send_all

    # Past the deadline already, as after a handshake that finished in the last slice.
    _send_all(object(), [], _Exchange(), lambda: -1.0, lambda: False)


def test_a_send_that_blocks_ends_on_cancellation() -> None:
    from bajutsu.common.cancellation import RunCancelled
    from bajutsu.common.orchestrator.actions.handlers.websocket import _Exchange, _send_all

    release = threading.Event()

    class _Socket:
        def shutdown(self, _how: int) -> None:
            release.set()

    class _Conn:
        socket = _Socket()

        def send(self, _payload: object) -> None:
            release.wait(10)

    with pytest.raises(RunCancelled):
        _send_all(_Conn(), ["x"], _Exchange(), lambda: 60.0, lambda: True)
    assert release.is_set()


def test_a_header_with_a_line_break_fails_without_quoting_it() -> None:
    ws = _step("ws://127.0.0.1:1", headers={"X-A": "secret\r\nInjected: 1"})
    with pytest.raises(base.SelectorError, match="a header holds a line break") as info:
        _run(ws)
    assert "secret" not in str(info.value)


def test_a_server_that_never_answers_runs_into_the_deadline() -> None:
    def handler(conn: Any) -> None:
        conn.send("one")
        conn.send(b"two")
        conn.send("three secret-ish")
        threading.Event().wait(10)

    with _serve(handler) as url:
        seen: list[dict[str, Any]] = []
        with pytest.raises(base.SelectorError, match=r"no frame matched within 2s") as info:
            _do_websocket(_step(url, timeout=2), None, on_exchange=seen.extend)
    assert "3 frame(s) received" in str(info.value)
    assert "three secret-ish" in str(info.value)
    assert len(seen) == 3


def test_a_server_that_never_answers_the_handshake_runs_into_the_deadline() -> None:
    import socket

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    try:
        ws = _step(f"ws://127.0.0.1:{sock.getsockname()[1]}", timeout=0.5)
        with pytest.raises(base.SelectorError, match="did not open before the deadline"):
            _run(ws)
    finally:
        sock.close()


def test_a_refused_handshake_names_the_status_and_not_the_body() -> None:
    def refuse(connection: Any, request: Any) -> Any:
        return connection.respond(HTTPStatus.FORBIDDEN, "token=hunter2\n")

    with (
        _serve(lambda c: None, process_request=refuse) as url,
        pytest.raises(base.SelectorError, match="refused the handshake with HTTP 403") as info,
    ):
        _run(_step(url))
    assert "hunter2" not in str(info.value)


def test_a_connection_that_cannot_open_fails_by_kind() -> None:
    with pytest.raises(base.SelectorError, match="cannot connect"):
        _run(_step("ws://127.0.0.1:1"))


def test_a_peer_close_before_a_match_names_the_code() -> None:
    def handler(conn: Any) -> None:
        conn.send("not yet")
        conn.close(4001)

    with _serve(handler) as url:
        seen: list[dict[str, Any]] = []
        with pytest.raises(
            base.SelectorError, match=r"closed the connection \(code 4001\)"
        ) as info:
            _do_websocket(_step(url), None, on_exchange=seen.extend)
    assert "1 frame(s) received" in str(info.value)
    assert len(seen) == 1


def test_a_frame_received_before_the_close_still_matches() -> None:
    def handler(conn: Any) -> None:
        conn.send(json.dumps({"type": "ready"}))
        conn.close()

    with _serve(handler) as url:
        _run(_step(url))


def test_a_match_after_the_peer_closed_mid_send_fails() -> None:
    from websockets import exceptions

    from bajutsu.common.orchestrator.actions.handlers.websocket import (
        _Exchange,
        _Matcher,
        _receive,
    )

    class _Closed:
        protocol = None

        def send(self, payload: Any) -> None:
            if payload == "b":
                raise exceptions.ConnectionClosedOK(None, None)

        def recv(self, timeout: float) -> str:
            return "ready"  # sent by the peer before it closed

    matcher = _Matcher()
    matcher.contains = "ready"
    with pytest.raises(base.SelectorError, match="before every frame was sent"):
        _receive(_Closed(), matcher, ["a", "b"], _Exchange(), lambda: 5.0, lambda: False, 5.0, repr)


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (1009, "a frame is larger than the 1048576-byte limit"),
        (
            1007,
            r"broke the WebSocket protocol \(closed with code 1007\) before every frame was sent",
        ),
        (1011, r"peer closed the connection .*before every frame was sent; 1 frame\(s\) received"),
    ],
)
def test_a_short_send_keeps_the_diagnosis_of_the_close(code: int, expected: str) -> None:
    from websockets import exceptions
    from websockets.frames import Close

    from bajutsu.common.orchestrator.actions.handlers.websocket import (
        _Exchange,
        _Matcher,
        _receive,
    )

    class _Closed:
        protocol = None

        def send(self, _payload: Any) -> None:
            # This side started the close, as the client library does over a bad frame.
            raise exceptions.ConnectionClosedError(None, Close(code, ""), None)

        def recv(self, timeout: float) -> str:
            return "ready"  # buffered before the frame that closed the connection

    matcher = _Matcher()
    matcher.contains = "ready"
    with pytest.raises(base.SelectorError, match=expected):
        _receive(_Closed(), matcher, ["a"], _Exchange(), lambda: 5.0, lambda: False, 5.0, repr)


def test_the_thousand_and_first_unmatched_frame_fails() -> None:
    def handler(conn: Any) -> None:
        for i in range(MAX_UNMATCHED_FRAMES + 1):
            conn.send(f"frame {i}")

    with (
        _serve(handler) as url,
        pytest.raises(base.SelectorError, match=f"more than {MAX_UNMATCHED_FRAMES} frames") as info,
    ):
        _run(_step(url))
    assert f"frame {MAX_UNMATCHED_FRAMES}" in str(info.value)


def test_the_cap_never_fails_a_frame_that_matches() -> None:
    def handler(conn: Any) -> None:
        for i in range(MAX_UNMATCHED_FRAMES):
            conn.send(f"frame {i}")
        conn.send(json.dumps({"type": "ready"}))

    bindings: dict[str, str] = {}
    with _serve(handler) as url:
        _run(_step(url, saveMessages="all"), bindings)
    assert len(json.loads(bindings["vars.all"])) == MAX_UNMATCHED_FRAMES + 1


def test_a_frame_over_one_mebibyte_fails_with_the_limit() -> None:
    def handler(conn: Any) -> None:
        conn.send("x" * ((1 << 20) + 1))

    with (
        _serve(handler) as url,
        pytest.raises(base.SelectorError, match="larger than the 1048576-byte limit"),
    ):
        _run(_step(url))


def test_a_cancelled_run_leaves_the_wait_and_still_records() -> None:
    def handler(conn: Any) -> None:
        conn.send("hi")
        threading.Event().wait(3)

    polls = {"n": 0}

    def cancelled() -> bool:
        polls["n"] += 1
        return polls["n"] > 8

    with _serve(handler) as url:
        seen: list[dict[str, Any]] = []
        with pytest.raises(RunCancelled):
            _do_websocket(_step(url), None, cancelled=cancelled, on_exchange=seen.extend)
    assert [e["direction"] for e in seen] == ["received"]


def test_a_run_cancelled_during_the_handshake_is_noticed() -> None:
    import socket

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    try:
        with pytest.raises(RunCancelled):
            _do_websocket(
                _step(f"ws://127.0.0.1:{sock.getsockname()[1]}"), None, cancelled=lambda: True
            )
    finally:
        sock.close()


def test_a_url_with_the_wrong_scheme_after_substitution_fails() -> None:
    ws = _step("${vars.base}/ws")
    with pytest.raises(base.SelectorError, match="ws:// or wss://"):
        _do_websocket(ws.model_copy(update={"url": "http://x/ws"}), None)


def test_a_malformed_address_fails_by_kind() -> None:
    with pytest.raises(base.SelectorError, match="not a valid WebSocket address"):
        _run(_step("ws://"))


@pytest.mark.parametrize(
    "url", ["ws://127.0.0.1:99999", "ws://127.0.0.1:abc", "ws://[::1", f"ws://{'a' * 70}.é.invalid"]
)
def test_an_address_the_client_cannot_parse_fails_as_the_step(url: str) -> None:
    with pytest.raises(base.SelectorError, match="not valid for a handshake"):
        _run(_step(url))


def test_the_evidence_cut_leaves_a_masked_prefix_alone() -> None:
    entries = [
        {"direction": "received", "kind": "text", "payload": "a" * (EVIDENCE_CAP + 10)},
        {"direction": "received", "kind": "binary", "payload": {"size": 1, "sha256": "x"}},
    ]
    cut = bound_entries(entries)
    assert len(cut[0]["payload"]) == EVIDENCE_CAP
    assert cut[1]["payload"] == {"size": 1, "sha256": "x"}
    assert bound_entries({"not": "a list"}) == {"not": "a list"}


# --- through the run loop: the evidence file, masking, and secret flagging ---


def _loop_scenario(url: str, **over: Any) -> Any:
    from _orch import _scenario

    step = {
        "websocket": {
            "url": url,
            "until": {"text": {"contains": "ready"}},
            "timeout": 5,
            **over,
        }
    }
    return _scenario({"name": "ws", "steps": [step]})


def _run_loop(tmp_path: Path, scenario: Any, **kwargs: Any) -> Any:
    from _orch import FakeClock

    from bajutsu.common.drivers.fake import FakeDriver
    from bajutsu.common.evidence import FileSink
    from bajutsu.common.orchestrator import run_scenario

    sink = FileSink(tmp_path / "run", secrets=kwargs.pop("secrets", None))
    return run_scenario(FakeDriver([]), scenario, clock=FakeClock(), sink=sink, **kwargs)


def test_the_run_loop_writes_the_evidence_file_masked_before_the_cut(tmp_path: Path) -> None:
    secret = "s3cr3t-token-value"
    # The secret starts inside the cap and ends past it: a cut made first would leave a prefix that
    # no masking recognizes.
    reply = "a" * (EVIDENCE_CAP - 6) + secret + " ready"

    with _serve(lambda c: c.send(reply)) as url:
        result = _run_loop(tmp_path, _loop_scenario(url), secrets=[secret])
    assert result.ok
    doc = json.loads((tmp_path / "run" / "ws" / "step0" / "websocket-0.json").read_text())
    assert secret not in json.dumps(doc) and "s3cr3t" not in json.dumps(doc)
    assert len(doc[0]["payload"]) <= EVIDENCE_CAP
    names = [a.name for o in result.steps for a in o.artifacts]
    assert "ws/step0/websocket-0.json" in names


def test_a_token_the_peer_returns_is_masked_in_the_steps_own_evidence(tmp_path: Path) -> None:
    # Plain words, so the repository's own secret scan stays quiet.
    credential, received = "fixture-credential-value", "fixture-received-value"
    reply = json.dumps({"type": "ready", "session": received})
    with _serve(lambda c: c.send(reply)) as url:
        scenario = _loop_scenario(
            url,
            headers={"Authorization": "Bearer ${secrets.T}"},
            until={"json": [{"path": "type", "equals": "ready"}]},
            saveMatched="reply",
        )
        result = _run_loop(
            tmp_path, scenario, bindings={"secrets.T": credential}, secrets=[credential]
        )
    assert result.ok
    text = (tmp_path / "run" / "ws" / "step0" / "websocket-0.json").read_text()
    assert credential not in text and received not in text


def test_a_token_in_an_unsaved_or_unmatched_frame_is_masked_too(tmp_path: Path) -> None:
    credential, early = "fixture-credential-value", "fixture-early-token-value"

    def handler(conn: Any) -> None:
        conn.send(json.dumps({"type": "hello", "session": early}))
        conn.send("ready")

    with _serve(handler) as url:
        scenario = _loop_scenario(
            url,
            headers={"Authorization": "Bearer ${secrets.T}"},
            saveMessages="all",
        )
        result = _run_loop(
            tmp_path, scenario, bindings={"secrets.T": credential}, secrets=[credential]
        )
    assert result.ok
    text = (tmp_path / "run" / "ws" / "step0" / "websocket-0.json").read_text()
    assert credential not in text and early not in text


def test_a_failing_step_still_writes_its_evidence(tmp_path: Path) -> None:
    with _serve(lambda c: c.send("nope")) as url:
        result = _run_loop(
            tmp_path, _loop_scenario(url, until={"text": {"contains": "ready"}}, timeout=0.5)
        )
    assert not result.ok
    doc = json.loads((tmp_path / "run" / "ws" / "step0" / "websocket-0.json").read_text())
    assert doc[0]["payload"] == "nope"


def test_a_secret_bearing_connection_marks_what_it_saves(tmp_path: Path) -> None:
    from bajutsu.common.orchestrator.types import DerivedSecrets

    derived = DerivedSecrets()
    from bajutsu.common.orchestrator.actions.handlers.websocket import record_websocket_secret

    ws = Websocket.model_validate(
        {
            "url": "wss://x.test",
            "headers": {"Authorization": "Bearer ${secrets.T}"},
            "until": {"text": {"contains": "x"}},
            "timeout": 1,
            "saveMatched": "reply",
            "saveMessages": "all",
        }
    )
    record_websocket_secret(
        ws, [], {"vars.reply": "token-from-server", "vars.all": "[]"}, derived, completed=True
    )
    assert derived.secret_vars == {"reply", "all"}
    assert derived.unquotable == {"reply", "all"}
    assert derived.values == ["token-from-server"]
    plain = ws.model_copy(update={"headers": None})
    record_websocket_secret(plain, [], {"vars.reply": "x"}, derived, completed=False)
    assert derived.secret_vars == {"reply", "all"}  # a step that did not finish clears nothing
    record_websocket_secret(plain, [], {"vars.reply": "x"}, derived, completed=True)
    assert derived.secret_vars == set() and derived.unquotable == set()


def test_every_received_text_frame_is_registered_for_a_secret_bearing_step() -> None:
    from bajutsu.common.orchestrator.actions.handlers.websocket import record_websocket_secret
    from bajutsu.common.orchestrator.types import DerivedSecrets

    derived = DerivedSecrets()
    ws = _step("wss://x.test", headers={"Authorization": "Bearer ${secrets.T}"})
    exchange: list[dict[str, Any]] = [
        {"direction": "sent", "kind": "text", "payload": "hello-from-client"},
        {"direction": "received", "kind": "text", "payload": "early-token-frame"},
        {"direction": "received", "kind": "text", "payload": "short"},
        {"direction": "received", "kind": "binary", "payload": {"size": 1, "sha256": "x"}},
    ]
    # No `save*` at all, and a step that did not complete: both still register what arrived.
    record_websocket_secret(ws, exchange, {}, derived, completed=False)
    assert derived.values == ["early-token-frame"]
    plain = _step("wss://x.test")
    other = DerivedSecrets()
    record_websocket_secret(plain, exchange, {}, other, completed=True)
    assert other.values == []


def test_frames_past_the_masking_budget_leave_the_evidence_instead_of_going_unmasked() -> None:
    from bajutsu.common.orchestrator.actions.handlers import websocket as wsh
    from bajutsu.common.orchestrator.types import DerivedSecrets

    derived = DerivedSecrets()
    ws = _step("wss://x.test", headers={"Authorization": "Bearer ${secrets.T}"})
    chunk = "a" * (wsh.MAX_REGISTERED_BYTES // 2 + 1)
    exchange: list[dict[str, Any]] = [
        {"direction": "received", "kind": "text", "payload": chunk + str(i)} for i in range(3)
    ]
    wsh.record_websocket_secret(ws, exchange, {}, derived, completed=True)
    assert len(derived.values) == 1
    assert [e["payload"] for e in exchange[1:]] == [wsh._OMITTED, wsh._OMITTED]


def test_the_masking_count_is_capped_as_well_as_the_bytes() -> None:
    from bajutsu.common.orchestrator.actions.handlers import websocket as wsh
    from bajutsu.common.orchestrator.types import DerivedSecrets

    derived = DerivedSecrets()
    ws = _step("wss://x.test", headers={"Authorization": "Bearer ${secrets.T}"})
    cap = wsh.MAX_REGISTERED_BYTES // wsh.EVIDENCE_CAP
    exchange: list[dict[str, Any]] = [
        {"direction": "received", "kind": "text", "payload": f"frame-{i:05d}"}
        for i in range(cap + 5)
    ]
    wsh.record_websocket_secret(ws, exchange, {}, derived, completed=True)
    assert len(derived.values) == cap
    assert [e["payload"] for e in exchange[cap:]] == [wsh._OMITTED] * 5


def test_a_saved_value_past_the_byte_budget_is_still_a_masking_term() -> None:
    from bajutsu.common.orchestrator.actions.handlers import websocket as wsh
    from bajutsu.common.orchestrator.types import DerivedSecrets

    derived = DerivedSecrets()
    ws = _step(
        "wss://x.test", headers={"Authorization": "Bearer ${secrets.T}"}, saveMatched="token"
    )
    big = "t" * (wsh.MAX_REGISTERED_BYTES + 1)
    exchange: list[dict[str, Any]] = [{"direction": "received", "kind": "text", "payload": big}]
    wsh.record_websocket_secret(ws, exchange, {"vars.token": big}, derived, completed=True)
    assert derived.values == [big]


def test_a_secret_bearing_step_fails_when_its_saved_array_cannot_be_masked() -> None:
    from bajutsu.common.orchestrator.actions.handlers import websocket as wsh

    frame = "m" * (wsh.MAX_FRAME_BYTES // 2 + 1)

    def handler(conn: Any) -> None:
        for text in (frame, frame, "ready"):
            conn.send(text)

    with _serve(handler) as url:
        ws = _step(url, saveMessages="all", until={"text": {"contains": "ready"}})
        bindings: dict[str, str] = {}
        with pytest.raises(base.SelectorError, match=r"cannot be masked"):
            _do_websocket(ws, bindings, secret_bearing=True)
    assert bindings == {}


def test_a_step_without_a_secret_saves_a_large_array_untouched() -> None:
    from bajutsu.common.orchestrator.actions.handlers import websocket as wsh
    from bajutsu.common.orchestrator.types import DerivedSecrets

    frame = "m" * (wsh.MAX_FRAME_BYTES // 2 + 1)

    def handler(conn: Any) -> None:
        for text in (frame, frame, "ready"):
            conn.send(text)

    bindings: dict[str, str] = {}
    with _serve(handler) as url:
        ws = _step(url, saveMessages="all", until={"text": {"contains": "ready"}})
        _do_websocket(ws, bindings)
    assert len(bindings["vars.all"]) > wsh.MAX_FRAME_BYTES
    derived = DerivedSecrets()
    wsh.record_websocket_secret(ws, [], bindings, derived, completed=True)
    assert derived.values == [] and bindings["vars.all"] != wsh._OMITTED
    assert not wsh.is_secret_bearing(ws, derived)
    assert wsh.is_secret_bearing(_step("wss://x.test", headers={"A": "${secrets.T}"}), derived)


def test_a_step_without_saves_marks_nothing() -> None:
    from bajutsu.common.orchestrator.actions.handlers.websocket import record_websocket_secret
    from bajutsu.common.orchestrator.types import DerivedSecrets

    derived = DerivedSecrets()
    record_websocket_secret(_step("wss://x.test"), [], {}, derived, completed=True)
    assert derived.secret_vars == set()


def test_the_plain_action_path_runs_the_step_on_the_real_clock() -> None:
    from bajutsu.common.orchestrator.actions import _do_action
    from bajutsu.common.scenario import Step

    bindings: dict[str, str] = {}
    with _serve(lambda c: c.send(json.dumps({"type": "ready"}))) as url:
        step = Step.model_validate(
            {"websocket": _step(url, saveMatched="m").model_dump(by_alias=True)}
        )
        _do_action(None, step, None, None, bindings)  # type: ignore[arg-type]
    assert json.loads(bindings["vars.m"]) == {"type": "ready"}


# --- the remaining branches ---


def test_a_frame_without_the_path_or_not_json_does_not_match() -> None:
    def handler(conn: Any) -> None:
        conn.send("not json")
        conn.send(json.dumps({"other": 1}))
        conn.send(json.dumps({"type": "nope"}))
        conn.send(json.dumps({"type": "ready"}))

    bindings: dict[str, str] = {}
    with _serve(handler) as url:
        _run(_step(url, saveMessages="all"), bindings)
    assert len(json.loads(bindings["vars.all"])) == 4


def test_a_frame_nested_too_deeply_to_decode_is_only_a_frame_that_does_not_match() -> None:
    def handler(conn: Any) -> None:
        conn.send("[" * 200_000)
        conn.send(json.dumps({"type": "ready"}))

    with _serve(handler) as url:
        _run(_step(url))


@pytest.mark.parametrize("entry", [{"text": "a\ud800"}, {"json": {"a": "\ud800"}}])
def test_a_frame_that_cannot_be_encoded_fails_even_when_a_reply_would_match(
    entry: dict[str, Any],
) -> None:
    with (
        _serve(lambda c: c.send(json.dumps({"type": "ready"}))) as url,
        pytest.raises(base.SelectorError, match="send entry 2 holds text that is not valid"),
    ):
        _run(_step(url, send=[{"text": "ok"}, entry]))


def test_a_text_frame_that_is_not_utf8_is_not_reported_as_a_peer_close() -> None:
    from websockets.frames import Frame, Opcode

    def handler(conn: Any) -> None:
        conn.socket.sendall(Frame(Opcode.TEXT, b"\xff\xfe").serialize(mask=False))
        threading.Event().wait(3)

    with (
        _serve(handler) as url,
        pytest.raises(base.SelectorError, match=r"broke the WebSocket protocol .*code 1007"),
    ):
        _run(_step(url))


@pytest.mark.parametrize(
    ("rcvd_then_sent", "expected"),
    [(False, "broke the WebSocket protocol"), (True, "the peer closed the connection")],
)
def test_a_1007_close_is_attributed_to_the_side_that_started_it(
    rcvd_then_sent: bool, expected: str
) -> None:
    from websockets import exceptions
    from websockets.frames import Close

    from bajutsu.common.orchestrator.actions.handlers.websocket import _closed_failure

    class _Conn:
        protocol = None

    # Both close frames are present in each case: only the order tells who was at fault.
    error = exceptions.ConnectionClosedError(Close(1007, ""), Close(1007, ""), rcvd_then_sent)
    assert expected in str(_closed_failure(_Conn(), error, [], repr))


def test_a_deadline_with_only_binary_frames_names_none() -> None:
    def handler(conn: Any) -> None:
        conn.send(b"\x00")
        threading.Event().wait(3)

    with _serve(handler) as url, pytest.raises(base.SelectorError, match="no text frame received"):
        _run(_step(url, timeout=0.5))


def test_a_pattern_that_breaks_after_substitution_fails_without_quoting() -> None:
    ws = _step("ws://127.0.0.1:1", until={"text": {"matches": "(${vars.p}"}})
    with pytest.raises(base.SelectorError, match="does not compile") as info:
        _run(ws, {"vars.p": ""})
    assert "vars.p" not in str(info.value)


def test_a_path_segment_that_breaks_the_grammar_fails() -> None:
    ws = _step("ws://127.0.0.1:1", until={"json": [{"path": "a.${vars.k}", "equals": 1}]})
    with pytest.raises(base.SelectorError, match="path"):
        _run(ws, {"vars.k": "b.c"})


def test_an_unreadable_send_file_fails_by_kind(tmp_path: Path) -> None:
    ws = _step("ws://127.0.0.1:1", send=[{"file": "f.bin"}])
    assert ws.send is not None
    ws.send[0].set_resolved(tmp_path / "missing.bin")
    with pytest.raises(base.SelectorError, match=r"cannot read a send file \(FileNotFoundError\)"):
        _run(ws)


def test_a_missing_package_names_the_install_command(monkeypatch: pytest.MonkeyPatch) -> None:
    import builtins

    real = builtins.__import__

    def fake(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "websockets.sync":
            raise ImportError(name)
        return real(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake)
    with pytest.raises(base.SelectorError, match=r"bajutsu\[websocket\]"):
        _run(_step("ws://127.0.0.1:1"))


def test_a_run_cancelled_before_the_first_send_sends_nothing() -> None:
    seen: list[str] = []

    def handler(conn: Any) -> None:
        seen.append("connected")
        threading.Event().wait(1)

    polls = {"n": 0}

    def cancelled() -> bool:
        polls["n"] += 1
        return polls["n"] > 3

    with _serve(handler) as url, pytest.raises(RunCancelled):
        _do_websocket(_step(url, send=[{"text": "x"}]), None, cancelled=cancelled)


@pytest.mark.parametrize(
    ("error", "message"),
    [
        ("InvalidHandshake", "the handshake failed"),
        ("TimeoutError", "did not open before the deadline"),
        ("OSError", "cannot connect"),
    ],
)
def test_each_handshake_error_maps_to_a_message_without_quoting(error: str, message: str) -> None:
    from websockets import exceptions

    from bajutsu.common.orchestrator.actions.handlers.websocket import _connect_failure

    raised: dict[str, Exception] = {
        "InvalidHandshake": exceptions.InvalidHandshake("secret-detail"),
        "TimeoutError": TimeoutError("secret-detail"),
        "OSError": OSError("secret-detail"),
    }
    failure = _connect_failure(raised[error])
    assert message in str(failure) and "secret-detail" not in str(failure)


def test_an_unknown_handshake_error_passes_through() -> None:
    from bajutsu.common.orchestrator.actions.handlers.websocket import _connect_failure

    err = RuntimeError("boom")
    assert _connect_failure(err) is err


# --- the run loop's evidence recorder ---


def test_a_null_sink_records_nothing_and_the_step_still_passes() -> None:
    from _orch import FakeClock

    from bajutsu.common.drivers.fake import FakeDriver
    from bajutsu.common.orchestrator import run_scenario

    with _serve(lambda c: c.send("ready")) as url:
        result = run_scenario(FakeDriver([]), _loop_scenario(url), clock=FakeClock())
    assert result.ok
    assert [a.name for o in result.steps for a in o.artifacts if "websocket" in a.name] == []


def test_the_recorder_only_logs_without_a_sink_or_an_outcome_index() -> None:
    from bajutsu.common.orchestrator.loop._functions import _websocket_recorder

    entry = {"direction": "received", "kind": "text", "payload": "x"}
    for sink, step_id, index in ((None, "s", 0), (object(), None, 0), (object(), "s", None)):
        queue: list[Any] = []
        log: list[dict[str, Any]] = []
        _websocket_recorder(sink, [], step_id, index, queue, log)([entry])  # type: ignore[arg-type]
        assert log == [entry] and queue == []


@pytest.mark.parametrize(
    ("secret", "prefix"),
    [
        # Starts inside the cap and ends past it.
        ("s3cr3t-token-value", "a" * (EVIDENCE_CAP - 6)),
        # Holds characters `repr` would escape.
        ("pa\\ss'w\"ord", ""),
    ],
)
def test_the_failure_reason_masks_the_frame_before_it_cuts_and_quotes(
    tmp_path: Path, secret: str, prefix: str
) -> None:
    from bajutsu.common.evidence.redaction import Redactor

    with _serve(lambda c: c.send(prefix + secret)) as url:
        result = _run_loop(
            tmp_path,
            _loop_scenario(url, until={"text": {"contains": "never"}}),
            redactor=Redactor(None, values=[secret]),
        )
    assert not result.ok
    assert "last text frame: " in result.steps[0].reason
    assert secret[:4] not in result.steps[0].reason
    # The escape case leaks as the spelling `repr` gives, which `secret[:4]` cannot match.
    assert repr(secret)[1:-1] not in result.steps[0].reason


def test_a_secret_bearing_step_does_not_quote_the_received_frame(tmp_path: Path) -> None:
    with _serve(lambda c: c.send("issued-" + "t" * EVIDENCE_CAP)) as url:
        result = _run_loop(
            tmp_path,
            _loop_scenario(
                url,
                until={"text": {"contains": "never"}},
                headers={"x-key": "${secrets.key}"},
            ),
            bindings={"secrets.key": "abc12345"},
        )
    assert not result.ok
    assert "[omitted: this step sends a secret]" in result.steps[0].reason
    assert "issued-" not in result.steps[0].reason
