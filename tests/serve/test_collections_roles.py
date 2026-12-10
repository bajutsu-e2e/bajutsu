"""BE-0574: who may read and write evidence collections, and the org boundary, on both transports."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from _shared import _serve
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from bajutsu.serve.server.app import make_app
from bajutsu.serve.server.collection_store import DbCollectionStore
from bajutsu.serve.server.db import SqlRepository
from bajutsu.serve.server.models import Base
from bajutsu.serve.state import ServeState, SessionManager, StoreBundle

Call = Callable[..., tuple[int, Any]]
_LOGINS = (("erin", "editor", "acme"), ("victor", "viewer", "acme"), ("gus", "editor", "globex"))


class _OAuth:
    def authorize_url(self, state: str) -> str:
        return ""

    def fetch_identity(self, code: str) -> None:
        return None


def _state(tmp_path: Path) -> ServeState:
    config = tmp_path / "bajutsu.config.yaml"
    config.write_text("targets: {}\n", encoding="utf-8")
    engine = create_engine(f"sqlite:///{tmp_path / 'serve.db'}")
    Base.metadata.create_all(engine)
    repository = SqlRepository(engine)
    for org in ("default", "acme", "globex"):
        repository.ensure_org(org, slug=org, name=org)
    for login, role, org in _LOGINS:
        repository.upsert_user(login, org_id=org, github_login=login, email=f"{login}@x", role=role)
    state = ServeState(
        runs_dir=tmp_path / "runs",
        config=config,
        root=tmp_path,
        cwd=tmp_path,
        repository=repository,
        auth=SessionManager(token="s3cret", oauth=_OAuth()),
    )

    # What a hosted start wires per org: each bundle's collections are that org's own table rows.
    def bundle(org: str) -> StoreBundle:
        return StoreBundle(
            state.artifacts,
            state.scenarios,
            state.baselines,
            state.secrets,
            collections=DbCollectionStore(engine, org),
        )

    state.org_stores = bundle
    return state


@pytest.fixture(params=["stdlib", "fastapi"])
def served(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[tuple[ServeState, Call]]:
    import json
    import urllib.error
    import urllib.request

    state = _state(tmp_path)
    if request.param == "fastapi":
        client = TestClient(make_app(state))

        def fastapi_call(
            method: str, path: str, login: str, body: dict[str, Any] | None = None
        ) -> Any:
            cookie = {"Cookie": f"bajutsu_session={state.auth.issue_session(login)}"}
            r = client.request(method, path, json=body, headers=cookie)
            return r.status_code, r.json()

        yield state, fastapi_call
        return
    server, port = _serve(state)

    def stdlib_call(method: str, path: str, login: str, body: dict[str, Any] | None = None) -> Any:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}{path}",
            data=json.dumps(body).encode() if body is not None else None,
            method=method,
            headers={"Cookie": f"bajutsu_session={state.auth.issue_session(login)}"},
        )
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    try:
        yield state, stdlib_call
    finally:
        server.shutdown()


def test_a_viewer_reads_but_cannot_write(served: tuple[ServeState, Call]) -> None:
    _, call = served
    assert call("POST", "/api/collections", "erin", {"slug": "rel"})[0] == 200

    assert call("GET", "/api/collections", "victor")[0] == 200
    assert call("GET", "/api/collections/rel", "victor")[0] == 200
    assert call("POST", "/api/collections", "victor", {"slug": "x"})[0] == 403
    assert call("PATCH", "/api/collections/rel", "victor", {"note": "n"})[0] == 403
    assert call("POST", "/api/collections/rel/members", "victor", {"members": []})[0] == 403
    assert call("DELETE", "/api/collections/rel", "victor")[0] == 403
    assert call("PATCH", "/api/collections/rel", "erin", {"note": "n"})[0] == 200


def test_another_orgs_collection_reads_as_absent(served: tuple[ServeState, Call]) -> None:
    _, call = served
    call("POST", "/api/collections", "erin", {"slug": "rel"})

    assert call("GET", "/api/collections", "gus")[1] == {"collections": []}
    assert call("GET", "/api/collections/rel", "gus")[0] == 404
    assert call("DELETE", "/api/collections/rel", "gus")[0] == 404
    assert call("POST", "/api/collections", "gus", {"slug": "rel"})[0] == 200  # slugs are per org
