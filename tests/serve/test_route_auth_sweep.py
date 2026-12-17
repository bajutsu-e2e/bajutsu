"""Every serve route answers a request with no credentials the same way on both backends.

With a token configured, a request carrying no credential gets the gate's 401 on every route of
the shared registry, on the stdlib handler and on the FastAPI app, except the routes named in
`_OPEN`. The sampled checks in `test_http_auth.py` and `test_server_app.py` cover a few endpoints;
this sweep covers the whole table, including the streaming and `off_loop` routes each backend
dispatches ahead of its uniform path. A route added to the registry is swept on its own, and one
meant to be reachable before login has to be added to `_OPEN` deliberately.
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
from starlette.routing import Route as StarletteRoute

from bajutsu import serve as srv
from bajutsu.serve import gate
from bajutsu.serve.routes import ROUTES
from bajutsu.serve.server.app import make_app
from bajutsu.serve.server.file_object_store import FileObjectStore, UrlSigner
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
