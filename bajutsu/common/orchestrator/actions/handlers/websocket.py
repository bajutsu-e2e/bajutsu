"""The `websocket` step: open a connection, send frames, and receive until one matches (BE-0533).

A runner-side protocol step beside `http`: it speaks to a service, never through the app. The
verdict is a handshake result, a close code, a frame or size cap, the required deadline, or a
machine-checked match over frames. No model is involved and no fixed pause exists.

No error here quotes a header value, a substituted token, a proxy address, or a frame body other
than the last text frame a deadline, close, or cap report names. That frame is masked whole, then cut
to `EVIDENCE_CAP`, and a secret-bearing step does not quote it at all.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import socket
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from bajutsu.common.assertions.dict_match import json_text
from bajutsu.common.cancellation import CancelSource, RunCancelled, not_cancelled
from bajutsu.common.drivers import base
from bajutsu.common.orchestrator.actions._registry import _handler
from bajutsu.common.orchestrator.actions.handlers.http import (
    _MIN_DERIVED_BODY,
    _escaped_pattern,
    _operand_text,
)
from bajutsu.common.orchestrator.types import Clock, DerivedSecrets, RealClock
from bajutsu.common.scenario import Step, Websocket, WebsocketUntil
from bajutsu.common.scenario.interp import find_tokens, interpolate
from bajutsu.common.scenario.json_path import (
    JsonPathError,
    PathSeg,
    PathUnresolved,
    parse_path,
    resolve_path,
    substitute_path,
)

# The largest frame the client accepts, `max_size` of the `websockets` client (1 MiB).
MAX_FRAME_BYTES = 1 << 20
# Frames that do not match `until` before the step gives up; the 1,001st one fails it. A streaming
# peer therefore cannot grow `vars` or the evidence file without bound.
MAX_UNMATCHED_FRAMES = 1000
# A text payload is cut to this many characters in the evidence file and in any message that quotes
# a frame, after the run's masking has seen it whole.
EVIDENCE_CAP = 4096
# What one secret-bearing step may register as masking terms, in characters (BE-0524).
MAX_REGISTERED_BYTES = 256 * 1024
_OMITTED = "[omitted: over the masking budget of a secret-bearing step]"
# How long a wait on the connection lasts before the cancel source is read again (BE-0370).
_SLICE = 0.1
# How long a close handshake may take before the step abandons it; the verdict never depends on it.
_CLOSE_TIMEOUT = 2.0
_INSTALL_HINT = "install it with `pip install 'bajutsu[websocket]'`"


class _WebsocketError(base.SelectorError):
    """A failure whose message quotes no header value and no substituted token."""


@dataclass
class _Frame:
    """One received frame as the step keeps it."""

    text: str | None
    size: int
    sha256: str | None = None

    def saved(self) -> object:
        """What `saveMessages` / `saveMatched` store: the text, or a binary frame's size and digest."""
        if self.text is not None:
            return self.text
        return {"size": self.size, "sha256": self.sha256}


@dataclass
class _Exchange:
    """The step's record, kept whatever its ending, for the evidence file."""

    entries: list[dict[str, Any]] = field(default_factory=list)

    def add(self, direction: str, payload: str | bytes) -> None:
        stamp = datetime.now(UTC).isoformat(timespec="milliseconds")
        if isinstance(payload, str):
            self.entries.append(
                {"time": stamp, "direction": direction, "kind": "text", "payload": payload}
            )
        else:
            digest = hashlib.sha256(payload).hexdigest()
            self.entries.append(
                {
                    "time": stamp,
                    "direction": direction,
                    "kind": "binary",
                    "payload": {"size": len(payload), "sha256": digest},
                }
            )


def bound_entries(document: Any) -> Any:
    """Cut each text payload of a (masked) evidence document to `EVIDENCE_CAP` characters."""
    if not isinstance(document, list):
        return document
    for entry in document:
        payload = entry.get("payload") if isinstance(entry, dict) else None
        if isinstance(payload, str) and len(payload) > EVIDENCE_CAP:
            entry["payload"] = payload[:EVIDENCE_CAP]
    return document


@dataclass
class _Matcher:
    """`until`, substituted and compiled once for the run of the step."""

    regex: re.Pattern[str] | None = None
    contains: str | None = None
    # Each JSON condition: the path to read, and the text values it may take.
    conditions: list[tuple[list[PathSeg], list[str]]] = field(default_factory=list)

    def matches(self, text: str) -> bool:
        """Whether a text frame satisfies the condition; a binary frame never reaches here."""
        if self.regex is not None:
            return self.regex.search(text) is not None
        if self.contains is not None:
            return self.contains in text
        try:
            data = json.loads(text)
            return all(
                json_text(resolve_path(data, segments, "websocket: a condition path")) in allowed
                for segments, allowed in self.conditions
            )
        except (ValueError, PathUnresolved, RecursionError):
            # RecursionError: the peer chooses the nesting depth, and such a frame is just no match.
            return False


def _compile(until: WebsocketUntil, bindings: Mapping[str, str]) -> _Matcher:
    tokens = find_tokens(until.model_dump(by_alias=True))
    missing = sorted(tokens - bindings.keys())
    if missing:
        # A token name is the author's own text, not a value, so naming it leaks nothing.
        raise _WebsocketError(
            f"websocket: no value is bound for {', '.join('${' + m + '}' for m in missing)}"
        )
    matcher = _Matcher()
    if until.text is not None:
        if until.text.contains is not None:
            matcher.contains = str(interpolate(until.text.contains, bindings))
        else:
            assert until.text.matches is not None
            try:
                matcher.regex = _escaped_pattern(until.text.matches, bindings)
            except base.SelectorError as e:
                raise _WebsocketError(str(e).replace("http:", "websocket:", 1)) from None
        return matcher
    assert until.json_ is not None
    for cond in until.json_:
        try:
            segments = parse_path(
                substitute_path(cond.path, "websocket: a condition path", bindings),
                "websocket: a condition path",
            )
        except JsonPathError as e:
            raise _WebsocketError(str(e)) from None
        operands = cond.in_ if cond.in_ is not None else [cond.equals]
        matcher.conditions.append(
            (segments, [_operand_text(interpolate(v, bindings)) for v in operands])
        )
    return matcher


# How a failure reason shows one received text frame.
Quote = Callable[[str], str]


def _quoter(mask: Callable[[str], str], secret_bearing: bool) -> Quote:
    def quote(text: str) -> str:
        if secret_bearing:
            # What the peer returns is registered as secret only after the step body (BE-0524),
            # so nothing here could mask it yet.
            return "[omitted: this step sends a secret]"
        # Masked before the cut and before `repr`: either one would stop a value from matching.
        return repr(mask(text)[:EVIDENCE_CAP])

    return quote


def _last_text(frames: list[_Frame], quote: Quote) -> str:
    for frame in reversed(frames):
        if frame.text is not None:
            return f"last text frame: {quote(frame.text)}"
    return "no text frame received"


def _frames_of(frames: list[_Frame], quote: Quote) -> str:
    return f"{len(frames)} frame(s) received; {_last_text(frames, quote)}"


def _check_headers(headers: Mapping[str, str] | None) -> dict[str, str]:
    for name, value in (headers or {}).items():
        if any(c in name + value for c in "\r\n"):
            raise _WebsocketError("websocket: a header holds a line break")
    return dict(headers or {})


def _sendable(text: str, number: int) -> str:
    """Refuse a lone surrogate before connecting.

    The client would close its own connection over it, which the send loop reads as a peer close, so
    a frame the peer had already sent could pass the step with this one never sent.
    """
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        raise _WebsocketError(
            f"websocket: send entry {number} holds text that is not valid Unicode"
        ) from None
    return text


def _payloads(ws: Websocket) -> list[str | bytes]:
    out: list[str | bytes] = []
    for number, entry in enumerate(ws.send or [], start=1):
        if entry.text is not None:
            out.append(_sendable(entry.text, number))
        elif entry.json_ is not None:
            text = json.dumps(entry.json_, separators=(",", ":"), ensure_ascii=False)
            out.append(_sendable(text, number))
        else:
            path = entry.resolved_file
            if path is None:
                raise _WebsocketError(
                    "websocket: a send file was not resolved when the scenario loaded"
                )
            try:
                out.append(path.read_bytes())
            except OSError as e:
                raise _WebsocketError(
                    f"websocket: cannot read a send file ({type(e).__name__})"
                ) from None
    return out


def _import_client() -> Any:
    try:
        from websockets.sync import client
    except ImportError:
        raise _WebsocketError(
            f"websocket: the websockets package is missing; {_INSTALL_HINT}"
        ) from None
    return client


def _connect(
    url: str,
    headers: dict[str, str],
    left: Callable[[], float],
    cancelled: CancelSource,
) -> Any:
    """Open the connection on a daemon thread, awaited in slices that read the cancel source.

    Raises:
        _WebsocketError: The handshake failed, was refused, or did not finish by the deadline.
        RunCancelled: The run was cancelled while the handshake was in flight.
    """
    client = _import_client()
    box: dict[str, Any] = {}
    abandoned = threading.Event()
    # Makes "hand the connection over" and "give up on it" exclusive, so one side always closes it.
    handover = threading.Lock()

    def abandon() -> None:
        with handover:
            abandoned.set()
            conn = box.pop("conn", None)
        if conn is not None:
            with contextlib.suppress(Exception):  # closing never changes the verdict
                conn.close()

    def work() -> None:
        try:
            conn = client.connect(
                url,
                additional_headers=headers,
                max_size=MAX_FRAME_BYTES,
                open_timeout=max(left(), 0.001),
                close_timeout=_CLOSE_TIMEOUT,
            )
        except Exception as e:  # noqa: BLE001  # handed to the waiting step, which re-raises it
            box["error"] = e
            return
        with handover:
            if not abandoned.is_set():
                box["conn"] = conn
                return
        conn.close()

    thread = threading.Thread(target=work, name="bajutsu-websocket-connect", daemon=True)
    thread.start()
    while thread.is_alive():
        if cancelled():
            abandon()
            raise RunCancelled
        if left() <= 0:
            abandon()
            raise _WebsocketError("websocket: the connection did not open before the deadline")
        thread.join(min(_SLICE, max(left(), 0.001)))
    error = box.get("error")
    if error is None:
        return box["conn"]
    raise _connect_failure(error)


def _connect_failure(error: Exception) -> Exception:
    """The step's own failure for what the handshake raised, quoting no address or response body."""
    from websockets import exceptions

    if isinstance(error, getattr(exceptions, "InvalidProxy", ())):  # absent before websockets 15
        # Its own message holds the proxy URL, credentials included.
        return _WebsocketError("websocket: the configured proxy address is not valid")
    if isinstance(error, exceptions.InvalidStatus):
        return _WebsocketError(
            f"websocket: the server refused the handshake with HTTP {error.response.status_code}"
        )
    if isinstance(error, exceptions.InvalidURI):
        return _WebsocketError("websocket: the url is not a valid WebSocket address")
    if isinstance(error, exceptions.InvalidHandshake):
        return _WebsocketError("websocket: the handshake failed")
    if isinstance(error, TimeoutError):
        return _WebsocketError("websocket: the connection did not open before the deadline")
    if isinstance(error, ValueError):
        # A port or host the client cannot parse or encode, raised outside `InvalidURI`.
        return _WebsocketError("websocket: the url or a header is not valid for a handshake")
    if isinstance(error, (OSError, EOFError)):
        return _WebsocketError(f"websocket: cannot connect ({type(error).__name__})")
    return error


def _close_code(conn: Any) -> str:
    rcvd = getattr(conn.protocol, "close_rcvd", None)
    return str(rcvd.code) if rcvd is not None else "none"


def _send_all(
    conn: Any,
    sends: list[str | bytes],
    exchange: _Exchange,
    left: Callable[[], float],
    cancelled: CancelSource,
) -> Exception | None:
    """Send each frame on a daemon thread, awaited in slices that read the deadline and cancel source.

    `Connection.send` takes no timeout, so a peer that stops reading would hold a large frame in a
    full send buffer past `timeout` and past cancellation. The wait here bounds the sends as it
    bounds the handshake and the receive loop.

    Returns:
        `None` when every frame went out, else the close that ended the sends short.

    Raises:
        _WebsocketError: The sends did not finish by the deadline.
        RunCancelled: The run was cancelled while a frame was being sent.
    """
    from websockets import exceptions

    if not sends:
        return None

    box: dict[str, BaseException] = {}
    closed: list[Exception] = []

    def work() -> None:
        try:
            for payload in sends:
                conn.send(payload)
                exchange.add("sent", payload)
        except exceptions.ConnectionClosed as e:
            # Frames the peer sent before closing are still read next, so a failure can quote them;
            # the returned close stops any of them from passing the step.
            closed.append(e)
        except Exception as e:  # noqa: BLE001  # handed to the waiting step, which re-raises it
            box["error"] = e

    thread = threading.Thread(target=work, name="bajutsu-websocket-send", daemon=True)
    thread.start()
    while thread.is_alive():
        if cancelled():
            _unblock(conn)
            raise RunCancelled
        if left() <= 0:
            _unblock(conn)
            raise _WebsocketError("websocket: the frames were not all sent before the deadline")
        thread.join(min(_SLICE, max(left(), 0.001)))
    if "error" in box:
        raise box["error"]
    return closed[0] if closed else None


def _unblock(conn: Any) -> None:
    """Shut the socket so a send blocked on a full buffer returns and the close can proceed."""
    with contextlib.suppress(Exception):
        conn.socket.shutdown(socket.SHUT_RDWR)


def _closed_failure(
    conn: Any, error: Exception, kept: list[_Frame], quote: Quote, before: str = "a frame matched"
) -> _WebsocketError:
    if _is_too_big(error):
        return _WebsocketError(
            f"websocket: a frame is larger than the {MAX_FRAME_BYTES}-byte limit"
        )
    # A 1002/1007 this side sent first says the peer's bytes were at fault, whether or not the peer
    # answered the close frame.
    code = getattr(getattr(error, "sent", None), "code", None)
    if getattr(error, "rcvd_then_sent", None) is not True and code in (1002, 1007):
        return _WebsocketError(
            f"websocket: the server broke the WebSocket protocol (closed with code {code}) "
            f"before {before}; {_frames_of(kept, quote)}"
        )
    return _WebsocketError(
        f"websocket: the peer closed the connection (code {_close_code(conn)}) before "
        f"{before}; {_frames_of(kept, quote)}"
    )


def _receive(
    conn: Any,
    matcher: _Matcher,
    sends: list[str | bytes],
    exchange: _Exchange,
    left: Callable[[], float],
    cancelled: CancelSource,
    timeout: float,
    quote: Quote,
) -> tuple[list[_Frame], _Frame]:
    """Send every frame, then receive until one matches; returns the kept frames and the match.

    A match after a short send fails: the step's condition holds for the whole exchange only.
    """
    from websockets import exceptions

    kept: list[_Frame] = []
    cut_short = _send_all(conn, sends, exchange, left, cancelled)
    while True:
        if cancelled():
            raise RunCancelled
        remaining = left()
        if remaining <= 0:
            raise _WebsocketError(
                f"websocket: no frame matched within {timeout:g}s; {_frames_of(kept, quote)}"
            )
        try:
            raw = conn.recv(timeout=min(_SLICE, remaining))
        except TimeoutError:
            continue
        except exceptions.ConnectionClosed as e:
            raise _closed_failure(conn, e, kept, quote) from None
        exchange.add("received", raw)
        if isinstance(raw, str):
            frame = _Frame(raw, len(raw.encode("utf-8")))
            matched = matcher.matches(raw)
        else:
            frame = _Frame(None, len(raw), hashlib.sha256(raw).hexdigest())
            matched = False
        if matched:
            if cut_short is not None:
                raise _closed_failure(
                    conn, cut_short, [*kept, frame], quote, "every frame was sent"
                )
            return kept, frame
        # Tested against `until` first, so the cap never fails a frame that would have matched.
        if len(kept) >= MAX_UNMATCHED_FRAMES:
            raise _WebsocketError(
                f"websocket: more than {MAX_UNMATCHED_FRAMES} frames arrived without a match; "
                f"{_last_text([*kept, frame], quote)}"
            )
        kept.append(frame)


def _is_too_big(e: Exception) -> bool:
    rcvd = getattr(e, "rcvd", None) or getattr(e, "sent", None)
    return getattr(rcvd, "code", None) == 1009


def _store(
    ws: Websocket,
    kept: list[_Frame],
    match: _Frame,
    bindings: dict[str, str] | None,
    secret_bearing: bool,
) -> None:
    if bindings is None:
        return
    if ws.save_messages is not None:
        saved = json.dumps([f.saved() for f in [*kept, match]], ensure_ascii=False)
        # A secret-bearing step masks this whole value as one term, re-encoded on every later
        # registration, so it must stay within a frame's size. The step fails here, at the step,
        # rather than leaving the array unmasked or replaced by a marker a later step trips on.
        if secret_bearing and len(saved) > MAX_FRAME_BYTES:
            raise _WebsocketError(
                f"websocket: the frames to save in saveMessages exceed {MAX_FRAME_BYTES} bytes "
                "on a step that sends a secret, so they cannot be masked"
            )
        bindings[f"vars.{ws.save_messages}"] = saved
    if ws.save_matched is not None:
        bindings[f"vars.{ws.save_matched}"] = (
            match.text if match.text is not None else json.dumps(match.saved())
        )


def is_secret_bearing(spec: Websocket, derived: DerivedSecrets) -> bool:
    """Whether the written step sends a `${secrets.*}` value or a secret variable."""
    return any(
        t.startswith("secrets.")
        or (t.startswith("vars.") and t.removeprefix("vars.") in derived.secret_vars)
        for t in find_tokens(spec.model_dump(by_alias=True))
    )


def _register_received(exchange: list[dict[str, Any]], derived: DerivedSecrets) -> None:
    """Register the received text frames, up to a byte budget; later ones leave the evidence.

    Every registered value costs a replace pass over each later artifact's strings, so a streaming
    peer must not grow that without bound. A frame past the budget cannot be masked, so its payload
    is replaced in the document (the entries are the ones the evidence write holds) rather than
    written as it arrived.
    """
    spent = 0
    budgeted: list[str] = []
    # Each registered value costs a replace pass over every string of every later artifact, so the
    # count is capped as well as the bytes: 1,000 short frames fit the byte budget whole.
    max_values = MAX_REGISTERED_BYTES // EVIDENCE_CAP
    for entry in exchange:
        payload = entry.get("payload")
        if entry.get("direction") != "received" or not isinstance(payload, str):
            continue
        if len(payload) < _MIN_DERIVED_BODY:
            continue
        spent += len(payload)
        if spent > MAX_REGISTERED_BYTES or len(budgeted) >= max_values:
            entry["payload"] = _OMITTED
        else:
            budgeted.append(payload)
    # One batch: every `register` call rebuilds each listener's whole term set from scratch.
    derived.register(budgeted)


def record_websocket_secret(
    spec: Websocket,
    exchange: list[dict[str, Any]],
    bindings: Mapping[str, str],
    derived: DerivedSecrets,
    *,
    completed: bool,
) -> None:
    """After a `websocket` step: what a secret-bearing connection received is secret, and unquotable.

    A token a service returns in exchange for a credential matches no configured name or known
    value, so the redactor learns it here, as for `http` (BE-0524). *spec* is the written step,
    since only the uninterpolated form says whether an input was a secret. Fail-closed: only a
    *completed* step clears an earlier mark on its `saveMessages` / `saveMatched` variables. Every
    text frame received is registered, not only a saved one: the evidence file holds them all, a
    failing step included, and a saved array is no substring of the frame text it was built from.
    """
    names = [n for n in (spec.save_messages, spec.save_matched) if n is not None]
    tokens = find_tokens(spec.model_dump(by_alias=True))
    secret = is_secret_bearing(spec, derived)
    flagged = any(derived.is_flagged_input(t) for t in tokens)
    if secret:
        _register_received(exchange, derived)
    for name in names:
        if flagged:
            derived.unquotable.add(name)
        elif completed:
            derived.unquotable.discard(name)
        if secret:
            derived.secret_vars.add(name)
            if len(value := bindings.get(f"vars.{name}", "")) >= _MIN_DERIVED_BODY:
                derived.register([value])
        elif completed:
            derived.secret_vars.discard(name)


def _do_websocket(
    ws: Websocket,
    bindings: dict[str, str] | None,
    clock: Clock | None = None,
    cancelled: CancelSource = not_cancelled,
    on_exchange: Callable[[list[dict[str, Any]]], None] | None = None,
    secret_bearing: bool = False,
    mask: Callable[[str], str] = str,
) -> None:
    """Run the step: connect, send, receive until a frame matches, and record the exchange.

    `on_exchange` receives the sent and received entries under every ending, a failing one
    included. The connection is closed before the step ends whatever the verdict, and a close the
    peer never acknowledges is abandoned after a short bound. `mask` is the run's masking, applied
    to a received frame before a failure reason quotes it.

    Raises:
        base.SelectorError: The step failed (a refused handshake, a peer close, a cap, or the deadline).
        RunCancelled: The run was cancelled during the wait.
    """
    clock = clock or RealClock()
    bound = bindings or {}
    exchange = _Exchange()
    conn: Any = None
    try:
        if not ws.url.startswith(("ws://", "wss://")):
            raise _WebsocketError("websocket: url must start with ws:// or wss://")
        matcher = _compile(ws.until, bound)
        headers = _check_headers(ws.headers)
        sends = _payloads(ws)
        deadline = clock.now() + ws.timeout

        def left() -> float:
            return deadline - clock.now()

        conn = _connect(ws.url, headers, left, cancelled)
        kept, match = _receive(
            conn,
            matcher,
            sends,
            exchange,
            left,
            cancelled,
            ws.timeout,
            _quoter(mask, secret_bearing),
        )
        _store(ws, kept, match, bindings, secret_bearing)
    finally:
        if conn is not None:
            with contextlib.suppress(Exception):  # closing never changes the verdict
                conn.close()
        if on_exchange is not None:
            on_exchange(exchange.entries)


@_handler("websocket")
def _do_websocket_action(
    _d: object, step: Step, _r: object, _c: object, bindings: dict[str, str] | None
) -> None:
    """The `_do_action` path (the REPL), which has no run loop: it waits on the real clock."""
    assert step.websocket is not None
    _do_websocket(step.websocket, bindings)
