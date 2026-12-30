"""Unit tests for the shared request-gate policy (BE-0253 Part 5).

`bajutsu/serve/gate.py` defines the auth / CSRF / Host / hardening policy once, so the two serve
backends can't drift it. These tests pin each pure decision directly, independent of either
transport, so a change to the policy shows up here rather than only in the two HTTP suites.
"""

from __future__ import annotations

from bajutsu.serve import gate
from bajutsu.serve.server.oauth import Identity
from bajutsu.serve.sessions import MACHINE
from bajutsu.serve.state import SessionManager


def test_hardening_headers_are_the_documented_ones() -> None:
    headers = dict(gate.HARDENING_HEADERS)
    csp = headers.pop("Content-Security-Policy")
    assert csp.startswith("script-src 'self' 'sha256-")
    assert headers == {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "SAMEORIGIN",
        "Referrer-Policy": "no-referrer",
    }


def test_https_is_seen_directly_or_through_a_proxy() -> None:
    assert gate.served_over_https("https", None)
    assert gate.served_over_https("http", "HTTPS, http")
    assert not gate.served_over_https("http", None)
    assert not gate.served_over_https("http", "http")


def test_allowed_hosts_loopback_bind_accepts_every_loopback_name() -> None:
    assert gate.allowed_hosts("127.0.0.1") == frozenset({"localhost", "127.0.0.1", "::1"})


def test_allowed_hosts_named_bind_adds_that_name_plus_loopback() -> None:
    assert gate.allowed_hosts("example.test") == frozenset(
        {"localhost", "127.0.0.1", "::1", "example.test"}
    )


def test_allowed_hosts_wildcard_bind_is_empty_so_enforcement_is_off() -> None:
    for wildcard in ("", "0.0.0.0", "::"):
        assert gate.allowed_hosts(wildcard) == frozenset()


def test_host_allowed_empty_allowlist_accepts_any_host() -> None:
    assert gate.host_allowed(frozenset(), "anything.example") is True


def test_host_allowed_enforces_membership_when_configured() -> None:
    allowed = frozenset({"localhost", "127.0.0.1"})
    assert gate.host_allowed(allowed, "localhost:8765") is True
    assert gate.host_allowed(allowed, "evil.example") is False


def test_csrf_ok_allows_a_request_with_no_origin() -> None:
    assert gate.csrf_ok(None, "localhost:8765") is True


def test_csrf_ok_matches_origin_netloc_against_host() -> None:
    assert gate.csrf_ok("http://localhost:8765", "localhost:8765") is True
    assert gate.csrf_ok("http://evil.example", "localhost:8765") is False


def test_is_open_covers_the_login_ui_login_endpoint_and_frontend_modules() -> None:
    assert gate.is_open("GET", "/") is True
    assert gate.is_open("GET", "/index.html") is True
    assert gate.is_open("GET", "/api/oauth/login") is True
    assert gate.is_open("GET", "/api/oauth/callback") is True
    assert gate.is_open("POST", "/api/login") is True
    # The frontend ES modules load before login (BE-0247), so their GET routes are open too. Matched
    # by shape, so an as-yet-unknown module name is still exempt (it 404s at the serving layer).
    assert gate.is_open("GET", "/serve.core.mjs") is True
    assert gate.is_open("GET", "/serve.author.mjs") is True
    assert gate.is_open("GET", "/serve.future.mjs") is True
    # Everything else is gated — including a non-GET on a module path or a non-module static asset.
    assert gate.is_open("GET", "/api/runs") is False
    assert gate.is_open("POST", "/") is False
    assert gate.is_open("GET", "/api/login") is False
    assert gate.is_open("POST", "/serve.core.mjs") is False
    assert gate.is_open("GET", "/serve.css") is False


def _method(auth: SessionManager, authorization: str, sid: str | None, path: str) -> str | None:
    caller = gate.authenticate(auth, authorization, sid, path=path)
    return caller.method if caller is not None else None


def test_authenticate_by_bearer_token() -> None:
    auth = SessionManager(token="s3cret")
    assert _method(auth, "Bearer s3cret", None, "/api/runs") == "bearer"
    assert _method(auth, "Bearer wrong", None, "/api/runs") is None
    assert _method(auth, "", None, "/api/runs") is None


def test_authenticate_by_session_cookie() -> None:
    auth = SessionManager(token="s3cret")
    sid = auth.issue_session("alice")
    caller = gate.authenticate(auth, "", sid, path="/api/runs")
    assert caller is not None and caller.method == "session" and caller.identity == "alice"
    assert _method(auth, "", "not-a-session", "/api/runs") is None
    assert _method(auth, "", None, "/api/runs") is None


def test_authenticate_tells_a_machine_session_apart() -> None:
    auth = SessionManager(token="s3cret")
    sid = auth.issue_session("repo:acme/app", org="acme", kind=MACHINE)
    assert _method(auth, "", sid, "/api/runs") == "machine"


def test_authenticate_with_no_token_configured_is_open() -> None:
    auth = SessionManager(token=None)
    assert _method(auth, "", None, "/api/worker/lease") == "open"


class _StubOAuth:
    """A minimal non-None `oauth` so `SessionManager.oauth` reads as configured (BE-0313)."""

    def authorize_url(self, state: str) -> str:
        return ""

    def fetch_identity(self, code: str) -> Identity | None:
        return None


_WORKER_PATHS = (
    "/api/worker/lease",
    "/api/worker/heartbeat",
    "/api/worker/decline",
    "/api/worker/log",
    "/api/worker/batch-run",
    "/api/worker/result",
    "/api/worker/artifact-urls",
    "/api/worker/scenario-url",
    # A worker also requests evidence upload URLs here (BE-0257), outside the /api/worker/ prefix.
    "/api/runs/20260101-000000/upload-urls",
)


def test_bearer_token_authorizes_any_path_without_oauth() -> None:
    # The single-Mac token deployment (no OAuth): the shared token still reaches every endpoint.
    auth = SessionManager(token="s3cret")
    for path in ("/api/config", *_WORKER_PATHS):
        assert _method(auth, "Bearer s3cret", None, path) == "bearer"


def test_bearer_token_narrows_to_worker_paths_once_oauth_is_configured() -> None:
    # BE-0313: once OAuth is configured the token authorizes only worker traffic, closing the direct
    # Bearer bypass on every other endpoint.
    auth = SessionManager(token="s3cret", oauth=_StubOAuth())
    for path in _WORKER_PATHS:
        assert _method(auth, "Bearer s3cret", None, path) == "bearer"
    for path in (
        "/api/config",
        "/api/run",
        "/api/runs",
        "/api/apikey",
        # A non-upload /api/runs/ path (an editor action, not worker traffic) must not match the
        # upload-urls shape check — only the exact "/upload-urls" suffix is worker traffic.
        "/api/runs/20260101-000000/restore",
    ):
        assert _method(auth, "Bearer s3cret", None, path) is None
    # A valid session cookie still authorizes a non-worker path (the human OAuth session).
    sid = auth.issue_session("alice")
    assert _method(auth, "Bearer s3cret", sid, "/api/run") == "session"


def test_a_token_login_session_stops_counting_once_oauth_is_configured() -> None:
    auth = SessionManager(token="s3cret")
    sid = auth.issue_session()
    assert _method(auth, "", sid, "/api/runs") == "session"
    auth.oauth = _StubOAuth()
    assert _method(auth, "", sid, "/api/runs") is None


def test_a_session_is_refused_a_worker_route_once_oauth_is_configured() -> None:
    auth = SessionManager(token="s3cret", oauth=_StubOAuth())
    signed_in: tuple[gate.AuthMethod, ...] = ("session", "machine", "api-key")
    for method in signed_in:
        assert gate.forbidden_without_token(auth, gate.Caller(method), "/api/worker/lease") is True
        upload = "/api/runs/20260101-000000/upload-urls"
        assert gate.forbidden_without_token(auth, gate.Caller(method), upload) is True
        assert gate.forbidden_without_token(auth, gate.Caller(method), "/api/runs") is False
    token_holders: tuple[gate.AuthMethod, ...] = ("bearer", "open")
    for method in token_holders:
        assert gate.forbidden_without_token(auth, gate.Caller(method), "/api/worker/lease") is False


def test_a_session_keeps_a_worker_route_without_oauth() -> None:
    auth = SessionManager(token="s3cret")
    assert gate.forbidden_without_token(auth, gate.Caller("session"), "/api/worker/lease") is False


# --- the machine allowlist (BE-0414 unit 3) -----------------------------------------------------


def test_the_machine_allowlist_is_exactly_the_pipelines_own_sequence() -> None:
    """Probe for a build, publish the artifact kinds, dispatch a run, then watch it."""
    for method, path in (
        ("GET", "/api/artifacts/exists"),
        ("POST", "/api/artifacts/config"),
        ("POST", "/api/artifacts/scenarios"),
        ("POST", "/api/artifacts/binary"),
        ("POST", "/api/artifacts/bundle"),  # a project bundle named per request (BE-0530)
        ("POST", "/api/run"),
        ("GET", "/api/runs"),
        ("GET", "/api/jobs/j-1"),
        ("POST", "/api/run-set"),  # register a group of jobs (BE-0484)
        ("GET", "/api/run-set/g-1"),
    ):
        assert gate.forbidden_for_machine(method, path, org="acme") is False, (method, path)


def test_the_machine_group_poll_matches_one_segment_only_and_cancel_stays_closed() -> None:
    """A machine polls a group it registered, but cancelling one stays a person's act, as for a job."""
    assert gate.forbidden_for_machine("GET", "/api/run-set/g-1/x", org="acme") is True
    assert gate.forbidden_for_machine("GET", "/api/run-set/", org="acme") is True
    assert gate.forbidden_for_machine("POST", "/api/run-set/g-1/cancel", org="acme") is True


def test_the_machine_allowlist_denies_by_default() -> None:
    """Refusing by saying nothing, not by remembering: a route added later is closed to a machine
    until someone opens it deliberately."""
    for method, path in (
        ("POST", "/api/compose"),  # rebinding the org's active configuration
        ("POST", "/api/config"),
        ("GET", "/api/config/content"),  # a config body may embed secrets
        ("POST", "/api/apikey"),  # operator secrets
        ("POST", "/api/claudecodetoken"),
        ("GET", "/api/orgs"),  # who may sign in and write
        ("POST", "/api/orgs/acme/machine-sessions/revoke"),
        ("POST", "/api/upload"),
        ("GET", "/api/route-invented-next-year"),
    ):
        assert gate.forbidden_for_machine(method, path, org="acme") is True, (method, path)


def test_the_machine_allowlist_is_method_specific() -> None:
    """A path on the list opens for the verb it was listed with and no other."""
    assert gate.forbidden_for_machine("POST", "/api/runs", org="acme") is True
    assert gate.forbidden_for_machine("GET", "/api/run", org="acme") is True
    assert gate.forbidden_for_machine("DELETE", "/api/jobs/j-1", org="acme") is True


def test_the_machine_job_poll_matches_one_segment_only() -> None:
    """`/api/jobs/{id}` and not its `/events` stream, which each backend serves with its own
    streaming plumbing — a pipeline learns the same outcome by polling."""
    assert gate.forbidden_for_machine("GET", "/api/jobs/j-1", org="acme") is False
    assert gate.forbidden_for_machine("GET", "/api/jobs/j-1/events", org="acme") is True
    assert gate.forbidden_for_machine("GET", "/api/jobs/", org="acme") is True
    assert gate.forbidden_for_machine("GET", "/api/jobs", org="acme") is True


def test_a_machine_principal_with_no_org_is_refused_everywhere() -> None:
    """The exchange is the only thing that ever sets an org, and every allowlisted operation scopes
    itself by it — so admitting one without it would act as the `default` tenant."""
    for method, path in (("GET", "/api/runs"), ("POST", "/api/run"), ("GET", "/api/jobs/j-1")):
        assert gate.forbidden_for_machine(method, path, org=None) is True, (method, path)
