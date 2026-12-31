"""The live log pane and the repeating reads, in a real browser.

The `web` marker keeps it out of `make check`.
"""

from __future__ import annotations

import importlib.util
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
def page(tmp_path: Path) -> Iterator[Page]:
    scn_dir, cfg, runs = project(tmp_path)
    server, port = _serve(
        srv.ServeState(scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path)
    )
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{port}")
            page.wait_for_load_state("networkidle")
            yield page
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


# A pane small enough to scroll, and helpers that reach the shipped module.
_SETUP = """async () => {
    const core = await import('/serve.core.mjs');
    const el = document.body.appendChild(document.createElement('pre'));
    el.style.cssText = 'position:fixed;top:0;left:0;width:300px;height:80px;overflow:auto';
    const frames = () => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
    const add = async (from, to) => {
        for (let i = from; i < to; i++) core.appendLine(el, 'line ' + i);
        await frames();
    };
    window.__log = {core, el, add, frames,
        atBottom: () => el.scrollHeight - el.scrollTop - el.clientHeight < 8};
}"""


def _run(page: Page, script: str) -> Any:
    page.evaluate(_SETUP)
    return page.evaluate("async () => { const {core, el, add, frames, atBottom} = __log;" + script)


def test_a_batch_of_lines_lands_as_one_text_node(page: Page) -> None:
    got = _run(
        page,
        """await add(0, 500);
        const first = el.firstChild;
        await add(500, 502);
        return [el.childNodes.length, el.firstChild === first, el.textContent.split('\\n')]; }""",
    )
    assert got == [2, True, [f"line {i}" for i in range(502)]]


def test_clearing_the_pane_drops_the_lines_still_waiting(page: Page) -> None:
    got = _run(
        page,
        """core.appendLine(el, 'old');
        el.textContent = '';
        core.appendLine(el, 'new');
        await frames();
        return el.textContent; }""",
    )
    assert got == "new"


def test_the_pane_follows_only_while_the_reader_is_at_the_bottom(page: Page) -> None:
    got = _run(
        page,
        """await add(0, 100);
        const followed = atBottom();
        el.scrollTop = 40;
        await frames();
        await add(100, 200);
        const held = el.scrollTop;
        el.scrollTop = el.scrollHeight;
        await frames();
        await add(200, 300);
        return [followed, held, atBottom()]; }""",
    )
    assert got == [True, 40, True]


def test_a_pane_hidden_while_following_still_follows_when_shown(page: Page) -> None:
    got = _run(
        page,
        """await add(0, 100);
        el.style.display = 'none';
        await add(100, 200);
        el.style.display = 'block';
        await frames();
        await add(200, 300);
        return atBottom(); }""",
    )
    assert got is True


def test_hiding_a_pane_with_a_scroll_event_pending_does_not_resume_following(page: Page) -> None:
    got = _run(
        page,
        """await add(0, 100);
        el.scrollTop = 40;
        await frames();
        el.scrollTop = 30;
        el.style.display = 'none';
        await frames();
        el.style.display = 'block';
        await add(100, 200);
        return atBottom(); }""",
    )
    assert got is False


def test_a_cleared_pane_follows_again(page: Page) -> None:
    got = _run(
        page,
        """await add(0, 100);
        el.scrollTop = 0;
        await frames();
        el.textContent = '';
        await add(0, 100);
        return atBottom(); }""",
    )
    assert got is True


def test_a_crawl_whose_stream_died_reads_the_map_when_the_tab_returns(page: Page) -> None:
    page.route("**/api/crawl", lambda r: r.fulfill(json={"jobId": "gone", "runId": "r1"}))
    page.route("**/api/jobs/gone/events", lambda r: r.fulfill(status=404))
    reads: list[str] = []
    page.on("request", lambda r: reads.append(r.url) if "/r1/screenmap" in r.url else None)
    page.evaluate(
        """async () => {
            window.tabHidden = true;
            Object.defineProperty(document, 'hidden', {configurable: true, get: () => window.tabHidden});
            const crawl = await import('/serve.crawl.mjs');
            crawl.openPastCrawl({id: 'r1', frontier: 1}, {cont: true});
        }"""
    )
    page.wait_for_function(
        "document.querySelector('#crawl-status').textContent.includes('not reachable') ||"
        " !document.querySelector('#crawl-go').classList.contains('running')"
    )
    page.wait_for_load_state("networkidle")
    before = len(reads)
    with page.expect_request("**/r1/screenmap.json", timeout=5000):
        page.evaluate(
            "window.tabHidden = false; document.dispatchEvent(new Event('visibilitychange'))"
        )
    assert len(reads) == before + 1
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_load_state("networkidle")
    assert len(reads) == before + 1  # the one read owed was made; a dead job owes no more


def test_a_hidden_tab_reads_nothing_and_refreshes_when_shown(page: Page) -> None:
    got = _run(
        page,
        """let hidden = true;
        Object.defineProperty(document, 'hidden', {configurable: true, get: () => hidden});
        let polls = 0, once = 0;
        core.pollWhileVisible(() => polls++, 20);
        core.whenVisible(() => once++);
        await new Promise(r => setTimeout(r, 100));
        const paused = [polls, once];
        hidden = false;
        document.dispatchEvent(new Event('visibilitychange'));
        const resumed = [polls, once];
        document.dispatchEvent(new Event('visibilitychange'));
        return [paused, resumed, once]; }""",
    )
    assert got == [[0, 0], [1, 1], 1]


def _keep(held: list[Route], route: Route) -> None:
    """Hold a request unanswered for the test to answer later."""
    held.append(route)


def test_an_owed_read_is_dropped_by_a_return_that_cannot_make_it(page: Page) -> None:
    page.route("**/api/crawl", lambda r: r.fulfill(json={"jobId": "gone", "runId": "r1"}))
    events: list[Route] = []
    page.route("**/api/jobs/gone/events", lambda route: _keep(events, route))
    reads: list[str] = []
    page.on("request", lambda r: reads.append(r.url) if "/r1/screenmap" in r.url else None)
    with page.expect_request("**/api/jobs/gone/events"):
        page.evaluate(
            """async () => {
                window.tabHidden = false;
                Object.defineProperty(document, 'hidden', {configurable: true, get: () => window.tabHidden});
                window.crawl = await import('/serve.crawl.mjs');
                window.crawl.openPastCrawl({id: 'r1', frontier: 1}, {cont: true});
            }"""
        )
    # A past crawl borrows the graph, then the stream dies behind a hidden tab.
    page.evaluate("window.crawl.openPastCrawl({id: 'r2', frontier: 0}); window.tabHidden = true")
    events[0].fulfill(status=404)
    page.wait_for_function("!document.querySelector('#crawl-go').classList.contains('running')")
    page.wait_for_load_state("networkidle")
    back = "window.tabHidden = false; document.dispatchEvent(new Event('visibilitychange'))"
    page.evaluate(back)  # the history view holds the graph, so this return reads nothing
    page.evaluate("document.querySelector('#crawl-pastbadge').click()")
    page.wait_for_load_state("networkidle")
    before = len(reads)
    page.evaluate(back)
    page.wait_for_timeout(500)  # nothing should follow, so there is no condition to wait for
    assert len(reads) == before
