"""The websocket step's worker-thread edges, driven with a fake client so no timing decides them."""

from __future__ import annotations

import threading
from typing import Any

import pytest

from bajutsu.common.cancellation import RunCancelled

pytest.importorskip("websockets")

from bajutsu.common.orchestrator.actions.handlers import websocket as ws


class _Client:
    """Stands in for `websockets.sync.client`; `connect` runs `behave` on the worker thread."""

    def __init__(self, behave: Any) -> None:
        self._behave = behave

    def connect(self, *_a: Any, **_k: Any) -> Any:
        return self._behave()


class _Conn:
    def __init__(self) -> None:
        self.closed = threading.Event()

    def close(self) -> None:
        self.closed.set()


def test_a_handshake_still_open_at_the_deadline_is_abandoned_and_closed_when_it_lands(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    release = threading.Event()
    conn = _Conn()

    def behave() -> _Conn:
        release.wait(5)
        return conn

    monkeypatch.setattr(ws, "_import_client", lambda: _Client(behave))
    with pytest.raises(ws._WebsocketError, match="did not open before the deadline"):
        ws._connect("ws://x", {}, lambda: 0.0, lambda: False)
    release.set()
    # The late connection is closed by the worker, not leaked.
    assert conn.closed.wait(5)


def test_a_handshake_error_is_re_raised_as_the_steps_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def behave() -> Any:
        raise ConnectionRefusedError

    monkeypatch.setattr(ws, "_import_client", lambda: _Client(behave))
    with pytest.raises(ws._WebsocketError, match="cannot connect"):
        ws._connect("ws://x", {}, lambda: 5.0, lambda: False)


def test_a_send_that_raises_is_re_raised_to_the_waiting_step() -> None:
    class _Boom:
        def send(self, _payload: Any) -> None:
            raise RuntimeError("send failed")

    with pytest.raises(RuntimeError, match="send failed"):
        ws._send_all(_Boom(), ["a"], ws._Exchange(), lambda: 5.0, lambda: False)


def test_a_peer_that_closes_mid_send_ends_the_sends_without_an_error() -> None:
    # The step tests cover this only when the peer's close happens to beat the send, so the branch
    # ran on some gate runs and not on others. A send that raises the close makes it run every time.
    from websockets import exceptions

    exchange = ws._Exchange()

    class _Closing:
        def send(self, payload: Any) -> None:
            if payload == "b":
                raise exceptions.ConnectionClosedOK(None, None)

    closed = ws._send_all(_Closing(), ["a", "b", "c"], exchange, lambda: 5.0, lambda: False)
    assert isinstance(closed, exceptions.ConnectionClosedOK)

    # The frame sent before the close is recorded; the one that met it, and the rest, are not.
    assert [e["payload"] for e in exchange.entries] == ["a"]


@pytest.mark.parametrize("ending", ["cancel", "deadline"])
def test_a_connection_that_opens_as_the_wait_gives_up_is_closed(
    monkeypatch: pytest.MonkeyPatch, ending: str
) -> None:
    release = threading.Event()
    conn = _Conn()

    def behave() -> _Conn:
        release.wait(5)
        return conn

    def finish_handshake() -> None:
        # The worker hands the connection over between the wait's check and its give-up.
        release.set()
        for thread in threading.enumerate():
            if thread.name == "bajutsu-websocket-connect":
                thread.join(5)

    def cancelled() -> bool:
        if ending != "cancel":
            return False
        finish_handshake()
        return True

    def left() -> float:
        if ending != "deadline" or threading.current_thread() is not threading.main_thread():
            return 5.0
        finish_handshake()
        return 0.0

    monkeypatch.setattr(ws, "_import_client", lambda: _Client(behave))
    expected = RunCancelled if ending == "cancel" else ws._WebsocketError
    with pytest.raises(expected):
        ws._connect("ws://x", {}, left, cancelled)
    assert conn.closed.is_set()


def test_an_invalid_proxy_failure_does_not_quote_the_address() -> None:
    from websockets import exceptions

    error = exceptions.InvalidProxy("ftp://alice:pr0xy-pass@proxy.test", "unsupported scheme")

    failure = ws._connect_failure(error)

    assert isinstance(failure, ws._WebsocketError)
    assert str(failure) == "websocket: the configured proxy address is not valid"
