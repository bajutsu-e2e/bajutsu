"""The `http` step: issue an HTTP request (test-data setup, webhook triggers, API calls) and
optionally save the response body (`saveBody`) and status (`saveStatus`) to vars.*. With `timeout`,
the request repeats until the expected status (BE-0515). With `stream`, the response is read as
Server-Sent Events (BE-0540). Each step leaves one exchange in the scenario's `network.json`
(BE-0524)."""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import urllib.error
import urllib.response
from collections.abc import Mapping
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit
from urllib.request import Request

from bajutsu.common.assertions.dict_match import json_text
from bajutsu.common.cancellation import CancelSource, RunCancelled, not_cancelled
from bajutsu.common.drivers import base
from bajutsu.common.evidence.network import NetworkExchange, RequestFile
from bajutsu.common.evidence.stream_events import DuplicateStreamName, SavedStream, StreamStore
from bajutsu.common.orchestrator.actions._registry import _handler
from bajutsu.common.orchestrator.actions.handlers import http_open
from bajutsu.common.orchestrator.actions.handlers.http_sse import (
    StreamFailed,
    StreamOutcome,
    read_stream,
)
from bajutsu.common.orchestrator.step_exchanges import current_recorder
from bajutsu.common.orchestrator.types import Clock, DerivedSecrets, RealClock
from bajutsu.common.scenario import HttpCondition, HttpRequest, MultipartPart, Step
from bajutsu.common.scenario.interp import _TOKEN, find_tokens, interpolate
from bajutsu.common.scenario.json_path import (
    MAX_CHARS,
    JsonPathError,
    PathSeg,
    PathUnresolved,
    parse_path,
    resolve_path,
    substitute_path,
)
from bajutsu.common.scenario.models.actions.http_stream import SaveEventData

# The ceiling on one request, and how often a `timeout` wait repeats it. Like `email`, each repeat
# is a call to a remote service, so it runs about once a second rather than at the UI's poll rate.
_REQUEST_TIMEOUT = 30.0
_HTTP_POLL = 1.0
# How long a wait on a request or a pause lasts before the cancel source is read again (BE-0370).
_SLICE = 0.1
_PAUSE_SLICE = 0.25
_READ_CHUNK = 65536
# How much of a response body the step keeps; the rest is read and counted, then dropped. It is the
# cap a body condition reads to, so a condition never judges a cut body.
_MAX_BODY_BYTES = MAX_CHARS
# What `_judge` returns when only the status missed, so the deadline report names no `until` miss.
_STATUS_DIFFERS = "the status differs"
# The shortest response body a secret-bearing request registers for literal masking (BE-0524). A
# shorter body is a status word (`ok`, `{}`, `true`) that the redactor's plain replace would blank
# across the rest of the scenario's evidence; the `saveBody` variable is still marked secret.
_MIN_DERIVED_BODY = 8
# The multipart boundary's fixed prefix; with 32 hexadecimal characters after it, the boundary stays
# well inside the format's 70-character limit (RFC 2046).
_BOUNDARY_PREFIX = "bajutsu-"
_OCTET_STREAM = "application/octet-stream"
_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*")  # RFC 3986
# Stands for a file part's bytes in the recorded `multipart` body; the number is the part's
# `requestFiles` index, so a reader (and the redactor) can pair the two records.
_FILE_PLACEHOLDER = "[file:{index}]"


class _HttpError(base.SelectorError):
    """A request that got no response. `kind` names why without quoting the URL or the error,
    which a `parallel` step's reason must not do (BE-0522).

    `cause_name` keeps the class of an error that is dropped from the chain because it quotes a value.
    """

    def __init__(self, message: str, kind: str, cause_name: str = "") -> None:
        super().__init__(message)
        self.kind = kind
        self.cause_name = cause_name


def _invalid_request(error: Exception) -> _HttpError:
    return _HttpError(http_open.invalid_request(error), "request error", type(error).__name__)


@dataclass(frozen=True)
class _Response:
    """One response as it arrived: the body stays bytes until a reader picks its decoding."""

    status: int
    headers: dict[str, str]
    raw: bytes
    # The whole body's length when `raw` holds only its first `_MAX_BODY_BYTES`, else None.
    cut_from: int | None = None

    @property
    def text(self) -> str:
        """The lenient decode the step has always given `saveBody` and the status check."""
        return self.raw.decode("utf-8", errors="replace")


@dataclass
class _Sent:
    """What one request carried, as its exchange record shows it (BE-0535).

    `body` is the text the record keeps: the encoded `multipart` with each file part's bytes replaced
    by `_FILE_PLACEHOLDER`, or None for a `bodyFile` (the digest in `files` says what it held).
    """

    headers: dict[str, str]
    body: str | None
    files: list[RequestFile]


class _SentBox:
    """Where `_prepare` leaves the `_Sent` of the attempt whose thread it runs on."""

    sent: _Sent | None = None


# `_send` runs on a worker thread and tests replace it, so the box reaches `_prepare` through the
# thread rather than a parameter either would have to carry.
_BOX = threading.local()


@dataclass
class _Attempts:
    """What the step's requests came to, kept for its exchange record (BE-0524).

    Only the last request survives: with `timeout`, the earlier responses carry the same news as the
    last in the common case — a status other than the expected one.
    """

    count: int = 0
    response: _Response | None = None
    error: str | None = None
    duration_ms: float = 0.0
    # Monotonic, like a collector entry's receive time, so the pipeline converts both alike.
    completed: float = 0.0
    sent: _Sent | None = None


def _read_fixture(ref: str, path: Path | None) -> bytes:
    """A fixture's bytes, read from the path the loader resolved (BE-0535).

    Raises:
        _HttpError: The step never passed through the loader's resolver, or the read failed. The
            message names the authored ref, never the resolved path.
    """
    if path is None:
        raise _HttpError(
            f"http: fixture {ref!r} was not resolved when the scenario loaded, so no file is read",
            "unresolved fixture",
        )
    try:
        return path.read_bytes()
    except OSError as e:
        # The OS error quotes the path, so only its kind is kept.
        raise _HttpError(
            f"http: cannot read fixture {ref!r} ({type(e).__name__})", "unreadable fixture"
        ) from None


def _check_header_value(what: str, value: str) -> None:
    """Fail a part field that could close its header line or its quoted string.

    A backslash counts: it is the quoting character, so a value ending in one escapes the closing
    quote, and a parser then reads the next parameter (`filename`) as part of the value.
    """
    if any(c in value for c in '\r\n"\\'):
        raise _HttpError(
            f"http: multipart {what} holds a line break, a double quote, or a backslash",
            "bad multipart field",
        )


def _boundary(digests: list[str]) -> str:
    """The multipart boundary, derived from the file parts' digests alone.

    A `value` can carry a substituted secret, and the boundary reaches the evidence unmasked in the
    `Content-Type` header, so a boundary derived from a value would be a guessing oracle (BE-0524).
    With no file part the input is empty and the boundary a constant.
    """
    combined = hashlib.sha256("".join(digests).encode("ascii")).hexdigest()
    return _BOUNDARY_PREFIX + combined[:32]


def _multipart(parts: list[MultipartPart]) -> tuple[bytes, str, _Sent]:
    """The encoded `multipart/form-data` body, its `Content-Type`, and what the record keeps (BE-0535).

    Raises:
        _HttpError: A part field holds a line break or a double quote, a fixture fails to read, or a
            part's bytes hold the boundary.
    """
    encoded: list[tuple[MultipartPart, bytes, str | None]] = []
    digests: list[str] = []
    files: list[RequestFile] = []
    for part in parts:
        _check_header_value("name", part.name)
        if part.filename is not None:
            _check_header_value("filename", part.filename)
        if part.content_type is not None:
            _check_header_value("contentType", part.content_type)
        if part.file is not None:
            data = _read_fixture(part.file, part.resolved_file)
            digest = hashlib.sha256(data).hexdigest()
            digests.append(digest)
            # The authored ref's base name, not the resolved one a symlink may differ by.
            filename = part.filename if part.filename is not None else PurePosixPath(part.file).name
            _check_header_value("filename", filename)
            files.append(
                RequestFile(
                    filename=filename,
                    size=len(data),
                    sha256=digest,
                    contentType=part.content_type or _OCTET_STREAM,
                )
            )
            encoded.append((part, data, filename))
        else:
            assert part.value is not None  # `MultipartPart` requires one of value / file
            encoded.append((part, part.value.encode("utf-8"), None))
    boundary = _boundary(digests)
    delimiter = boundary.encode("ascii")
    out = bytearray()
    record = bytearray()
    index = 0
    for part, data, shown_name in encoded:
        if delimiter in data:
            raise _HttpError(
                f"http: multipart part {part.name!r} holds the boundary", "boundary collision"
            )
        disposition = f'form-data; name="{part.name}"'
        if shown_name is not None:
            disposition += f'; filename="{shown_name}"'
        content_type = part.content_type
        if content_type is None and shown_name is not None:
            content_type = _OCTET_STREAM
        head = f"--{boundary}\r\nContent-Disposition: {disposition}\r\n".encode()
        if content_type is not None:
            head += f"Content-Type: {content_type}\r\n".encode()
        head += b"\r\n"
        shown = data
        if shown_name is not None:
            shown = _FILE_PLACEHOLDER.format(index=index).encode("ascii")
            index += 1
        out += head + data + b"\r\n"
        record += head + shown + b"\r\n"
    tail = f"--{boundary}--\r\n".encode()
    out += tail
    record += tail
    content_type = f"multipart/form-data; boundary={boundary}"
    return bytes(out), content_type, _Sent({}, record.decode("utf-8"), files)


def _body(request: HttpRequest) -> tuple[bytes | None, dict[str, str], _Sent | None]:
    """The request's body bytes, headers, and record, for whichever body form it sets.

    The record is None for a text `body`, whose exchange entry has always been built from the step.
    """
    headers = dict(request.headers or {})
    if request.body_file is not None:
        data = _read_fixture(request.body_file, request.resolved_body_file)
        content_type = next((v for k, v in headers.items() if k.lower() == "content-type"), None)
        if content_type is None:
            content_type = headers["Content-Type"] = _OCTET_STREAM
        file = RequestFile(
            filename=PurePosixPath(request.body_file).name,
            size=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
            contentType=content_type,
        )
        return data, headers, _Sent(dict(headers), None, [file])
    if request.multipart is not None:
        data, content_type, sent = _multipart(request.multipart)
        headers["Content-Type"] = content_type
        sent.headers = dict(headers)
        return data, headers, sent
    return (request.body.encode("utf-8") if request.body else None), headers, None


def _prepare(request: HttpRequest) -> Request:
    """Build the request, refusing any protocol but http/https."""
    if not request.url.startswith(("http://", "https://")):
        # The scheme alone: the rest of a URL can carry values that do not belong in a report.
        # `://` is required, so the user name in `user:password@host` is not taken for one.
        scheme, sep, _ = request.url.partition("://")
        got = (
            f"scheme {scheme!r}"
            if sep and _SCHEME.fullmatch(scheme)
            else "a URL with no `scheme://`"
        )
        raise _HttpError(
            f"http: only http/https URLs are allowed, got {got}", "disallowed protocol"
        )
    try:
        data, headers, sent = _body(request)
        # Stored before the URL is built, so a URL that cannot be sent still records the parts.
        box = getattr(_BOX, "box", None)
        if box is not None:
            box.sent = sent
        req = Request(  # noqa: S310 (scheme restricted to http/https above)
            http_open.to_uri(request.url),
            data=data,
            headers=headers,
            method=request.method,
        )
    except http_open.INVALID_REQUEST as e:
        raise _invalid_request(e) from None
    return req


def _error_kind(cause: object) -> str:
    return "timeout" if isinstance(cause, TimeoutError) else "request error"


def _read_within(
    resp: urllib.response.addinfourl | urllib.error.HTTPError, deadline: float
) -> tuple[bytes, int | None]:
    """Read a body in pieces, so a server that trickles it cannot outlast the request's time share.

    Returns the first `_MAX_BODY_BYTES`, and the whole length when that left some out.
    """
    kept = bytearray()
    total = 0
    while chunk := resp.read(_READ_CHUNK):
        total += len(chunk)
        kept += chunk[: _MAX_BODY_BYTES - len(kept)]
        if time.monotonic() > deadline:
            raise TimeoutError
    return bytes(kept), total if total > len(kept) else None


def _fetch_response(req: Request, timeout: float) -> _Response:
    """Send a prepared request once and return the response as it arrived, whatever its status.

    `timeout` bounds the whole request: the socket limit covers each operation, and the body read
    stops once the share has passed (BE-0534).
    """
    deadline = time.monotonic() + timeout
    # `OSError` / `HTTPException` as well as `URLError`: urllib wraps only a failure to send, so a
    # read timeout or a dropped connection would otherwise escape the step's own failure handling.
    try:
        try:
            with http_open.open_url(req, timeout) as resp:
                return _Response(
                    resp.status, dict(resp.headers.items()), *_read_within(resp, deadline)
                )
        except urllib.error.HTTPError as e:
            return _Response(e.code, dict(e.headers.items()), *_read_within(e, deadline))
    except urllib.error.URLError as e:
        raise _HttpError(f"http: request failed: {e.reason}", _error_kind(e.reason)) from e
    except http_open.RefusedRedirect:
        raise _HttpError(http_open.REFUSED_REDIRECT, "request error") from None
    except http_open.INVALID_REQUEST as e:
        raise _invalid_request(e) from None
    except (OSError, HTTPException) as e:
        raise _HttpError(f"http: request failed: {e!r}", _error_kind(e)) from e


def _fetch(req: Request, timeout: float) -> tuple[int, str]:
    """Send a prepared request once and return the status and the leniently decoded body."""
    response = _fetch_response(req, timeout)
    return response.status, response.text


def _send(request: HttpRequest, timeout: float) -> _Response:
    """Issue the request once and return the response, whatever its status is."""
    return _fetch_response(_prepare(request), timeout)


def _send_bounded(
    request: HttpRequest,
    timeout: float,
    cancelled: CancelSource,
    sent_box: _SentBox | None = None,
) -> _Response:
    """`_send` on a daemon thread, awaited in slices that read the cancel source (BE-0534).

    The request gets `timeout` as a limit on the whole exchange. A request left behind keeps its own
    socket limit and the bounded body read, so it closes on its own and its result is dropped.

    Raises:
        _HttpError: The time share passed, or the request got no response.
        RunCancelled: The run was cancelled while the request was in flight.
    """
    box: dict[str, _Response | Exception] = {}

    def work() -> None:
        _BOX.box = sent_box
        try:
            box["result"] = _send(request, timeout)
        except Exception as e:  # noqa: BLE001  # handed to the waiting step, which re-raises it
            box["result"] = e

    thread = threading.Thread(target=work, name="bajutsu-http-request", daemon=True)
    started = time.monotonic()
    thread.start()
    while thread.is_alive():
        if cancelled():
            raise RunCancelled
        left = timeout - (time.monotonic() - started)
        if left <= 0:
            raise _HttpError(f"http: request failed: no answer within {timeout:g}s", "timeout")
        thread.join(min(_SLICE, left))
    if cancelled():
        raise RunCancelled
    result = box.get("result")
    if result is None:
        # The thread ended on something no `except Exception` catches, so it left no result.
        raise _HttpError("http: request failed: the request thread ended early", "request error")
    if isinstance(result, Exception):
        raise result
    return result


def _attempt(
    request: HttpRequest, timeout: float, log: _Attempts, cancelled: CancelSource = not_cancelled
) -> _Response:
    """`_send_bounded`, with its outcome noted in *log*."""
    log.count += 1
    started = time.monotonic()
    sent_box = _SentBox()
    try:
        response = _send_bounded(request, timeout, cancelled, sent_box)
    except Exception as e:
        # Any escape, not only the step's own `SelectorError`: an entry with neither a status nor
        # an error would say nothing about why the request got no answer.
        log.response, log.error = None, str(e) or repr(e)
        raise
    else:
        log.response, log.error = response, None
        return response
    finally:
        log.sent = sent_box.sent
        log.completed = time.monotonic()
        log.duration_ms = (log.completed - started) * 1000.0


def _store_response(
    http: HttpRequest, status: int, body: str, bindings: dict[str, str] | None
) -> None:
    """Apply `saveBody` / `saveStatus` to a response whose variables the step keeps."""
    if bindings is None:
        return
    if http.save_body is not None:
        bindings[f"vars.{http.save_body}"] = body
    if http.save_status is not None:
        bindings[f"vars.{http.save_status}"] = str(status)


class _ConditionError(base.SelectorError):
    """A condition cannot be carried out; the message quotes no value (a value may be secret)."""


class _Miss(Exception):
    """The body does not satisfy a condition; the message says why, quoting nothing."""


def _not_json(_constant: str) -> object:
    # `json` accepts `NaN` and `Infinity` by default; neither is JSON.
    raise ValueError


def _operand_text(value: object) -> str:
    return value if isinstance(value, str) else json_text(value)


def _escaped_pattern(pattern: str, bindings: Mapping[str, str]) -> re.Pattern[str]:
    """Compile *pattern* with each token's value escaped, so a value matches as literal text."""
    text = _TOKEN.sub(lambda m: re.escape(str(bindings[m.group(1).strip()])), pattern)
    try:
        return re.compile(text)
    except re.error:
        raise _ConditionError(
            "http: a condition holds a regular expression that does not compile"
        ) from None


@dataclass
class _Condition:
    """One `until` / `failOn` condition, substituted and compiled for the run of a wait."""

    authored: str
    regex: re.Pattern[str] | None = None
    segments: list[PathSeg] | None = None
    equals: str | None = None
    members: list[str] | None = None

    def check(self, body: _Body) -> None:
        """Return when the body satisfies the condition.

        Raises:
            _Miss: It does not; the message names the reason.
        """
        if self.segments is None:
            assert self.regex is not None
            if self.regex.search(body.text()) is None:
                raise _Miss("the bodyMatches pattern found no match")
            return
        try:
            found = resolve_path(body.data(), self.segments, "http: a condition path")
        except PathUnresolved:
            raise _Miss("the body lacked the path") from None
        try:
            text = found if isinstance(found, str) else json_text(found)
        except RecursionError:
            raise _Miss("the value is nested too deeply") from None
        if self.equals is not None:
            held = text == self.equals
        elif self.members is not None:
            held = text in self.members
        else:
            assert self.regex is not None
            held = self.regex.search(text) is not None
        if not held:
            raise _Miss("the path held another value")


class _Body:
    """A response body read by conditions: the cap and the JSON parse are each paid once."""

    def __init__(self, raw: str, *, cut: bool = False) -> None:
        self._raw = raw
        self._cut = cut
        self._parsed: object | _Miss | None = None

    def text(self) -> str:
        if self._cut:
            raise _Miss(f"the body exceeded the {_MAX_BODY_BYTES}-byte cap")
        return self._raw

    def data(self) -> object:
        if self._parsed is None:
            try:
                self._parsed = json.loads(self.text(), parse_constant=_not_json)
            except _Miss as e:
                self._parsed = e
            except (ValueError, RecursionError):
                self._parsed = _Miss("the body was not JSON")
        if isinstance(self._parsed, _Miss):
            raise self._parsed
        return self._parsed


def _compile_condition(cond: HttpCondition, bindings: Mapping[str, str]) -> _Condition:
    """Substitute and compile *cond*; its message quotes no value (BE-0534).

    Raises:
        _ConditionError: A token is unbound, or a substituted path or pattern fails its check.
    """
    authored = json.dumps(
        cond.model_dump(by_alias=True, exclude_unset=True, exclude_none=False),
        ensure_ascii=False,
        separators=(",", ":"),
    )
    if cond.body_matches is not None:
        return _Condition(authored, regex=_escaped_pattern(cond.body_matches, bindings))
    json_cond = cond.json_
    assert json_cond is not None
    try:
        segments = parse_path(
            substitute_path(json_cond.path, "http: a condition path", bindings),
            "http: a condition path",
        )
    except JsonPathError as e:
        raise _ConditionError(str(e)) from None
    compiled = _Condition(authored, segments=segments)
    if json_cond.matches is not None:
        compiled.regex = _escaped_pattern(json_cond.matches, bindings)
    elif json_cond.in_ is not None:
        compiled.members = [_operand_text(interpolate(v, bindings)) for v in json_cond.in_]
    else:
        compiled.equals = _operand_text(interpolate(json_cond.equals, bindings))
    return compiled


def _compile_conditions(
    http: HttpRequest, bindings: Mapping[str, str]
) -> tuple[_Condition | None, _Condition | None]:
    """The `until` and `failOn` conditions, or None for each the step leaves out."""
    given = [c for c in (http.until, http.fail_on) if c is not None]
    tokens = find_tokens([c.model_dump(by_alias=True) for c in given])
    missing = sorted(tokens - bindings.keys())
    if missing:
        # A token name is the author's own text, not a value, so naming it leaks nothing.
        raise _ConditionError(
            f"http: no value is bound for {', '.join('${' + m + '}' for m in missing)}"
        )
    until = _compile_condition(http.until, bindings) if http.until is not None else None
    fail_on = _compile_condition(http.fail_on, bindings) if http.fail_on is not None else None
    return until, fail_on


def _pause(seconds: float, clock: Clock, cancelled: CancelSource) -> None:
    """Wait *seconds* in slices that read the cancel source, like the `sleep` step."""
    deadline = clock.now() + seconds
    while (remaining := deadline - clock.now()) > 0:
        if cancelled():
            raise RunCancelled
        clock.sleep(min(_PAUSE_SLICE, remaining))


def _judge(
    response: _Response,
    wanted: list[int] | None,
    until: _Condition | None,
    fail_on: _Condition | None,
    attempt: int,
) -> str:
    """Judge one response of a wait: an empty string when it ends the wait, else why it does not.

    The reason names the `until` miss, or is `_STATUS_DIFFERS` when only the status misses.

    Raises:
        base.SelectorError: `failOn` holds, whatever the status is.
    """
    body = _Body(response.text, cut=response.cut_from is not None)
    if fail_on is not None:
        try:
            fail_on.check(body)
        except _Miss:
            pass
        else:
            raise base.SelectorError(
                f"http: failOn held on attempt {attempt} (last status was {response.status}): "
                f"{fail_on.authored}"
            )
    until_miss = ""
    if until is not None:
        try:
            until.check(body)
        except _Miss as miss:
            until_miss = str(miss)
    if until_miss:
        return until_miss
    return "" if wanted is None or response.status in wanted else _STATUS_DIFFERS


def _await_response(
    http: HttpRequest,
    timeout: float,
    clock: Clock,
    cancelled: CancelSource,
    log: _Attempts,
    bindings: Mapping[str, str],
) -> tuple[int, str]:
    """Repeat the request until the response satisfies the step's wait, and return it.

    Each response is judged in order (BE-0534): `failOn` stops the step at once, whatever the status;
    then the success condition, the status (when set) and `until` (when set), ends the wait; else the
    step pauses for `interval` and tries again. A request that used up its own time leads to the next
    attempt, and one that errors sooner fails the step.

    Raises:
        base.SelectorError: `failOn` held, the deadline passed, or a request got no response.
        RunCancelled: The run was cancelled mid-wait (BE-0370).
    """
    until, fail_on = _compile_conditions(http, bindings)
    wanted = http.status_codes
    request_limit = http.request_timeout or _REQUEST_TIMEOUT
    interval = http.interval if http.interval is not None else _HTTP_POLL
    deadline = clock.now() + timeout
    last: int | None = None
    why_not: str | None = None
    cut_off: base.SelectorError | None = None
    while True:
        if cancelled():
            raise RunCancelled
        remaining = deadline - clock.now()
        if remaining <= 0:
            break
        budget = min(remaining, request_limit)
        started = clock.now()
        try:
            response = _attempt(http, budget, log, cancelled)
        except base.SelectorError as e:
            # Elapsed time tells a real error from a request its own time limit cut short.
            if clock.now() - started < budget:
                raise
            cut_off = e
            continue
        cut_off = None
        last = response.status
        why_not = _judge(response, wanted, until, fail_on, log.count)
        if why_not == "":
            return response.status, response.text
        _pause(max(0.0, min(interval, deadline - clock.now())), clock, cancelled)
    seen = "no response arrived" if last is None else f"last status was {last}"
    if why_not is not None and why_not != _STATUS_DIFFERS:
        seen += f"; until not met: {why_not}"
    # A cut-off last request may mean more than slowness, so its cause is kept.
    if cut_off is not None:
        seen += f"; last attempt: {cut_off}"
    seen += f"; {log.count} attempts"
    if until is None:
        head = f"http: no status {http.status_label} within {timeout:g}s"
    else:
        head = f"http: the wait ended without its condition within {timeout:g}s"
    raise base.SelectorError(f"{head}; {seen}") from cut_off


def _url_path(url: str) -> str:
    """The URL's path, or empty when `urlsplit` rejects the URL.

    An exchange is built in the step's `finally`, so a `ValueError` raised here must not replace the
    step's own error.
    """
    try:
        return urlsplit(url).path
    except ValueError:
        return ""


def _recorded_url(url: str) -> str:
    """A refused URL is recorded by its scheme alone: nothing was sent, and the rest can be secret."""
    if url.startswith(("http://", "https://")):
        return url
    scheme, sep, _ = url.partition("://")
    return f"{scheme}://" if sep and _SCHEME.fullmatch(scheme) else ""


def _exchange(http: HttpRequest, log: _Attempts) -> NetworkExchange:
    """The step's record: the request as sent, and the last response or why there was none.

    The strict decode is the record's alone (`saveBody` keeps the lenient one): a body that is not
    UTF-8 cannot be masked, so only its length is kept. The same holds for a body cut at
    `_MAX_BODY_BYTES`, where the cut can leave part of a secret that no rule would match.
    """
    response = log.response
    sent = log.sent
    text: str | None = None
    binary_bytes: int | None = None
    if response is not None and response.cut_from is not None:
        binary_bytes = response.cut_from
    elif response is not None:
        try:
            text = response.raw.decode("utf-8")
        except UnicodeDecodeError:
            binary_bytes = len(response.raw)
    url = _recorded_url(http.url)
    return NetworkExchange(
        method=http.method,
        url=url,
        path=_url_path(url),
        status=response.status if response is not None else None,
        requestHeaders=dict(sent.headers if sent else http.headers or {}),
        requestBody=sent.body if sent else http.body,
        requestFiles=sent.files if sent else None,
        responseHeaders=response.headers if response is not None else {},
        responseBody=text,
        responseBodyBytes=binary_bytes,
        bodyTruncated=True if response is not None and response.cut_from is not None else None,
        durationMs=round(log.duration_ms, 1),
        attempts=log.count if log.count > 1 else None,
        error=log.error if response is None else None,
    )


def _do_http(
    http: HttpRequest,
    bindings: dict[str, str] | None,
    clock: Clock | None = None,
    cancelled: CancelSource = not_cancelled,
) -> None:
    """Execute an HTTP request and optionally save the response body and status to vars.*.

    `clock` and `cancelled` matter only under `http.timeout`: the run loop passes its own, while a
    caller with no run loop (the REPL) waits on the real clock. Whatever the outcome, the last
    request is handed to the scenario's step-exchange recorder when one is open (BE-0524).
    """
    if http.stream is not None:
        _do_stream(http, bindings, cancelled)
        return
    log = _Attempts()
    try:
        if http.timeout is not None:
            try:
                status, body = _await_response(
                    http, http.timeout, clock or RealClock(), cancelled, log, bindings or {}
                )
            except _ConditionError as e:
                raise base.SelectorError(str(e)) from None
        else:
            response = _attempt(http, http.request_timeout or _REQUEST_TIMEOUT, log, cancelled)
            status, body = response.status, response.text
            wanted = http.status_codes
            if wanted is not None and status not in wanted:
                raise base.SelectorError(f"http: expected status {http.status_label}, got {status}")
        _store_response(http, status, body, bindings)
    finally:
        recorder = current_recorder()
        if recorder is not None and log.count:
            recorder.add(_exchange(http, log), log.completed)


def _stream_exchange(
    http: HttpRequest, outcome: StreamOutcome, error: str | None, sent: _Sent | None = None
) -> NetworkExchange:
    """A stream step's record: the request and the response head; the events go to `events.json`."""
    url = _recorded_url(http.url)
    return NetworkExchange(
        method=http.method,
        url=url,
        path=_url_path(url),
        status=outcome.status,
        requestHeaders=dict(sent.headers if sent else http.headers or {}),
        requestBody=sent.body if sent else http.body,
        requestFiles=sent.files if sent else None,
        responseHeaders=outcome.headers,
        durationMs=round(outcome.duration_ms, 1),
        error=error if outcome.status is None else None,
    )


def pick_event_data(spec: SaveEventData, saved: SavedStream) -> str:
    """The `data` of the first or last event named `spec.event`, skipping an `until` data marker.

    Raises:
        base.SelectorError: No such event arrived.
    """
    found = [e for e in saved.events if e.name == spec.event and e.position != saved.marker]
    if not found:
        raise base.SelectorError(f"http: saveEventData found no {spec.event!r} event in the stream")
    return (found[0] if spec.which == "first" else found[-1]).data


def _do_stream(http: HttpRequest, bindings: dict[str, str] | None, cancelled: CancelSource) -> None:
    """Send the request once and read its Server-Sent Events (BE-0540).

    A list that read past the status and media-type check is saved even when the step then fails, so
    a reader of the run sees what arrived; a second write to one `saveEvents` name fails the step
    before the request is sent.
    """
    assert http.stream is not None
    recorder = current_recorder()
    store = recorder.streams if recorder is not None else StreamStore()
    if http.save_events is not None:
        try:
            store.reserve(http.save_events)
        except DuplicateStreamName as e:
            raise base.SelectorError(str(e)) from None
    outcome = StreamOutcome()
    error: str | None = None
    sent_box = _SentBox()
    try:
        # `_prepare` runs on this thread, so install the box here as `_send_bounded`'s worker does.
        _BOX.box = sent_box
        try:
            req = _prepare(http)
        finally:
            _BOX.box = None
        try:
            read_stream(req, http.stream, http.status_codes, outcome, cancelled)
        except StreamFailed as e:
            error = str(e)
            raise base.SelectorError(error) from None
        if http.save_event_data is not None and bindings is not None:
            data = pick_event_data(http.save_event_data, outcome.saved)
            bindings[f"vars.{http.save_event_data.var}"] = data
        if http.save_status is not None and bindings is not None and outcome.status is not None:
            bindings[f"vars.{http.save_status}"] = str(outcome.status)
    except Exception as e:
        if error is None:
            error = str(e) or repr(e)
        raise
    finally:
        if recorder is not None and (outcome.status is not None or error is not None):
            recorder.add(
                _stream_exchange(http, outcome, error, sent_box.sent),
                outcome.completed or time.monotonic(),
            )
            if outcome.accepted:
                recorder.add_stream(outcome.saved)
        if outcome.accepted and http.save_events is not None:
            store.save(http.save_events, outcome.saved)


def _saved_text_vars(spec: HttpRequest) -> list[str]:
    """The variables that hold response text: `saveBody`, and `saveEventData` (BE-0540)."""
    names = [spec.save_body] if spec.save_body is not None else []
    if spec.save_event_data is not None:
        names.append(spec.save_event_data.var)
    return names


def flag_saved_body(spec: HttpRequest, derived: DerivedSecrets, *, completed: bool) -> None:
    """Flag the `saveBody` / `saveEventData` variable unquotable when the request used a secret (BE-0541).

    A `var` assertion reason quotes an excerpt of the body it judges, and an authenticated call's
    body can hold a token or personal data that no masking rule knows. The flag covers a `${secrets.*}`
    token, a secret variable, or an already flagged variable anywhere in the request (URL, headers,
    body). Fail-closed like `record_http_secret`: only a *completed* step clears an earlier flag.
    """
    names = _saved_text_vars(spec)
    if not names:
        return
    tokens = find_tokens(spec.model_dump(by_alias=True))
    if any(derived.is_flagged_input(t) for t in tokens):
        derived.unquotable.update(names)
    elif completed:
        derived.unquotable.difference_update(names)


def record_http_secret(
    spec: HttpRequest,
    exchange: NetworkExchange | None,
    bindings: Mapping[str, str],
    derived: DerivedSecrets,
    *,
    completed: bool,
    events: SavedStream | None = None,
) -> None:
    """After an `http` step: treat what a secret-bearing request received as secret (BE-0524).

    A token received in exchange for a credential matches no configured name, no known secret value,
    and no credential shape, so the redactor learns it here. *spec* is the written step, since only
    the uninterpolated form says whether an input was a secret. Fail-closed like `record_parse_json`:
    only a *completed* step clears an earlier mark on its `saveBody` variable. A body shorter than
    `_MIN_DERIVED_BODY` is not masked as literal text, though its variable is still marked secret.
    """
    tokens = find_tokens(spec.model_dump(by_alias=True))
    secret = any(
        t.startswith("secrets.")
        or (t.startswith("vars.") and t.removeprefix("vars.") in derived.secret_vars)
        for t in tokens
    )
    names = _saved_text_vars(spec)
    flag_saved_body(spec, derived, completed=completed)
    if secret:
        values = [exchange.response_body] if exchange and exchange.response_body else []
        # A stream's events are its body, held in `events.json` instead of the exchange (BE-0540).
        if events is not None:
            values.extend(e.data for e in events.events)
        for name in names:
            if f"vars.{name}" in bindings:
                values.append(bindings[f"vars.{name}"])
                derived.secret_vars.add(name)
        derived.register([v for v in values if len(v) >= _MIN_DERIVED_BODY])
    elif completed:
        derived.secret_vars.difference_update(names)


@_handler("http")
def _do_http_action(
    _d: object, step: Step, _r: object, _c: object, bindings: dict[str, str] | None
) -> None:
    assert step.http is not None
    _do_http(step.http, bindings)
