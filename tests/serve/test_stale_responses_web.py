"""A slow earlier answer never overwrites what a newer request drew, in a real browser.

Each test holds the page's requests at its network layer and answers them newest first, so the
reversed order is exact rather than a matter of timing. The `web` marker keeps it out of
`make check`.
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import re
import struct
import zlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from _shared import _serve, project

from bajutsu import serve as srv

if importlib.util.find_spec("playwright") is None:
    pytest.skip("Playwright (the web extra) is not installed", allow_module_level=True)

from playwright.sync_api import Page, Route, expect, sync_playwright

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
def page() -> Iterator[Page]:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        yield browser.new_page()
        browser.close()


def _hold(page: Page, pattern: str) -> list[Route]:
    """Keep every request matching `pattern` unanswered, in the order the page sent them."""
    held: list[Route] = []

    def keep(route: Route) -> None:  # Playwright cannot take `held.append` itself
        held.append(route)

    page.route(re.compile(pattern), keep)
    return held


def _await(page: Page, held: list[Route], count: int) -> None:
    for _ in range(250):
        if len(held) >= count:
            return
        page.wait_for_timeout(20)
    raise AssertionError(f"the page sent {len(held)} of {count} requests")


def _json(route: Route, body: Any) -> None:
    route.fulfill(content_type="application/json", body=json.dumps(body))


def _settle(page: Page, route: Route, **answer: Any) -> None:
    """Answer a superseded request, and return once the page has had the chance to draw it."""
    with page.expect_request_finished(lambda r: r == route.request):
        route.fulfill(**answer)
    page.evaluate("() => new Promise(done => setTimeout(done, 500))")


def _late(page: Page, route: Route, body: Any) -> None:
    """Answer a superseded request with a JSON body."""
    _settle(page, route, content_type="application/json", body=json.dumps(body))


def _hook(page: Page, name: str, argument: Any) -> None:
    page.evaluate(
        "async ([name, arg]) => { (await import('/serve.core.mjs')).hook(name)(arg); }",
        [name, argument],
    )


def test_a_slow_scenario_list_does_not_replace_a_newer_one(base_url: str, page: Page) -> None:
    page.goto(base_url + "/?tab=run&section=replay")
    page.locator("#scn option").first.wait_for(state="attached")
    held = _hold(page, r"/api/scenarios\?")

    page.select_option("#target", "other")
    page.select_option("#target", "demo")
    _await(page, held, 2)
    files = [{"path": p, "file": p, "scenarios": []} for p in ("a.yaml", "b.yaml")]
    _json(held[1], files)
    expect(page.locator("#scn option")).to_have_count(2)
    _late(page, held[0], [{"path": "stale.yaml", "file": "stale.yaml", "scenarios": []}])
    expect(page.locator("#scn option")).to_have_text(["a.yaml", "b.yaml"])

    page.select_option("#scn", "b.yaml")
    page.locator("#target").dispatch_event("change")
    _await(page, held, 3)
    _late(page, held[2], files)
    expect(page.locator("#scn")).to_have_value("b.yaml")


def test_a_slow_run_list_does_not_replace_a_newer_one(base_url: str, page: Page) -> None:
    def run(run_id: str) -> dict[str, Any]:
        return {"id": run_id, "ok": True, "passed": 1, "total": 1, "scenarios": []}

    page.goto(base_url + "/?tab=evidence")
    page.get_by_test_id("evidence.history-empty").wait_for()
    held = _hold(page, r"/api/runs(\?[^/]*)?$")

    page.click("#ev-refresh")
    page.click("#ev-refresh")
    _await(page, held, 2)
    _json(held[1], [run("newer")])
    expect(page.locator("#ev-list .hid")).to_have_text(["newer"])
    _late(page, held[0], [run("older")])
    expect(page.locator("#ev-list .hid")).to_have_text(["newer"])


def test_a_slow_screen_map_does_not_draw_over_a_later_one(base_url: str, page: Page) -> None:
    def screen_map(screens: int) -> dict[str, Any]:
        return {"nodes": [{"fingerprint": f"screen{i}", "ids": []} for i in range(screens)]}

    page.goto(base_url + "/?tab=evidence")
    page.get_by_test_id("evidence.history-empty").wait_for()
    held = _hold(page, r"/screenmap\.json$")

    _hook(page, "openPastCrawl", {"id": "first", "frontier": 0})
    _hook(page, "openPastCrawl", {"id": "second", "frontier": 0})
    _await(page, held, 2)
    _json(held[1], screen_map(2))
    expect(page.locator("#crawl-counts")).to_contain_text("2 screens")
    _late(page, held[0], screen_map(5))
    expect(page.locator("#crawl-counts")).to_contain_text("2 screens")


def test_a_new_triage_drops_the_earlier_runs_diagnosis(base_url: str, page: Page) -> None:
    page.goto(base_url + "/?tab=evidence")
    page.get_by_test_id("evidence.history-empty").wait_for()
    jobs = iter(["1", "2"])
    page.route("**/api/triage", lambda r: _json(r, {"jobId": next(jobs)}))
    page.route(
        "**/triage.json",
        lambda r: _json(r, {"summary": "OLD DIAGNOSIS", "category": "timing"}),
    )
    held = _hold(page, r"/api/jobs/\d+/events$")

    open_triage = """async id => {
        const core = await import('/serve.core.mjs');
        let box = document.querySelector('#box');
        if (!box) {
            box = document.body.appendChild(document.createElement('div'));
            box.id = 'box';
            box.innerHTML = '<div id="triagepanel"></div>';
        }
        core.hook('openTriage')(id, {root: box, target: 'demo', scenario: 'smoke.yaml'});
        box.querySelector('#triage-go').click();
    }"""
    page.evaluate(open_triage, "run-a")
    _await(page, held, 1)
    page.evaluate(open_triage, "run-b")
    _await(page, held, 2)
    with contextlib.suppress(Exception):  # the page closed this stream; a late answer may fail
        held[0].fulfill(
            content_type="text/event-stream",
            body='event: log\ndata: OLD LOG\n\nevent: done\ndata: {"ok": true}\n\n',
        )
    held[1].fulfill(content_type="text/event-stream", body="event: log\ndata: NEW LOG\n\n")
    log = page.locator("#box #triage-log")
    expect(log).to_contain_text("NEW LOG")
    expect(log).not_to_contain_text("OLD LOG")
    expect(page.locator("#box #triage-result")).not_to_contain_text("OLD DIAGNOSIS")


@pytest.mark.parametrize(
    ("view", "path"), [("stats", "stats"), ("flaky", "flakiness"), ("usage", "usage")]
)
@pytest.mark.parametrize("old_status", [200, 500])
def test_a_slow_dashboard_does_not_replace_a_newer_one(
    base_url: str, page: Page, view: str, path: str, old_status: int
) -> None:
    def report(text: str, status: int = 200) -> dict[str, Any]:
        return {"status": status, "content_type": "text/html", "body": f"<body>{text}</body>"}

    page.goto(base_url + "/?tab=evidence")
    page.get_by_test_id("evidence.history-empty").wait_for()
    held = _hold(page, rf"/{path}$")

    _hook(page, f"load{view.title()}", None)
    _hook(page, f"load{view.title()}", None)
    _await(page, held, 2)
    host = page.locator(f"#{view}-host")
    held[1].fulfill(**report("newer"))
    expect(host).to_contain_text("newer")
    _settle(page, held[0], **report("older", old_status))
    expect(host).to_contain_text("newer")


@pytest.mark.parametrize("old_status", [200, 500])
def test_a_slow_coverage_map_does_not_replace_a_newer_one(
    base_url: str, page: Page, old_status: int
) -> None:
    page.goto(base_url + "/?tab=evidence")
    page.get_by_test_id("evidence.history-empty").wait_for()
    held = _hold(page, r"/api/coverage$")
    compute = (
        "() => { const t = document.querySelector('#cov-target');"
        " t.innerHTML = '<option>app</option>'; document.querySelector('#cov-go').click(); }"
    )
    page.evaluate(compute)
    page.evaluate(compute)
    _await(page, held, 2)
    host = page.locator("#cov-host")
    _json(held[1], {"html": "<body>newer</body>"})
    expect(host).to_contain_text("newer")
    _settle(
        page,
        held[0],
        status=old_status,
        content_type="application/json",
        body=json.dumps({"html": "<body>older</body>", "error": "older"}),
    )
    expect(host).to_contain_text("newer")
    expect(host).not_to_contain_text("older")


def _png(side: int) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    header = struct.pack(">IIBBBBB", side, side, 8, 0, 0, 0, 0)
    pixels = zlib.compress((b"\x00" + b"\x80" * side) * side)
    return (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")
    )


def test_a_slow_selector_resolve_is_dropped(base_url: str, page: Page) -> None:
    steps = [
        {"action": "tap", "fields": {"id": i}, "stepId": i, "screenshotUrl": "/shot.png"}
        for i in ("one", "two")
    ]
    page.route("**/shot.png", lambda r: r.fulfill(content_type="image/png", body=_png(200)))
    page.route(
        re.compile(r"/api/scenario\?"), lambda r: _json(r, {"yaml": "- name: s", "steps": steps})
    )
    held = _hold(page, r"/api/scenario/resolve$")
    page.goto(base_url + "/?tab=authoring")
    page.locator("#au-scenario option[value*='|']").first.wait_for(state="attached")
    page.get_by_test_id("authoring.mode-edit").click()
    page.click("#au-load")
    shot = page.locator("#au-screenshot")
    shot.wait_for()

    def answer(selector: str) -> dict[str, Any]:
        return {"selector": {"id": selector}, "rung": "id"}

    # A later click on the same step wins over an earlier one.
    shot.click()
    shot.click()
    _await(page, held, 2)
    _json(held[1], answer("newer"))
    expect(page.locator("#au-sel")).to_have_text("#newer")
    _late(page, held[0], answer("older"))
    expect(page.locator("#au-sel")).to_have_text("#newer")

    # An answer for a step no longer on show offers nothing to apply.
    shot.click()
    _await(page, held, 3)
    page.click("#au-next")
    _late(page, held[2], answer("first-step"))
    expect(page.locator("#au-sel")).to_have_text("#newer")
    expect(page.locator("#au-status")).to_have_text("")


def test_a_slow_run_set_read_does_not_narrow_a_newer_one(base_url: str, page: Page) -> None:
    def run(run_id: str) -> dict[str, Any]:
        return {"id": run_id, "ok": True, "passed": 1, "total": 1, "scenarios": []}

    page.route(re.compile(r"/api/runs(\?[^/]*)?$"), lambda r: _json(r, [run("one"), run("two")]))
    held = _hold(page, r"/api/run-set/")
    page.goto(base_url + "/?tab=history&group=g1")
    _await(page, held, 1)

    page.click("#ev-refresh")
    _await(page, held, 2)
    _json(held[1], {"jobs": [{"runId": "one"}, {"runId": "two"}]})
    expect(page.locator("#ev-list .hid")).to_have_text(["one", "two"])
    _late(page, held[0], {"jobs": [{"runId": "one"}]})
    page.fill("#ev-search", "o")  # redraws from the drilldown the late read may have narrowed
    expect(page.locator("#ev-list .hid")).to_have_text(["one", "two"])


def test_a_superseded_report_read_leaves_the_newer_reports_bar(base_url: str, page: Page) -> None:
    def run(run_id: str) -> dict[str, Any]:
        return {"id": run_id, "ok": True, "passed": 1, "total": 1, "scenarios": []}

    page.route(re.compile(r"/api/runs(\?[^/]*)?$"), lambda r: _json(r, [run("one"), run("two")]))
    held = _hold(page, r"/report\.html$")
    page.goto(base_url + "/?tab=evidence")
    page.locator('#ev-list li[data-id="one"] .hid').click()
    _await(page, held, 1)
    page.locator('#ev-list li[data-id="two"] .hid').click()
    _await(page, held, 2)

    held[1].fulfill(content_type="text/html", body="<main>newer report</main>")
    download = page.get_by_test_id("report.download")
    download.wait_for(state="attached")
    _settle(page, held[0], status=404, body="gone")
    expect(download).to_be_attached()
