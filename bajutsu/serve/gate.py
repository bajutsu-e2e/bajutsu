"""The shared request-gate policy both serve backends enforce (BE-0253).

`serve` runs two HTTP backends behind one API surface — a stdlib `http.server` handler
(`handler.py`) and a FastAPI app (`server/app.py`) — and each must apply the same security
posture: the authentication gate (BE-0051), the unconditional cross-origin (CSRF) `Origin`
check and the `Host` allowlist (BE-0121), and the hardening response headers. Previously each
backend reimplemented that posture independently, so the two copies had to be kept
byte-compatible by hand for the security enforcement to actually match — a latent path to a
security-relevant divergence with nothing checking for it.

This module owns those *policy decisions* once, and `decide` owns the order they run in. It is
deliberately small and pure: each backend still owns its own *transport mechanics* — how it reads a request's headers/cookies and writes a
response, and where it drains a body or closes a connection — because those differ (sync stdlib
vs. async ASGI) and are mechanism, not policy. The gate is the shared judgment; the plumbing
around it stays local.

Framework-agnostic by construction — it must import without FastAPI so the default stdlib serve
path stays lean (`tests/serve/test_import_guard.py`).
"""

from __future__ import annotations

import base64
import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Literal
from urllib.parse import urlparse

from bajutsu.serve._paths import TEMPLATES_DIR as _TEMPLATE_DIR
from bajutsu.serve.authz import required_role, role_allows
from bajutsu.serve.sessions import MACHINE, Principal
from bajutsu.serve.state import SessionManager


def _script_hash(script: str) -> str:
    return f"'sha256-{base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()}'"


class _InlineScripts(HTMLParser):
    """Collects the body of every `<script>` that has no attributes, the way a browser reads it."""

    def __init__(self) -> None:
        super().__init__()
        self.bodies: list[str] = []
        self._open = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script" and not attrs:
            self._open = True
            self.bodies.append("")

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._open = False

    def handle_data(self, data: str) -> None:
        if self._open:
            self.bodies[-1] += data


def _inline_scripts(page: str) -> list[str]:
    parser = _InlineScripts()
    parser.feed(page)
    parser.close()
    return parser.bodies


def _content_security_policy() -> str:
    """Scripts run only from this origin, plus the two bundled scripts that are inline by design:
    the index page's pre-paint theme script and the run report's own, which the report view also
    re-runs inside the index page. Hashed from the shipped files, so an edit cannot drift from it.
    """
    index = (_TEMPLATE_DIR / "serve.html.j2").read_text(encoding="utf-8")
    inline = _inline_scripts(index)
    report = (_TEMPLATE_DIR / "report.js").read_text(encoding="utf-8")
    scripts = " ".join(["'self'", *map(_script_hash, [*inline, report])])
    return f"script-src {scripts}; frame-ancestors 'self'; object-src 'none'"


# Standard hardening headers on every response (BE-0051): block MIME sniffing and cross-origin
# framing (clickjacking), and don't leak the URL via Referer. SAMEORIGIN (not DENY) so the Replay
# view can frame its own run report (/runs/<id>/report.html); cross-origin framing stays blocked.
# A response may carry a second, stricter `Content-Security-Policy` (a sandboxed artifact), so a
# backend adds this one beside it rather than replacing it.
HARDENING_HEADERS: dict[str, str] = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": _content_security_policy(),
}

# Sent only over HTTPS; a browser ignores it on plain HTTP anyway.
HSTS_HEADER = ("Strict-Transport-Security", "max-age=31536000")


def served_over_https(scheme: str, forwarded_proto: str | None) -> bool:
    """Whether the client reached serve over HTTPS, directly or through a TLS-terminating proxy.

    The forwarded header is taken from any peer: a caller who forges it only marks the cookie in
    their own response `Secure`.
    """
    forwarded = (forwarded_proto or "").split(",")[0].strip().lower()
    return scheme == "https" or forwarded == "https"


# Host-header values that always name this machine (BE-0121 DNS-rebinding defense).
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

# Endpoints reachable without a credential when a token is configured: the index page so the login
# UI can load, the OAuth round-trip, and the login endpoint itself.
_OPEN_GET_PATHS = ("/", "/index.html", "/api/oauth/login", "/api/oauth/callback")
_LOGIN_PATH = "/api/login"
OIDC_EXCHANGE_PATH = "/api/oidc/exchange"
_WORKER_PREFIX = "/api/worker/"

# Every endpoint a machine principal may reach (BE-0414 unit 3), as `(method, path)` pairs — the
# pipeline's whole sequence: probe for a build, publish the artifact kinds, dispatch a run or
# a group of runs (BE-0484), then watch it. `GET /api/runs` and the job and group polls below are
# how it learns the outcome; all are
# scoped to the machine's own org at the operation, since the gate admits a path and never a tenant.
_MACHINE_PATHS = frozenset(
    {
        ("POST", "/api/artifacts/config"),
        ("POST", "/api/artifacts/scenarios"),
        ("POST", "/api/artifacts/binary"),
        # A project bundle named per request (BE-0530): stored, never bound.
        ("POST", "/api/artifacts/bundle"),
        ("GET", "/api/artifacts/exists"),
        ("POST", "/api/run"),
        ("POST", "/api/run-set"),
        ("GET", "/api/runs"),
        # A finished run a CI job hands to serve, which binds it to the job (BE-0581).
        ("POST", "/api/runs/import"),
        # The step hashes the job's own run reports while it executes (BE-0581).
        ("POST", "/api/runs/chain"),
    }
)


# Every endpoint an organization-scoped API key may reach (BE-0509), as `(method, path)` pairs.
# Each item that adds a key-callable route adds that route here, so a new route stays closed.
_API_KEY_PATHS: frozenset[tuple[str, str]] = frozenset(
    {
        # A script hands a finished local run to serve (BE-0510). `required_role` asks `editor`.
        ("POST", "/api/runs/import"),
    }
)


def _is_machine_job_route(path: str) -> bool:
    """Whether *path* is the job or job-group poll a machine may read (BE-0414 unit 3, BE-0484).

    Matched by shape because the job id is in the path, the same way `_is_worker_route` matches the
    upload-URL route. One trailing segment only, so neither `/api/jobs/{id}`'s `/events` stream nor
    `POST /api/run-set/{id}/cancel` is admitted: the stream each backend serves off the uniform
    route table with its own streaming plumbing, and a pipeline learns the same outcome by polling,
    so opening a second, differently-shaped path buys nothing.

    Admitting the path is not admitting the job: `job_view` and `job_group_view` refuse one
    belonging to another org.
    """
    return any(
        path.startswith(prefix) and "/" not in path[len(prefix) :] and len(path) > len(prefix)
        for prefix in ("/api/jobs/", "/api/run-set/")
    )


def _is_worker_route(path: str) -> bool:
    """Whether *path* is a control-plane route a worker authenticates to with the shared token
    (BE-0313). Once OAuth is configured the token authorizes only these — never a human session or
    another endpoint. Beyond the `/api/worker/*` routes (lease / decline / heartbeat / log / result /
    artifact-urls / scenario-url), a worker also requests evidence upload URLs at
    `POST /api/runs/{id}/upload-urls` (BE-0257), which sits outside that prefix — so it is matched
    by shape here, the same way `required_role` already treats it as worker traffic with no role
    gate."""
    return path.startswith(_WORKER_PREFIX) or (
        path.startswith("/api/runs/") and path.endswith("/upload-urls")
    )


def _is_frontend_module(path: str) -> bool:
    """Whether *path* is a serve.*.mjs frontend module route (BE-0247). Matched by shape, not an
    exact name list, so `gate` stays independent of the handler that owns that list — this only
    grants the auth exemption; the serving side still validates the exact name (traversal safety)."""
    return path.startswith("/serve.") and path.endswith(".mjs")


def allowed_hosts(host: str) -> frozenset[str]:
    """The `Host`-header hostnames a server bound to *host* accepts (BE-0121).

    A loopback bind accepts every loopback name; a specific host adds that name (still reachable via
    loopback locally). A wildcard bind (``0.0.0.0`` / ``::`` / empty) can't enumerate its reachable
    names — the operator chose broad exposure, often behind a proxy with its own hostname — so it
    returns an empty set, which disables Host enforcement (CSRF stays the cross-origin guard).
    """
    if host in ("", "0.0.0.0", "::"):  # noqa: S104 — matching a wildcard bind, not binding one
        return frozenset()
    normalized = host.lower()
    if normalized in _LOOPBACK_HOSTS:
        return _LOOPBACK_HOSTS
    return _LOOPBACK_HOSTS | {normalized}


def host_allowed(allowed: frozenset[str], host_header: str) -> bool:
    """Whether *host_header* names an interface serve is bound to (BE-0121 DNS-rebinding defense).

    An empty allowlist (a wildcard bind, whose reachable names can't be enumerated) accepts any
    Host; a loopback/named bind enforces its own names, so a page that rebinds a hostname to
    127.0.0.1 can't reach the loopback server through a same-origin request.
    """
    if not allowed:
        return True
    return urlparse(f"//{host_header}").hostname in allowed


def csrf_ok(origin: str | None, host_header: str) -> bool:
    """CSRF defense (BE-0051), defense-in-depth atop the SameSite session cookie: if an `Origin`
    header is present it must match the `Host`. Non-browser clients (no Origin, no ambient cookie)
    are allowed; a cross-origin browser request is blocked.
    """
    if not origin:
        return True
    return urlparse(origin).netloc == host_header


def is_open(method: str, path: str, *, oidc: bool = False) -> bool:
    """Whether this request may skip authentication even when a token is configured — the login UI,
    the OAuth round-trip, the login endpoint itself, and the frontend ES-module routes (BE-0247), so
    the login UI's JS loads before auth exactly as the old inlined index script did.

    The OIDC exchange joins them when *oidc* says this deployment configured one (BE-0414): it is
    the machine's way *in*, so it can require no prior serve credential — only a verifiable OIDC
    token, which it checks itself. A deployment with no expected audience leaves it closed, the
    same fail-closed rule that disables the caller shape everywhere else.
    """
    return (
        (method == "GET" and (path in _OPEN_GET_PATHS or _is_frontend_module(path)))
        or (method == "POST" and path == _LOGIN_PATH)
        or (oidc and method == "POST" and path == OIDC_EXCHANGE_PATH)
    )


# The `file://` store's object routes (BE-0449). Its signed URL is their whole authorization, so a
# worker or browser holding one needs no serve credential. Served only by the FastAPI backend, and
# only when its object store is a `FileObjectStore` — the caller says whether that holds.
SIGNED_STORE_PREFIX = "/api/store/objects/"


def is_signed_store_route(method: str, path: str) -> bool:
    """Whether this request targets the ``file://`` store's signed-URL routes (BE-0449), which skip
    the credential gate because each verifies its own HMAC signature instead. The caller combines it
    with whether the deployment serves those routes at all, so the policy stays closed elsewhere."""
    return method in ("GET", "PUT") and path.startswith(SIGNED_STORE_PREFIX)


# How a request was authenticated. "open" is a deployment with neither a token nor OAuth
# configured, where no credential exists to tell callers apart.
AuthMethod = Literal["bearer", "session", "machine", "api-key", "open"]


@dataclass(frozen=True)
class Caller:
    """Who the gate admitted a request as, decided once and carried on the request.

    Everything downstream reads this rather than the session store. A second read can disagree with
    the first (a logout, an expiry, or an org retirement in between), and a handler that infers the
    caller from what is *absent* then mistakes a signed-out person for a worker.

    Attributes:
        method: How the request was authenticated.
        principal: The session or API key behind it; None for a shared-token Bearer caller.
    """

    method: AuthMethod
    principal: Principal | None = None

    @property
    def identity(self) -> str | None:
        """The identity to attribute the request to, or None for a caller that has none."""
        return self.principal.identity if self.principal is not None else None


def authenticate(
    auth: SessionManager, authorization: str, session_value: str | None, *, path: str
) -> Caller | None:
    """Authenticate a request by `Authorization: Bearer <token>` or a session cookie (the browser,
    after signing in), reading the session store at most once. None means unauthorized. API keys
    are judged separately, ahead of this.

    Once GitHub OAuth is configured, the shared token narrows to worker traffic (BE-0313): a valid
    Bearer token authorizes only the `/api/worker/*` routes, closing the operator-credential reach
    over every other endpoint that carried no identity to check a role for. Without OAuth (the
    single-Mac token deployment) the Bearer token still authorizes any endpoint, unchanged.

    *path* is the path the router matches on, so the gate and the route cannot disagree.
    """
    principal: Principal | None
    if not auth.gated:
        principal = auth.principal(session_value) if session_value else None
        return Caller("open", principal)
    # A valid Bearer token authorizes when OAuth is off (it reaches everything) or, once OAuth is on,
    # only on a worker route. Otherwise fall through to the session check — a Bearer request usually
    # carries no session, so a non-worker request with OAuth configured is denied here.
    if (
        authorization.startswith("Bearer ")
        and auth.check_token(authorization[len("Bearer ") :])
        and (auth.oauth is None or _is_worker_route(path))
    ):
        return Caller("bearer")
    principal = auth.principal(session_value) if session_value else None
    # A session with no identity comes from the token login, which OAuth turns off (BE-0313). One
    # that outlived the switch has no user to check a role for, which the role gate reads as full
    # access, so it no longer counts.
    if principal is None or (auth.oauth is not None and principal.identity is None):
        return None
    return Caller("machine" if principal.kind == MACHINE else "session", principal)


def forbidden_without_token(auth: SessionManager, caller: Caller, path: str) -> bool:
    """Whether *caller* is refused a route that only a worker's shared token may reach.

    With OAuth configured a signed-in person, whatever their role, is not a worker: a worker route
    leases any org's job and records its verdict, so no role covers it. Without OAuth a session is
    the token holder's own, so it stays admitted.
    """
    return (
        auth.oauth is not None
        and caller.method not in ("bearer", "open")
        and _is_worker_route(path)
    )


def forbidden_for_machine(method: str, path: str, *, org: str | None) -> bool:
    """Whether a machine principal acting as *org* is refused this request (BE-0414 unit 3).

    An allowlist, not a rank. A pipeline is not a person, so no viewer / editor / admin describes
    it: four of the endpoints below are admin today, and granting a machine that *rank* would carry
    config rebinding and the operator-secret reads along with it. Naming endpoints keeps its reach
    to publishing an artifact and starting a run — the whole of what a pipeline needs — while
    `required_role` goes on deciding what a human needs. Neither gate widens the other.

    Default deny: anything not named here is refused, so a route added later is closed to a machine
    until someone opens it deliberately. That is why this is an allowlist rather than a list of
    refusals — `POST /api/compose` and `GET /api/config/content` are refused by saying nothing about
    them, not by being remembered.

    Refused outright when *org* is None. The exchange is the only thing that ever sets one, so a
    machine principal without it is a session row this version does not understand
    (`sessions.principal.kind_from_stored`) — and every allowlisted operation scopes itself by that
    org, so admitting one with none would fall back to the `default` tenant.

    Unconditional of the database on purpose: `forbidden_for_role` returns *allowed* when no
    repository is wired ("DB-less = full access"), and an allowlist conditioned the same way would
    inherit that fail-open. No machine principal can exist without a database — the exchange
    refuses one — so this is belt-and-braces rather than a live path.
    """
    if org is None:
        return True
    return (method, path) not in _MACHINE_PATHS and not (
        method == "GET" and _is_machine_job_route(path)
    )


def forbidden_for_api_key(method: str, path: str, *, role: str | None) -> bool:
    """Whether an API key issued with *role* is refused this request (BE-0509).

    Default deny, like `forbidden_for_machine`: a route not named in `_API_KEY_PATHS` is closed.
    A named one is still bounded by the key's role, wherever `required_role` asks for one, so a
    viewer key cannot call an editor route. A key with no role is refused outright.

    Where `required_role` says nothing, only a read stays open to a viewer: it names no role for
    several writes, and listing one of those must not quietly grant it to a read-only key.
    """
    if role is None or (method, path) not in _API_KEY_PATHS:
        return True
    required = required_role(method, path) or ("viewer" if method == "GET" else "editor")
    return not role_allows(role, required)


# Methods that change state, so a browser's cross-origin request for one is blocked (BE-0121).
_CSRF_METHODS = frozenset({"POST", "PATCH", "DELETE"})

# Why a request was turned away. A transport reads it to choose what to do with an unread body.
RefusalCause = Literal["credential", "host", "framing", "cross-origin", "path", "oversized"]


@dataclass(frozen=True)
class Refusal:
    """How to turn a request away: the status, the only text the body carries, and the cause."""

    status: int
    error: str
    cause: RefusalCause = "credential"


_UNAUTHORIZED = Refusal(401, "unauthorized")
_FORBIDDEN = Refusal(403, "forbidden")
_CROSS_ORIGIN = Refusal(403, "cross-origin request blocked", "cross-origin")


@dataclass(frozen=True)
class RequestFacts:
    """What `decide` reads about one request, as one transport saw it.

    The three callables are lookups that reach the session store or the database. `decide` calls
    each only when the verdict depends on it, so a request refused earlier costs no read or write.

    Attributes:
        method: The request method.
        path: The path the transport's router matches on.
        host: The `Host` header, empty when absent.
        origin: The `Origin` header.
        authorization: The `Authorization` header, empty when absent.
        auth: The deployment's credential policy.
        allowed_hosts: The `Host` allowlist; empty accepts any.
        session_value: Reads the session cookie.
        admit_key: Judges the request as an API key; None means it is not one.
        forbidden_for_role: Whether a signed-in login lacks the role this request needs.
        csrf_after_auth: Check `Origin` after the credential and body-size checks, not before.
        framing_ok: Whether the declared body length is usable.
        signed_store: Whether the request targets a route that verifies its own signed URL.
        body_length: The declared body length, compared with `body_cap`.
        body_cap: The largest body the gate accepts, or None where the gate checks no size.
    """

    method: str
    path: str
    host: str
    origin: str | None
    authorization: str
    auth: SessionManager
    allowed_hosts: frozenset[str]
    session_value: Callable[[], str | None]
    admit_key: Callable[[], Principal | Refusal | None]
    forbidden_for_role: Callable[[str], bool]
    csrf_after_auth: bool = False
    framing_ok: bool = True
    signed_store: bool = False
    body_length: int = 0
    body_cap: int | None = None


@dataclass(frozen=True)
class Decision:
    """The gate's verdict: a refusal to send, or the caller the request was admitted as.

    `caller` stays None for an admitted request on an open or signed route, which reads none.
    """

    caller: Caller | None = None
    refusal: Refusal | None = None

    @property
    def machine_org(self) -> str | None:
        """The tenant carried by a machine session or an API key, which has no user row to read."""
        caller = self.caller
        if (
            caller is None
            or caller.principal is None
            or caller.method not in ("machine", "api-key")
        ):
            return None
        return caller.principal.org

    @property
    def ci_job(self) -> dict[str, str] | None:
        """The CI job a machine session was minted for."""
        caller = self.caller
        if caller is None or caller.principal is None or caller.method != "machine":
            return None
        return caller.principal.ci_job


def decide(facts: RequestFacts) -> Decision:
    """Run every gate check on one request, in the order the checks apply (BE-0051, BE-0121)."""
    # DNS-rebinding defense: a Host that names no bound interface reaches no endpoint at all,
    # whatever the token or CSRF posture.
    if not host_allowed(facts.allowed_hosts, facts.host):
        return Decision(refusal=Refusal(403, "host not allowed", "host"))
    if not facts.framing_ok:
        return Decision(refusal=Refusal(400, "invalid Content-Length", "framing"))
    # Unconditional, not only when a token is configured: a no-token server would otherwise leave
    # every write as an unguarded CSRF surface.
    if not facts.csrf_after_auth and _cross_origin_write(facts):
        return Decision(refusal=_CROSS_ORIGIN)
    # A router pattern ending in `$` also matches ahead of a final line break, so such a path would
    # run a route that no gate comparison names. No route takes one.
    if facts.path.endswith("\n"):
        return Decision(refusal=Refusal(404, "not found", "path"))
    decision = _decide_credential(facts)
    if decision.refusal is not None:
        return decision
    if facts.body_cap is not None and facts.body_length > facts.body_cap:
        error = f"request body over {facts.body_cap} bytes"
        return Decision(refusal=Refusal(413, error, "oversized"))
    if facts.csrf_after_auth and _cross_origin_write(facts):
        return Decision(refusal=_CROSS_ORIGIN)
    return decision


def _cross_origin_write(facts: RequestFacts) -> bool:
    """Whether the CSRF check refuses this request. Parsed only when a check reaches it."""
    return facts.method in _CSRF_METHODS and not csrf_ok(facts.origin, facts.host)


def _decide_credential(facts: RequestFacts) -> Decision:
    """Who the request is from, and whether that caller may reach this route."""
    auth, method, path = facts.auth, facts.method, facts.path
    if not auth.gated:
        return Decision(authenticate(auth, facts.authorization, facts.session_value(), path=path))
    if facts.signed_store or is_open(method, path, oidc=auth.oidc is not None):
        return Decision()
    # An API key (BE-0509) is judged ahead of the session gates: it has no session to read and no
    # user row for the role gate.
    key = facts.admit_key()
    if isinstance(key, Refusal):
        return Decision(refusal=key)
    caller = (
        Caller("api-key", key)
        if key is not None
        else authenticate(auth, facts.authorization, facts.session_value(), path=path)
    )
    if caller is None:
        return Decision(refusal=_UNAUTHORIZED)
    if forbidden_without_token(auth, caller, path):
        return Decision(refusal=_FORBIDDEN)
    decision = Decision(caller)
    # A machine session carries an identity like a person's, so its own gate runs first and with or
    # without a database: the role gate would read it as a user with no row, and its "no database
    # means full access" is the wrong default to inherit.
    if caller.method == "machine":
        if forbidden_for_machine(method, path, org=decision.machine_org):
            return Decision(refusal=_FORBIDDEN)
    elif (
        caller.method != "api-key"
        and caller.identity is not None
        and facts.forbidden_for_role(caller.identity)
    ):
        return Decision(refusal=_FORBIDDEN)
    return decision


def upload_refusal(length: int, cap: int) -> Refusal | None:
    """Judge a raw-body upload by its declared length, before any of it is read."""
    if length <= 0:
        return Refusal(400, "empty upload", "framing")
    if length > cap:
        return Refusal(413, f"upload too large (max {cap} bytes)", "oversized")
    return None
