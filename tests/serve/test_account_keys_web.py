"""The Account page's personal API-key section in a real browser, against a stubbed API.

A GitHub session needs an OAuth round-trip a test cannot make, so the account and key routes are
answered from the page's network layer. What it pins is the page's own behaviour: the section shows
for a signed-in user, the key is shown once and never listed, and a revoke removes the row. The
`web` marker keeps it out of `make check`.
"""

from __future__ import annotations

import importlib.util
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from _shared import _serve, project

from bajutsu import serve as srv

if importlib.util.find_spec("playwright") is None:
    pytest.skip("Playwright (the web extra) is not installed", allow_module_level=True)

from playwright.sync_api import Page, Route, sync_playwright

pytestmark = pytest.mark.web

# Built from parts so the fixture is not mistaken for a real key by the secret scanner.
_KEY = "_".join(["bajutsu", "0123456789abcdef", "not" + "-a-real-secret"])


@pytest.fixture
def base_url(tmp_path: Path) -> Iterator[str]:
    scn_dir, cfg, runs = project(tmp_path)
    server, port = _serve(
        srv.ServeState(scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path)
    )
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()


def _stub(page: Page, *, kind: str = "github") -> list[dict[str, Any]]:
    keys: list[dict[str, Any]] = []

    def reply(route: Route, body: Any, status: int = 200) -> None:
        route.fulfill(status=status, content_type="application/json", body=json.dumps(body))

    def account(route: Route) -> None:
        reply(
            route,
            {"actor": "erin", "kind": kind, "org": "acme", "role": "editor", "roleGated": True},
        )

    def collection(route: Route) -> None:
        if route.request.method == "POST":
            body: dict[str, Any] = route.request.post_data_json or {}
            keys.append(
                {
                    "id": "0123456789abcdef",
                    "name": body["name"],
                    "role": body["role"],
                    "org": "acme",
                    "expiresAt": "2027-03-10T00:00:00+00:00",
                    "lastUsedAt": None,
                }
            )
            reply(route, {"ok": True, "key": _KEY, **keys[-1]})
        else:
            reply(route, {"keys": keys})

    def one(route: Route) -> None:
        keys.clear()
        reply(route, {"ok": True})

    page.route("**/api/account", account)
    page.route("**/api/account/keys", collection)
    page.route("**/api/account/keys/*", one)
    return keys


def test_issue_reveals_the_key_once_and_revoke_removes_it(base_url: str) -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        _stub(page)
        page.goto(base_url + "/?tab=account&section=account")
        page.locator('[data-testid="account.keys-empty"]').wait_for()
        page.fill('[data-testid="account.key-name"]', "laptop")
        page.click('[data-testid="account.key-issue"]')
        value = page.locator('[data-testid="account.key-value"]')
        value.wait_for()
        assert value.inner_text() == _KEY
        row = page.locator('[data-testid="account.key-row"]')
        row.wait_for()
        summary = row.inner_text()
        assert "laptop" in summary and "editor in acme" in summary
        assert _KEY not in summary  # the list never carries the secret
        page.once("dialog", lambda d: d.accept())
        row.locator('[data-testid="account.key-revoke"]').click()
        page.locator('[data-testid="account.keys-empty"]').wait_for()
        browser.close()


def test_the_section_stays_hidden_without_a_user_session(base_url: str) -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        _stub(page, kind="shared-token")
        page.goto(base_url + "/?tab=account&section=account")
        page.locator('[data-testid="account.login"]').wait_for()
        assert not page.locator('[data-testid="account.keys"]').is_visible()
        browser.close()
