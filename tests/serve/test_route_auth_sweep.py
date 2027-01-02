"""Every serve route answers a request with no credentials the same way on both backends.

With a token configured, a request carrying no credential gets the gate's 401 on every route of
the shared registry, on the stdlib handler and on the FastAPI app, except the routes named in
`_OPEN`. The sampled checks in `test_http_auth.py` and `test_server_app.py` cover a few endpoints;
this sweep covers the whole table, including the streaming and `off_loop` routes each backend
dispatches ahead of its uniform path. A route added to the registry is swept on its own, and one
meant to be reachable before login has to be added to `_OPEN` deliberately.

It also sweeps every worker route with each kind of signed-in session on an OAuth deployment, where
only the shared token is a worker, and every route of an OAuth deployment that has no token.
"""

from __future__ import annotations

import http.client
import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from _shared import _serve
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from starlette.routing import Route as StarletteRoute

from bajutsu import serve as srv
from bajutsu.serve import gate
from bajutsu.serve.routes import ROUTES
from bajutsu.serve.server.app import make_app
from bajutsu.serve.server.db import SqlRepository
from bajutsu.serve.server.db_executor import DbQueueExecutor
from bajutsu.serve.server.file_object_store import FileObjectStore, UrlSigner
from bajutsu.serve.server.models import Base
from bajutsu.serve.server.oauth import Identity
from bajutsu.serve.sessions import MACHINE, InMemorySessionStore, Principal
from bajutsu.serve.state import SessionManager

# The registry routes a caller reaches with no credential while a token is configured. Each entry
# says why it is open; anything absent from this table must answer the gate's 401.
_OPEN: dict[tuple[str, str], str] = {
    ("GET", "/"): "the index page, so the login UI can load",
    ("GET", "/index.html"): "the index page under its file name",
    ("GET", "/api/oauth/login"): "starts the OAuth round-trip that signs a user in",
    ("GET", "/api/oauth/callback"): "finishes the OAuth round-trip; it checks its own state cookie",
    ("POST", "/api/login"): "exchanges the shared token for a session; it checks the token itself",
}

# Routes only the FastAPI app registers, outside the shared registry, that are open by design.
_OPEN_APP_ONLY: dict[tuple[str, str], str] = {
    ("GET", "/serve.{name}.mjs"): "the frontend modules the login UI loads before auth",
    ("GET", gate.SIGNED_STORE_PREFIX + "{key:path}"): "authorized by its signed URL alone",
    ("PUT", gate.SIGNED_STORE_PREFIX + "{key:path}"): "authorized by its signed URL alone",
}

_GATE_REFUSAL = (401, {"error": "unauthorized"})
_PLACEHOLDER = re.compile(r"\{[^}]+\}")
_CASES = sorted({(r.method, r.path) for r in ROUTES})


def _concrete(template: str) -> str:
    """The template with each `{name}` or `{name:path}` segment filled by a plain value."""
    return _PLACEHOLDER.sub("x", template)


def _payload(raw: bytes) -> Any:
    try:
        return json.loads(raw)
    except ValueError:
        return None


def _state(tmp_path: Path) -> srv.ServeState:
    runs = tmp_path / "runs"
    runs.mkdir()
    return srv.ServeState(
        runs_dir=runs, root=tmp_path, cwd=tmp_path, auth=SessionManager(token="s3cret")
    )


@pytest.fixture(scope="module")
def stdlib_port(tmp_path_factory: pytest.TempPathFactory) -> Iterator[int]:
    server, port = _serve(_state(tmp_path_factory.mktemp("stdlib")))
    try:
        yield port
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture(scope="module")
def app_client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    tmp_path = tmp_path_factory.mktemp("asgi")
    state = _state(tmp_path)
    # The `file://` store, so the app registers its signed-URL routes and the sweep sees them.
    state.object_store = FileObjectStore(
        tmp_path / "store", "http://testserver", UrlSigner(b"sweep-signing-key")
    )
    return TestClient(make_app(state), follow_redirects=False)


def _stdlib_answer(port: int, method: str, path: str) -> tuple[int, Any]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request(method, path)
        resp = conn.getresponse()
        return resp.status, _payload(resp.read())
    finally:
        conn.close()


def _app_answer(client: TestClient, method: str, path: str) -> tuple[int, Any]:
    resp = client.request(method, path)
    return resp.status_code, _payload(resp.content)


def _check(
    method: str, template: str, answer: tuple[int, Any], open_routes: set[tuple[str, str]]
) -> None:
    if (method, template) in open_routes:
        assert answer != _GATE_REFUSAL, f"{method} {template} is listed open but the gate refused"
    else:
        assert answer == _GATE_REFUSAL, f"{method} {template} answered without a credential"


@pytest.mark.parametrize(("method", "template"), _CASES, ids=[f"{m} {p}" for m, p in _CASES])
def test_stdlib_route_without_credentials(stdlib_port: int, method: str, template: str) -> None:
    answer = _stdlib_answer(stdlib_port, method, _concrete(template))
    _check(method, template, answer, set(_OPEN))


@pytest.mark.parametrize(("method", "template"), _CASES, ids=[f"{m} {p}" for m, p in _CASES])
def test_app_route_without_credentials(app_client: TestClient, method: str, template: str) -> None:
    answer = _app_answer(app_client, method, _concrete(template))
    _check(method, template, answer, set(_OPEN))


def test_open_table_names_only_registry_routes() -> None:
    # A stale entry (a route renamed or removed) would otherwise sit in the table unchecked.
    assert set(_OPEN) <= set(_CASES)


def test_stdlib_paths_outside_the_registry(stdlib_port: int) -> None:
    for name in srv.handler._JS_MODULES:
        assert _stdlib_answer(stdlib_port, "GET", f"/{name}")[0] == 200, name
    # A path no route claims still meets the gate first, whatever the method's dispatch does next.
    for method in sorted({m for m, _ in _CASES}):
        assert _stdlib_answer(stdlib_port, method, "/api/no-such-route") == _GATE_REFUSAL, method


def test_app_registers_no_ungated_route_outside_the_registry(app_client: TestClient) -> None:
    # The FastAPI app also registers routes by hand, beside the ones it generates from the
    # registry. Sweeping what it actually serves catches one added there and nowhere else.
    routes = app_client.app.routes  # type: ignore[attr-defined]
    # A websocket or a mount never passes the HTTP middleware that holds the gate, and the loop
    # below cannot sweep one, so adding either has to extend this test first.
    assert all(isinstance(r, StarletteRoute) for r in routes), routes
    registered = {
        (method, route.path) for route in routes for method in (route.methods or set()) - {"HEAD"}
    }
    assert set(_OPEN_APP_ONLY) <= registered
    assert not set(_OPEN_APP_ONLY) & set(_CASES)
    open_routes = set(_OPEN) | set(_OPEN_APP_ONLY)
    for method, template in sorted(registered):
        _check(method, template, _app_answer(app_client, method, _concrete(template)), open_routes)


# --- signed-in sessions on the worker routes ---------------------------------------------------

_WORKER_CASES = [
    (method, template)
    for method, template in _CASES
    if template.startswith("/api/worker/") or template.endswith("/upload-urls")
]
_SESSION_KINDS = ("viewer", "editor", "admin", "machine")
_FORBIDDEN = (403, {"error": "forbidden"})


class _StubOAuth:
    def authorize_url(self, state: str) -> str:
        return ""

    def fetch_identity(self, code: str) -> Identity | None:
        return None


def _oauth_state(tmp_path: Path) -> tuple[srv.ServeState, dict[str, str]]:
    """An OAuth deployment with a database, and a session id for each kind of signed-in caller."""
    # A file, not `:memory:`: the server's threads each need a connection to the same database.
    engine = create_engine(f"sqlite:///{tmp_path / 'serve.db'}")
    Base.metadata.create_all(engine)
    repo = SqlRepository(engine)
    repo.ensure_org("acme", slug="acme", name="acme")
    (tmp_path / "runs").mkdir()
    state = srv.ServeState(
        runs_dir=tmp_path / "runs",
        root=tmp_path,
        cwd=tmp_path,
        auth=SessionManager(token="s3cret", oauth=_StubOAuth()),
        repository=repo,
        executor=DbQueueExecutor(repo),
    )
    sessions = {}
    for role in ("viewer", "editor", "admin"):
        repo.upsert_user(role, org_id="acme", github_login=role, email=f"{role}@x", role=role)
        sessions[role] = state.auth.issue_session(identity=role)
    sessions["machine"] = state.auth.issue_session("repo:acme/app", org="acme", kind=MACHINE)
    return state, sessions


@pytest.fixture(scope="module")
def oauth_stdlib(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[int, dict[str, str]]]:
    state, sessions = _oauth_state(tmp_path_factory.mktemp("oauth-stdlib"))
    server, port = _serve(state)
    try:
        yield port, sessions
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture(scope="module")
def oauth_app(tmp_path_factory: pytest.TempPathFactory) -> tuple[TestClient, dict[str, str]]:
    state, sessions = _oauth_state(tmp_path_factory.mktemp("oauth-asgi"))
    return TestClient(make_app(state), follow_redirects=False), sessions


def _headers(credential: str) -> dict[str, str]:
    if credential == "bearer":
        return {"Authorization": "Bearer s3cret"}
    return {"Cookie": f"bajutsu_session={credential}"}


@pytest.mark.parametrize("kind", _SESSION_KINDS)
@pytest.mark.parametrize(("method", "template"), _WORKER_CASES)
def test_stdlib_worker_route_refuses_a_session(
    oauth_stdlib: tuple[int, dict[str, str]], method: str, template: str, kind: str
) -> None:
    port, sessions = oauth_stdlib
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request(method, _concrete(template), headers=_headers(sessions[kind]))
        resp = conn.getresponse()
        assert (resp.status, _payload(resp.read())) == _FORBIDDEN
    finally:
        conn.close()


@pytest.mark.parametrize("kind", _SESSION_KINDS)
@pytest.mark.parametrize(("method", "template"), _WORKER_CASES)
def test_app_worker_route_refuses_a_session(
    oauth_app: tuple[TestClient, dict[str, str]], method: str, template: str, kind: str
) -> None:
    client, sessions = oauth_app
    resp = client.request(method, _concrete(template), headers=_headers(sessions[kind]))
    assert (resp.status_code, _payload(resp.content)) == _FORBIDDEN


@pytest.mark.parametrize(("method", "template"), _WORKER_CASES)
def test_worker_route_admits_the_shared_token(
    oauth_stdlib: tuple[int, dict[str, str]],
    oauth_app: tuple[TestClient, dict[str, str]],
    method: str,
    template: str,
) -> None:
    # The other half of the sweep above: the gate refuses the session, not the route.
    port, _ = oauth_stdlib
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request(method, _concrete(template), headers=_headers("bearer"))
        stdlib_status = conn.getresponse().status
    finally:
        conn.close()
    client, _ = oauth_app
    app_status = client.request(method, _concrete(template), headers=_headers("bearer")).status_code
    assert stdlib_status not in (401, 403)
    assert app_status not in (401, 403)


def test_the_worker_sweep_covers_the_worker_routes() -> None:
    assert ("POST", "/api/worker/lease") in _WORKER_CASES
    assert ("POST", "/api/worker/result") in _WORKER_CASES
    assert ("POST", "/api/runs/{run_id}/upload-urls") in _WORKER_CASES


@pytest.mark.parametrize("suffix", ["%3F", "%23"])
def test_app_judges_the_path_the_router_matches(
    oauth_app: tuple[TestClient, dict[str, str]], suffix: str
) -> None:
    # The run id decodes to one holding `?` or `#`; the gate must still see the upload route.
    client, sessions = oauth_app
    resp = client.post(f"/api/runs/x{suffix}/upload-urls", headers=_headers(sessions["viewer"]))
    assert (resp.status_code, _payload(resp.content)) == _FORBIDDEN


# --- a session that ends while its request is in flight ----------------------------------------


class _RevokedAfterFirstRead(InMemorySessionStore):
    """Signs each session out as soon as the gate has read it, standing in for a logout that lands
    while the request body is still arriving."""

    def principal(self, sid: str) -> Principal | None:
        principal = super().principal(sid)
        self.revoke_identities([principal.identity] if principal and principal.identity else [])
        return principal


@pytest.mark.parametrize("backend", ["stdlib", "asgi"])
def test_a_session_signed_out_mid_request_is_not_taken_for_a_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str
) -> None:
    seen: list[bool] = []

    def lease(*_args: Any, relay_secrets: bool, **_kwargs: Any) -> tuple[Any, int]:
        seen.append(relay_secrets)
        return {}, 200

    monkeypatch.setattr("bajutsu.serve.operations.worker_lease", lease)
    state = _state(tmp_path)
    state.auth.sessions = _RevokedAfterFirstRead()
    headers = _headers(state.auth.issue_session("alice"))
    if backend == "stdlib":
        server, port = _serve(state)
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            conn.request("POST", "/api/worker/lease", headers=headers)
            status = conn.getresponse().status
            conn.close()
        finally:
            server.shutdown()
            server.server_close()
    else:
        status = TestClient(make_app(state)).post("/api/worker/lease", headers=headers).status_code
    assert (status, seen) == (200, [False])


@pytest.mark.parametrize("token", ["s3cret", None], ids=["token", "open"])
def test_a_worker_is_relayed_the_secrets_without_oauth(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, token: str | None
) -> None:
    seen: list[bool] = []

    def lease(*_args: Any, relay_secrets: bool, **_kwargs: Any) -> tuple[Any, int]:
        seen.append(relay_secrets)
        return {}, 200

    monkeypatch.setattr("bajutsu.serve.operations.worker_lease", lease)
    state = _state(tmp_path)
    state.auth.token = token
    headers = _headers("bearer") if token else {}
    server, port = _serve(state)
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request("POST", "/api/worker/lease", headers=headers)
        assert conn.getresponse().status == 200
        conn.close()
    finally:
        server.shutdown()
        server.server_close()
    app = TestClient(make_app(state), base_url="http://127.0.0.1")
    assert app.post("/api/worker/lease", headers=headers).status_code == 200
    assert seen == [True, True]


# --- OAuth with no shared token ----------------------------------------------------------------


@pytest.fixture(scope="module")
def tokenless_stdlib(
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[tuple[int, dict[str, str]]]:
    state, sessions = _oauth_state(tmp_path_factory.mktemp("tokenless-stdlib"))
    state.auth.token = None
    server, port = _serve(state)
    try:
        yield port, sessions
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture(scope="module")
def tokenless_app(tmp_path_factory: pytest.TempPathFactory) -> tuple[TestClient, dict[str, str]]:
    state, sessions = _oauth_state(tmp_path_factory.mktemp("tokenless-asgi"))
    state.auth.token = None
    return TestClient(make_app(state), follow_redirects=False), sessions


@pytest.mark.parametrize(("method", "template"), _CASES, ids=[f"{m} {p}" for m, p in _CASES])
def test_oauth_without_a_token_still_gates_every_route(
    tokenless_stdlib: tuple[int, dict[str, str]],
    tokenless_app: tuple[TestClient, dict[str, str]],
    method: str,
    template: str,
) -> None:
    port, _ = tokenless_stdlib
    client, _ = tokenless_app
    path = _concrete(template)
    _check(method, template, _stdlib_answer(port, method, path), set(_OPEN))
    _check(method, template, _app_answer(client, method, path), set(_OPEN))


@pytest.mark.parametrize(("method", "template"), _WORKER_CASES)
def test_oauth_without_a_token_admits_no_worker(
    tokenless_app: tuple[TestClient, dict[str, str]], method: str, template: str
) -> None:
    client, sessions = tokenless_app
    path = _concrete(template)
    for headers, refusal in (
        ({}, _GATE_REFUSAL),
        ({"Authorization": "Bearer "}, _GATE_REFUSAL),
        (_headers("bearer"), _GATE_REFUSAL),
        (_headers(sessions["admin"]), _FORBIDDEN),
    ):
        resp = client.request(method, path, headers=headers)
        assert (resp.status_code, _payload(resp.content)) == refusal


@pytest.mark.parametrize("backend", ["stdlib", "asgi"])
def test_oauth_without_a_token_applies_roles(
    tokenless_stdlib: tuple[int, dict[str, str]],
    tokenless_app: tuple[TestClient, dict[str, str]],
    backend: str,
) -> None:
    port, stdlib_sessions = tokenless_stdlib
    client, app_sessions = tokenless_app

    def status(method: str, path: str, role: str) -> int:
        if backend == "asgi":
            return client.request(method, path, headers=_headers(app_sessions[role])).status_code
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            conn.request(method, path, headers=_headers(stdlib_sessions[role]))
            return conn.getresponse().status
        finally:
            conn.close()

    assert status("POST", "/api/config", "viewer") == 403
    assert status("GET", "/api/runs", "viewer") == 200
    assert status("GET", "/api/workers", "viewer") == 403


def test_session_manager_is_gated_by_a_token_or_oauth() -> None:
    assert not SessionManager().gated
    assert SessionManager(token="s3cret").gated
    assert SessionManager(oauth=_StubOAuth()).gated


@pytest.mark.parametrize("backend", ["stdlib", "asgi"])
def test_oauth_refuses_a_session_left_from_the_token_login(tmp_path: Path, backend: str) -> None:
    state, _ = _oauth_state(tmp_path)
    headers = _headers(state.auth.issue_session())
    if backend == "asgi":
        resp = TestClient(make_app(state)).get("/api/workers", headers=headers)
        assert (resp.status_code, _payload(resp.content)) == _GATE_REFUSAL
        return
    server, port = _serve(state)
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request("GET", "/api/workers", headers=headers)
        answer = conn.getresponse()
        assert (answer.status, _payload(answer.read())) == _GATE_REFUSAL
        conn.close()
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("backend", ["stdlib", "asgi"])
def test_an_api_key_is_refused_a_worker_route_even_if_listed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str
) -> None:
    # A worker route added to the key allowlist must still take the shared token only.
    key = Principal(identity="api-key:k1", org="acme", kind="api-key", role="admin")
    monkeypatch.setattr("bajutsu.serve.api_keys.admit", lambda *_a, **_k: key)
    state, _ = _oauth_state(tmp_path)
    headers = {"Authorization": "Bearer bajutsu_k1_secret"}
    if backend == "asgi":
        monkeypatch.setattr("bajutsu.serve.api_keys.bearer_key", lambda _header: "k1")
        resp = TestClient(make_app(state)).post("/api/worker/lease", headers=headers)
        assert (resp.status_code, _payload(resp.content)) == _FORBIDDEN
        return
    server, port = _serve(state)
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request("POST", "/api/worker/lease", headers=headers)
        answer = conn.getresponse()
        assert (answer.status, _payload(answer.read())) == _FORBIDDEN
        conn.close()
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/config/content"),
        ("POST", "/api/run"),
        ("POST", "/api/config"),
        ("POST", "/api/runs/x/upload-urls"),
        ("DELETE", "/api/runs/x"),
    ],
)
def test_app_refuses_a_path_ending_in_a_line_break(
    oauth_app: tuple[TestClient, dict[str, str]], method: str, path: str
) -> None:
    # The router would match such a path to the route without the line break, which the gate's
    # exact comparisons do not.
    client, sessions = oauth_app
    resp = client.request(method, f"{path}%0A", headers=_headers(sessions["viewer"]))
    assert (resp.status_code, _payload(resp.content)) == (404, {"error": "not found"})
