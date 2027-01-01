"""The Web UI's start, save, and config-load actions under repeats and failures, in a real browser.

The job and save routes are answered from the page's network layer, so the test drives only the
page's own behaviour. The `web` marker keeps it out of `make check`.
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


def _posts(page: Page, pattern: str, body: Any) -> list[dict[str, Any]]:
    seen: list[dict[str, Any]] = []

    def handle(route: Route) -> None:
        if route.request.method != "POST":
            route.fallback()
            return
        seen.append(route.request.post_data_json or {})
        _json(route, body)

    page.route(pattern, handle)
    return seen


def _open_record(page: Page, base_url: str) -> None:
    page.goto(base_url + "/?tab=run&section=record")
    page.locator("#rec-target option").first.wait_for(state="attached")


def test_a_double_click_on_run_starts_one_job(page: Page, base_url: str) -> None:
    _posts(page, "**/api/scenario", {"path": "a.yaml"})
    runs = _posts(page, "**/api/run", {"jobId": "1"})
    page.route("**/api/jobs/1/events", lambda r: None)  # the job never finishes
    _open_record(page, base_url)
    page.fill("#rec-yaml", "- name: a\n  steps: []\n")
    with page.expect_request("**/api/run"):
        page.dblclick("#rec-run")
    page.wait_for_timeout(200)  # room for a second POST to show up
    assert len(runs) == 1


def test_a_start_while_busy_is_refused_even_on_an_enabled_button(page: Page, base_url: str) -> None:
    _posts(page, "**/api/scenario", {"path": "a.yaml"})
    runs = _posts(page, "**/api/run", {"jobId": "1"})
    page.route("**/api/jobs/1/events", lambda r: None)
    _open_record(page, base_url)
    page.fill("#rec-yaml", "- name: a\n  steps: []\n")
    # A disabled button swallows the click, so re-enable it to reach the start path's own guard.
    with page.expect_request("**/api/run"):
        page.evaluate(
            "() => { const b = document.querySelector('#rec-run');"
            " b.click(); b.disabled = false; b.click(); }"
        )
    page.wait_for_timeout(200)
    assert len(runs) == 1


def test_a_lost_stream_returns_the_buttons(page: Page, base_url: str) -> None:
    _posts(page, "**/api/record", {"jobId": "1", "path": "a.yaml"})
    page.route("**/api/jobs/1/events", lambda r: r.fulfill(status=404))
    _open_record(page, base_url)
    page.fill("#rec-goal", "log in")
    page.click("#rec-go")
    page.locator("#rec-go:not(.running):enabled").wait_for()
    page.fill("#rec-yaml", "- name: a\n  steps: []\n")
    page.locator("#rec-run:enabled").wait_for()


def test_a_save_with_no_answer_returns_the_button(page: Page, base_url: str) -> None:
    page.route("**/api/scenario", lambda r: r.abort())
    _open_record(page, base_url)
    page.fill("#rec-yaml", "- name: a\n  steps: []\n")
    page.click("#rec-save")
    page.get_by_text("save failed").wait_for()
    page.locator("#rec-save:enabled").wait_for()


def test_a_repeated_config_load_binds_once(page: Page, base_url: str) -> None:
    held: list[Route] = []
    page.route(
        "**/api/config",
        lambda r: held.append(r) if r.request.method == "POST" else r.fallback(),
    )
    page.goto(base_url + "/")
    with page.expect_request(lambda r: r.method == "POST" and r.url.endswith("/api/config")):
        page.evaluate(
            "() => { document.querySelector('#gitspec').value = 'github:o/r';"
            " for (let i = 0; i < 2; i++) document.querySelector('#gitspec')"
            ".dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter'})); }"
        )
    page.wait_for_timeout(200)
    assert len(held) == 1
    _json(held[0], {"error": "nope"})
    page.locator("#gitload:enabled").wait_for(state="attached")


def test_a_pruned_branch_tapped_during_a_crawl_is_refused(page: Page, base_url: str) -> None:
    held: list[Route] = []  # unanswered, so the page has no run id yet

    def hold(route: Route) -> None:
        held.append(route)

    page.route("**/api/crawl", hold)
    page.goto(base_url + "/?tab=run&section=crawl")
    page.locator("#crawl-target option").first.wait_for(state="attached")
    with page.expect_request("**/api/crawl"):
        page.click("#crawl-go")
    page.evaluate(
        "() => { const row = document.createElement('div');"
        " row.className = 'plrow op pruned'; row.dataset.src = 's'; row.dataset.key = 'k';"
        " row.textContent = 'pruned'; document.querySelector('#crawl-plan').replaceChildren(row);"
        " row.click(); }"
    )
    page.get_by_text("a crawl is already running").wait_for()
    assert len(held) == 1


def _diagnose(page: Page, base_url: str) -> None:
    """Open the triage panel on a host element the test adds, so no failed run is needed."""
    page.goto(base_url + "/")
    page.evaluate(
        """async () => {
            const host = document.body.appendChild(document.createElement('div'));
            host.id = 'box';
            host.innerHTML = '<div id="triagepanel"></div>';
            (await import('/serve.core.mjs')).hook('openTriage')('r1', {root: host});
            host.querySelector('#triage-go').click();
        }"""
    )


@pytest.mark.parametrize(
    ("status", "body", "message"),
    [
        (400, '{"error": "open a config first"}', "open a config first"),
        (200, "<html>proxy error</html>", "request failed"),
        (200, "{}", "no job started"),
    ],
)
def test_a_failed_triage_start_says_why_and_frees_the_button(
    page: Page, base_url: str, status: int, body: str, message: str
) -> None:
    page.route(
        "**/api/triage",
        lambda r: r.fulfill(status=status, content_type="application/json", body=body),
    )
    _diagnose(page, base_url)
    page.locator("#box #triage-status").get_by_text(message).wait_for(state="attached")
    page.locator("#box #triage-go:not(.running):enabled").wait_for(state="attached")
    page.locator("#box #triage-stop").wait_for(state="hidden")


def test_a_superseded_triage_start_closes_its_stream_and_frees_the_button(
    page: Page, base_url: str
) -> None:
    held: list[Route] = []

    def hold(route: Route) -> None:
        held.append(route)

    page.route("**/api/triage", hold)
    page.route("**/api/jobs/7/events", lambda r: None)
    # The page keeps no handle on a superseded stream, so record each one as it opens.
    page.add_init_script(
        "window.streams = []; window.EventSource = class extends EventSource {"
        " constructor(url) { super(url); window.streams.push(this); } };"
    )
    with page.expect_request("**/api/triage"):
        _diagnose(page, base_url)
    # A Triage under another root leaves the first panel on the page, unlike a re-render in place.
    page.evaluate(
        """async () => {
            const host = document.body.appendChild(document.createElement('div'));
            host.innerHTML = '<div id="triagepanel"></div>';
            (await import('/serve.core.mjs')).hook('openTriage')('r2', {root: host});
        }"""
    )
    _json(held[0], {"jobId": "7"})
    page.wait_for_function(
        "() => window.streams.some(s => s.url.endsWith('/api/jobs/7/events')"
        " && s.readyState === EventSource.CLOSED)"
    )
    page.locator("#box #triage-go:not(.running):enabled").wait_for(state="attached")
    page.locator("#box #triage-stop").wait_for(state="hidden")


def test_a_reset_event_replaces_the_log_pane(page: Page, base_url: str) -> None:
    _posts(page, "**/api/scenario", {"path": "a.yaml"})
    _posts(page, "**/api/run", {"jobId": "1"})
    stream = (
        "event: log\ndata: stale\n\nevent: reset\ndata: \n\n"
        'event: log\ndata: fresh\n\nevent: done\ndata: {"status": "done", "ok": true}\n\n'
    )
    page.route(
        "**/api/jobs/1/events",
        lambda r: r.fulfill(content_type="text/event-stream", body=stream),
    )
    _open_record(page, base_url)
    page.fill("#rec-yaml", "- name: a\n  steps: []\n")
    page.click("#rec-run")
    page.wait_for_function("() => document.querySelector('#rec-out').textContent === 'fresh'")
