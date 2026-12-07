"""BE-0558: `GET /api/workers`, its admin gate, and the `workers` capability, on both backends."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest
from _shared import _serve, queue_repository

from bajutsu import serve as srv
from bajutsu.serve import operations as ops
from bajutsu.serve.authz import required_role
from bajutsu.serve.gate import _is_worker_route
from bajutsu.serve.operations.config import WORKERS_ADMIN_ONLY_REASON, serve_capabilities
from bajutsu.serve.operations.workers import NO_WORKER_QUEUE_ERROR
from bajutsu.serve.server import app as app_mod
from bajutsu.serve.state import SessionManager


def _get(state: srv.ServeState, backend: str, role_session: str) -> tuple[int, Any]:
    headers = {"Cookie": f"bajutsu_session={role_session}"}
    if backend == "fastapi":
        from fastapi.testclient import TestClient

        client = TestClient(app_mod.make_app(state), base_url="http://127.0.0.1")
        response = client.get("/api/workers", headers=headers)
        return response.status_code, response.json()
    server, port = _serve(state)
    try:
        request = urllib.request.Request(f"http://127.0.0.1:{port}/api/workers", headers=headers)
        try:
            with urllib.request.urlopen(request) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())
    finally:
        server.shutdown()
        server.server_close()


def _signed_in(tmp_path: Path, role: str) -> tuple[srv.ServeState, str]:
    repo = queue_repository()
    repo.ensure_org("default", slug="default", name="Default")
    repo.upsert_user("u", org_id="default", github_login="u", email="u@x", role=role)
    state = srv.ServeState(
        runs_dir=tmp_path / "runs",
        cwd=tmp_path,
        repository=repo,
        auth=SessionManager(token="s3cret"),
    )
    return state, state.auth.issue_session(identity="u")


@pytest.mark.parametrize("backend", ["stdlib", "fastapi"])
def test_an_admin_lists_the_live_workers_sorted_by_id(tmp_path: Path, backend: str) -> None:
    state, sid = _signed_in(tmp_path, "admin")
    assert state.repository is not None
    state.repository.register_worker("zulu", ["platform:android"])
    state.repository.register_worker("alpha", ["platform:ios", "machine:3f2a"])
    status, body = _get(state, backend, sid)
    assert status == 200
    assert [w["id"] for w in body["workers"]] == ["alpha", "zulu"]
    alpha = body["workers"][0]
    assert alpha["capabilities"] == ["platform:ios", "machine:3f2a"]
    assert alpha["leasedJobs"] == []
    assert alpha["lastSeenSecondsAgo"] >= 0
    assert body["leaseTimeoutSeconds"] == state.repository.lease_timeout_seconds


@pytest.mark.parametrize("backend", ["stdlib", "fastapi"])
@pytest.mark.parametrize("role", ["editor", "viewer"])
def test_a_non_admin_is_refused(tmp_path: Path, backend: str, role: str) -> None:
    state, sid = _signed_in(tmp_path, role)
    status, body = _get(state, backend, sid)
    assert status == 403
    assert "workers" not in body


def test_a_server_without_a_queue_refuses_the_list(tmp_path: Path) -> None:
    state = srv.ServeState(runs_dir=tmp_path / "runs", cwd=tmp_path)
    assert ops.list_workers_view(state) == ({"error": NO_WORKER_QUEUE_ERROR}, 400)
    assert serve_capabilities(state)["workers"] == {
        "available": False,
        "reason": NO_WORKER_QUEUE_ERROR,
    }


@pytest.mark.parametrize(
    ("role", "expected"),
    [
        ("admin", {"available": True, "reason": None}),
        ("editor", {"available": False, "reason": WORKERS_ADMIN_ONLY_REASON}),
        ("viewer", {"available": False, "reason": WORKERS_ADMIN_ONLY_REASON}),
    ],
)
def test_the_capability_follows_the_role_gate(
    tmp_path: Path, role: str, expected: dict[str, Any]
) -> None:
    state, _ = _signed_in(tmp_path, role)
    assert serve_capabilities(state, "u")["workers"] == expected


def test_the_list_is_admin_only_and_outside_the_worker_token_routes() -> None:
    assert required_role("GET", "/api/workers") == "admin"
    assert not _is_worker_route("/api/workers")
