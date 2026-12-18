"""Run the report's own script in a real Chromium to check the log filter's highlight.

Which characters the filter wraps in `<mark>` is decided by the `input` handler in report.js, so
only executing the page can check it. Needs the `web` extra + a Chromium binary, so like
`test_report_lanes_web.py` it carries the `web` marker (deselected by the fast gate) and skips
outright when Playwright is absent.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from bajutsu.common.evidence import Artifact
from bajutsu.common.orchestrator import RunResult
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
            yield browser.new_page()
        finally:
            browser.close()


def _filter(page: Any, tmp_path: Path, log: str, term: str) -> list[dict[str, Any]]:
    """Load a report whose log panel holds `log`, type `term` into its filter, return each line."""
    (tmp_path / _SID).mkdir(parents=True, exist_ok=True)
    (tmp_path / _SID / "device.log").write_text(log, encoding="utf-8")
    result = RunResult(
        scenario="s1",
        ok=True,
        steps=[],
        artifacts=[Artifact(f"{_SID}/device.log", "deviceLog", "simctl")],
    )
    page.set_content(html_report("run1", [result], tmp_path))
    # A passing scenario renders collapsed, and the log panel sits behind its tab.
    page.eval_on_selector("details.scn", "d => { d.open = true; }")
    page.click(".tab[data-tab=log]")
    page.fill(".logfilter", term)
    lines: list[dict[str, Any]] = page.eval_on_selector_all(
        ".log .ln",
        """ls => ls.map(l => ({
            text: l.textContent,
            hidden: l.classList.contains('hide'),
            marks: [...l.querySelectorAll('mark')].map(m => m.textContent),
        }))""",
    )
    return lines


@pytest.mark.web
def test_highlight_stays_on_the_match_after_a_character_that_lengthens_when_lowercased(
    page: Any, tmp_path: Path
) -> None:
    # U+0130 lowercases to two UTF-16 code units, which used to shift every later highlight on the
    # line one character to the right (#3013).
    lines = _filter(page, tmp_path, "İİ ERROR then error\nplain line\n", "error")
    assert lines[0] == {
        "text": "İİ ERROR then error",
        "hidden": False,
        "marks": ["ERROR", "error"],
    }
    assert lines[1]["hidden"] is True and lines[1]["marks"] == []
    assert page.text_content(".logcount") == "1 lines"


@pytest.mark.web
def test_the_term_is_matched_literally_and_the_line_stays_escaped(
    page: Any, tmp_path: Path
) -> None:
    # The term is text, never a pattern: `.` must not match any character, and markup in the log
    # must come back as text around the highlight.
    lines = _filter(page, tmp_path, "<b>a.c</b> [x]\nabc\n", "A.C")
    assert lines[0] == {"text": "<b>a.c</b> [x]", "hidden": False, "marks": ["a.c"]}
    assert lines[1]["hidden"] is True
    assert _filter(page, tmp_path, "<b>a.c</b> [x]\n", "[x]")[0]["marks"] == ["[x]"]


@pytest.mark.web
def test_clearing_the_term_restores_every_line(page: Any, tmp_path: Path) -> None:
    _filter(page, tmp_path, "İ one\ntwo\n", "one")
    page.fill(".logfilter", "")
    lines = page.eval_on_selector_all(
        ".log .ln", "ls => ls.map(l => [l.innerHTML, l.classList.contains('hide')])"
    )
    assert lines == [["İ one", False], ["two", False]]
    assert page.text_content(".logcount") == "2 lines"
