"""Run the report's own script in a real Chromium to check the element viewer.

The trees are embedded compressed and built into a table by report.js, so only executing the page
opened from `file://` can show that a reader without a server still gets them.
"""

from __future__ import annotations

import importlib.util
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from bajutsu.common.evidence import Artifact
from bajutsu.common.orchestrator import RunResult, StepOutcome
from bajutsu.common.report import html_report

if importlib.util.find_spec("playwright") is None:
    pytest.skip("Playwright (the web extra) is not installed", allow_module_level=True)


@pytest.fixture(scope="module")
def page() -> Iterator[Any]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            yield browser.new_page()
        finally:
            browser.close()


def _open_report(page: Any, tmp_path: Path) -> None:
    steps = []
    for i, label in enumerate(["<b>first</b>", "second"]):
        name = f"00-s1/step{i}/elements.json"
        (tmp_path / name).parent.mkdir(parents=True)
        element = {
            "identifier": f"home.{i}",
            "label": label,
            "value": None,
            "traits": ["button"],
            "frame": [1.0, 2.0, 30.0, 40.0],
        }
        (tmp_path / name).write_text(json.dumps([element]), encoding="utf-8")
        artifacts = [Artifact(name, "elements", "driver")]
        steps.append(
            StepOutcome(index=i, action="tap", ok=True, started_at=0.0, artifacts=artifacts)
        )
    result = RunResult(scenario="s1", ok=False, steps=steps, expect_results=[], artifacts=[])
    report = tmp_path / "report.html"
    report.write_text(html_report("run1", [result], tmp_path), encoding="utf-8")
    page.goto(report.as_uri())


@pytest.mark.web
def test_the_viewer_builds_each_step_tree_from_a_report_opened_from_disk(
    page: Any, tmp_path: Path
) -> None:
    _open_report(page, tmp_path)
    page.locator(".treebtn").first.click()
    row = page.locator("#tv tr.tvrow")
    row.wait_for()
    assert row.locator("td").all_text_contents() == [
        "home.0",
        "<b>first</b>",  # app content stays text
        "",
        "button",
        "1, 2 · 30×40",
    ]
    assert row.get_attribute("data-w") == "30"
    assert page.text_content(".tvcount") == "1 element"
    page.click(".tv-next")
    page.locator("#tv td.tvid", has_text="home.1").wait_for()
    assert page.locator("#tv tr.tvrow").count() == 1


@pytest.mark.web
def test_a_browser_without_decompression_gets_a_link_to_the_file(page: Any, tmp_path: Path) -> None:
    _open_report(page, tmp_path)
    page.evaluate("delete window.DecompressionStream")
    page.locator(".treebtn").first.click()
    link = page.locator("#tv .tv-tree a")
    link.wait_for()
    assert link.get_attribute("href") == "00-s1/step0/elements.json"
    assert "this browser" in (link.text_content() or "")
