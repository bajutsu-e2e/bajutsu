"""Evaluate `QUERY_JS` in a real headless Chromium to pin which DOM source each tag's `value` reads.

The fast suite can only string-match the script; whether `getAttribute('href')` and friends actually
land in the record needs a real DOM. Like `test_driver_conformance_web.py`, this needs the `web` extra
plus a Chromium binary: the `web` marker keeps it out of `make check`, `web-e2e.yml` runs it, and a
`find_spec` module-skip drops it when Playwright is absent.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Iterator
from typing import Any

import pytest

from bajutsu.common.drivers.dom import QUERY_JS, parse_dom

if importlib.util.find_spec("playwright") is None:
    pytest.skip("Playwright (the web extra) is not installed", allow_module_level=True)

_PAGE = """
<a data-testid="link" href="/docs?q=1">Docs</a>
<a data-testid="anchor">No href</a>
<img data-testid="img" src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" width="10" height="10">
<time data-testid="time" datetime="2026-10-26">Oct 26</time>
<input data-testid="field" value="typed">
<div data-testid="slider" role="slider" aria-valuenow="40" aria-valuetext="40 percent">s</div>
<div data-testid="meter" role="progressbar" aria-valuenow="7">p</div>
<button data-testid="btnslider" role="slider" aria-valuenow="5">b</button>
<input data-testid="range" type="range" value="30" aria-valuenow="99">
<input data-testid="rolerange" type="range" role="slider" value="30" aria-valuenow="99">
<progress data-testid="progress" role="progressbar" max="1" value="0.7" aria-valuenow="0"></progress>
<progress data-testid="busy" role="progressbar" aria-valuetext="Loading"></progress>
<progress data-testid="busyplain" aria-valuetext="Loading"></progress>
<progress data-testid="spinner"></progress>
<meter data-testid="gauge" role="progressbar" min="0" max="10" value="7" aria-valuenow="1"></meter>
<div data-testid="emptytext" role="slider" aria-valuetext="" aria-valuenow="40">e</div>
"""


@pytest.fixture(scope="module")
def page() -> Iterator[Any]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            pg = browser.new_page()
            pg.set_content(_PAGE)
            yield pg
        finally:
            browser.close()


@pytest.mark.web
def test_query_js_reads_each_tags_own_value_source(page: Any) -> None:
    values = {e["identifier"]: e["value"] for e in parse_dom(page.evaluate(QUERY_JS))}
    # The raw attribute, not the resolved `el.href`, so the value does not shift with the host/port.
    assert values["link"] == "/docs?q=1"
    assert values["anchor"] is None
    assert values["img"] == "data:image/gif;base64,R0lGODlhAQABAAAAACw="
    assert values["time"] == "2026-10-26"
    assert values["field"] == "typed"
    assert values["slider"] == "40 percent"
    assert values["meter"] == "7"
    # A role'd widget's ARIA value beats its host element's own empty `value` property...
    assert values["btnslider"] == "5"
    # ...but a native form control keeps its live `value`, role or not: aria-valuenow can lag it.
    assert values["range"] == "30"
    assert values["rolerange"] == "30"
    assert values["progress"] == "0.7"
    # An indeterminate <progress> has no value of its own, so its ARIA text is what it publishes.
    assert values["busy"] == "Loading"
    # ...with or without an explicit role: <progress> carries the progressbar role implicitly.
    assert values["busyplain"] == "Loading"
    # One with no ARIA value publishes nothing, not a determinate-looking 0.
    assert values["spinner"] is None
    assert values["gauge"] == "7"
    # An empty aria-valuetext (an unfilled template) must not hide a published aria-valuenow.
    assert values["emptytext"] == "40"


_LABELLED = """
<label><input data-testid="wrapped" type="radio" name="ship"> Express shipping</label>
<input data-testid="forced" type="checkbox" id="terms"><label for="terms">Accept terms</label>
<input data-testid="aria" type="checkbox" aria-label="Own name" id="a"><label for="a">Label</label>
<label for="email">Email</label><input data-testid="email" id="email">
<label for="size">Size</label><select data-testid="size" id="size"><option>S</option></select>
<label>Country <select data-testid="country"><option>Japan</option><option>USA</option></select></label>
<label>Notes <textarea data-testid="notes">draft text</textarea></label>
<input data-testid="bare" type="checkbox">
<input data-testid="aria-radio" role="radio" type="checkbox">
<label for="pick">Pick</label><button data-testid="pick" id="pick" role="radio"></button>
<label for="go">Confirm</label><button data-testid="go" id="go">Go</button>
<label for="sum">Total</label><output data-testid="sum" id="sum" role="status">42</output>
"""


@pytest.mark.web
def test_query_js_names_a_control_after_its_label_and_reports_toggles_as_switch(
    page: Any,
) -> None:
    """A control takes its first associated `<label>`'s text after `aria-label` (BE-0523).

    Both the wrapping and the `for` association resolve through `el.labels`, so either build of a
    component library's styled control is addressable by the name its user reads. A native checkbox
    or radio reports its type, which the role map turns into `switch`, as for an ARIA toggle.
    """
    page.set_content(_LABELLED)
    elements = {e["identifier"]: e for e in parse_dom(page.evaluate(QUERY_JS)) if e["identifier"]}
    assert elements["wrapped"]["label"] == "Express shipping"
    assert elements["forced"]["label"] == "Accept terms"
    assert elements["aria"]["label"] == "Own name"
    assert elements["email"]["label"] == "Email"
    assert elements["size"]["label"] == "Size"
    # A wrapping label leaves the control's own options and text out of the name.
    assert elements["country"]["label"] == "Country"
    assert elements["notes"]["label"] == "Notes"
    assert elements["bare"]["label"] is None
    assert elements["pick"]["label"] == "Pick"
    # Anything but a form field keeps the name its own content gives it, label or not.
    assert elements["go"]["label"] == "Go"
    assert elements["sum"]["label"] == "42"
    for toggle in ("wrapped", "forced", "bare", "aria-radio"):
        assert elements[toggle]["traits"][0] == "switch"
    # A text field keeps its trait: only a checkbox or radio reports its type.
    assert elements["email"]["traits"][0] == "textField"
