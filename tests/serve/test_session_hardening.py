"""Cookie, header, session, and login hardening for serve, on both backends."""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest
from _shared import _serve
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from typer.testing import CliRunner

from bajutsu import serve as srv
from bajutsu.serve import authz
from bajutsu.serve import operations as ops
from bajutsu.serve.server.app import make_app
from bajutsu.serve.sessions import InMemorySessionStore
from bajutsu.serve.state import ServeState, SessionManager

_TEMPLATES = Path(__file__).resolve().parents[2] / "bajutsu" / "templates"
_HTTPS = {"X-Forwarded-Proto": "https"}


def _state(tmp_path: Path) -> ServeState:
    return srv.ServeState(
        runs_dir=tmp_path / "runs", cwd=tmp_path, auth=SessionManager(token="s3cret")
    )


Request = Callable[..., tuple[int, dict[str, str], str]]


@contextmanager
def _backend(name: str, state: ServeState) -> Iterator[Request]:
    """A `request(method, path, body=None, headers=None) -> (status, headers, body)` over one backend."""
    if name == "app":
        client = TestClient(make_app(state), follow_redirects=False)

        def send(
            method: str, path: str, body: Any = None, headers: dict[str, str] | None = None
        ) -> tuple[int, dict[str, str], str]:
            resp = client.request(method, path, json=body, headers=headers)
            client.cookies.clear()
            return resp.status_code, {k.lower(): v for k, v in resp.headers.items()}, resp.text

        yield send
        return
    server, port = _serve(state)

    def send_stdlib(
        method: str, path: str, body: Any = None, headers: dict[str, str] | None = None
    ) -> tuple[int, dict[str, str], str]:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            data = None if body is None else json.dumps(body)
            conn.request(method, path, body=data, headers=headers or {})
            resp = conn.getresponse()
            text = resp.read().decode("utf-8")
            return resp.status, {k.lower(): v for k, v in resp.getheaders()}, text
        finally:
            conn.close()

    try:
        yield send_stdlib
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture(params=["stdlib", "app"])
def request_(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Request]:
    with _backend(request.param, _state(tmp_path)) as send:
        yield send


def test_https_login_sets_a_secure_cookie_and_hsts(request_: Request) -> None:
    status, headers, _ = request_("POST", "/api/login", {"token": "s3cret"}, _HTTPS)
    assert status == 200
    assert "secure" in headers["set-cookie"].lower()
    assert headers["strict-transport-security"] == "max-age=31536000"


def test_plain_http_keeps_the_cookie_usable(request_: Request) -> None:
    status, headers, _ = request_("POST", "/api/login", {"token": "s3cret"})
    assert status == 200
    assert "secure" not in headers["set-cookie"].lower()
    assert "strict-transport-security" not in headers


def _hash(script: str) -> str:
    return f"'sha256-{base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()}'"


class _InlineScripts(HTMLParser):
    """The text of every `<script>` without a `src`, whatever other attributes it carries."""

    def __init__(self) -> None:
        super().__init__()
        self.scripts: list[str] = []
        self._open = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script" and "src" not in dict(attrs):
            self._open = True
            self.scripts.append("")

    def handle_data(self, data: str) -> None:
        if self._open:
            self.scripts[-1] += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._open = False


def test_csp_allows_only_the_bundled_scripts(request_: Request) -> None:
    status, headers, body = request_("GET", "/")
    assert status == 200
    policy = dict(
        part.strip().split(" ", 1) for part in headers["content-security-policy"].split(";")
    )
    assert policy["frame-ancestors"] == "'self'"
    assert policy["object-src"] == "'none'"
    # Hashed from the served page, not the template: the browser checks what it receives.
    served = _InlineScripts()
    served.feed(body)
    assert served.scripts
    report = (_TEMPLATES / "report.js").read_text(encoding="utf-8")
    assert policy["script-src"].split() == ["'self'", *map(_hash, [*served.scripts, report])]


def test_the_frontend_has_no_inline_event_handler() -> None:
    # `script-src` without 'unsafe-inline' drops these silently.
    for path in [*_TEMPLATES.glob("serve.*"), *_TEMPLATES.glob("*.j2"), _TEMPLATES / "report.js"]:
        assert not re.search(r"\son[a-z]+=[\"']", path.read_text(encoding="utf-8")), path.name


@pytest.mark.parametrize("backend", ["stdlib", "app"])
def test_a_wrong_token_is_answered_after_a_delay(
    backend: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    waited: list[int] = []

    def delay(status: int) -> float:
        waited.append(status)
        return 0.0

    monkeypatch.setattr(authz, "login_delay", delay)
    with _backend(backend, _state(tmp_path)) as send:
        assert send("POST", "/api/login", {"token": "nope"})[0] == 401
    assert waited == [401]


def test_only_a_refused_token_is_delayed() -> None:
    assert authz.login_delay(401) == authz.LOGIN_FAILURE_DELAY_SECONDS > 0
    assert authz.login_delay(200) == 0


def test_an_in_memory_human_session_expires() -> None:
    store = InMemorySessionStore(ttl=60)
    assert store.valid(store.issue("alice"))
    expired = InMemorySessionStore(ttl=-1)
    assert not expired.valid(expired.issue("alice"))


def test_serve_refuses_a_short_token_off_loopback() -> None:
    from bajutsu.cli import app

    result = CliRunner().invoke(app, ["serve", "--host", "0.0.0.0", "--token", "change-me"])
    assert result.exit_code == 2
    assert "at least 16 characters" in result.output


def test_a_membership_change_ends_the_members_sessions(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    from bajutsu.serve.server.db import SqlRepository
    from bajutsu.serve.server.models import Base

    engine = serve_engine(foreign_keys=True)
    Base.metadata.create_all(engine)
    repo = SqlRepository(engine)
    for org in ("acme", "other"):
        repo.create_org(slug=org, name=org)
    for user, org in (("root", "acme"), ("ann", "acme"), ("bob", "other"), ("cat", "other")):
        repo.upsert_user(user, org_id=org, github_login=user, email=f"{user}@x")
    repo.set_user_orgs("bob", {"other": "editor", "acme": "editor"})
    state = ServeState(runs_dir=tmp_path, repository=repo)
    sids = {user: state.auth.issue_session(user) for user in ("root", "ann", "bob", "cat")}

    def live() -> set[str]:
        return {user for user, sid in sids.items() if state.auth.valid_session(sid)}

    _, status = ops.update_org_membership(state, "acme", {"members": ["ann"]}, actor="root")
    assert status == 200
    # The acting admin keeps theirs; so does a user the org never admitted.
    assert live() == {"root", "cat"}

    sids["ann"] = state.auth.issue_session("ann")
    _, status = ops.update_org_membership(state, "acme", {"members": ["ann"]}, actor="root")
    assert status == 200
    assert "ann" in live()  # an unchanged roster revokes nobody


def test_a_sandboxed_artifact_keeps_its_policy_beside_the_common_one(tmp_path: Path) -> None:
    attachments = tmp_path / "runs" / "r1" / "annotations" / "files"
    attachments.mkdir(parents=True)
    (attachments / "a.html").write_text("<p>x</p>", encoding="utf-8")
    state = srv.ServeState(runs_dir=tmp_path / "runs", cwd=tmp_path)
    resp = TestClient(make_app(state)).get("/runs/r1/annotations/files/a.html")
    assert resp.status_code == 200
    policies = resp.headers.get_list("content-security-policy")
    assert "sandbox" in policies and len(policies) == 2
