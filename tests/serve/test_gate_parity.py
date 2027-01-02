"""Both serve backends answer one request with one status, through `gate.decide`.

Each row is sent unchanged to the stdlib handler and to the FastAPI app. `_SAME` holds the rows
both answer alike. `_DIFFERENT` pins where the transports differ today, so a change to either side
of a row shows up here and is made on purpose.
"""

from __future__ import annotations

import http.client
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from _shared import _serve
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from bajutsu import serve as srv
from bajutsu.serve import gate
from bajutsu.serve import operations as ops
from bajutsu.serve.server.app import make_app
from bajutsu.serve.server.db import SqlRepository
from bajutsu.serve.server.db_executor import DbQueueExecutor
from bajutsu.serve.server.models import Base
from bajutsu.serve.server.oauth import Identity
from bajutsu.serve.sessions import MACHINE
from bajutsu.serve.state import SessionManager

_HUGE = str(10**15)
_EVIL = "http://evil.example"


@dataclass(frozen=True)
class _Row:
    name: str
    # The deployment: "open" (no credential configured), "token", or "oauth" (with a database).
    deployment: str
    method: str
    path: str
    # "bearer", a session kind, "key", or "bad-key"; None sends no credential.
    credential: str | None = None
    headers: dict[str, str] = field(default_factory=dict)


_SAME: list[tuple[_Row, int]] = [
    (_Row("open-read", "open", "GET", "/api/version"), 200),
    (_Row("open-cross-origin", "open", "POST", "/api/run", headers={"Origin": _EVIL}), 403),
    (_Row("open-rebound-host", "open", "GET", "/api/version", headers={"Host": "evil"}), 403),
    (_Row("no-credential", "token", "GET", "/api/version"), 401),
    (_Row("bearer", "token", "GET", "/api/version", "bearer"), 200),
    (_Row("session", "token", "GET", "/api/version", "token-session"), 200),
    (_Row("open-route", "token", "GET", "/"), 200),
    (_Row("rebound-host", "token", "GET", "/", headers={"Host": "evil"}), 403),
    (_Row("write-no-credential", "token", "POST", "/api/run"), 401),
    (_Row("cross-origin", "token", "POST", "/api/run", "bearer", {"Origin": _EVIL}), 403),
    (_Row("cross-origin-open", "token", "POST", "/api/login", headers={"Origin": _EVIL}), 403),
    (
        _Row("cross-origin-delete", "token", "DELETE", "/api/runs/x", "bearer", {"Origin": _EVIL}),
        403,
    ),
    (_Row("big-json", "token", "POST", "/api/run", "bearer", {"Content-Length": _HUGE}), 413),
    (
        _Row("big-no-credential", "token", "POST", "/api/run", headers={"Content-Length": _HUGE}),
        401,
    ),
    (_Row("empty-upload", "token", "POST", "/api/upload", "bearer"), 400),
    (_Row("big-upload", "token", "POST", "/api/upload", "bearer", {"Content-Length": _HUGE}), 413),
    (_Row("cross-origin-upload", "token", "POST", "/api/upload", "bearer", {"Origin": _EVIL}), 403),
    (_Row("upload-no-credential", "token", "POST", "/api/upload"), 401),
    (_Row("bearer-off-worker", "oauth", "GET", "/api/version", "bearer"), 401),
    (_Row("bearer-worker", "oauth", "POST", "/api/worker/lease", "bearer"), 400),
    (_Row("session-on-worker", "oauth", "POST", "/api/worker/lease", "admin"), 403),
    (_Row("role-too-low", "oauth", "GET", "/api/orgs", "viewer"), 403),
    (_Row("role-enough", "oauth", "GET", "/api/orgs", "admin"), 200),
    (_Row("machine-allowed", "oauth", "GET", "/api/runs", "machine"), 200),
    (_Row("machine-off-list", "oauth", "GET", "/api/version", "machine"), 403),
    (_Row("key-allowed", "oauth", "POST", "/api/runs/import", "key"), 400),
    (_Row("key-off-list", "oauth", "GET", "/api/version", "key"), 403),
    (_Row("key-bad-secret", "oauth", "POST", "/api/runs/import", "bad-key"), 401),
]

# (row, stdlib status, FastAPI status)
_DIFFERENT: list[tuple[_Row, int, int]] = [
    # The stdlib handler checks `Origin` after the credential and the body size; the app, before.
    (
        _Row("anonymous-cross-origin", "token", "POST", "/api/run", headers={"Origin": _EVIL}),
        401,
        403,
    ),
    (
        _Row(
            "big-cross-origin",
            "token",
            "POST",
            "/api/run",
            "bearer",
            {"Origin": _EVIL, "Content-Length": _HUGE},
        ),
        413,
        403,
    ),
    # Only the stdlib handler parses `Content-Length` itself; the app leaves it to its ASGI server.
    (_Row("bad-length", "open", "GET", "/api/version", headers={"Content-Length": "x"}), 400, 200),
    # Only the stdlib handler bounds a DELETE body.
    (
        _Row("big-delete", "open", "DELETE", "/api/runs/x", headers={"Content-Length": _HUGE}),
        413,
        404,
    ),
    # The stdlib handler matches the raw request path; the app's router matches the decoded one.
    (_Row("encoded-path", "open", "GET", "/api/versio%6E"), 404, 200),
    (_Row("encoded-line-break", "token", "GET", "/api/version%0A"), 401, 404),
]


class _StubOAuth:
    def authorize_url(self, state: str) -> str:
        return ""

    def fetch_identity(self, code: str) -> Identity | None:
        return None


def _state(root: Path, deployment: str) -> tuple[srv.ServeState, dict[str, dict[str, str]]]:
    """A state for *deployment* and the headers that present each of its credentials."""
    (root / "runs").mkdir()
    credentials = {"bearer": {"Authorization": "Bearer s3cret"}}
    repository = None
    if deployment == "oauth":
        # A file, not `:memory:`: both backends answer on other threads.
        engine = create_engine(f"sqlite:///{root / 'serve.db'}")
        Base.metadata.create_all(engine)
        repository = SqlRepository(engine)
        repository.ensure_org("acme", slug="acme", name="acme")
    state = srv.ServeState(
        runs_dir=root / "runs",
        root=root,
        cwd=root,
        repository=repository,
        auth=SessionManager(
            token=None if deployment == "open" else "s3cret",
            oauth=_StubOAuth() if deployment == "oauth" else None,
        ),
    )
    if repository is not None:
        state.executor = DbQueueExecutor(repository)
    if deployment == "token":
        sid = state.auth.issue_session()
        credentials["token-session"] = {"Cookie": f"bajutsu_session={sid}"}
    if repository is not None:
        for role in ("viewer", "admin"):
            repository.upsert_user(
                role, org_id="acme", github_login=role, email=f"{role}@x", role=role
            )
            sid = state.auth.issue_session(identity=role)
            credentials[role] = {"Cookie": f"bajutsu_session={sid}"}
        sid = state.auth.issue_session("repo:acme/app", org="acme", kind=MACHINE)
        credentials["machine"] = {"Cookie": f"bajutsu_session={sid}"}
        payload, status = ops.create_api_key(
            state, "acme", {"name": "ci", "role": "editor"}, actor="admin"
        )
        assert status == 200, payload
        credentials["key"] = {"Authorization": f"Bearer {payload['key']}"}
        credentials["bad-key"] = {"Authorization": f"Bearer {payload['key']}x"}
    return state, credentials


def _headers(row: _Row, credentials: dict[str, dict[str, str]]) -> dict[str, str]:
    credential = credentials[row.credential] if row.credential is not None else {}
    return {"Host": "127.0.0.1", **credential, **row.headers}


@pytest.fixture
def answer(tmp_path: Path) -> Iterator[object]:
    servers = []

    def send(row: _Row, backend: str) -> int:
        root = tmp_path / backend
        root.mkdir()
        state, credentials = _state(root, row.deployment)
        if backend == "app":
            state.allowed_hosts = gate.allowed_hosts("127.0.0.1")
            client = TestClient(make_app(state), follow_redirects=False)
            return client.request(
                row.method, row.path, headers=_headers(row, credentials)
            ).status_code
        server, port = _serve(state)
        servers.append(server)
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            conn.request(row.method, row.path, headers=_headers(row, credentials))
            return conn.getresponse().status
        finally:
            conn.close()

    yield send
    for server in servers:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize(("row", "status"), _SAME, ids=[row.name for row, _ in _SAME])
def test_both_backends_answer_alike(answer, row: _Row, status: int) -> None:  # type: ignore[no-untyped-def]
    assert (answer(row, "stdlib"), answer(row, "app")) == (status, status)


@pytest.mark.parametrize(
    ("row", "stdlib", "app"), _DIFFERENT, ids=[row.name for row, _, _ in _DIFFERENT]
)
def test_the_known_differences_hold(answer, row: _Row, stdlib: int, app: int) -> None:  # type: ignore[no-untyped-def]
    assert (answer(row, "stdlib"), answer(row, "app")) == (stdlib, app)
