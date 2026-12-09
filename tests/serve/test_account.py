"""The Account page's read route, `GET /api/account` (BE-0571): who the caller is, which org the
request acts as, and the role the request gate enforces — per caller kind, on both transports."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from _shared import _serve
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine

from bajutsu import serve as srv
from bajutsu.serve import gate
from bajutsu.serve import operations as ops
from bajutsu.serve.server.app import make_app
from bajutsu.serve.server.db import SqlRepository
from bajutsu.serve.server.models import Base
from bajutsu.serve.sessions import MACHINE
from bajutsu.serve.state import ServeState, SessionManager


def _db_state(
    serve_engine: Callable[..., Engine], tmp_path: Path, *, token: str | None = "t"
) -> ServeState:
    return _state_on(serve_engine(), tmp_path, token=token)


def _state_on(engine: Engine, tmp_path: Path, *, token: str | None = "t") -> ServeState:
    Base.metadata.create_all(engine)
    repo = SqlRepository(engine)
    for org in ("default", "acme"):
        repo.ensure_org(org, slug=org, name=org)
    repo.upsert_user("v", org_id="default", github_login="v", email="v@x", role="viewer")
    repo.upsert_user("e", org_id="acme", github_login="e", email="e@x", role="editor")
    repo.upsert_user("a", org_id="acme", github_login="a", email="a@x", role="admin")
    return ServeState(runs_dir=tmp_path, repository=repo, auth=SessionManager(token=token))


def test_a_signed_in_login_reports_its_own_org_and_stored_role(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state = _db_state(serve_engine, tmp_path)
    expected = {"v": ("default", "viewer"), "e": ("acme", "editor"), "a": ("acme", "admin")}
    for login, (org, role) in expected.items():
        payload, status = ops.account_info(state, actor=login)
        assert status == 200
        assert payload == {
            "actor": login,
            "kind": "github",
            "org": org,
            "role": role,
            "roleGated": True,
        }


def test_a_login_with_no_user_row_reads_as_viewer_like_the_gate(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    payload, _ = ops.account_info(_db_state(serve_engine, tmp_path), actor="ghost")
    assert (payload["role"], payload["roleGated"]) == ("viewer", True)


def test_a_login_without_a_database_is_not_role_gated(tmp_path: Path) -> None:
    state = ServeState(runs_dir=tmp_path, auth=SessionManager(token="t"))
    payload, _ = ops.account_info(state, actor="alice")
    assert payload["kind"] == "github"
    assert (payload["role"], payload["roleGated"]) == (None, False)


def test_a_shared_token_session_has_no_login_and_no_role(tmp_path: Path) -> None:
    payload, _ = ops.account_info(
        ServeState(runs_dir=tmp_path, auth=SessionManager(token="t")), actor=None
    )
    assert payload == {
        "actor": None,
        "kind": "shared-token",
        "org": "default",
        "role": None,
        "roleGated": False,
    }


def test_a_local_session_reports_the_local_kind(tmp_path: Path) -> None:
    payload, _ = ops.account_info(ServeState(runs_dir=tmp_path), actor=None)
    assert (payload["kind"], payload["role"], payload["roleGated"]) == ("local", None, False)


def test_a_machine_org_overrides_the_actors_own(tmp_path: Path) -> None:
    payload, _ = ops.account_info(ServeState(runs_dir=tmp_path), actor=None, machine_org="acme")
    assert payload["org"] == "acme"


def test_no_api_key_may_call_the_account_route() -> None:
    # Default deny: `_API_KEY_PATHS` does not list it, so even an admin key is refused.
    assert gate.forbidden_for_api_key("GET", "/api/account", role="admin") is True
    assert gate.forbidden_for_api_key("POST", "/api/logout", role="admin") is True


def _stdlib_get(port: int, cookie: str | None) -> tuple[int, Any]:
    headers = {"Cookie": f"bajutsu_session={cookie}"} if cookie else {}
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/account", headers=headers)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def _fastapi_get(state: srv.ServeState, cookie: str | None) -> tuple[int, Any]:
    client = TestClient(make_app(state))
    if cookie:
        client.cookies.set("bajutsu_session", cookie)
    resp = client.get("/api/account")
    return resp.status_code, resp.json()


@pytest.mark.parametrize("transport", ["stdlib", "fastapi"])
def test_the_route_answers_per_caller_kind_on_both_transports(
    transport: str, tmp_path: Path
) -> None:
    # A file database: the stdlib server answers on its own thread, and an in-memory SQLite is a
    # separate empty database per thread.
    state = _state_on(create_engine(f"sqlite:///{tmp_path / 'account.db'}"), tmp_path)
    human = state.auth.issue_session(identity="e")
    shared = state.auth.issue_session()
    machine = state.auth.issue_session(identity="repo:acme/app", org="acme", kind=MACHINE)

    if transport == "stdlib":
        server, port = _serve(state)
        try:
            get = lambda cookie: _stdlib_get(port, cookie)  # noqa: E731
            results = [get(None), get(human), get(shared), get(machine)]
        finally:
            server.shutdown()
    else:
        results = [_fastapi_get(state, c) for c in (None, human, shared, machine)]

    assert results[0][0] == 401  # no session
    assert results[1] == (
        200,
        {"actor": "e", "kind": "github", "org": "acme", "role": "editor", "roleGated": True},
    )
    assert results[2][0] == 200 and results[2][1]["kind"] == "shared-token"
    assert results[3][0] == 403  # a machine session never reaches it


def _stdlib_post(
    port: int, path: str, cookie: str | None, *, origin: str | None = None
) -> tuple[int, dict[str, str], Any]:
    headers = {"Cookie": f"bajutsu_session={cookie}"} if cookie else {}
    if origin:
        headers["Origin"] = origin
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=b"", method="POST", headers=headers
    )
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, dict(r.headers), json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), json.loads(e.read())


def _assert_cookie_cleared(set_cookie: str) -> None:
    assert set_cookie.startswith("bajutsu_session=")
    assert "Max-Age=0" in set_cookie
    assert "expires=" in set_cookie.lower()  # an expiry as well, for a browser that ignores Max-Age


def test_stdlib_logout_ends_the_session_and_clears_the_cookie(
    caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    state = _state_on(create_engine(f"sqlite:///{tmp_path / 'account.db'}"), tmp_path)
    sid = state.auth.issue_session(identity="e")
    other = state.auth.issue_session(identity="e")
    server, port = _serve(state)
    try:
        with caplog.at_level("INFO"):
            status, headers, body = _stdlib_post(port, "/api/logout", sid)
        assert (status, body) == (200, {"ok": True})
        _assert_cookie_cleared(headers["Set-Cookie"])
        assert any(getattr(r, "event", None) == "oauth.logout" for r in caplog.records)
        # The old cookie opens no API route, and a repeat is refused before the route runs.
        assert _stdlib_get(port, sid)[0] == 401
        assert _stdlib_post(port, "/api/logout", sid)[0] == 401
        # Only the caller's own session ended.
        assert _stdlib_get(port, other)[0] == 200
        # A cross-origin POST (a link or image tag on another site) cannot sign anyone out.
        assert _stdlib_post(port, "/api/logout", other, origin="http://evil.test")[0] == 403
        assert _stdlib_get(port, other)[0] == 200
    finally:
        server.shutdown()


def test_fastapi_logout_ends_the_session_and_clears_the_cookie(
    caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    state = _state_on(create_engine(f"sqlite:///{tmp_path / 'account.db'}"), tmp_path)
    sid = state.auth.issue_session(identity="e")
    other = state.auth.issue_session(identity="e")
    client = TestClient(make_app(state))
    client.cookies.set("bajutsu_session", sid)
    with caplog.at_level("INFO"):
        resp = client.post("/api/logout")
    assert (resp.status_code, resp.json()) == (200, {"ok": True})
    _assert_cookie_cleared(resp.headers["set-cookie"])
    assert any(getattr(r, "event", None) == "oauth.logout" for r in caplog.records)
    assert _fastapi_get(state, sid)[0] == 401
    assert _fastapi_get(state, other)[0] == 200
    again = TestClient(make_app(state))
    again.cookies.set("bajutsu_session", sid)
    assert again.post("/api/logout").status_code == 401
    cross = TestClient(make_app(state))
    cross.cookies.set("bajutsu_session", other)
    assert cross.post("/api/logout", headers={"Origin": "http://evil.test"}).status_code == 403
    assert _fastapi_get(state, other)[0] == 200


def _fastapi_post(state: ServeState, cookie: str | None) -> Any:
    client = TestClient(make_app(state))
    if cookie:
        client.cookies.set("bajutsu_session", cookie)
    return client.post("/api/logout")


@pytest.mark.parametrize("transport", ["stdlib", "fastapi"])
def test_a_shared_token_session_may_sign_out(transport: str, tmp_path: Path) -> None:
    state = ServeState(runs_dir=tmp_path, auth=SessionManager(token="t"))
    sid = state.auth.issue_session()
    if transport == "stdlib":
        server, port = _serve(state)
        try:
            assert _stdlib_post(port, "/api/logout", sid)[0] == 200
            assert _stdlib_get(port, sid)[0] == 401
        finally:
            server.shutdown()
    else:
        assert _fastapi_post(state, sid).status_code == 200
        assert _fastapi_get(state, sid)[0] == 401


@pytest.mark.parametrize("transport", ["stdlib", "fastapi"])
def test_a_request_with_no_session_of_its_own_has_nothing_to_sign_out(
    transport: str, tmp_path: Path
) -> None:
    # No token configured (a local serve): admitted, but there is no session cookie to end.
    state = ServeState(runs_dir=tmp_path)
    if transport == "stdlib":
        server, port = _serve(state)
        try:
            status, headers, body = _stdlib_post(port, "/api/logout", None)
        finally:
            server.shutdown()
        assert "Set-Cookie" not in headers
    else:
        resp = _fastapi_post(state, None)
        status, body = resp.status_code, resp.json()
        assert "set-cookie" not in resp.headers
    assert (status, body) == (400, {"error": "no session"})


@pytest.mark.parametrize("transport", ["stdlib", "fastapi"])
def test_a_machine_session_cannot_sign_out_through_the_route(
    transport: str, tmp_path: Path
) -> None:
    # Default deny: the machine allowlist does not list it, so a pipeline ends only by expiry.
    state = ServeState(runs_dir=tmp_path, auth=SessionManager(token="t"))
    sid = state.auth.issue_session(identity="repo:acme/app", org="acme", kind=MACHINE)
    if transport == "stdlib":
        server, port = _serve(state)
        try:
            assert _stdlib_post(port, "/api/logout", sid)[0] == 403
        finally:
            server.shutdown()
    else:
        assert _fastapi_post(state, sid).status_code == 403
    assert state.auth.valid_session(sid)  # refused, not revoked
