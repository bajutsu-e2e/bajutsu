"""The Replay screen never shows an earlier run's report for a later run, in a real browser.

The run routes and the report are answered from the page's network layer, so the test drives only
the page's own behaviour. The `web` marker keeps it out of `make check`.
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


def _done(route: Route, view: dict[str, Any]) -> None:
    route.fulfill(
        status=200,
        content_type="text/event-stream",
        body=f"event: done\ndata: {json.dumps(view)}\n\n",
    )


def _run(page: Page, outcome: dict[str, Any], *, start_error: str = "") -> None:
    page.unroute("**/api/run")
    page.unroute("**/api/jobs/*/events")
    started = {"error": start_error} if start_error else {"jobId": "1"}
    page.route(
        "**/api/run",
        lambda r: r.fulfill(content_type="application/json", body=json.dumps(started)),
    )
    page.route("**/api/jobs/*/events", lambda r: _done(r, outcome))
    page.click('[data-testid="replay.run"]')


@pytest.mark.parametrize(
    ("outcome", "start_error"),
    [({"ok": False, "runId": None}, ""), ({}, "could not start")],
    ids=["job-without-run-id", "refused-start"],
)
def test_a_failure_with_no_run_leaves_no_earlier_report(
    base_url: str, outcome: dict[str, Any], start_error: str
) -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.route(
            "**/runs/r1/report.html",
            lambda r: r.fulfill(content_type="text/html", body="<p id='marker'>OLD REPORT</p>"),
        )
        page.goto(base_url + "/?tab=run&section=replay")
        page.locator("#scn option").first.wait_for(state="attached")
        report = page.locator('[data-testid="replay.report"]')

        _run(page, {"ok": True, "runId": "r1"})
        page.locator("#marker").wait_for()

        _run(page, outcome, start_error=start_error)
        report.get_by_text("No report for this run.").wait_for()
        assert page.locator("#marker").count() == 0
        browser.close()


@pytest.mark.parametrize("dispatched", [False, True], ids=["nothing-picked", "dispatched"])
def test_only_a_dispatched_run_set_clears_the_report(base_url: str, dispatched: bool) -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.route(
            "**/runs/r1/report.html",
            lambda r: r.fulfill(content_type="text/html", body="<p id='marker'>OLD REPORT</p>"),
        )
        page.route(
            "**/api/run-set",
            lambda r: r.fulfill(content_type="application/json", body='{"jobIds": ["2"]}'),
        )
        page.goto(base_url + "/?tab=run&section=replay")
        page.locator("#scn option").first.wait_for(state="attached")
        _run(page, {"ok": True, "runId": "r1"})
        page.locator("#marker").wait_for()

        page.evaluate(
            """(all) => {
                const set = (id, on) => {
                    const box = document.querySelector(id);
                    box.checked = on;
                    box.dispatchEvent(new Event("change", {bubbles: true}));
                };
                set("#fanout", true);
                set("#all-scns", all);
            }""",
            dispatched,
        )
        page.click('[data-testid="replay.run"]')
        if dispatched:
            page.locator("#marker").wait_for(state="detached")
        else:
            page.get_by_text("pick at least one scenario").wait_for()
            assert page.locator("#marker").count() == 1
        browser.close()


def test_a_started_run_clears_the_earlier_report_before_its_own_arrives(base_url: str) -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.route(
            "**/runs/r1/report.html",
            lambda r: r.fulfill(content_type="text/html", body="<p id='marker'>OLD REPORT</p>"),
        )
        page.goto(base_url + "/?tab=run&section=replay")
        page.locator("#scn option").first.wait_for(state="attached")
        _run(page, {"ok": True, "runId": "r1"})
        page.locator("#marker").wait_for()

        page.unroute("**/api/jobs/*/events")
        page.route("**/api/jobs/*/events", lambda r: None)  # the stream never delivers `done`
        page.click('[data-testid="replay.run"]')
        page.locator('[data-testid="replay.report-empty"]').wait_for()
        assert page.locator("#marker").count() == 0
        assert page.locator("#run-open-evidence").is_hidden()
        browser.close()
