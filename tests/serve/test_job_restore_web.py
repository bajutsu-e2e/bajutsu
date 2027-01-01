"""A reload reattaches the page to the jobs it left running, in a real browser.

The job routes are answered from the page's network layer, so the test drives only the page's own
behaviour. The `web` marker keeps it out of `make check`.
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


@pytest.fixture
def page(base_url: str) -> Iterator[Page]:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.route("**/api/provider", lambda r: _json(r, {"claudeAvailable": True}))
        yield page
        browser.close()


def _json(route: Route, body: Any) -> None:
    route.fulfill(content_type="application/json", body=json.dumps(body))


def _saved(page: Page, key: str, value: Any) -> None:
    # Once per tab, so a reload sees what the page itself left rather than this seed again.
    page.add_init_script(
        f"if(!sessionStorage.getItem('seeded')){{sessionStorage.setItem('seeded','1');"
        f"sessionStorage.setItem('bj-job:{key}',{json.dumps(json.dumps(value))});}}"
    )


def _stream(route: Route, *, done: bool) -> None:
    body = "id: 1-00000001\nevent: log\ndata: still going\n\n"
    if done:
        body += 'event: done\ndata: {"status": "done", "ok": true}\n\n'
    route.fulfill(content_type="text/event-stream", body=body)


@pytest.mark.parametrize(
    ("key", "section", "pane", "stop"),
    [
        ("run", "replay", "#out", "#stop"),
        ("record", "record", "#rec-out", "#rec-stop"),
        ("crawl", "crawl", "#crawl-out", "#crawl-stop"),
    ],
)
def test_a_reload_brings_back_the_log_and_stop(
    page: Page, base_url: str, key: str, section: str, pane: str, stop: str
) -> None:
    # The stream ends without a `done`, so the browser keeps reconnecting: the job is still running.
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/api/jobs/5/events", lambda r: _stream(r, done=False))
    _saved(page, key, {"jobId": "5", "runId": "r", "path": "a.yaml"})
    page.goto(f"{base_url}/?tab=run&section={section}")
    for _ in range(2):
        page.wait_for_function(
            "([p]) => document.querySelector(p)?.textContent.includes('still going')", arg=[pane]
        )
        page.locator(stop).wait_for(state="visible")
        page.reload()
    assert errors == []


def test_a_finished_job_is_forgotten(page: Page, base_url: str) -> None:
    page.route("**/api/jobs/5/events", lambda r: _stream(r, done=True))
    _saved(page, "run", {"jobId": "5"})
    page.goto(f"{base_url}/?tab=run&section=replay")
    page.wait_for_function("() => sessionStorage.getItem('bj-job:run') === null")
    page.locator("#stop").wait_for(state="hidden")


def test_a_reload_brings_back_a_run_set(page: Page, base_url: str) -> None:
    page.route("**/api/jobs/5?lines=0", lambda r: _json(r, {"id": "5", "status": "running"}))
    _saved(page, "runset", {"groupId": "g", "rows": [{"id": "5", "name": "a.yaml"}]})
    page.goto(f"{base_url}/?tab=run&section=replay")
    page.locator("#runset-rows li[data-job='5']").wait_for(state="visible")
