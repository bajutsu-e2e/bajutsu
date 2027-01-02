"""A serve state with seeded orgs and users, and a caller that runs against both serve backends."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from _run_import import minimal_files, zip_files
from _shared import _serve
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from bajutsu.serve import operations as ops
from bajutsu.serve.server.db import SqlRepository
from bajutsu.serve.server.models import AuditLog, Base
from bajutsu.serve.server.oauth import Identity
from bajutsu.serve.state import ServeState, SessionManager

SHARED_TOKEN = "s3cret"


class StubOAuth:
    """A non-None `oauth`, which narrows the shared token to worker routes (BE-0313)."""

    def authorize_url(self, state: str) -> str:
        return ""

    def fetch_identity(self, code: str) -> Identity | None:
        return None


@dataclass(frozen=True)
class Reply:
    status: int
    body: Any


Call = Callable[..., Reply]


def api_state(
    tmp_path: Path, *, database: bool = True, token: str = SHARED_TOKEN, oauth: bool = True
) -> ServeState:
    config = tmp_path / "bajutsu.config.yaml"
    config.write_text("targets: {}\n", encoding="utf-8")
    repository: SqlRepository | None = None
    if database:
        # A file, not `:memory:`: both backends answer on another thread.
        engine = create_engine(f"sqlite:///{tmp_path / 'serve.db'}")
        Base.metadata.create_all(engine)
        repository = SqlRepository(engine)
        for org in ("default", "acme", "globex"):
            repository.ensure_org(org, slug=org, name=org)
        for login, role in (("alice", "admin"), ("erin", "editor"), ("victor", "viewer")):
            repository.upsert_user(
                login, org_id="acme", github_login=login, email=f"{login}@x", role=role
            )
    return ServeState(
        runs_dir=tmp_path / "runs",
        config=config,
        root=tmp_path,
        cwd=tmp_path,
        repository=repository,
        auth=SessionManager(token=token, oauth=StubOAuth() if oauth else None),
    )


@pytest.fixture(params=["stdlib", "fastapi"])
def backend(request: pytest.FixtureRequest) -> Iterator[Callable[[ServeState], Call]]:
    """A factory turning a state into one `call(method, path, ...)` against the chosen backend."""
    cleanups: list[Callable[[], None]] = []

    def headers_for(
        bearer: str | None, session: str | None, *, raw: bool = False
    ) -> dict[str, str]:
        headers = {"Content-Type": "application/zip"} if raw else {}
        if bearer is not None:
            headers["Authorization"] = f"Bearer {bearer}"
        if session is not None:
            headers["Cookie"] = f"bajutsu_session={session}"
        return headers

    def stdlib(state: ServeState) -> Call:
        server, port = _serve(state)
        cleanups.extend([server.server_close, server.shutdown])

        def call(
            method: str,
            path: str,
            *,
            bearer: str | None = None,
            session: str | None = None,
            body: dict[str, Any] | None = None,
            raw: bytes | None = None,
        ) -> Reply:
            data = (
                raw if raw is not None else json.dumps(body).encode() if body is not None else None
            )
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}{path}",
                data=data,
                headers=headers_for(bearer, session, raw=raw is not None),
                method=method,
            )
            try:
                with urllib.request.urlopen(req) as response:
                    return Reply(response.status, json.loads(response.read() or b"{}"))
            except urllib.error.HTTPError as e:
                return Reply(e.code, json.loads(e.read() or b"{}"))

        return call

    def fastapi(state: ServeState) -> Call:
        from fastapi.testclient import TestClient

        from bajutsu.serve.server.app import make_app

        client = TestClient(make_app(state))

        def call(
            method: str,
            path: str,
            *,
            bearer: str | None = None,
            session: str | None = None,
            body: dict[str, Any] | None = None,
            raw: bytes | None = None,
        ) -> Reply:
            headers = headers_for(bearer, session, raw=raw is not None)
            if raw is not None:
                response = client.request(method, path, content=raw, headers=headers)
            else:
                response = client.request(method, path, json=body, headers=headers)
            return Reply(response.status_code, response.json() if response.content else {})

        return call

    yield stdlib if request.param == "stdlib" else fastapi
    # Reversed, so a server is shut down before it is closed.
    for cleanup in reversed(cleanups):
        cleanup()


def issue_key(state: ServeState, org: str = "acme", role: str = "editor") -> tuple[str, str]:
    """A fresh key for *org*: `(identifier, bearer value)`."""
    payload, status = ops.create_api_key(
        state, org, {"name": "laptop", "role": role}, actor="alice"
    )
    assert status == 200, payload
    return payload["id"], payload["key"]


def sql_repository(state: ServeState) -> SqlRepository:
    assert isinstance(state.repository, SqlRepository)
    return state.repository


def audit_rows(state: ServeState) -> list[AuditLog]:
    with Session(sql_repository(state)._engine) as session:
        return list(session.scalars(select(AuditLog).order_by(AuditLog.at, AuditLog.id)))


def run_zip(tmp_path: Path) -> bytes:
    return zip_files(tmp_path / "run.zip", minimal_files()).read_bytes()
