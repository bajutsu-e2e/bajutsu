"""The `http` step: issue an HTTP request (test-data setup, webhook triggers, API calls) and
optionally save the response body (`saveBody`) and status (`saveStatus`) to vars.*. With `timeout`,
the request repeats until the expected status (BE-0515). Each step leaves one exchange in the
scenario's `network.json` (BE-0524)."""

from __future__ import annotations

import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from http.client import HTTPException
from urllib.parse import urlsplit
from urllib.request import Request

from bajutsu.common.cancellation import CancelSource, RunCancelled, not_cancelled
from bajutsu.common.drivers import base
from bajutsu.common.evidence.network import NetworkExchange
from bajutsu.common.orchestrator.actions._registry import _handler
from bajutsu.common.orchestrator.step_exchanges import current_recorder
from bajutsu.common.orchestrator.types import Clock, DerivedSecrets, RealClock
from bajutsu.common.scenario import HttpRequest, Step
from bajutsu.common.scenario.interp import find_tokens

# The ceiling on one request, and how often a `timeout` wait repeats it. Like `email`, each repeat
# is a call to a remote service, so it runs about once a second rather than at the UI's poll rate.
_REQUEST_TIMEOUT = 30.0
_HTTP_POLL = 1.0
# The shortest response body a secret-bearing request registers for literal masking (BE-0524). A
# shorter body is a status word (`ok`, `{}`, `true`) that the redactor's plain replace would blank
# across the rest of the scenario's evidence; the `saveBody` variable is still marked secret.
_MIN_DERIVED_BODY = 8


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


def _prepare(request: HttpRequest) -> Request:
    """Build the request, refusing any protocol but http/https."""
    if not request.url.startswith(("http://", "https://")):
        raise _HttpError(
            f"http: only http/https URLs are allowed, got {request.url!r}", "disallowed protocol"
        )
    return Request(  # noqa: S310 (scheme restricted to http/https above)
        request.url,
        data=request.body.encode("utf-8") if request.body else None,
        headers=dict(request.headers or {}),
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
