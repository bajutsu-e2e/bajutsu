"""Reopening a report in the serve UI does not pile up its document and window listeners.

The embed runs report.js once per render in the same document, so the check needs a real browser:
listeners are counted through the DevTools protocol. The `web` marker keeps it out of `make check`.
"""

from __future__ import annotations

import importlib.util
import json
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from _shared import _serve, project

from bajutsu import serve as srv
from bajutsu.common.evidence import Artifact
from bajutsu.common.orchestrator import RunResult, StepOutcome
from bajutsu.common.report import html_report

if importlib.util.find_spec("playwright") is None:
    pytest.skip("Playwright (the web extra) is not installed", allow_module_level=True)

from playwright.sync_api import CDPSession, Page, sync_playwright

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


def _global_listeners(cdp: CDPSession) -> Counter[str]:
    counts: Counter[str] = Counter()
    for target in ("document", "window"):
        obj = cdp.send("Runtime.evaluate", {"expression": target})["result"]["objectId"]
        found: Any = cdp.send("DOMDebugger.getEventListeners", {"objectId": obj})
        counts.update(f"{target}:{item['type']}" for item in found["listeners"])
    return counts


def _open_report(page: Page, nth: int) -> None:
    page.click('[data-testid="replay.run"]')
    page.locator(f"#rephost-{nth} .wrap, #rephost-{nth} details.scn").first.wait_for()


def test_reopening_a_report_keeps_the_global_listener_count(base_url: str) -> None:
    report = html_report("r1", [RunResult(scenario="s1", ok=True, steps=[], expect_results=[])])
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.route(
            "**/runs/r1/report.html",
            lambda r: r.fulfill(content_type="text/html", body=report),
        )
        page.route(
            "**/api/run",
            lambda r: r.fulfill(content_type="application/json", body='{"jobId": "1"}'),
        )
        done = json.dumps({"ok": True, "runId": "r1"})
        page.route(
            "**/api/jobs/*/events",
            lambda r: r.fulfill(
                content_type="text/event-stream", body=f"event: done\ndata: {done}\n\n"
            ),
        )
        page.goto(base_url + "/?tab=run&section=replay")
        page.locator("#scn option").first.wait_for(state="attached")
        cdp = page.context.new_cdp_session(page)

        _open_report(page, 1)
        first = _global_listeners(cdp)
        for nth in range(2, 12):
            _open_report(page, nth)
        assert _global_listeners(cdp) == first

        # The surviving listeners belong to the report on screen.
        overlay = page.locator("#rephost-11 #vz")
        overlay.evaluate("e => e.classList.add('open')")
        page.keyboard.press("Escape")
        assert "open" not in (overlay.get_attribute("class") or "")
        assert errors == []
        browser.close()


def test_the_embedded_report_opens_an_element_tree(base_url: str, tmp_path: Path) -> None:
    # The embed rebuilds the report from its parsed body, so the compressed trees must survive that.
    (tmp_path / "elements.json").write_text('[{"identifier": "home.title"}]', encoding="utf-8")
    step = StepOutcome(
        index=0,
        action="tap",
        ok=True,
        started_at=0.0,
        artifacts=[Artifact("elements.json", "elements", "driver")],
    )
    result = RunResult(scenario="s1", ok=False, steps=[step], expect_results=[])
    report = html_report("r1", [result], tmp_path)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.route(
            "**/runs/r1/report.html",
            lambda r: r.fulfill(content_type="text/html", body=report),
        )
        page.route(
            "**/api/run",
            lambda r: r.fulfill(content_type="application/json", body='{"jobId": "1"}'),
        )
        done = json.dumps({"ok": False, "runId": "r1"})
        page.route(
            "**/api/jobs/*/events",
            lambda r: r.fulfill(
                content_type="text/event-stream", body=f"event: done\ndata: {done}\n\n"
            ),
        )
        page.goto(base_url + "/?tab=run&section=replay")
        page.locator("#scn option").first.wait_for(state="attached")
        _open_report(page, 1)
        page.locator("#rephost-1 .treebtn").click()
        page.locator("#rephost-1 td.tvid", has_text="home.title").wait_for()
        browser.close()


def test_a_standalone_report_still_handles_its_keys() -> None:
    report = html_report("r1", [RunResult(scenario="s1", ok=True, steps=[], expect_results=[])])
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_content(report)
        overlay = page.locator("#vz")
        overlay.evaluate("e => e.classList.add('open')")
        page.keyboard.press("Escape")
        assert "open" not in (overlay.get_attribute("class") or "")
        assert errors == []
        browser.close()


def test_the_report_css_styles_a_shadow_root_as_written(base_url: str) -> None:
    report = html_report("r1", [RunResult(scenario="s1", ok=True, steps=[], expect_results=[])])
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(base_url + "/")
        # The app's own `--ok` differs, so each reading tells which rule supplied it.
        got = page.evaluate(
            """html => {
              document.documentElement.style.setProperty('--ok', 'rgb(1, 2, 3)');
              const css = new DOMParser().parseFromString(html, 'text/html').querySelector('style');
              return [false, true].map(embed => {
                const host = document.body.appendChild(document.createElement('div'));
                host.toggleAttribute('data-embed', embed);
                host.attachShadow({mode: 'open'}).innerHTML = `<style>${css.textContent}</style>`;
                const style = getComputedStyle(host);
                return [style.getPropertyValue('--ok').trim(), style.marginTop];
              });
            }""",
            report,
        )
        assert got == [["#1a7f37", "0px"], ["rgb(1, 2, 3)", "0px"]]
        browser.close()
