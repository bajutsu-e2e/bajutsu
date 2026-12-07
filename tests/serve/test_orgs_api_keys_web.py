"""The Orgs page's API-key panel in a real browser: issue, copy-once reveal, list, revoke.

The structural tests in test_http_orgs_ui.py pin what the module's source says. This drives the page
against a database-backed serve, because the behaviour a source assertion cannot see is the one
that matters here: the key is shown once and only once, the list never carries it, and a revoked key
leaves the list. The `web` marker keeps it out of `make check`.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Iterator
from pathlib import Path

import pytest
from _shared import _serve, project
from sqlalchemy import create_engine

from bajutsu import serve as srv
from bajutsu.serve.server.db import SqlRepository
from bajutsu.serve.server.models import Base

if importlib.util.find_spec("playwright") is None:
    pytest.skip("Playwright (the web extra) is not installed", allow_module_level=True)

from playwright.sync_api import Page, sync_playwright

pytestmark = pytest.mark.web


@pytest.fixture
def base_url(tmp_path: Path) -> Iterator[tuple[str, SqlRepository]]:
    scn_dir, cfg, runs = project(tmp_path)
    engine = create_engine(f"sqlite:///{tmp_path / 'serve.db'}")
    Base.metadata.create_all(engine)
    repository = SqlRepository(engine)
    repository.ensure_org("default", slug="default", name="default")
    repository.ensure_org("acme", slug="acme", name="Acme")
    server, port = _serve(
        srv.ServeState(
            scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path, repository=repository
        )
    )
    try:
        yield f"http://127.0.0.1:{port}", repository
    finally:
        server.shutdown()
        server.server_close()


def _open_keys(page: Page, url: str) -> None:
    page.goto(url + "/?tab=admin&section=orgs")
    row = page.locator('[data-testid="orgs.row"][data-slug="acme"]')
    row.locator('[data-testid="orgs.keys"]').click()
    page.locator('[data-testid="orgs.keys-panel"]').wait_for()


def test_issue_reveals_the_key_once_and_revoke_removes_it(
    base_url: tuple[str, SqlRepository], tmp_path: Path
) -> None:
    url, repository = base_url
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1100, "height": 800}, device_scale_factor=1)
        _open_keys(page, url)
        page.locator('[data-testid="orgs.keys-empty"]').wait_for()
        page.fill('[data-testid="orgs.key-name"]', "laptop")
        page.click('[data-testid="orgs.key-issue"]')
        value = page.locator('[data-testid="orgs.key-value"]')
        value.wait_for()
        key = value.inner_text()
        assert key.startswith("bajutsu_")
        rows = page.locator('[data-testid="orgs.key-row"]')
        rows.first.wait_for()
        assert rows.count() == 1
        summary = rows.first.inner_text()
        assert "laptop" in summary and "editor" in summary and "never used" in summary
        assert key not in summary  # the list never carries the secret
        page.screenshot(path=str(tmp_path / "keys.png"))
        page.once("dialog", lambda d: d.accept())
        rows.first.locator('[data-testid="orgs.key-revoke"]').click()
        page.locator('[data-testid="orgs.keys-empty"]').wait_for()
        assert repository.list_api_keys("acme") == []
        # Re-opening the panel must not bring the secret back.
        page.click('[data-testid="orgs.keys-close"]')
        page.locator('[data-testid="orgs.row"][data-slug="acme"] [data-testid="orgs.keys"]').click()
        page.locator('[data-testid="orgs.keys-panel"]').wait_for()
        assert page.locator('[data-testid="orgs.key-value"]').count() == 0
        browser.close()


def test_a_bad_expiry_is_reported_inline(base_url: tuple[str, SqlRepository]) -> None:
    url, repository = base_url
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        _open_keys(page, url)
        page.fill('[data-testid="orgs.key-name"]', "x")
        page.fill('[data-testid="orgs.key-days"]', "9999")
        page.click('[data-testid="orgs.key-issue"]')
        err = page.locator('[data-testid="orgs.error"]')
        err.wait_for()
        assert "expiresInDays" in err.inner_text()
        assert repository.list_api_keys("acme") == []
        browser.close()
