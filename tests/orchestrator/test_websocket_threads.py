"""The websocket step's worker-thread edges, driven with a fake client so no timing decides them."""

from __future__ import annotations

import threading
from typing import Any

import pytest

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
