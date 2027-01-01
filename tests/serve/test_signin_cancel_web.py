"""Cancelling the token prompt leaves a signed-out screen and an app that stops calling the server.

Real browser, since the prompt and the polling are browser behavior; `web` keeps it out of the gate.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Iterator
from pathlib import Path

import pytest
from _shared import _serve, project

from bajutsu import serve as srv

if importlib.util.find_spec("playwright") is None:
    pytest.skip("Playwright (the web extra) is not installed", allow_module_level=True)

from playwright.sync_api import Dialog, Route, sync_playwright

pytestmark = pytest.mark.web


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


def test_cancelling_the_token_prompt_signs_out_and_stops_requests(base_url: str) -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        prompts: list[str] = []
        calls: list[str] = []

        def dismiss(dialog: Dialog) -> None:
            prompts.append(dialog.message)
            dialog.dismiss()

        def refuse(route: Route) -> None:
            calls.append(route.request.url)
            status = 404 if route.request.url.endswith("/api/oauth/login") else 401
            route.fulfill(status=status, content_type="application/json", body="{}")

        page.on("dialog", dismiss)
        page.route("**/api/**", refuse)
        page.goto(base_url + "/")
        page.get_by_test_id("signedout").wait_for()
        page.wait_for_load_state("networkidle")
        before = len(calls)

        status = page.evaluate("fetch('/api/config').then(r => r.status)")

        assert status == 401
        assert len(calls) == before
        assert len(prompts) == 1

        page.get_by_test_id("signedout.signin").click()
        page.get_by_test_id("signedout").wait_for()
        assert len(prompts) == 2
        browser.close()
