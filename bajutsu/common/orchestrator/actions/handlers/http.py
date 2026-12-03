"""The `http` step: issue an HTTP request (test-data setup, webhook triggers, API calls) and
optionally save the response body (`saveBody`) and status (`saveStatus`) to vars.*. With `timeout`,
the request repeats until the expected status (BE-0515). Each step leaves one exchange in the
scenario's `network.json` (BE-0524)."""

from __future__ import annotations

import hashlib
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit
from urllib.request import Request

from bajutsu.common.cancellation import CancelSource, RunCancelled, not_cancelled
from bajutsu.common.drivers import base
from bajutsu.common.evidence.network import NetworkExchange
from bajutsu.common.orchestrator.actions._registry import _handler
from bajutsu.common.orchestrator.step_exchanges import current_recorder
from bajutsu.common.orchestrator.types import Clock, DerivedSecrets, RealClock
from bajutsu.common.scenario import HttpRequest, MultipartPart, Step
from bajutsu.common.scenario.interp import find_tokens

# The ceiling on one request, and how often a `timeout` wait repeats it. Like `email`, each repeat
# is a call to a remote service, so it runs about once a second rather than at the UI's poll rate.
_REQUEST_TIMEOUT = 30.0
_HTTP_POLL = 1.0
# The shortest response body a secret-bearing request registers for literal masking (BE-0524). A
# shorter body is a status word (`ok`, `{}`, `true`) that the redactor's plain replace would blank
# across the rest of the scenario's evidence; the `saveBody` variable is still marked secret.
_MIN_DERIVED_BODY = 8
# The multipart boundary's fixed prefix; with 32 hexadecimal characters after it, the boundary stays
# well inside the format's 70-character limit (RFC 2046).
_BOUNDARY_PREFIX = "bajutsu-"
_OCTET_STREAM = "application/octet-stream"


class _HttpError(base.SelectorError):
    """A request that got no response. `kind` names why without quoting the URL or the error,
    which a `parallel` step's reason must not do (BE-0522)."""

    def __init__(self, message: str, kind: str) -> None:
        super().__init__(message)
        self.kind = kind


@dataclass(frozen=True)
class _Response:
    """One response as it arrived: the body stays bytes until a reader picks its decoding."""

    status: int
    headers: dict[str, str]
    raw: bytes

    @property
    def text(self) -> str:
        """The lenient decode the step has always given `saveBody` and the status check."""
        return self.raw.decode("utf-8", errors="replace")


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


def _multipart(parts: list[MultipartPart]) -> tuple[bytes, str]:
    """The encoded `multipart/form-data` body and its `Content-Type` (BE-0535).

    Raises:
        _HttpError: A part field holds a line break or a double quote, a fixture fails to read, or a
            part's bytes hold the boundary.
    """
    encoded: list[tuple[MultipartPart, bytes, str | None]] = []
    digests: list[str] = []
    for part in parts:
        _check_header_value("name", part.name)
        if part.filename is not None:
            _check_header_value("filename", part.filename)
        if part.content_type is not None:
            _check_header_value("contentType", part.content_type)
        if part.file is not None:
            data = _read_fixture(part.file, part.resolved_file)
            digests.append(hashlib.sha256(data).hexdigest())
            # The authored ref's base name, not the resolved one a symlink may differ by.
            filename = part.filename if part.filename is not None else PurePosixPath(part.file).name
            _check_header_value("filename", filename)
            encoded.append((part, data, filename))
        else:
            assert part.value is not None  # `MultipartPart` requires one of value / file
            encoded.append((part, part.value.encode("utf-8"), None))
    boundary = _boundary(digests)
    delimiter = boundary.encode("ascii")
    out = bytearray()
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
        out += f"--{boundary}\r\nContent-Disposition: {disposition}\r\n".encode()
        if content_type is not None:
            out += f"Content-Type: {content_type}\r\n".encode()
        out += b"\r\n" + data + b"\r\n"
    out += f"--{boundary}--\r\n".encode()
    return bytes(out), f"multipart/form-data; boundary={boundary}"


def _body(request: HttpRequest) -> tuple[bytes | None, dict[str, str]]:
    """The request's body bytes and headers, for whichever body form it sets."""
    headers = dict(request.headers or {})
    if request.body_file is not None:
        data = _read_fixture(request.body_file, request.resolved_body_file)
        if not any(k.lower() == "content-type" for k in headers):
            headers["Content-Type"] = _OCTET_STREAM
        return data, headers
    if request.multipart is not None:
        data, content_type = _multipart(request.multipart)
        headers["Content-Type"] = content_type
        return data, headers
    return (request.body.encode("utf-8") if request.body else None), headers


def _prepare(request: HttpRequest) -> Request:
    """Build the request, refusing any protocol but http/https."""
    if not request.url.startswith(("http://", "https://")):
        raise _HttpError(
            f"http: only http/https URLs are allowed, got {request.url!r}", "disallowed protocol"
        )
    data, headers = _body(request)
    return Request(  # noqa: S310 (scheme restricted to http/https above)
        request.url,
        data=data,
        headers=headers,
        method=request.method,
    )


def _error_kind(cause: object) -> str:
    return "timeout" if isinstance(cause, TimeoutError) else "request error"


def _fetch_response(req: Request, timeout: float) -> _Response:
    """Send a prepared request once and return the response as it arrived, whatever its status."""
    # `OSError` / `HTTPException` as well as `URLError`: urllib wraps only a failure to send, so a
    # read timeout or a dropped connection would otherwise escape the step's own failure handling.
    try:
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (http/https only)
                return _Response(resp.status, dict(resp.headers.items()), resp.read())
        except urllib.error.HTTPError as e:
            return _Response(e.code, dict(e.headers.items()), e.read())
    except urllib.error.URLError as e:
        raise _HttpError(f"http: request failed: {e.reason}", _error_kind(e.reason)) from e
    except (OSError, HTTPException) as e:
        raise _HttpError(f"http: request failed: {e!r}", _error_kind(e)) from e


def _fetch(req: Request, timeout: float) -> tuple[int, str]:
    """Send a prepared request once and return the status and the leniently decoded body."""
    response = _fetch_response(req, timeout)
    return response.status, response.text


def _send(request: HttpRequest, timeout: float) -> _Response:
    """Issue the request once and return the response, whatever its status is."""
    return _fetch_response(_prepare(request), timeout)


def _attempt(request: HttpRequest, timeout: float, log: _Attempts) -> _Response:
    """`_send`, with its outcome noted in *log*."""
    log.count += 1
    started = time.monotonic()
    try:
        response = _send(request, timeout)
    except Exception as e:
        # Any escape, not only the step's own `SelectorError`: an entry with neither a status nor
        # an error would say nothing about why the request got no answer.
        log.response, log.error = None, str(e) or repr(e)
        raise
    else:
        log.response, log.error = response, None
        return response
    finally:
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


def _await_status(
    http: HttpRequest, timeout: float, clock: Clock, cancelled: CancelSource, log: _Attempts
) -> tuple[int, str]:
    """Repeat the request until the response carries a status `http.status` names, and return it.

    The first response whose status is any listed code ends the wait (BE-0515, BE-0541); the result
    is that status and the body.

    A condition wait bounded by `timeout`: another status leads to the next attempt, and so does a
    request that used up its own time. A request that errors sooner fails at once.

    Raises:
        base.SelectorError: The deadline passed, or a request got no response.
        RunCancelled: The run was cancelled mid-wait (BE-0370).
    """
    wanted = http.status_codes or []
    deadline = clock.now() + timeout
    last: int | None = None
    cut_off: base.SelectorError | None = None
    while True:
        if cancelled():
            raise RunCancelled
        remaining = deadline - clock.now()
        if remaining <= 0:
            break
        budget = min(remaining, _REQUEST_TIMEOUT)
        started = clock.now()
        try:
            response = _attempt(http, budget, log)
        except base.SelectorError as e:
            # Elapsed time tells a real error from a request its own time limit cut short.
            if clock.now() - started < budget:
                raise
            cut_off = e
            continue
        cut_off = None
        if response.status in wanted:
            return response.status, response.text
        last = response.status
        clock.sleep(max(0.0, min(_HTTP_POLL, deadline - clock.now())))
    seen = "no response arrived" if last is None else f"last status was {last}"
    # A cut-off last request may mean more than slowness, so its cause is kept.
    if cut_off is not None:
        seen += f"; last attempt: {cut_off}"
    raise base.SelectorError(
        f"http: no status {http.status_label} within {timeout:g}s; {seen}"
    ) from cut_off


def _exchange(http: HttpRequest, log: _Attempts) -> NetworkExchange:
    """The step's record: the request as sent, and the last response or why there was none.

    The strict decode is the record's alone (`saveBody` keeps the lenient one): a body that is not
    UTF-8 cannot be masked, so only its length is kept.
    """
    response = log.response
    text: str | None = None
    binary_bytes: int | None = None
    if response is not None:
        try:
            text = response.raw.decode("utf-8")
        except UnicodeDecodeError:
            binary_bytes = len(response.raw)
    # Built in `_do_http`'s `finally`, so a URL `urlsplit` rejects must not replace the step's own
    # error with a `ValueError` raised here.
    try:
        path = urlsplit(http.url).path
    except ValueError:
        path = ""
    return NetworkExchange(
        method=http.method,
        url=http.url,
        path=path,
        status=response.status if response is not None else None,
        requestHeaders=dict(http.headers or {}),
        requestBody=http.body,
        responseHeaders=response.headers if response is not None else {},
        responseBody=text,
        responseBodyBytes=binary_bytes,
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
    log = _Attempts()
    try:
        if http.timeout is not None:
            status, body = _await_status(http, http.timeout, clock or RealClock(), cancelled, log)
        else:
            response = _attempt(http, _REQUEST_TIMEOUT, log)
            status, body = response.status, response.text
            wanted = http.status_codes
            if wanted is not None and status not in wanted:
                raise base.SelectorError(f"http: expected status {http.status_label}, got {status}")
        _store_response(http, status, body, bindings)
    finally:
        recorder = current_recorder()
        if recorder is not None and log.count:
            recorder.add(_exchange(http, log), log.completed)


def flag_saved_body(spec: HttpRequest, derived: DerivedSecrets, *, completed: bool) -> None:
    """Flag the `saveBody` variable unquotable when the request used a secret (BE-0541).

    A `var` assertion reason quotes an excerpt of the body it judges, and an authenticated call's
    body can hold a token or personal data that no masking rule knows. The flag covers a `${secrets.*}`
    token, a secret variable, or an already flagged variable anywhere in the request (URL, headers,
    body). Fail-closed like `record_http_secret`: only a *completed* step clears an earlier flag.
    """
    if spec.save_body is None:
        return
    tokens = find_tokens(spec.model_dump(by_alias=True))
    if any(derived.is_flagged_input(t) for t in tokens):
        derived.unquotable.add(spec.save_body)
    elif completed:
        derived.unquotable.discard(spec.save_body)


def record_http_secret(
    spec: HttpRequest,
    exchange: NetworkExchange | None,
    bindings: Mapping[str, str],
    derived: DerivedSecrets,
    *,
    completed: bool,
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
    saved = f"vars.{spec.save_body}" if spec.save_body is not None else None
    flag_saved_body(spec, derived, completed=completed)
    if secret:
        values = [exchange.response_body] if exchange and exchange.response_body else []
        if saved is not None and saved in bindings:
            values.append(bindings[saved])
            derived.secret_vars.add(saved.removeprefix("vars."))
        derived.register([v for v in values if len(v) >= _MIN_DERIVED_BODY])
    elif completed and spec.save_body is not None:
        derived.secret_vars.discard(spec.save_body)


@_handler("http")
def _do_http_action(
    _d: object, step: Step, _r: object, _c: object, bindings: dict[str, str] | None
) -> None:
    assert step.http is not None
    _do_http(step.http, bindings)
