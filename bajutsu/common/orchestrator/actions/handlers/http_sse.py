"""The Server-Sent Events reader behind an `http` step's `stream` block (BE-0540).

The parser is a pure function of the bytes fed to it. The reader opens one connection and never
reconnects (so it sends no `Last-Event-ID`): a reconnect is client behavior a test must observe, not
hide. Every wait in it is bounded by the stream's `timeout` and `idleTimeout`, and is cut into slices
that read the cancel source (BE-0370), so no stream can hold the step open.
"""

from __future__ import annotations

import contextlib
import queue
import socket
import threading
import time
import urllib.error
from collections.abc import Callable
from dataclasses import dataclass, field
from http.client import HTTPException
from typing import Any
from urllib.request import Request

from bajutsu.common.cancellation import CancelSource, RunCancelled
from bajutsu.common.evidence.stream_events import SavedStream, StreamEvent
from bajutsu.common.orchestrator.actions.handlers import http_open
from bajutsu.common.scenario.models.actions.http_stream import HttpStream, StreamUntil

_MEDIA_TYPE = "text/event-stream"
_DEFAULT_NAME = "message"
_READ_CHUNK = 65536
# How often the reader checks the clocks and the cancel source while no chunk arrives: about once a
# second, like other waits on a remote service.
_SLICE = 1.0
_BOM = "﻿"


@dataclass(frozen=True)
class RawEvent:
    """One event as the wire format dispatches it, before the reader numbers and times it."""

    name: str
    data: str
    id: str | None


class SseParser:
    """An incremental parser for the `text/event-stream` format.

    A blank line dispatches an event; `event`, `data`, and `id` are read, `retry` and unknown fields
    are dropped, and a line starting with `:` is a comment. Consecutive `data` lines join with a
    newline. An event with no `data` line dispatches nothing, as the format specifies.
    """

    def __init__(self) -> None:
        self._pending = b""
        self._skip_lf = False
        self._started = False
        self._name: str | None = None
        self._data: list[str] = []
        self._id: str | None = None

    def feed(self, chunk: bytes) -> list[RawEvent]:
        """Parse *chunk* and return the events it completed, in order."""
        self._pending += chunk
        out: list[RawEvent] = []
        while True:
            line, ok = self._next_line()
            if not ok:
                return out
            event = self._line(line)
            if event is not None:
                out.append(event)

    def _next_line(self) -> tuple[str, bool]:
        buf = self._pending
        # A CRLF split across chunks leaves its LF at the front of the next one; it belongs to the
        # line already ended, so it is dropped rather than read as a blank line.
        if self._skip_lf and buf:
            self._skip_lf = False
            if buf[:1] == b"\n":
                buf = buf[1:]
        cr, lf = buf.find(b"\r"), buf.find(b"\n")
        ends = [i for i in (cr, lf) if i >= 0]
        if not ends:
            self._pending = buf
            return "", False
        end = min(ends)
        width = 1
        if end == cr:
            if buf[end + 1 : end + 2] == b"\n":
                width = 2
            elif end + 1 == len(buf):
                self._skip_lf = True
        raw, self._pending = buf[:end], buf[end + width :]
        text = raw.decode("utf-8", errors="replace")
        if not self._started:
            self._started = True
            text = text.removeprefix(_BOM)
        return text, True

    def _line(self, line: str) -> RawEvent | None:
        if line == "":
            return self._dispatch()
        if line.startswith(":"):
            return None
        name, sep, value = line.partition(":")
        if sep and value.startswith(" "):
            value = value[1:]
        if name == "event":
            self._name = value
        elif name == "data":
            self._data.append(value)
        elif name == "id" and "\0" not in value:
            self._id = value
        return None

    def _dispatch(self) -> RawEvent | None:
        data, name = self._data, self._name
        self._data, self._name = [], None
        if not data:
            return None
        # The last `id` carries over to later events until another `id` field replaces it, as the
        # format specifies for an `EventSource`'s last event ID.
        return RawEvent(name or _DEFAULT_NAME, "\n".join(data), self._id)


def until_matches(until: StreamUntil, event: RawEvent) -> bool:
    """Whether *event* ends the read: each key `until` sets must match."""
    if until.event is not None and event.name != until.event:
        return False
    return until.data is None or event.data == until.data


def until_label(until: StreamUntil) -> str:
    """How a failure names the awaited event, quoting the name but never the `data` text."""
    if until.event is not None:
        return f"`{until.event}`" + (" with the until data" if until.data is not None else "")
    return "the until data marker"


def media_type(headers: dict[str, str]) -> str:
    """The response's media type, lowercased, without parameters."""
    for key, value in headers.items():
        if key.lower() == "content-type":
            return value.split(";", 1)[0].strip().lower()
    return ""


class StreamFailed(Exception):
    """The stream did not end as the step requires; the message says why, quoting no `data`.

    ``kind`` names the reason in a word; no caller reads it today.
    """

    def __init__(self, message: str, kind: str) -> None:
        super().__init__(message)
        self.kind = kind


@dataclass
class StreamOutcome:
    """What one stream read came to, kept even when it failed, for the step's evidence."""

    saved: SavedStream = field(default_factory=SavedStream)
    status: int | None = None
    headers: dict[str, str] = field(default_factory=dict)
    # Whether the response passed its status and media-type check, so its events are worth saving.
    accepted: bool = False
    received_bytes: int = 0
    duration_ms: float = 0.0
    completed: float = 0.0


def status_problem(status: int, wanted: list[int] | None, headers: dict[str, str]) -> str:
    """Why a response cannot be read as the stream, or an empty string when it can.

    With no configured status any 2xx passes; a stream must never parse an error body as events.
    """
    if wanted is not None:
        if status not in wanted:
            label = str(wanted[0]) if len(wanted) == 1 else f"in {wanted}"
            return f"http: expected status {label}, got {status}"
    elif not 200 <= status < 300:
        return f"http: expected a 2xx status for a stream, got {status}"
    got = media_type(headers)
    if got != _MEDIA_TYPE:
        return f"http: expected media type {_MEDIA_TYPE}, got {got or 'none'}"
    return ""


def _shutdown(resp: Any) -> None:
    """End the connection now, so the server sees the client leave and the read thread wakes.

    Closing the response alone leaves a `recv` blocked on another thread until its socket timeout;
    shutting the socket down returns it at once. Both are best-effort.
    """
    sock = getattr(getattr(getattr(resp, "fp", None), "raw", None), "_sock", None)
    if isinstance(sock, socket.socket):
        with contextlib.suppress(OSError):
            sock.shutdown(socket.SHUT_RDWR)
    # Best-effort teardown of a connection the step has already given up on.
    with contextlib.suppress(Exception):
        resp.close()


# What the read thread hands the step: the opened response, a chunk, the end of the body, or why
# the request or a read failed.
_Msg = tuple[str, Any]


def _reader(
    req: Request, socket_timeout: float, out: queue.Queue[_Msg], stop: threading.Event
) -> None:
    """Open the connection and pass its chunks to the step until the body ends or the step leaves."""
    resp: Any = None
    try:
        try:
            resp = http_open.open_url(req, socket_timeout)
        except urllib.error.HTTPError as e:
            resp = e
        out.put(("open", resp))
        while not stop.is_set():
            chunk = resp.read1(_READ_CHUNK)
            if not chunk:
                out.put(("eof", None))
                return
            out.put(("chunk", chunk))
    except urllib.error.URLError as e:
        out.put(("error", e.reason))
    except http_open.RefusedRedirect:
        out.put(("refused", http_open.REFUSED_REDIRECT))
    except http_open.INVALID_REQUEST as e:
        out.put(("refused", http_open.invalid_request(e)))
    except (OSError, HTTPException) as e:
        out.put(("error", e))
    except Exception as e:  # noqa: BLE001  # a close from the step races `read1` inside http.client
        if not stop.is_set():
            out.put(("error", e))
    finally:
        # The step may have left before the response opened, so it never saw this one to close.
        if resp is not None and stop.is_set():
            _shutdown(resp)


class _Read:
    """One stream read: the clocks, the parser, and what each message from the read thread does."""

    def __init__(
        self,
        stream: HttpStream,
        wanted: list[int] | None,
        outcome: StreamOutcome,
        now: Callable[[], float],
    ) -> None:
        self.stream, self.wanted, self.outcome, self.now = stream, wanted, outcome, now
        self.started = now()
        self.deadline = self.started + stream.timeout
        self.last_chunk = self.started
        self.parser = SseParser()
        self.resp: Any = None

    def wait(self) -> float:
        """How long to wait for the next message, failing the read once a limit has run out."""
        t = self.now()
        if t >= self.deadline:
            raise StreamFailed(
                f"http: the stream did not end within its timeout of {self.stream.timeout:g}s",
                "timeout",
            )
        idle = self.stream.idle_limit
        if t - self.last_chunk >= idle:
            raise StreamFailed(f"http: no bytes arrived for {idle:g}s", "idle timeout")
        return max(0.0, min(_SLICE, self.deadline - t, self.last_chunk + idle - t))

    def handle(self, kind: str, value: Any) -> bool:
        """Apply one message from the read thread; True once the read has ended as it should."""
        if kind == "refused":
            raise StreamFailed(value, "request error")
        if kind == "error":
            raise StreamFailed(f"http: stream failed: {value!r}", "request error")
        if kind == "open":
            self._open(value)
            return False
        if kind == "eof":
            if self.stream.until is not None:
                raise StreamFailed(
                    f"http: the stream ended before {until_label(self.stream.until)}",
                    "ended early",
                )
            self.outcome.saved.complete = True
            return True
        return self._chunk(value)

    def _open(self, resp: Any) -> None:
        self.resp = resp
        outcome = self.outcome
        outcome.status = int(resp.status)
        outcome.headers = dict(resp.headers.items())
        self.last_chunk = self.now()
        problem = status_problem(outcome.status, self.wanted, outcome.headers)
        if problem:
            raise StreamFailed(problem, "status")
        outcome.accepted = True

    def _chunk(self, chunk: bytes) -> bool:
        stream, outcome = self.stream, self.outcome
        saved = outcome.saved
        self.last_chunk = self.now()
        outcome.received_bytes += len(chunk)
        if outcome.received_bytes > stream.max_bytes:
            raise StreamFailed(
                f"http: the stream crossed maxBytes ({stream.max_bytes})", "too large"
            )
        offset_ms = (self.last_chunk - self.started) * 1000
        for raw in self.parser.feed(chunk):
            if len(saved.events) >= stream.max_events:
                raise StreamFailed(
                    f"http: the stream crossed maxEvents ({stream.max_events})", "too many"
                )
            position = len(saved.events) + 1
            saved.events.append(StreamEvent(position, raw.name, raw.data, raw.id, offset_ms))
            if stream.until is not None and until_matches(stream.until, raw):
                saved.until_position = position
                if stream.until.data is not None:
                    saved.marker = position
                saved.complete = True
                return True
        return False


def read_stream(
    req: Request,
    stream: HttpStream,
    wanted: list[int] | None,
    outcome: StreamOutcome,
    cancelled: CancelSource,
    now: Callable[[], float] = time.monotonic,
) -> None:
    """Send *req* once and read its event stream into *outcome* until the stream says to stop.

    The read passes when the `until` event arrives (the connection is then closed) or, with no
    `until`, when the server closes the stream. *outcome* holds whatever arrived either way.

    Raises:
        StreamFailed: The status or media type did not match, the stream ended before `until`, a
            timeout ran out, a cap was crossed, or the connection failed.
        RunCancelled: The run was cancelled mid-read (BE-0370).
    """
    read = _Read(stream, wanted, outcome, now)
    box: queue.Queue[_Msg] = queue.Queue()
    stop = threading.Event()
    # The socket limit only frees a read thread the step has stopped waiting for; the step's own
    # deadlines are what end the read.
    socket_limit = min(stream.idle_limit, stream.timeout) + _SLICE
    thread = threading.Thread(
        target=_reader, args=(req, socket_limit, box, stop), name="bajutsu-http-stream", daemon=True
    )
    thread.start()
    try:
        while True:
            if cancelled():
                raise RunCancelled
            try:
                kind, value = box.get(timeout=read.wait())
            except queue.Empty:
                continue
            if read.handle(kind, value):
                return
    finally:
        stop.set()
        if read.resp is not None:
            _shutdown(read.resp)
        outcome.completed = now()
        outcome.duration_ms = (outcome.completed - read.started) * 1000.0
