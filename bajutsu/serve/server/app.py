"""The hosted-backend control plane: a FastAPI app over the serve seams (BE-0015 server phase).

`make_app(state)` serves the **same** SPA + API as the local stdlib handler, delegating every
request to the shared `bajutsu.serve.operations` — so the local and hosted backends stay in
lockstep and only differ in which seam implementations the `ServeState` carries. FastAPI is a base
dependency (BE-0449), but this module is still imported only when the FastAPI transport is selected
(the import guard in ``tests/serve/test_import_guard.py`` keeps it off the default path), so the CLI
starts without loading it.

The uniform (JSON/text) routes are generated from the shared `bajutsu.serve.routes` registry
(BE-0253 Part 3): `make_app` iterates `ROUTES` and registers each entry that carries a `handle` and
is not `local_only`, so this backend's route table is derived from the same source of truth the
stdlib handler dispatches from — the two can't drift. `off_loop` routes (the SPA index, the
ES-module frontend, run file / range / archive serving, SSE, the OAuth round-trip, login, and the
raw-body uploads) write their own responses and stay bespoke below. `local_only` routes
(`/api/ant/login`, `/api/capture/*`) need a single-process model (an in-process `Driver`, a
machine-global credential) that a horizontally scaled deployment can't offer, so a hosted
deployment skips them. A deployment that is not hosted, such as the local start (BE-0449), sits at
the device and registers them, so authoring keeps capture and the live step picker.

The transport-specific parts mirror the stdlib handler one-to-one: the auth gate (BE-0051), the
unconditional CSRF Origin check and Host allowlist (BE-0121), the session cookie, and the hardening
response headers.
"""

from __future__ import annotations

import asyncio
import errno
import json
import logging
import os
import stat
from collections.abc import AsyncIterator, Callable, Iterator
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    StreamingResponse,
)
from starlette.requests import ClientDisconnect
from starlette.types import Receive, Scope, Send

from bajutsu.common.run_meta.object_store import content_type_for
from bajutsu.serve import api_keys, authz, gate, oplog
from bajutsu.serve import operations as ops
from bajutsu.serve.artifacts import SANDBOX_POLICY
from bajutsu.serve.handler import (
    _JS_MODULES,
    _OAUTH_STATE_COOKIE,
    _SESSION_COOKIE,
    _asset,
    _index_html,
)
from bajutsu.serve.helpers import (
    INLINE_ARTIFACT_CACHE_CONTROL,
    SIGNED_REDIRECT_CACHE_CONTROL,
    range_reply,
    valid_run_id,
)
from bajutsu.serve.routes import ROUTES, Handle, Route, json_body_cap
from bajutsu.serve.server.file_object_store import FileObjectStore, PendingPut
from bajutsu.serve.sessions import Principal
from bajutsu.serve.state import ConfigUnavailable, ServeState
from bajutsu.serve.upload_artifacts import StoredKind
from bajutsu.serve.uploads import (
    MAX_SCENARIO_ZIP_TOTAL_BYTES,
    MAX_UPLOAD_BYTES,
    BoundedZipReceiver,
    UploadTooLarge,
    bounded_zip_receiver,
)
from bajutsu.serve.uploads.run_bundle import MAX_RUN_IMPORT_BYTES

# How long an idle SSE stream waits before sending a `:keepalive` comment (and rechecking for a
# client disconnect). Short enough to stay under a reverse proxy's idle timeout (BE-0015).
_SSE_KEEPALIVE = 15.0


def _next_frame(frames: Iterator[str]) -> str | None:
    # `next` with a default, as a typed function: the overloaded builtin loses the frame type
    # through `run_in_threadpool`'s ParamSpec. None marks exhaustion, because `StopIteration`
    # cannot cross the threadpool/coroutine boundary cleanly.
    return next(frames, None)


# Route-path constants reused as FastAPI decorators below. The open-endpoint list itself lives in
# `gate.is_open`, shared with the stdlib backend (BE-0253).
_LOGIN_PATH = "/api/login"
_LOGOUT_PATH = "/api/logout"
_OAUTH_LOGIN = "/api/oauth/login"
_OAUTH_CALLBACK = "/api/oauth/callback"

_logger = logging.getLogger(__name__)


def _https(request: Request) -> bool:
    return gate.served_over_https(request.url.scheme, request.headers.get("x-forwarded-proto"))


def _set_session_cookie(resp: Response, request: Request, sid: str) -> None:
    resp.set_cookie(
        _SESSION_COOKIE,
        sid,
        httponly=True,
        samesite="strict",
        path="/",
        secure=_https(request),
    )


def _result(payload_status: tuple[Any, int]) -> Response:
    payload, status = payload_status
    # A 204/304 is framed as content-length 0 no matter what we declare (RFC 9110 6.4.1, and h11's
    # `_body_framing` enforces it), so sending the payload anyway makes uvicorn raise
    # `LocalProtocolError: Too much data for declared Content-Length` — which the worker lease's
    # empty-queue 204 did on every idle poll. Drop the body instead of the connection.
    if status in (204, 304):
        return Response(status_code=status)
    return JSONResponse(payload, status_code=status)


class _FastapiCtx:
    """Adapt one FastAPI request to the backend-neutral `RequestCtx` the route registry expects
    (BE-0253) — the hosted-backend twin of the stdlib handler's `_StdlibCtx`. Starlette has already
    URL-decoded the path params and query, so `path_param`/`query` return them straight through,
    honoring the shared `path_param` "returns the decoded segment" contract without a second
    `unquote`."""

    def __init__(
        self,
        request: Request,
        body: dict[str, Any],
        *,
        actor: Callable[[], str | None],
        session: Callable[[], str | None],
        auth_method: Callable[[], gate.AuthMethod | None],
        machine_org: Callable[[], str | None],
        ci_job: Callable[[], dict[str, str] | None],
    ) -> None:
        self._request = request
        self._body = body
        self._actor = actor
        self._session = session
        self._auth_method = auth_method
        self._machine_org = machine_org
        self._ci_job = ci_job

    def path_param(self, name: str) -> str:
        return str(self._request.path_params[name])

    def query(self, key: str) -> str | None:
        return self._request.query_params.get(key)

    def body(self) -> dict[str, Any]:
        return self._body

    def actor(self) -> str | None:
        return self._actor()

    def session(self) -> str | None:
        return self._session()

    def auth_method(self) -> gate.AuthMethod | None:
        return self._auth_method()

    def machine_org(self) -> str | None:
        return self._machine_org()

    def ci_job(self) -> dict[str, str] | None:
        return self._ci_job()


def _serve_artifact(art: Any, request: Request, *, filename: str | None = None) -> Response:
    """Emit an `Artifact` (404 if None): a 302 to its signed URL (server store) or its inline bytes
    (local), honoring a `Range` request (a report's `<video>` needs 206/`Content-Range` to seek).
    `filename`, when given, forces a download via Content-Disposition (the archive route); a redirect
    relies on the signed URL's own disposition. Mirrors the stdlib handler's `_serve_artifact`."""
    if art is None:
        return _result(({"error": "not found"}, 404))
    if art.redirect is not None:  # a server store hands back a signed URL
        return RedirectResponse(
            art.redirect,
            status_code=302,
            headers={"Cache-Control": SIGNED_REDIRECT_CACHE_CONTROL},
        )
    status, chunk, headers = range_reply(art.body or b"", request.headers.get("range"))
    headers = {**headers, "Cache-Control": INLINE_ARTIFACT_CACHE_CONTROL}
    if art.sandbox:
        headers["Content-Security-Policy"] = SANDBOX_POLICY
    if status == 416:
        return Response(status_code=416, headers=headers)
    if filename is not None:
        headers = {**headers, "Content-Disposition": f'attachment; filename="{filename}"'}
    return Response(chunk, status_code=status, media_type=art.content_type, headers=headers)


def _store_signature_ok(
    store: FileObjectStore, method: str, key: str, content_type: str, request: Request
) -> bool:
    """Whether the request's ``expires`` / ``sig`` query parameters authorize *method* on *key*."""
    try:
        expires = int(request.query_params.get("expires", ""))
    except ValueError:
        return False
    return store.signer.verify(
        method, key, content_type, expires, request.query_params.get("sig", "")
    )


async def _json_body(request: Request, cap: int) -> dict[str, Any] | Response:
    """A POST's JSON object, read at most *cap* bytes deep, or the error response to send instead.

    Parsed the way the stdlib handler parses it (empty -> {}, malformed or non-object -> 400), so
    both backends reject the same input the same way. The cap is checked against Content-Length
    first and again while reading, so a chunked or lying body is cut off at *cap* rather than
    buffered whole (413).
    """
    too_large = _result(({"error": f"request body over {cap} bytes"}, 413))
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > cap:
        return too_large
    chunks: list[bytes] = []
    received = 0
    async for chunk in request.stream():
        received += len(chunk)
        if received > cap:
            return too_large
        chunks.append(chunk)
    try:
        parsed = json.loads(b"".join(chunks) or b"{}")
    except json.JSONDecodeError:
        return _result(({"error": "bad json"}, 400))
    if not isinstance(parsed, dict):
        return _result(({"error": "expected a JSON object"}, 400))
    return parsed


def _store_put_cap() -> int:
    # Read live, like `BoundedZipReceiver`, so a test can shrink the cap with a monkeypatch.
    return bounded_zip_receiver.MAX_UPLOAD_BYTES


async def _receive_store_body(
    request: Request, pending: PendingPut, cap: int
) -> tuple[dict[str, str], int] | None:
    """Stream the request body into *pending* and commit it, or abort it and return the error."""
    received = 0
    try:
        async for chunk in request.stream():
            received += len(chunk)
            # Counted while reading too, so a lying or absent Content-Length can't overrun it.
            if received > cap:
                await run_in_threadpool(pending.abort)
                return {"error": f"upload too large (max {cap} bytes)"}, 413
            await run_in_threadpool(pending.write, chunk)
        await run_in_threadpool(pending.commit)
    except ClientDisconnect:
        await run_in_threadpool(pending.abort)
        return {"error": "upload interrupted"}, 400
    except OSError:
        # The server's own fault (a full disk on write or fsync), not the uploader's: a 5xx lets a
        # worker tell the two apart.
        await run_in_threadpool(pending.abort)
        return {"error": "upload could not be stored"}, 500
    except BaseException:
        # A cancelled request must not leave its staging file behind in the store.
        pending.abort()
        raise
    return None


class _StoreFileResponse(FileResponse):
    """A `FileResponse` that answers 404, not a 500, when the object vanished after the route found
    it (a concurrent purge). The stat it takes here is the one Starlette would take, so range
    support is unchanged; a delete landing after the headers are sent still ends that read."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if self.stat_result is None:
            try:
                st = await run_in_threadpool(os.stat, self.path)
            except FileNotFoundError:
                st = None
            if st is None or not stat.S_ISREG(st.st_mode):
                await _result(({"error": "not found"}, 404))(scope, receive, send)
                return
            self.stat_result = st
            self.set_stat_headers(st)
        await super().__call__(scope, receive, send)


def _begin_put_error(e: OSError) -> tuple[dict[str, Any], int]:
    # A key component that is an existing file, or a name too long for the filesystem: the key
    # conflicts with what the store holds. No path in the message.
    if e.errno in (errno.EEXIST, errno.ENOTDIR, errno.ENAMETOOLONG):
        return {"error": "object key conflicts with the store"}, 409
    # Anything else (a full disk, a permission loss) is ours, like `_receive_store_body`'s 500.
    return {"error": "upload could not be stored"}, 500


def _register_store_routes(app: FastAPI, store: FileObjectStore) -> None:
    """Serve the `FileObjectStore`'s signed GET and PUT URLs (BE-0449). The signature is the only
    authorization, so each route verifies it before touching the disk, and accepts nothing else."""

    @app.get(gate.SIGNED_STORE_PREFIX + "{key:path}")
    async def store_get(key: str, request: Request) -> Response:
        if not _store_signature_ok(store, "GET", key, "", request):
            return _result(({"error": "invalid or expired signature"}, 403))
        try:
            path = store.path_for(key)
            found = await run_in_threadpool(path.is_file)
        except (ValueError, OSError):  # an escaping key, or a name the filesystem rejects
            return _result(({"error": "not found"}, 404))
        if not found:
            return _result(({"error": "not found"}, 404))
        return _StoreFileResponse(
            path,
            media_type=content_type_for(key),
            headers={
                "Cache-Control": SIGNED_REDIRECT_CACHE_CONTROL,
                # Worker-written HTML or SVG is served from this origin; a sandbox without
                # allow-same-origin keeps it from acting as the UI (cookies, same-origin API calls).
                "Content-Security-Policy": "sandbox",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.put(gate.SIGNED_STORE_PREFIX + "{key:path}")
    async def store_put(key: str, request: Request) -> Response:
        content_type = request.query_params.get("ct", "")
        if not _store_signature_ok(store, "PUT", key, content_type, request):
            return _result(({"error": "invalid or expired signature"}, 403))
        # The signature binds the content type, so a body sent under another one is refused the
        # way S3 refuses it (a signature mismatch), not stored under the wrong type.
        if (request.headers.get("content-type") or "") != content_type:
            return _result(({"error": "content type does not match the signed URL"}, 403))
        cap = _store_put_cap()
        if int(request.headers.get("content-length") or 0) > cap:
            return _result(({"error": f"upload too large (max {cap} bytes)"}, 413))
        try:
            pending = await run_in_threadpool(store.begin_put, key)
        except ValueError:
            return _result(({"error": "invalid object key"}, 400))
        except OSError as e:
            return _result(_begin_put_error(e))
        error = await _receive_store_body(request, pending, cap)
        if error is not None:
            return _result(error)
        return Response(status_code=200)


# C901 and PLR0915 fold each nested function's count into the function enclosing it, so this score
# measures the endpoint functions defined below, not branching here. Ruff bounds each of those on
# its own, so the exemption loses no signal (BE-0386).
def make_app(state: ServeState) -> FastAPI:  # noqa: C901, PLR0915
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.exception_handler(ConfigUnavailable)
    async def config_unavailable(_request: Request, exc: ConfigUnavailable) -> JSONResponse:
        # A bound configuration this replica cannot materialize is worth retrying, and never worth
        # answering with a different one (BE-0521).
        return JSONResponse({"error": str(exc)}, status_code=503)

    def _caller(request: Request) -> gate.Caller | None:
        """Who `_security_gate` admitted this request as, or None for a path it leaves open."""
        caller = getattr(request.state, "caller", None)
        return caller if isinstance(caller, gate.Caller) else None

    def _auth_method(request: Request) -> gate.AuthMethod | None:
        caller = _caller(request)
        return caller.method if caller is not None else None

    def _actor(request: Request) -> str | None:
        # The gate's own read, rather than a second one a session revoked or expired mid-request
        # would answer None to (BE-0414 unit 3). Carried for every caller shape, not only a machine:
        # a person answering None to that second read also resolves `org_of(None)`, so the write
        # would land in `default` rather than their own tenant.
        caller = _caller(request)
        return caller.identity if caller is not None else None

    def _machine_org(request: Request) -> str | None:
        """The tenant a machine principal acts as (BE-0414 unit 3), stashed by `_security_gate`.

        Read off the request rather than looked up again: `state.org_of` reads the actor's persisted
        user row, which a machine has none of, so every allowlisted call would otherwise resolve
        `default` — a cross-tenant hole on exactly the routes the allowlist opens. The gate has
        already read the principal, so reusing its answer also avoids a second session lookup.
        """
        org = getattr(request.state, "machine_org", None)
        return org if isinstance(org, str) else None

    def _ci_job(request: Request) -> dict[str, str] | None:
        """The CI job a machine principal's session was minted for, stashed by `_security_gate`
        beside `machine_org` from the same principal read."""
        job = getattr(request.state, "ci_job", None)
        return job if isinstance(job, dict) else None

    def _session(request: Request) -> str | None:
        """This request's login-session id, or None for a shared-token or API-key caller
        (BE-0393 unit 2) — the hosted twin of the stdlib handler's `_session_value`. A cookie naming a session the store no
        longer knows resolves to None, so a revoked session reads the fallback binding rather than a
        slot it can no longer own.

        None for a machine principal too (BE-0414 unit 3), which validates like any session but owns
        no member slot: BE-0393 sized that map for members, and its restore is a Git or bundle fetch
        paid once per session. One session per CI job would pay that fetch per job and evict
        members' slots, so a machine reads the deployment's fallback instead."""
        if _machine_org(request) is not None or _auth_method(request) == "bearer":
            return None
        sid = request.cookies.get(_SESSION_COOKIE)
        return sid if sid is not None and state.auth.valid_session(sid) else None

    # The `file://` store's routes exist only when this server is that store (BE-0449).
    file_store = state.object_store if isinstance(state.object_store, FileObjectStore) else None

    def _authenticate(request: Request, path: str) -> gate.Caller | None:
        return gate.authenticate(
            state.auth,
            request.headers.get("authorization", ""),
            request.cookies.get(_SESSION_COOKIE),
            path=path,
        )

    def _gate_session(request: Request, method: str, path: str) -> Response | None:
        """The shared-token and session half of the gate: the refusal to send, or None to admit."""
        caller = _authenticate(request, path)
        if caller is None:
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        if gate.forbidden_without_token(state.auth, caller, path):
            return JSONResponse({"error": "forbidden"}, status_code=403)
        # A machine session (BE-0414) carries an identity like a human one, so its own gate runs
        # first and unconditionally — the role gate below would read it as a user with no row and
        # default it to viewer.
        principal = caller.principal
        is_machine = caller.method == "machine"
        if is_machine and gate.forbidden_for_machine(
            method, path, org=principal.org if principal is not None else None
        ):
            return JSONResponse({"error": "forbidden"}, status_code=403)
        request.state.caller = caller
        if is_machine and principal is not None:
            request.state.machine_org = principal.org
            request.state.ci_job = principal.ci_job
        # Enforce the user's role on mutating endpoints for an OAuth session (an identity)
        # when a database is wired (BE-0015 7c-2); token/Bearer has no identity and stays
        # full-access. A machine principal never reaches that gate — the allowlist above is
        # the whole of what governs it.
        login = None if is_machine else caller.identity
        if (
            login is not None
            and state.repository is not None
            and ops.forbidden_for_role(state, login, method, path)
        ):
            return JSONResponse({"error": "forbidden"}, status_code=403)
        return None

    def _gate_api_key(
        request: Request, path: str, key: Principal | api_keys.Refusal
    ) -> Response | None:
        """The API-key half (BE-0509): such a request has no session to read and no user row for
        the role gate, so what `admit` answered is the whole verdict."""
        if isinstance(key, api_keys.Refusal):
            return JSONResponse({"error": key.error}, status_code=key.status)
        caller = gate.Caller("api-key", key)
        if gate.forbidden_without_token(state.auth, caller, path):
            return JSONResponse({"error": "forbidden"}, status_code=403)
        request.state.caller = caller
        # The same slot a machine session fills, so `state.org_for` answers the key's org.
        request.state.machine_org = key.org
        # Bound on the request's own context, which the endpoint copies: the threadpool binding
        # inside `admit` does not come back out of it.
        oplog.bind_actor(key.identity)
        return None

    @app.middleware("http")
    async def _security_gate(request: Request, call_next: Any) -> Response:
        """Host allowlist + auth + CSRF + hardening headers, mirroring the stdlib handler's
        `_gate`/`_host_ok`/`_csrf_ok`/`end_headers` exactly so the two backends enforce the same
        policy (BE-0051/BE-0121)."""
        oplog.bind_request(oplog.new_request_id())
        # DNS-rebinding defense (BE-0121): a Host that names no bound interface is refused ahead of
        # everything else, regardless of the token/CSRF posture. An empty allowlist (a wildcard bind,
        # set by make_asgi_server) accepts any Host, so this is off unless we bound a named interface.
        if not gate.host_allowed(state.allowed_hosts, request.headers.get("host", "")):
            return _hardened(request, JSONResponse({"error": "host not allowed"}, status_code=403))
        # Block cross-origin state-changing requests unconditionally (BE-0121) — not only when a token
        # is configured. A no-token server would otherwise leave every POST as an unguarded CSRF
        # surface (the CSRF-to-arbitrary-config hole this closes). DELETE (delete a run,
        # BE-0225) is equally state-changing, so it is guarded too. No Origin (a non-browser client)
        # passes, matching the stdlib `_csrf_ok`.
        if request.method in ("POST", "PATCH", "DELETE") and not gate.csrf_ok(
            request.headers.get("origin"), request.headers.get("host") or ""
        ):
            return _hardened(
                request,
                JSONResponse({"error": "cross-origin request blocked"}, status_code=403),
            )
        # The router's own path. `request.url.path` is rebuilt as a URL and stops at a decoded `?`
        # or `#`, so it can name a different route from the one that runs.
        path, method = request.scope["path"], request.method
        # An open endpoint skips *both* gates, exactly as the stdlib handler's `_gate` returns
        # early on `is_open` before either runs. Keeping the machine check inside this branch is
        # what stops the two backends disagreeing about whether a caller holding a machine cookie
        # may still load the index or re-exchange its token — a divergence on a security branch is
        # the failure BE-0253 put this policy in `gate.py` to prevent.
        signed_store_route = file_store is not None and gate.is_signed_store_route(method, path)
        if not state.auth.gated:
            request.state.caller = _authenticate(request, path)
        elif not signed_store_route and not gate.is_open(
            method, path, oidc=state.auth.oidc is not None
        ):
            # An API key (BE-0509) is judged ahead of the session gates, as in the stdlib handler.
            # Off the event loop, since it reads and writes the database — but only for a bearer
            # shaped like one, so no other request waits on the shared threadpool to be gated.
            header = request.headers.get("authorization", "")
            key = (
                await run_in_threadpool(api_keys.admit, state, header, method, path)
                if api_keys.bearer_key(header) is not None
                else None
            )
            refusal = (
                _gate_session(request, method, path)
                if key is None
                else _gate_api_key(request, path, key)
            )
            if refusal is not None:
                return _hardened(request, refusal)
        try:
            response = await call_next(request)
        except Exception:
            # Log here, through oplog, so the traceback carries the request's correlation ids and
            # lands as one structured `exc_info` field. Answer the 500 ourselves rather than
            # re-raising: with no handler registered for a bare `Exception`, Starlette's own
            # `ServerErrorMiddleware` sends no response before re-raising, and the exception
            # re-reaches uvicorn's ASGI-exception logger — a *second*, unstructured, multi-line
            # dump on a logger ("uvicorn.error") that a `propagate=False` ancestor keeps off root,
            # so it bypasses oplog entirely. Swallowing it here keeps the traceback logged exactly
            # once, in the one structured shape.
            _logger.exception("unhandled exception in %s %s", request.method, request.url.path)
            # Deliberately *not* the stdlib handler's `_respond_uncaught` body (BE-0264), which
            # echoes the exception's own message: that backend is a local, single-tenant CLI run,
            # while this one is the hosted control plane, explicitly multi-tenant (BE-0055) — an
            # uncaught exception here is more likely to carry another tenant's data or config.
            # CodeQL's py/stack-trace-exposure flagged exactly this divergence; the full message
            # and traceback still reach oplog above, only the client-visible body is generic.
            return _hardened(
                request, JSONResponse({"error": "internal server error"}, status_code=500)
            )
        return _hardened(request, response)

    def _hardened(request: Request, response: Response) -> Response:
        # The shared hardening headers on every response (BE-0051); defined once in `gate` so both
        # backends emit the identical set (BE-0253).
        for name, value in gate.HARDENING_HEADERS.items():
            # Appended, so a sandboxed artifact keeps its own policy beside this one.
            if name == "Content-Security-Policy":
                response.headers.append(name, value)
            else:
                response.headers[name] = value
        if _https(request):
            response.headers[gate.HSTS_HEADER[0]] = gate.HSTS_HEADER[1]
        return response

    # --- SPA + static run artifacts (off_loop, bespoke) ---

    @app.get("/", response_class=HTMLResponse)
    @app.get("/index.html", response_class=HTMLResponse)
    async def index() -> HTMLResponse:
        return HTMLResponse(_index_html())

    @app.get("/serve.{name}.mjs")
    async def frontend_module(name: str) -> Response:
        # The ES-module frontend (BE-0247): the index loads these via <script type="module">, so the
        # hosted backend serves them alongside the stdlib handler (lockstep). Resolve the request to
        # the matching bundled module *constant* (not a string built from `name`), so an unknown or
        # traversing name 404s and no user-derived value ever reaches the file read (path-injection).
        # The `text/javascript` type is required for a browser to execute a module script. Not in the
        # route registry: its intra-segment `{name}` template (serve.{name}.mjs) is a shape the shared
        # matcher does not model, so both backends serve it bespoke.
        asset = next((m for m in _JS_MODULES if m == f"serve.{name}.mjs"), None)
        if asset is None:
            return _result(({"error": "not found"}, 404))
        return Response(_asset(asset), media_type="text/javascript; charset=utf-8")

    # The capture screenshot (off_loop, `local_only`): registered only where the local-only routes
    # are, below. Mirrors the stdlib handler's `_serve_capture_screenshot`.
    async def capture_screenshot(request: Request) -> Response:
        session = state.capture
        if session is None or not session.screenshot_path.exists():
            return _result(({"error": "no active capture session"}, 404))
        if session.actor is not None and _actor(request) != session.actor:
            return _result(({"error": "capture session belongs to another user"}, 403))
        data = await run_in_threadpool(session.screenshot_path.read_bytes)
        return Response(data, media_type="image/png", headers={"Cache-Control": "no-cache"})

    @app.get("/runs/{run_id}/archive.zip")
    async def run_archive(run_id: str, request: Request) -> Response:
        # A one-file download of the whole run (BE-0060), through the same org-scoped store as the
        # per-file route, so containment / multi-tenancy hold identically. Reject a non-segment id
        # up front so no `/` reaches the filename header (HTTP-splitting) — mirrors the stdlib
        # handler's `_serve_run_archive`. Declared before `/runs/{rel:path}` so the greedy run-file
        # route doesn't swallow it.
        if not valid_run_id(run_id):
            return _result(({"error": "not found"}, 404))
        store = state.for_org(state.org_of(_actor(request))).artifacts
        return _serve_artifact(store.archive(run_id), request, filename=f"{run_id}.zip")

    @app.get("/api/collections/{slug}.zip")
    async def collection_zip(slug: str, request: Request) -> Response:
        # One archive of every member's evidence (BE-0574). Declared before the uniform
        # `/api/collections/{slug}` read, which would otherwise take `<slug>.zip` as a slug.
        data, status = await run_in_threadpool(
            ops.collection_archive, state, slug, actor=_actor(request)
        )
        if status is not None:
            return _result((data, status))
        return Response(
            data,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{slug}.zip"'},
        )

    @app.get("/runs/{rel:path}")
    async def run_file(rel: str, request: Request) -> Response:
        # The actor's org-scoped artifact store: a run in another org's prefix reads as not-found
        # (BE-0015 multi-tenancy). report.html renders on view from the stored model (BE-0068).
        store = state.for_org(state.org_of(_actor(request))).artifacts
        # Off the loop: viewing a report can download the run from the store and render it.
        return _serve_artifact(await run_in_threadpool(ops.run_file, store, rel), request)

    # --- SSE (off_loop) ---

    @app.get("/api/jobs/{job_id}/events")
    async def job_events(job_id: str, request: Request) -> Response:
        frames = ops.job_sse(
            state,
            job_id,
            keepalive=_SSE_KEEPALIVE,
            actor=_actor(request),
            machine_org=_machine_org(request),
        )
        if frames is None:
            return _result(({"error": "no such job"}, 404))

        # The shared frame stream blocks (LogBus.stream), so pull each frame in a threadpool to keep
        # the event loop free. The stream's keepalive timeout bounds each pull, so between frames we
        # can check for a client disconnect and stop — freeing the worker thread within one
        # keepalive interval instead of parking it until the job ends. X-Accel-Buffering off so a
        # proxy doesn't buffer the stream.
        async def body() -> AsyncIterator[str]:
            # `next(it, _DONE)` returns the sentinel at exhaustion rather than raising StopIteration,
            # which can't cross the threadpool/coroutine boundary cleanly.
            while True:
                if await request.is_disconnected():
                    frames.close()
                    return
                frame = await run_in_threadpool(_next_frame, frames)
                if frame is None:
                    return
                yield frame

        return StreamingResponse(
            body(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # --- login + OAuth round-trip (off_loop, set cookies) ---

    @app.post(_LOGIN_PATH)
    async def login(request: Request) -> Response:
        body = await _json_body(request, json_body_cap(ROUTES, _LOGIN_PATH))
        if isinstance(body, Response):
            return body
        payload, status, sid = ops.login(state, str(body.get("token", "") or ""))
        await asyncio.sleep(authz.login_delay(status))
        resp = JSONResponse(payload, status_code=status)
        if sid is not None:
            _set_session_cookie(resp, request, sid)
        return resp

    @app.post(_LOGOUT_PATH)
    async def logout(request: Request) -> Response:
        # Mirror of the stdlib handler's `_post_logout` (BE-0571).
        payload, status = ops.logout(
            state, request.cookies.get(_SESSION_COOKIE), actor=_actor(request)
        )
        resp = JSONResponse(payload, status_code=status)
        if status == 200:
            resp.delete_cookie(
                _SESSION_COOKIE,
                path="/",
                httponly=True,
                samesite="strict",
                secure=_https(request),
            )
        return resp

    @app.post(gate.OIDC_EXCHANGE_PATH)
    async def oidc_exchange(request: Request) -> Response:
        body = await _json_body(request, json_body_cap(ROUTES, gate.OIDC_EXCHANGE_PATH))
        if isinstance(body, Response):
            return body
        # Mirror of the stdlib handler's `_post_oidc_exchange` (BE-0414 unit 1): a CI job presents
        # its OIDC token and gets a machine session cookie, so every later call in the pipeline is
        # an ordinary session request both backends already handle identically.
        # Off the event loop: verification can fetch the issuer's key set (a 5s timeout, taken
        # under `JwksCache`'s lock) and then writes the replay row, so running it inline would
        # stall every worker lease and heartbeat on this replica. `oauth_callback` below already
        # does the same for the same reason.
        payload, status, sid = await run_in_threadpool(
            ops.oidc_exchange,
            state,
            str(body.get("token", "") or ""),
            str(body.get("org", "") or ""),
        )
        resp = JSONResponse(payload, status_code=status)
        if sid is not None:
            _set_session_cookie(resp, request, sid)
        return resp

    @app.get(_OAUTH_LOGIN)
    async def oauth_login(request: Request) -> Response:
        # Mirror of the stdlib handler's `_oauth_login`: redirect to GitHub, stash the CSRF state in
        # a short-lived SameSite=Lax cookie (so it survives the redirect back).
        payload, status, csrf = ops.oauth_login(state)
        if status != 200 or csrf is None:
            return JSONResponse(payload, status_code=status)
        resp = RedirectResponse(payload["redirect"], status_code=302)
        resp.set_cookie(
            _OAUTH_STATE_COOKIE,
            csrf,
            httponly=True,
            samesite="lax",
            path="/",
            max_age=600,
            secure=_https(request),
        )
        return resp

    @app.get(_OAUTH_CALLBACK)
    async def oauth_callback(request: Request) -> Response:
        # `state` is the OAuth query param; read it via query_params to avoid shadowing the
        # ServeState closure. On success: session cookie + clear the state cookie + land on the app.
        # oauth_callback exchanges the code with GitHub (sync network I/O); run it off the event
        # loop so a slow GitHub call can't block other requests (mirrors the SSE pull).
        payload, status, sid = await run_in_threadpool(
            ops.oauth_callback,
            state,
            request.query_params.get("code", ""),
            request.query_params.get("state", ""),
            request.cookies.get(_OAUTH_STATE_COOKIE, ""),
        )
        if status != 200 or sid is None:
            return JSONResponse(payload, status_code=status)
        resp = RedirectResponse("/", status_code=302)
        _set_session_cookie(resp, request, sid)
        resp.delete_cookie(_OAUTH_STATE_COOKIE, path="/", secure=_https(request))
        return resp

    # --- raw-body uploads (off_loop) ---

    async def _stream_bounded_body(
        request: Request, *, cap: int | None = None
    ) -> BoundedZipReceiver | tuple[Any, int]:
        """Stream a raw POST body into a bounded, sha256-hashing temp file (`BoundedZipReceiver`,
        shared by `/api/upload` (BE-0073), the `/api/artifacts/*` routes (BE-0268), and
        `/api/scenarios/upload` (BE-0340, passing a smaller *cap* — a scenario zip has no reason to
        approach the whole-bundle wire size)) — the size cap is enforced both up front
        (Content-Length) and while reading, so a lying length can't overrun it. CSRF/Origin is
        already enforced unconditionally by the `gate` middleware above, so this only needs the size
        cap and the streamed read. Returns the receiver on success, or an `(error, status)` pair the
        caller passes straight to `_result` on any failure — a missing/oversized Content-Length, a
        short read, or a mid-stream cap/disconnect/OS error — cleaning the receiver up itself in that
        case; a caller only gets a receiver back on success, and owns its `cleanup()` from there.
        Leaving *cap* at its default constructs `BoundedZipReceiver` with none of its own, so it
        falls back to reading the module's live `MAX_UPLOAD_BYTES` itself (the same monkeypatch-
        friendly reasoning `BoundedZipReceiver.__init__` already documents for not binding that value
        as a parameter default here either) — an explicit *cap* instead overrides it outright, for a
        caller with its own, smaller bound."""
        effective_cap = MAX_UPLOAD_BYTES if cap is None else cap
        length = int(request.headers.get("content-length") or 0)
        if length <= 0:
            return {"error": "empty upload"}, 400
        if length > effective_cap:
            return {"error": f"upload too large (max {effective_cap} bytes)"}, 413
        receiver = BoundedZipReceiver() if cap is None else BoundedZipReceiver(cap=cap)
        try:
            async for chunk in request.stream():
                # receiver.write does a blocking disk write + SHA-256 update; off the event loop like
                # every other blocking call in this file, so a large (up to 1 GiB) upload can't stall
                # other requests on this worker.
                await run_in_threadpool(receiver.write, chunk)
            if receiver.received < length:
                receiver.cleanup()
                return {"error": "upload incomplete (body ended early)"}, 400
        except UploadTooLarge:
            result = {"error": f"upload too large (max {effective_cap} bytes)"}, 413
        except ClientDisconnect:
            # Starlette raises this from `request.stream()` on an early client disconnect — the ASGI
            # analogue of the stdlib handler's short read, so it gets the same graceful 400.
            result = {"error": "upload interrupted"}, 400
        except OSError:
            # Mirrors the stdlib handler's `_handle_upload`, which returns the same 400 on a
            # write failure (e.g. disk full) instead of letting it surface as a 500.
            result = {"error": "upload interrupted"}, 400
        else:
            return receiver
        receiver.cleanup()
        return result

    @app.post("/api/upload")
    async def upload(request: Request) -> Response:
        """Stream a raw-body zip upload to a temp file (bounded), then bind it as the active config
        (BE-0073) — the FastAPI mirror of the stdlib handler's `_handle_upload`, sharing its bound +
        hash logic via `BoundedZipReceiver` so the two backends can't drift again. Raw body (`?name=`
        for the filename), not multipart: the SPA controls the request, and streaming avoids
        buffering the whole (up to 1 GiB) body in memory."""
        received = await _stream_bounded_body(request)
        if not isinstance(received, BoundedZipReceiver):
            return _result(received)
        filename = request.query_params.get("name") or "bundle.zip"
        try:
            return _result(
                await run_in_threadpool(
                    ops.bind_upload_config,
                    state,
                    received.path,
                    filename,
                    sha256=received.digest(),
                    actor=_actor(request),
                    session=_session(request),
                )
            )
        finally:
            received.cleanup()

    @app.post("/api/runs/import")
    async def run_import(request: Request) -> Response:
        """Stream a raw-body zip of one finished run to a temp file (bounded), then store and record
        it (BE-0510: `ops.import_run`) — the FastAPI mirror of `_handle_run_import`."""
        received = await _stream_bounded_body(request, cap=MAX_RUN_IMPORT_BYTES)
        if not isinstance(received, BoundedZipReceiver):
            return _result(received)
        try:
            received.digest()  # closes the write handle before the zip is read back
            return _result(
                await run_in_threadpool(
                    ops.import_run,
                    state,
                    received.path,
                    actor=_actor(request),
                    machine_org=_machine_org(request),
                    ci_job=_ci_job(request),
                )
            )
        finally:
            received.cleanup()

    async def _artifact_upload(kind: StoredKind, request: Request) -> Response:
        """Stream one independently-uploaded artifact (BE-0268, BE-0530: `bundle` too) to a temp
        file (bounded), then store it (`ops.store_artifact`) — the FastAPI mirror of the stdlib
        handler's `_handle_artifact_upload`."""
        received = await _stream_bounded_body(request)
        if not isinstance(received, BoundedZipReceiver):
            return _result(received)
        try:
            return _result(
                await run_in_threadpool(
                    ops.store_artifact,
                    state,
                    kind,
                    received.path,
                    sha256=received.digest(),
                    actor=_actor(request),
                    machine_org=_machine_org(request),
                    ci_job=_ci_job(request),
                )
            )
        finally:
            received.cleanup()

    @app.post("/api/artifacts/config")
    async def upload_config_artifact(request: Request) -> Response:
        return await _artifact_upload("config", request)

    @app.post("/api/artifacts/scenarios")
    async def upload_scenarios_artifact(request: Request) -> Response:
        return await _artifact_upload("scenarios", request)

    @app.post("/api/artifacts/binary")
    async def upload_binary_artifact(request: Request) -> Response:
        return await _artifact_upload("binary", request)

    @app.post("/api/artifacts/bundle")
    async def upload_bundle_artifact(request: Request) -> Response:
        return await _artifact_upload("bundle", request)

    @app.post("/api/scenarios/upload")
    async def scenarios_upload(request: Request) -> Response:
        """Stream a raw-body `.zip` of scenario files to a temp file (bounded), then add them to the
        target's scenario scope (BE-0340: `ops.upload_scenarios`) — the FastAPI mirror of the stdlib
        handler's `_handle_scenarios_upload`. Raw body (`?target=` selects the scope), not the
        content-addressed `/api/artifacts/scenarios` leg above, which caches by hash for a compose
        bind rather than writing straight into an already-bound config's scope."""
        # A compressed zip can't usefully exceed its own declared uncompressed-total bound, so the
        # wire cap matches it — no reason to let a scenario zip approach the 1 GiB bundle cap.
        received = await _stream_bounded_body(request, cap=MAX_SCENARIO_ZIP_TOTAL_BYTES)
        if not isinstance(received, BoundedZipReceiver):
            return _result(received)
        target = request.query_params.get("target")
        try:
            # `digest()` closes the write handle — the hash itself is unused here, but the file must
            # be flushed before `upload_scenarios` reads it back as a zip.
            await run_in_threadpool(received.digest)
            return _result(
                await run_in_threadpool(
                    ops.upload_scenarios,
                    state,
                    received.path,
                    target=target,
                    actor=_actor(request),
                    session=_session(request),
                )
            )
        finally:
            received.cleanup()

    # --- the `file://` store's signed-URL routes (off_loop, BE-0449) ---
    # Registered here and not in the shared registry: the stdlib local handler never serves them,
    # because the local start that uses this store runs on this app (BE-0449 unit 1).
    if file_store is not None:
        _register_store_routes(app, file_store)

    # --- uniform (JSON / text) routes, generated from the shared registry (BE-0253 Part 3) ---

    def _register(route: Route) -> None:
        """Register one uniform route as a FastAPI endpoint that dispatches through the registry's
        shared `handle` adapter — the FastAPI half of the single source of truth both backends
        consume, so the route table can no longer drift between them."""
        handle: Handle | None = route.handle
        if handle is None:  # only uniform routes reach here; narrows the type for the closure
            return

        async def endpoint(request: Request) -> Response:
            body: dict[str, Any] = {}
            if route.method in ("POST", "PATCH"):
                # Parse the body the same way the stdlib handler does (empty -> {}, malformed -> 400,
                # non-object -> 400) rather than via a typed `dict` param, so a bodyless POST (cancel,
                # activate, restore) isn't forced to 422 and the two backends reject malformed input
                # identically.
                parsed = await _json_body(request, route.max_body)
                if isinstance(parsed, Response):
                    return parsed
                body = parsed
            ctx = _FastapiCtx(
                request,
                body,
                actor=lambda: _actor(request),
                session=lambda: _session(request),
                auth_method=lambda: _auth_method(request),
                machine_org=lambda: _machine_org(request),
                ci_job=lambda: _ci_job(request),
            )
            # The `ops` call blocks (disk / network / subprocess), so run it off the event loop —
            # uniformly, so a route like the from-Git config bind or compose stays non-blocking
            # exactly as its hand-written predecessor did.
            payload, code = await run_in_threadpool(handle, state, ctx)
            # A bodyless status goes through `_result` whatever the route's content type, so the
            # framing guard there covers this fork too (a conditional GET on /metrics or /stats is
            # where a 304 would come from, and those are the content_type routes).
            if route.content_type is not None and code not in (204, 304):
                return Response(payload, status_code=code, media_type=route.content_type)
            return _result((payload, code))

        app.add_api_route(route.path, endpoint, methods=[route.method])

    # A hosted deployment skips the `local_only` routes; one that is not hosted (the local start,
    # `serve --asgi`) sits at the device and serves them (BE-0449). Declared on the state the app
    # serves, so the boot read reports it and the UI disables Capture only where its first call
    # would 404 (issue 1721). Set here, beside the loop it governs, so the two cannot drift.
    state.serves_local_routes = not state.hosted
    if state.serves_local_routes:
        app.add_api_route("/api/capture/screenshot", capture_screenshot, methods=["GET"])
    for route in ROUTES:
        if route.handle is not None and (state.serves_local_routes or not route.local_only):
            _register(route)

    return app
