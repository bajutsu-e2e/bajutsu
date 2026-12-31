"""Check the report's layout and fold highlight in a real Chromium.

A container query and a hidden row's measurements exist only once a browser lays the page out.
Carries the `web` marker like `test_report_logfilter_web.py`.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from bajutsu.common.evidence import Artifact
from bajutsu.common.orchestrator import RunResult, StepOutcome
from bajutsu.common.report import html_report

if importlib.util.find_spec("playwright") is None:
    pytest.skip("Playwright (the web extra) is not installed", allow_module_level=True)

_SID = "00-s1"


@pytest.fixture(scope="module")
def page() -> Iterator[Any]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            yield browser.new_page(viewport={"width": 1440, "height": 900})
        finally:
            browser.close()


def _result(name: str = "s1", *, video: bool) -> RunResult:
    steps = [StepOutcome(index=i, action="tap", ok=True, started_at=float(i)) for i in range(3)]
    artifacts = [Artifact(f"{_SID}/scenario.webm", "video", "driver")] if video else []
    return RunResult(scenario=name, ok=False, steps=steps, artifacts=artifacts)


def _columns(page: Any) -> int:
    tracks: str = page.eval_on_selector(".body", "b => getComputedStyle(b).gridTemplateColumns")
    return len(tracks.split())


@pytest.mark.web
def test_the_columns_stack_by_the_cards_width_not_the_viewports(page: Any) -> None:
    page.set_content(html_report("run1", [_result(video=True)]))
    assert _columns(page) == 2
    # The viewport stays wide, as it does around the Web UI's centre pane.
    page.eval_on_selector("main", "m => { m.style.width = '600px'; }")
    assert _columns(page) == 1


@pytest.mark.web
def test_a_scenario_without_a_recording_takes_one_column(page: Any) -> None:
    page.set_content(html_report("run1", [_result(video=False)]))
    assert _columns(page) == 1


@pytest.mark.web
def test_a_long_unbroken_scenario_name_stays_inside_the_card(page: Any) -> None:
    page.set_content(html_report("run1", [_result("x" * 400, video=False)]))
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


@pytest.mark.web
def test_a_folded_groups_heading_stands_in_for_the_playing_row(page: Any, tmp_path: Path) -> None:
    group = {"tap": {"id": "a"}, "_reportGroup": "login", "_reportGroupId": 0}
    definitions = [{"name": "s1", "steps": [dict(group), dict(group), {"tap": {"id": "a"}}]}]
    result = _result(video=True)
    result.ok = True
    for step in result.steps:
        step.started_at = float(step.index)
    page.set_content(html_report("run1", [result], tmp_path, definitions=definitions))
    page.eval_on_selector("details.scn", "d => { d.open = true; }")
    box = ".rich-scroll"
    page.eval_on_selector(
        box, "b => { b.style.maxHeight = '40px'; b.style.overflow = 'auto'; b.scrollTop = 999; }"
    )
    before = page.eval_on_selector(box, "b => b.scrollTop")
    # No media loads here, so drive the playhead the way the tracker reads it.
    page.eval_on_selector(
        "video",
        """v => {
            Object.defineProperty(v, 'currentTime', { configurable: true, get: () => 1.5 });
            v.dispatchEvent(new Event('seeked'));
        }""",
    )
    head = "tr.grouphead[class*='playing-p']"
    assert page.locator(head).count() == 1
    assert page.eval_on_selector(box, "b => b.scrollTop") == before
    page.click(".grouptoggle")
    assert page.locator(head).count() == 0
    # Fold again, scroll the box elsewhere, then unfold: the playing row comes back into view.
    page.click(".grouptoggle")
    page.eval_on_selector(box, "b => { b.scrollTop = 999; }")
    page.click(".grouptoggle")
    assert page.eval_on_selector(
        "tr.playing",
        """r => {
            const row = r.getBoundingClientRect();
            const view = r.closest('.rich-scroll').getBoundingClientRect();
            return row.top < view.bottom && row.bottom > view.top;
        }""",
    )


@pytest.mark.web
def test_only_failures_hides_a_cancelled_card_and_its_border_is_neutral(page: Any) -> None:
    results = [
        RunResult(scenario="failed", ok=False, steps=[], failure="expect: boom"),
        RunResult(scenario="stopped", ok=False, steps=[], failure="cancelled"),
    ]
    page.set_content(html_report("run1", results))
    borders: list[str] = page.eval_on_selector_all(
        "details.scn", "ds => ds.map(d => getComputedStyle(d).borderTopColor)"
    )
    assert borders[0] != borders[1]
    page.check("[data-act=only-failures]")
    assert page.locator("details.scn .sname").all_inner_texts() == ["failed", "stopped"]
    assert [d.is_visible() for d in page.locator("details.scn").all()] == [True, False]


@pytest.mark.web
def test_a_long_failure_is_clamped_only_while_the_card_is_closed(page: Any) -> None:
    failure = "\n".join(f"line {i}" for i in range(8))
    page.set_content(
        html_report("run1", [RunResult(scenario="s1", ok=False, steps=[], failure=failure)])
    )

    def height() -> float:
        box: float = page.eval_on_selector(".sfail", "e => e.getBoundingClientRect().height")
        return box

    opened = height()
    page.eval_on_selector("details.scn", "d => { d.open = false; }")
    assert height() < opened / 2
