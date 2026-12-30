"""HTTP request handler for ``bajutsu serve`` (the local stdlib backend).

A thin transport over `bajutsu.serve.operations`: this module owns only the stdlib-specific parts
— auth / CSRF / cookies / security headers, JSON encoding, SSE streaming, and serving the SPA and
run artifacts. The request-handling logic itself lives in `operations`, shared with the hosted
FastAPI control plane so the two backends stay in lockstep (BE-0015).
"""

from __future__ import annotations

import contextlib
import functools
import json
import logging
import time
from collections.abc import Callable, Generator
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from jinja2 import Environment, FileSystemLoader

from bajutsu.serve import api_keys, authz, gate, oplog
from bajutsu.serve import operations as ops
from bajutsu.serve._paths import TEMPLATES_DIR as _TEMPLATE_DIR
from bajutsu.serve.artifacts import SANDBOX_POLICY, Artifact
from bajutsu.serve.helpers import (
    INLINE_ARTIFACT_CACHE_CONTROL,
    SIGNED_REDIRECT_CACHE_CONTROL,
    range_reply,
    valid_run_id,
)
from bajutsu.serve.routes import ROUTES, json_body_cap, match_route
from bajutsu.serve.sessions import Principal
from bajutsu.serve.state import ConfigUnavailable, ServeState
from bajutsu.serve.upload_artifacts import StoredKind
from bajutsu.serve.uploads import (
    MAX_SCENARIO_ZIP_TOTAL_BYTES,
    MAX_UPLOAD_BYTES,
    BoundedZipReceiver,
    UploadTooLarge,
)
from bajutsu.serve.uploads.run_bundle import MAX_RUN_IMPORT_BYTES

# Stream an uploaded bundle to disk in 1 MiB chunks so a large app binary never loads into memory.
_UPLOAD_CHUNK = 1024 * 1024
# The most body bytes read just to discard them, so a refused request's reply still reaches a
# client that already sent a small body. Anything larger closes the connection unread instead.
_DISCARD_BODY_BYTES = 64 * 1024
# Bounds each socket read of a request body, so a peer that declares one and never sends it no
# longer holds a handler thread. Response writes carry no deadline: a slow download is legitimate.
_BODY_READ_TIMEOUT_SECONDS = 60.0

# The independently-uploadable artifact routes (BE-0268, BE-0530), each a raw-body POST mirroring
# `/api/upload`'s own streaming shape — mapping path to kind lets `do_POST` dispatch with one lookup
# instead of a per-kind `if`.
_ARTIFACT_UPLOAD_PATHS: dict[str, StoredKind] = {
    "/api/artifacts/config": "config",
    "/api/artifacts/scenarios": "scenarios",
    "/api/artifacts/binary": "binary",
    "/api/artifacts/bundle": "bundle",
}

# Session cookie set at login when a serve token is configured (BE-0051).
_SESSION_COOKIE = "bajutsu_session"
_OAUTH_STATE_COOKIE = (
    "bajutsu_oauth_state"  # short-lived CSRF state for the OAuth round-trip (7b-2)
)


def _parse_content_length(values: list[str]) -> int | None:
    """The request's declared body length (0 when undeclared), or None when it is not a valid one.

    Digits only: `int()` would also take a sign, underscores, and non-ASCII digits, and a negative
    length turns a bounded read into a read-until-close. Repeated headers must agree, since the
    framing is ambiguous otherwise.
    """
    declared = {value.strip() for value in values}
    if not declared:
        return 0
    if len(declared) > 1:
        return None
    raw = declared.pop()
    # Bounded before `int()`, which refuses a conversion over `sys.int_max_str_digits` digits with a
    # ValueError; 19 digits already exceed any body a socket could carry.
    if not (raw.isascii() and raw.isdigit()) or len(raw) > 19:
        return None
    return int(raw)


def _secure(https: bool) -> str:
    return "; Secure" if https else ""


def _session_cookie(sid: str | None, *, https: bool) -> str | None:
    """The `Set-Cookie` a session-minting endpoint writes, or None when it minted none.

    Shared by the shared-token login and the OIDC exchange (BE-0414): both hand the browser — or
    the pipeline's cookie jar — an opaque id, never the credential it was exchanged for.
    """
    if sid is None:
        return None
    return f"{_SESSION_COOKIE}={sid}; HttpOnly; SameSite=Strict; Path=/{_secure(https)}"


# Both Max-Age and Expires, for a browser that ignores one of them.
_CLEARED_SESSION_COOKIE = (
    f"{_SESSION_COOKIE}=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0; "
    "Expires=Thu, 01 Jan 1970 00:00:00 GMT"
)


class _StdlibCtx:
    """Adapt one stdlib request to the backend-neutral `RequestCtx` the route registry expects
    (BE-0253): path parameters from the matcher, the query, session actor, and session id via the
    handler's own `_qs`/`_actor`/`_session_value`, and the already-parsed JSON body ({} for a GET)."""

    def __init__(
        self,
        params: dict[str, str],
        body: dict[str, Any],
        qs: Callable[[str], str | None],
        *,
        actor: Callable[[], str | None],
        session: Callable[[], str | None],
        auth_method: Callable[[], gate.AuthMethod | None],
        machine_org: Callable[[], str | None],
        ci_job: Callable[[], dict[str, str] | None],
    ) -> None:
        self._params = params
        self._body = body
        self._qs = qs
        self._actor = actor
        self._session = session
        self._auth_method = auth_method
        self._machine_org = machine_org
        self._ci_job = ci_job

    def path_param(self, name: str) -> str:
        # The matcher runs on the raw (still percent-encoded) request path, so decode here to honor
        # the `RequestCtx.path_param` contract of returning the decoded segment — the FastAPI ctx's
        # Starlette params arrive already decoded, so both backends hand closures the same value
        # (BE-0253).
        return unquote(self._params[name])

    def query(self, key: str) -> str | None:
        return self._qs(key)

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


# C901 and PLR0915 fold each nested function's count into the function enclosing it, so this score
# measures the handler methods defined below, not branching here. Ruff bounds each of those on its
# own, so the exemption loses no signal (BE-0386).
def _make_handler(state: ServeState) -> type[BaseHTTPRequestHandler]:  # noqa: C901
    class Handler(BaseHTTPRequestHandler):
        # The tenant a machine principal acts as (BE-0414 unit 3), and the caller the gate admitted
        # the request as. `_machine_org` is None for every other caller shape, whose org comes from
        # their persisted user row instead.
        #
        # `_caller` is carried for every shape, not only a machine, because the window it closes
        # is not one either: the gate reads the session once to admit the request, and a handler
        # that asked again would read the store a *second* time. A session that stops validating in
        # between — a machine at the end of its short time-to-live, or anyone whose org retirement revoked them
        # mid-request — answers None to that second read, after the gate already admitted it. For a
        # machine that drops the audit row `_record_audit`'s `not actor` early return skips; for a
        # person it also resolves `org_of(None)`, so the write lands in `default` rather than their
        # own tenant. One read, used everywhere, cannot disagree with itself.
        _machine_org: str | None = None
        _ci_job: dict[str, str] | None = None
        _caller: gate.Caller | None = None
        # The declared body length, validated once by `_gate` for every later read to share.
        _length: int = 0
        _body_timeout = _BODY_READ_TIMEOUT_SECONDS

        def end_headers(self) -> None:
            # The shared hardening headers on every response (BE-0051); defined once in `gate` so
            # both backends emit the identical set (BE-0253).
            for name, value in gate.HARDENING_HEADERS.items():
                self.send_header(name, value)
            if self._https():
                self.send_header(*gate.HSTS_HEADER)
            super().end_headers()

        def _https(self) -> bool:
            # A request too malformed to parse is answered before `headers` exists.
            headers = getattr(self, "headers", None)
            forwarded = None if headers is None else headers.get("X-Forwarded-Proto")
            return gate.served_over_https("http", forwarded)

        def _send_body(
            self, body: bytes, code: int, content_type: str, cookie: str | None = None
        ) -> None:
            """Write one framed response — the single place `_json` and `_text` both emit from.

            A 204/304 carries no body whatever the headers say (RFC 9110 6.4.1) — a client that
            frames it as zero-length would read this payload as the head of the next response.
            Kept in lockstep with the FastAPI backend's `_result`, which must drop it or h11
            refuses the write.
            """
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            if cookie is not None:
                self.send_header("Set-Cookie", cookie)
            if code in (204, 304):
                self.end_headers()
                return
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, payload: Any, code: int = 200, cookie: str | None = None) -> None:
            self._send_body(json.dumps(payload).encode("utf-8"), code, "application/json", cookie)

        def _text(self, text: str, code: int, content_type: str) -> None:
            """Write a text body with an explicit content type — the shared shape behind the
            non-JSON GET routes (/stats HTML, /metrics Prometheus)."""
            self._send_body(text.encode("utf-8"), code, content_type)

        def _respond_uncaught(self, exc: Exception) -> None:
            """Turn an uncaught dispatch exception into a JSON 500 (BE-0264) instead of the empty-body
            drop `socketserver` gives an operation that raises; the full traceback is always logged,
            but the client gets only the exception's message (deliberately — the readable operation
            error, e.g. "xcuitest backend requires a runner_port", is the diagnostic). If writing the
            500 itself fails (client already gone), just close the connection rather than re-raise."""
            logging.getLogger(__name__).exception(
                "unhandled error dispatching %s %s",
                oplog.escape_line_breaks(self.command),
                oplog.escape_line_breaks(self.path),
            )
            try:
                # A bound configuration this server cannot materialize is worth retrying (BE-0521).
                status = 503 if isinstance(exc, ConfigUnavailable) else 500
                self._json({"error": str(exc) or exc.__class__.__name__}, status)
            except Exception:  # noqa: BLE001  # the client may be gone; a failed 500 write must not re-raise
                self.close_connection = True

        def _serve_module(self, name: str) -> None:
            """Serve one serve.*.mjs frontend module (BE-0247). The caller already validated `name`
            is a _MODULE_PATHS member (its leading `/` stripped); resolve it to the matching
            _JS_MODULES *constant* so no user-derived value reaches the file read (path-injection),
            then serve it. `text/javascript` is required: a browser refuses to execute a module
            script served under any other MIME type."""
            asset = next((m for m in _JS_MODULES if m == name), None)
            if asset is None:  # unreachable via the gated route; defensive against a future caller
                self._json({"error": "not found"}, 404)
                return
            self._text(_asset(asset), 200, "text/javascript; charset=utf-8")

        def _sse_job(self, job_id: str) -> None:
            """Stream a job's log over SSE via the shared event stream: a `log` event per line
            (backlog + live from the LogBus), then a terminal `done` event carrying the job's final
            view. The buffered bus means a subscriber that attaches after the job finished still
            replays everything."""
            events = ops.job_log_events(
                state, job_id, actor=self._actor(), machine_org=self._machine_org
            )
            if events is None:
                self._json({"error": "no such job"}, 404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Accel-Buffering", "no")  # don't let a proxy buffer the stream
            self.end_headers()
            try:
                for event, data in events:
                    self.wfile.write(ops.format_sse(event, data).encode())
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass  # the client navigated away; stop streaming

        def _session_value(self) -> str | None:
            """This request's `bajutsu_session` cookie value, if any — the stdlib-side read behind
            the shared `gate.authenticate` policy (BE-0253)."""
            morsel = SimpleCookie(self.headers.get("Cookie", "")).get(_SESSION_COOKIE)
            return morsel.value if morsel is not None else None

        def _auth_method(self) -> gate.AuthMethod | None:
            return self._caller.method if self._caller is not None else None

        def _session_id(self) -> str | None:
            """The session id a request path may key its own state by (BE-0393 unit 2), or None for a
            shared-token or API-key caller. Validated against the session store, unlike the raw
            cookie read above, which the gate hands to policy that validates it itself: a cookie naming a session
            the store no longer knows must read the fallback binding rather than a slot it can no
            longer own.

            None for a machine principal too (BE-0414 unit 3), which validates like any session but
            owns no member slot: BE-0393 sized that map for members, and its restore is a Git or
            bundle fetch paid once per session. One session per CI job would pay that fetch per job
            and evict members' slots, so a machine reads the deployment's fallback instead — the
            sessionless path `binding_for` already documents for a CI request."""
            if self._machine_org is not None or self._auth_method() == "bearer":
                return None
            sid = self._session_value()
            return sid if sid is not None and state.auth.valid_session(sid) else None

        def _gate_api_key(self, key: Principal | api_keys.Refusal, path: str) -> bool:
            """The API-key half of `_gate` (BE-0509): what `api_keys.admit` answered, short of a
            worker route, which takes the shared token alone."""
            if isinstance(key, api_keys.Refusal):
                return self._refuse(key.status, key.error)
            self._caller = gate.Caller("api-key", key)
            # The same slot a machine session fills, so `state.org_for` answers the key's org.
            self._machine_org = key.org
            if gate.forbidden_without_token(state.auth, self._caller, path):
                return self._refuse(403, "forbidden")
            return True

        def _gate(self) -> bool:
            """Authentication gate (BE-0051). With neither a token nor OAuth configured the server is
            open (loopback-only legacy behavior). Otherwise every request must be authorized, except
            the index page and the frontend ES-module routes (so the login UI and its JS can load,
            BE-0247) and the login endpoint itself. Sends 401 and returns False when a required
            credential is missing."""
            # Cleared on every request, not just the ones that reach the machine branch: one handler
            # instance serves a whole keep-alive connection, so a value left behind here would leak
            # one request's tenant into the next request on the same socket.
            self._machine_org = None
            self._ci_job = None
            self._caller = None
            if not self._host_ok():
                # DNS-rebinding defense (BE-0121): a Host that names no bound interface is refused
                # ahead of everything else, so a rebound hostname reaches no endpoint at all
                # (including GET /api/apikey), regardless of the token/CSRF posture. Close
                # the connection rather than draining the body: a rejected request needs no
                # keep-alive, and this is the one gate an unbounded /api/upload body can hit, so
                # draining Content-Length here would read the whole upload just to discard it.
                self.close_connection = True
                self._json({"error": "host not allowed"}, 403)
                return False
            length = _parse_content_length(self.headers.get_all("Content-Length") or [])
            if length is None:
                # The body's extent is unknown, so nothing after these headers can be framed.
                self._length = 0
                self.close_connection = True
                self._json({"error": "invalid Content-Length"}, 400)
                return False
            self._length = length
            path = urlparse(self.path).path
            authorization = self.headers.get("Authorization", "")
            if not state.auth.gated:
                self._caller = gate.authenticate(
                    state.auth, authorization, self._session_value(), path=path
                )
                return True
            if gate.is_open(self.command, path, oidc=state.auth.oidc is not None):
                return True
            # An API key (BE-0509) is judged ahead of both session gates below: it has no session
            # to read and no user row for the role gate.
            key = api_keys.admit(state, authorization, self.command, path)
            if key is not None:
                return self._gate_api_key(key, path)
            caller = gate.authenticate(state.auth, authorization, self._session_value(), path=path)
            if caller is None:
                return self._refuse(401, "unauthorized")
            if gate.forbidden_without_token(state.auth, caller, path):
                return self._refuse(403, "forbidden")
            # Which caller shape is this? A machine session (BE-0414) carries an identity like a
            # human one, so it would otherwise fall into the role gate below and be read as a user
            # with no row, i.e. a viewer. Its own gate runs first and unconditionally, with or
            # without a database: the role gate's "DB-less = full access" would be exactly the wrong
            # default to inherit here.
            principal = caller.principal
            is_machine = caller.method == "machine"
            if is_machine and gate.forbidden_for_machine(
                self.command, path, org=principal.org if principal is not None else None
            ):
                return self._refuse(403, "forbidden")
            self._caller = caller
            if is_machine and principal is not None:
                # The tenant the exchange resolved, carried to this request's operation. It has
                # to come from here rather than `state.org_of`, which reads the actor's persisted
                # user row: a machine has none, so every allowlisted call would resolve `default`
                # — a cross-tenant hole on exactly the routes just opened.
                self._machine_org = principal.org
                self._ci_job = principal.ci_job
            # For an OAuth session (an identity) with a database wired, enforce the user's role
            # on mutating endpoints (BE-0015 7c-2). A token/Bearer request has no identity and
            # stays full-access (the operator credential). A machine principal never reaches
            # that gate — the allowlist above is the whole of what governs it.
            login = None if is_machine else caller.identity
            if (
                login is not None
                and state.repository is not None
                and ops.forbidden_for_role(state, login, self.command, path)
            ):
                return self._refuse(403, "forbidden")
            return True

        def _refuse(self, status: int, error: str) -> bool:
            """Answer a request the gate turns away, and return False for `_gate` to pass on."""
            self._discard_body()
            self._json({"error": error}, status)
            return False

        @contextlib.contextmanager
        def _body_deadline(self) -> Generator[None]:
            """Put the socket on the body-read timeout for the reads made inside the block."""
            self.connection.settimeout(self._body_timeout)
            try:
                yield
            finally:
                self.connection.settimeout(None)

        def _discard_body(self) -> None:
            """Dispose of a body nobody will parse, without buffering more than a small bound.

            A small body is drained, so closing the socket with it unread does not reset the
            connection under the reply. A larger one, or one the peer does not deliver, closes the connection
            unread: the caller may be unauthenticated, so its declared length buys no memory.
            """
            if not self._length:
                return
            if self._length > _DISCARD_BODY_BYTES:
                self.close_connection = True
                return
            try:
                with self._body_deadline():
                    drained = len(self.rfile.read(self._length))
            except OSError:
                drained = -1
            if drained != self._length:
                self.close_connection = True

        def _read_body(self) -> bytes | None:
            """The whole declared body, or None (after answering 400) when the peer fails to send it."""
            try:
                with self._body_deadline():
                    data = self.rfile.read(self._length) if self._length else b""
            except OSError:
                data = None
            if data is None or len(data) != self._length:
                self.close_connection = True
                with contextlib.suppress(OSError):
                    self._json({"error": "request body incomplete"}, 400)
                return None
            return data

        def _qs(self, key: str) -> str | None:
            return next(iter(parse_qs(urlparse(self.path).query).get(key) or []), None)

        def _actor(self) -> str | None:
            """The identity the gate admitted this request on; never a second session read."""
            return self._caller.identity if self._caller is not None else None

        def do_GET(self) -> None:
            oplog.bind_request(oplog.new_request_id())
            if not self._gate():
                return
            # No GET route reads a body, so whatever came with it is only disposed of.
            self._discard_body()
            path = urlparse(self.path).path
            # Streaming / binary routes (SSE, run file / zip / screenshot) send their own headers
            # then stream or range a body and handle client disconnects themselves, so they sit
            # outside the JSON-500 boundary (BE-0264): once their headers are on the wire a fallback
            # `_json` would double-write the response. Everything else dispatches under the boundary.
            if self._serve_streaming_get(path):
                return
            try:
                self._dispatch_get(path)
            except Exception as exc:  # noqa: BLE001  # the JSON-500 boundary for any operation error (BE-0264)
                self._respond_uncaught(exc)

        def _serve_streaming_get(self, path: str) -> bool:
            """Dispatch the streaming/binary GET routes kept outside do_GET's JSON-500 boundary
            (BE-0264); order matters (`archive.zip` before the generic run-file serve). Returns
            True when it handled the request."""
            if path.startswith("/api/jobs/") and path.endswith("/events"):
                self._sse_job(path[len("/api/jobs/") : -len("/events")])
            elif path.startswith("/runs/") and path.endswith("/archive.zip"):
                self._serve_run_archive(unquote(path[len("/runs/") : -len("/archive.zip")]))
            elif path.startswith("/api/collections/") and path.endswith(".zip"):
                self._serve_collection_archive(path[len("/api/collections/") : -len(".zip")])
            elif path == "/api/capture/screenshot":
                self._serve_capture_screenshot()
            elif path.startswith("/runs/"):
                self._serve_run_file(unquote(path[len("/runs/") :]))
            else:
                return False
            return True

        def _dispatch_registry(self, method: str, path: str, body: dict[str, Any]) -> None:
            """Dispatch a uniform (JSON or text) route from the shared registry (BE-0253). `off_loop`
            routes are handled bespoke by the caller before this runs, so an unmatched path — or a
            match with no handle — falls through to the same 404."""
            matched = match_route(ROUTES, method, path)
            if matched is None:
                self._json({"error": "not found"}, 404)
                return
            route, params = matched
            if route.handle is None:
                self._json({"error": "not found"}, 404)
                return
            ctx = _StdlibCtx(
                params,
                body,
                self._qs,
                actor=self._actor,
                session=self._session_id,
                auth_method=self._auth_method,
                machine_org=lambda: self._machine_org,
                ci_job=lambda: self._ci_job,
            )
            payload, code = route.handle(state, ctx)
            if route.content_type is not None:
                self._text(payload, code, route.content_type)
            else:
                self._json(payload, code)

        def _dispatch_get(self, path: str) -> None:
            # These GET routes write their own responses (off_loop), so they stay bespoke here:
            # the index render, the ES-module frontend (BE-0247, a static-asset family whose two
            # backends use different path conventions — folded into the registry in a later slice),
            # and the OAuth round-trip. The streaming/binary GETs are already handled by
            # `_serve_streaming_get` before this. Every other GET dispatches from the registry.
            if path in ("/", "/index.html"):
                body = _index_html().encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if path in _MODULE_PATHS:
                self._serve_module(path[1:])
                return
            if path == "/api/oauth/login":
                self._oauth_login()
                return
            if path == "/api/oauth/callback":
                self._oauth_callback()
                return
            self._dispatch_registry("GET", path, {})

        def _csrf_ok(self) -> bool:
            return gate.csrf_ok(self.headers.get("Origin"), self.headers.get("Host") or "")

        def _host_ok(self) -> bool:
            return gate.host_allowed(state.allowed_hosts, self.headers.get("Host", ""))

        def do_POST(self) -> None:
            oplog.bind_request(oplog.new_request_id())
            if not self._gate():
                return
            path = urlparse(self.path).path
            # A bundle upload (BE-0073) carries a raw zip body, not JSON, and can be large — handle
            # it before the JSON read so it streams to disk instead of loading into memory. Same for
            # a single independently-uploaded artifact (BE-0268).
            if path == "/api/upload":
                self._handle_upload()
                return
            if path == "/api/runs/import":
                self._handle_run_import()
                return
            if path in _ARTIFACT_UPLOAD_PATHS:
                self._handle_artifact_upload(_ARTIFACT_UPLOAD_PATHS[path])
                return
            if path == "/api/scenarios/upload":
                self._handle_scenarios_upload()
                return
            body = self._read_json_body(path, "POST")
            if body is None:
                return
            try:
                self._dispatch_post(path, body)
            except Exception as exc:  # noqa: BLE001  # the JSON-500 boundary for any operation error (BE-0264)
                self._respond_uncaught(exc)

        def _read_json_body(self, path: str, method: str) -> dict[str, Any] | None:
            """Read and validate a JSON object body, or answer the refusal and return None."""
            cap = json_body_cap(ROUTES, path, method)
            if self._length > cap:
                # Refused before a byte is read, so an oversized body never reaches memory; the
                # connection closes rather than draining it. `http.server` reads no chunked body
                # (no Content-Length means an empty one), so the declared length is the whole bound.
                self.close_connection = True
                self._json({"error": f"request body over {cap} bytes"}, 413)
                return None
            # Block cross-origin state-changing requests unconditionally (BE-0121) — not only when a
            # token is configured. The no-token loopback default is the common `make serve` case, and
            # an unguarded POST there is the CSRF-to-arbitrary-config hole this closes.
            if not self._csrf_ok():
                self._discard_body()
                self._json({"error": "cross-origin request blocked"}, 403)
                return None
            raw = self._read_body()
            if raw is None:
                return None
            try:
                body = json.loads(raw or b"{}")
            except json.JSONDecodeError:
                self._json({"error": "bad json"}, 400)
                return None
            if not isinstance(body, dict):
                # Handlers treat the body as a mapping; reject a non-object JSON (a list, string,
                # number) here rather than 500 on a `.get(...)`.
                self._json({"error": "expected a JSON object"}, 400)
                return None
            return body

        def _dispatch_post(self, path: str, body: dict[str, Any]) -> None:
            # Login writes a Set-Cookie (off_loop) and needs the parsed body, so it stays bespoke;
            # the raw-body uploads are handled in do_POST before the JSON read. Everything else
            # dispatches from the shared registry — an op that raises is still caught by do_POST's
            # boundary and turned into a JSON 500 (BE-0264).
            if path == "/api/login":
                self._post_login(body)
                return
            if path == gate.OIDC_EXCHANGE_PATH:
                self._post_oidc_exchange(body)
                return
            if path == "/api/logout":
                self._post_logout()
                return
            self._dispatch_registry("POST", path, body)

        def do_PATCH(self) -> None:
            # An edit in place (BE-0574). Same gate, body bounds, and cross-origin block as do_POST,
            # then the shared registry.
            oplog.bind_request(oplog.new_request_id())
            if not self._gate():
                return
            path = urlparse(self.path).path
            body = self._read_json_body(path, "PATCH")
            if body is None:
                return
            try:
                self._dispatch_registry("PATCH", path, body)
            except Exception as exc:  # noqa: BLE001  # the JSON-500 boundary for any operation error (BE-0264)
                self._respond_uncaught(exc)

        def do_DELETE(self) -> None:
            # DELETE surfaces: delete a run / crawl-run (BE-0239) and retire an org (BE-0375).
            # Each mutates server state, so it runs behind the same auth gate as every route and the
            # same unconditional cross-origin block as do_POST (BE-0121) — a DELETE is as
            # CSRF-sensitive as a POST.
            oplog.bind_request(oplog.new_request_id())
            if not self._gate():
                return
            path = urlparse(self.path).path
            cap = json_body_cap(ROUTES, path, "DELETE")
            if self._length > cap:
                self.close_connection = True
                self._json({"error": f"request body over {cap} bytes"}, 413)
                return
            # No DELETE route reads a body, so whatever came with it is only disposed of.
            self._discard_body()
            if not self._csrf_ok():
                self._json({"error": "cross-origin request blocked"}, 403)
                return
            # The DELETE routes (`?purge=true` skips the trash window, admin-only and gated in the
            # operation since the query isn't visible to the path-based RBAC; crawl and scenario runs
            # share the `runs/<id>/` tree, so one operation serves both, BE-0239) dispatch from the
            # shared registry like GET/POST.
            self._dispatch_registry("DELETE", path, {})

        def _stream_bounded_body(self, *, cap: int | None = None) -> BoundedZipReceiver | None:
            """Stream a raw POST body into a bounded, sha256-hashing temp file (`BoundedZipReceiver`,
            shared by `_handle_upload` (BE-0073), `_handle_artifact_upload` (BE-0268), and
            `_handle_scenarios_upload` (BE-0340, passing a smaller *cap* — a scenario zip has no
            reason to approach the whole-bundle wire size)) — the size cap is enforced both up front
            (Content-Length) and while reading, so a lying length can't overrun it. Writes the JSON
            error response itself and returns None on any failure — cross-origin block, a missing/
            oversized Content-Length, a short read, or a mid-stream cap/OS error — cleaning the
            receiver up before returning; a caller only gets a receiver back on success, and owns its
            `cleanup()` from there. Leaving *cap* at its default constructs `BoundedZipReceiver` with
            none of its own, so it falls back to reading the module's live `MAX_UPLOAD_BYTES` itself
            (the same monkeypatch-friendly reasoning `BoundedZipReceiver.__init__` already documents
            for not binding that value as a parameter default here either) — an explicit *cap*
            instead overrides it outright, for a caller with its own, smaller bound."""
            effective_cap = MAX_UPLOAD_BYTES if cap is None else cap
            # These early returns don't read the (possibly huge) body, so the connection still holds
            # the unread upload bytes. Close it rather than draining gigabytes or leaving them to
            # corrupt the next request on a keep-alive connection.
            if not self._csrf_ok():  # unconditional cross-origin block (BE-0121)
                self.close_connection = True
                self._json({"error": "cross-origin request blocked"}, 403)
                return None
            length = self._length
            if length <= 0:
                self._json({"error": "empty upload"}, 400)
                return None
            if length > effective_cap:
                self.close_connection = True
                self._json({"error": f"upload too large (max {effective_cap} bytes)"}, 413)
                return None
            receiver = BoundedZipReceiver() if cap is None else BoundedZipReceiver(cap=cap)
            try:
                remaining = length
                with self._body_deadline():
                    while remaining > 0:
                        chunk = self.rfile.read(min(_UPLOAD_CHUNK, remaining))
                        if not chunk:
                            break  # client closed early; `remaining > 0` below catches it
                        remaining -= len(chunk)
                        receiver.write(chunk)
                if remaining > 0:
                    # Body ended before Content-Length: a truncated upload. Fail explicitly (don't
                    # hand a partial zip downstream as an "invalid bundle"), and close the connection
                    # since its framing is now unreliable.
                    self.close_connection = True
                    self._json({"error": "upload incomplete (body ended early)"}, 400)
                    receiver.cleanup()
                    return None
            except UploadTooLarge:
                # Belt-and-suspenders: length <= effective_cap is checked above, so this loop never
                # actually exceeds the cap — kept only so the shared receiver's contract holds for
                # both backends alike.
                self.close_connection = True
                self._json({"error": f"upload too large (max {effective_cap} bytes)"}, 413)
            except OSError:
                self.close_connection = True
                self._json({"error": "upload interrupted"}, 400)
            else:
                return receiver
            receiver.cleanup()
            return None

        def _handle_upload(self) -> None:
            """Stream a raw-body zip upload to a temp file (bounded), then bind it as the active config
            (BE-0073). Raw body (`Content-Type: application/zip`, filename via `?name=`), not
            multipart: the SPA controls the request, and a streamed body needs no parser — the first
            POST here that doesn't read a JSON body."""
            filename = self._qs("name") or "bundle.zip"
            receiver = self._stream_bounded_body()
            if receiver is None:
                return
            # This raw-body route dispatches before do_POST's JSON-500 boundary (it reads the body
            # itself), so it needs its own: a raise from `bind_upload_config` — not the streaming
            # errors `_stream_bounded_body` already turns into JSON — would otherwise hit the
            # empty-body drop BE-0264 exists to eliminate.
            try:
                self._json(
                    *ops.bind_upload_config(
                        state,
                        receiver.path,
                        filename,
                        sha256=receiver.digest(),
                        actor=self._actor(),
                        session=self._session_id(),
                    )
                )
            except Exception as exc:  # noqa: BLE001  # the JSON-500 boundary for any operation error (BE-0264)
                self._respond_uncaught(exc)
            finally:
                receiver.cleanup()

        def _handle_run_import(self) -> None:
            """Stream a raw-body zip of one finished run to a temp file (bounded), then store and
            record it (BE-0510: `ops.import_run`)."""
            receiver = self._stream_bounded_body(cap=MAX_RUN_IMPORT_BYTES)
            if receiver is None:
                return
            # Its own JSON-500 boundary, as `_handle_upload` explains (BE-0264).
            try:
                receiver.digest()  # closes the write handle before the zip is read back
                self._json(
                    *ops.import_run(
                        state,
                        receiver.path,
                        actor=self._actor(),
                        machine_org=self._machine_org,
                        ci_job=self._ci_job,
                    )
                )
            except Exception as exc:  # noqa: BLE001  # the JSON-500 boundary for any operation error (BE-0264)
                self._respond_uncaught(exc)
            finally:
                receiver.cleanup()

        def _handle_artifact_upload(self, kind: StoredKind) -> None:
            """Stream one independently-uploaded artifact (BE-0268: `config` / `scenarios` /
            `binary`, BE-0530: `bundle`) to a temp file (bounded), then store it
            (`ops.store_artifact`). Raw body, no
            `?name=` — an artifact's provenance name lives on the *composition*'s source record,
            not the artifact itself."""
            receiver = self._stream_bounded_body()
            if receiver is None:
                return
            # Same as `_handle_upload`: this raw-body route sits before do_POST's boundary, so a
            # raise from `bind_artifact` gets its own JSON-500 conversion rather than dropping the
            # connection empty-bodied (the same BE-0264 fix `_handle_upload` applies).
            try:
                self._json(
                    *ops.store_artifact(
                        state,
                        kind,
                        receiver.path,
                        sha256=receiver.digest(),
                        actor=self._actor(),
                        machine_org=self._machine_org,
                        ci_job=self._ci_job,
                    )
                )
            except Exception as exc:  # noqa: BLE001  # the JSON-500 boundary for any operation error (BE-0264)
                self._respond_uncaught(exc)
            finally:
                receiver.cleanup()

        def _handle_scenarios_upload(self) -> None:
            """Stream a raw-body `.zip` of scenario files to a temp file (bounded), then add them to
            the target's scenario scope (BE-0340: `ops.upload_scenarios`). Raw body
            (`Content-Type: application/zip`, target via `?target=`), the same shape `_handle_upload`
            uses — no multipart parser needed."""
            target = self._qs("target")
            # A compressed zip can't usefully exceed its own declared uncompressed-total bound, so
            # the wire cap matches it — no reason to let a scenario zip approach the 1 GiB bundle cap.
            receiver = self._stream_bounded_body(cap=MAX_SCENARIO_ZIP_TOTAL_BYTES)
            if receiver is None:
                return
            # Same as `_handle_upload`/`_handle_artifact_upload`: this raw-body route sits before
            # do_POST's boundary, so a raise gets its own JSON-500 conversion (BE-0264).
            try:
                # `digest()` closes the write handle — the hash itself is unused here, but the file
                # must be flushed before `upload_scenarios` reads it back as a zip.
                receiver.digest()
                self._json(
                    *ops.upload_scenarios(
                        state,
                        receiver.path,
                        target=target,
                        actor=self._actor(),
                        session=self._session_id(),
                    )
                )
            except Exception as exc:  # noqa: BLE001  # the JSON-500 boundary for any operation error (BE-0264)
                self._respond_uncaught(exc)
            finally:
                receiver.cleanup()

        def _post_logout(self) -> None:
            """End this request's own session and expire its cookie (BE-0571)."""
            payload, status = ops.logout(state, self._session_value(), actor=self._actor())
            cleared = _CLEARED_SESSION_COOKIE + _secure(self._https())
            self._json(payload, status, cookie=cleared if status == 200 else None)

        def _post_login(self, body: dict[str, Any]) -> None:
            """Exchange the shared token for a session cookie (BE-0051). The token is sent in the
            POST body (never a URL); on success the response sets an HttpOnly, SameSite cookie
            holding an opaque session id — so the token itself is never stored in the browser."""
            payload, status, sid = ops.login(state, str(body.get("token", "") or ""))
            time.sleep(authz.login_delay(status))
            self._json(payload, status, cookie=_session_cookie(sid, https=self._https()))

        def _post_oidc_exchange(self, body: dict[str, Any]) -> None:
            """Exchange a CI job's OIDC token for a machine session cookie (BE-0414 unit 1).

            Bespoke beside `_post_login` and for the same reason: it writes a `Set-Cookie` and
            needs the parsed body. The token travels in the body, never a URL, like the shared
            token before it."""
            payload, status, sid = ops.oidc_exchange(
                state, str(body.get("token", "") or ""), str(body.get("org", "") or "")
            )
            self._json(payload, status, cookie=_session_cookie(sid, https=self._https()))

        def _oauth_login(self) -> None:
            """Begin GitHub OAuth (BE-0015 7b-2): redirect to GitHub's authorize URL and stash the
            CSRF state in a short-lived cookie (SameSite=Lax so it survives the redirect back)."""
            payload, status, csrf = ops.oauth_login(state)
            if status != 200 or csrf is None:
                self._json(payload, status)
                return
            self.send_response(302)
            self.send_header("Location", payload["redirect"])
            self.send_header(
                "Set-Cookie",
                f"{_OAUTH_STATE_COOKIE}={csrf}; HttpOnly; SameSite=Lax; Path=/; Max-Age=600"
                + _secure(self._https()),
            )
            self.end_headers()

        def _oauth_callback(self) -> None:
            """Complete GitHub OAuth: compare the returned state to the cookie, exchange the code,
            and on success set the session cookie, clear the state cookie, and land on the app."""
            morsel = SimpleCookie(self.headers.get("Cookie", "")).get(_OAUTH_STATE_COOKIE)
            payload, status, sid = ops.oauth_callback(
                state,
                self._qs("code") or "",
                self._qs("state") or "",
                morsel.value if morsel is not None else "",
            )
            if status != 200 or sid is None:
                self._json(payload, status)
                return
            self.send_response(302)
            self.send_header("Location", "/")
            self.send_header("Set-Cookie", _session_cookie(sid, https=self._https()) or "")
            self.send_header(
                "Set-Cookie",
                f"{_OAUTH_STATE_COOKIE}=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0"
                + _secure(self._https()),
            )
            self.end_headers()

        def _artifacts(self) -> Any:
            # The actor's org-scoped artifact store: a run in another org's prefix reads as
            # not-found (BE-0015 multi-tenancy).
            return state.for_org(state.org_of(self._actor())).artifacts

        def _serve_artifact(self, art: Any, *, filename: str | None = None) -> None:
            """Emit an `Artifact` (404 if None): a 302 to its signed URL (server store) or its
            inline bytes (local). For the inline case, `filename` (when given) forces a download via
            Content-Disposition; a redirect relies on the signed URL's own disposition. Honors a
            `Range` request (a report's `<video>` needs this to seek) with a 206/`Content-Range`
            reply, or 416 when the range isn't satisfiable."""
            if art is None:
                self._json({"error": "not found"}, 404)
                return
            if art.redirect is not None:  # a server store hands back a signed URL
                self.send_response(302)
                self.send_header("Location", art.redirect)
                self.send_header("Cache-Control", SIGNED_REDIRECT_CACHE_CONTROL)
                self.end_headers()
                return
            data = art.body or b""
            status, chunk, headers = range_reply(data, self.headers.get("Range"))
            self.send_response(status)
            self.send_header("Cache-Control", INLINE_ARTIFACT_CACHE_CONTROL)
            if art.sandbox:
                self.send_header("Content-Security-Policy", SANDBOX_POLICY)
            if status != 416:
                self.send_header("Content-Type", art.content_type)
                if filename is not None:
                    self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            for name, value in headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(chunk)))
            self.end_headers()
            self.wfile.write(chunk)

        def _serve_run_file(self, rel: str) -> None:
            # report.html is rendered on view from the stored model (BE-0068); other files served as-is.
            self._serve_artifact(ops.run_file(self._artifacts(), rel))

        def _serve_capture_screenshot(self) -> None:
            session = state.capture
            if session is None or not session.screenshot_path.exists():
                self._json({"error": "no active capture session"}, 404)
                return
            if session.actor is not None and self._actor() != session.actor:
                self._json({"error": "capture session belongs to another user"}, 403)
                return
            data = session.screenshot_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(data)

        def _serve_collection_archive(self, slug: str) -> None:
            data, status = ops.collection_archive(state, unquote(slug), actor=self._actor())
            if status is not None:
                self._json(data, status)
                return
            self._serve_artifact(
                Artifact(content_type="application/zip", body=data), filename=f"{unquote(slug)}.zip"
            )

        def _serve_run_archive(self, run_id: str) -> None:
            # A one-file download of the whole run (BE-0060), through the same org-scoped store, so
            # containment / multi-tenancy hold identically to the per-file route. Reject a non-segment
            # id (e.g. `<id>/demo`) up front, so no `/` reaches the filename header (HTTP-splitting).
            if not valid_run_id(run_id):
                self._json({"error": "not found"}, 404)
                return
            self._serve_artifact(self._artifacts().archive(run_id), filename=f"{run_id}.zip")

        def log_message(
            self, format: str, *_args: Any
        ) -> None:  # silence per-request stderr logging
            pass

    return Handler


def make_server(state: ServeState, host: str = "127.0.0.1", port: int = 0) -> ThreadingHTTPServer:
    # Derive the Host allowlist from the interface we actually bind, so `_gate` can reject a
    # rebound hostname (BE-0121). A wildcard bind yields an empty allowlist (enforcement off).
    state.allowed_hosts = gate.allowed_hosts(host)
    return ThreadingHTTPServer((host, port), _make_handler(state))


# The SPA shell + its CSS and design tokens live in bajutsu/templates/serve.* — split out of this
# module so they read/edit as real files. The CSS and tokens are still inlined into the one HTML
# response; the JS is served as ES modules from their own routes (BE-0247, see _JS_MODULES).
# _TEMPLATE_DIR is imported from bajutsu.serve._paths (shared constant, avoids independent
# hand-counted .parent chains across modules at different package depths).


@functools.lru_cache(maxsize=1)
def _env() -> Environment:
    return Environment(loader=FileSystemLoader(str(_TEMPLATE_DIR)), autoescape=True)


# The UI JS is split into section files (BE-0202), now native ES modules (BE-0247): each file
# `import`s what it needs and `export`s its public surface, so a file's dependencies are declared in
# the file itself. The page loads the entry module (serve.author.mjs) with <script type="module">;
# the browser then fetches the rest as its import graph resolves — so, unlike the old inlined
# <script>, each module is served at its own URL below. Order here is no longer load-bearing (the
# import graph decides evaluation order); this is just the set of module files the server exposes.
_JS_MODULES = (
    "serve.pure.mjs",
    "serve.theme.mjs",
    "serve.core.mjs",
    "serve.settings.mjs",
    "serve.panels.mjs",
    "serve.crawl.mjs",
    "serve.metrics.mjs",
    "serve.orgs.mjs",
    "serve.workers.mjs",
    "serve.account.mjs",
    "serve.runset.mjs",
    "serve.evidence.mjs",
    "serve.collections.mjs",
    "serve.components.mjs",
    "serve.design.mjs",
    "serve.share.mjs",
    "serve.compare.mjs",
    "serve.author.mjs",
)
_JS_ENTRY = "serve.author.mjs"  # the module <script type="module"> loads; pulls in the rest
# Request paths the modules are served at, e.g. "/serve.core.mjs". A frozenset both bounds what
# _serve_module will read (no path traversal — only these exact names) and lets _gate treat them as
# open GETs, so the login UI's JS loads before auth exactly as the inlined <script> did.
_MODULE_PATHS = frozenset(f"/{name}" for name in _JS_MODULES)


# Cache every bundled asset the server reads: the JS modules plus the CSS layers /
# serve.tokens.css / serve.html.j2. Size the cache off the module count so adding a module never
# silently starts evicting (the +5 covers the four CSS files and the HTML template).
@functools.lru_cache(maxsize=len(_JS_MODULES) + 5)
def _asset(name: str) -> str:
    return (_TEMPLATE_DIR / name).read_text(encoding="utf-8")


@functools.lru_cache(maxsize=1)
def _index_html() -> str:
    return (
        _env()
        .get_template("serve.html.j2")
        .render(
            # The CSS layers in their one served order (BE-0560 unit 5, rule 7): tokens first
            # (passed separately below), then base, components, and views.
            css=_asset("serve.base.css")
            + _asset("serve.components.css")
            + _asset("serve.views.css"),
            tokens_css=_asset("serve.tokens.css"),
            # The frontend loads as ES modules from their own routes (BE-0247), no longer inlined.
            js_entry=_JS_ENTRY,
            js_modules=_JS_MODULES,
        )
    )
