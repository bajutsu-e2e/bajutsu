"""The `css` point-action poll and hit check against a real headless Chromium (BE-0525).

Visibility, the count, and `target.contains(hit)` are all evaluated by the page, so only a real DOM
can pin them: a hidden copy neither counts nor becomes the target, an icon-only target with no name
still detects an overlay sized exactly to it, and a target that renders or uncovers mid-wait is
tapped instead of failed. Like `test_playwright_read_attribute_web.py`, the `web` marker keeps it out
of `make check` and `web-e2e.yml` runs it.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Iterator
from typing import Any

import pytest

from bajutsu.common.drivers import base
from bajutsu.common.drivers.playwright import PlaywrightDriver

if importlib.util.find_spec("playwright") is None:
    pytest.skip("Playwright (the web extra) is not installed", allow_module_level=True)

# Each control records its own click into `window.clicks`, so a test reads which element a tap hit.
_PAGE = """
<style>button { position: absolute; width: 40px; height: 40px; }</style>
<button class="day" style="left:0;top:0" onclick="clicks.push('day')"></button>
<button class="day" style="left:0;top:0;display:none" onclick="clicks.push('hidden')"></button>
<button class="day" style="left:0;top:0;visibility:hidden" onclick="clicks.push('invisible')"></button>
<button class="day" style="left:0;top:0;width:0;height:0;padding:0;border:0" onclick="clicks.push('empty')"></button>
<button class="day" style="left:0;top:0;width:40px;height:0;padding:0;border:0" onclick="clicks.push('flat')"></button>
<button class="far" style="left:0;top:5000px" onclick="clicks.push('far')"></button>
<button class="twin" style="left:100px;top:0"></button>
<button class="twin" style="left:150px;top:0"></button>
<button class="icon" style="left:0;top:100px" onclick="clicks.push('icon')"></button>
<div class="overlay" style="position:absolute;left:0;top:100px;width:40px;height:40px"></div>
<script>window.clicks = [];</script>
"""


@pytest.fixture
def driver() -> Iterator[tuple[PlaywrightDriver, Any]]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page: Any = browser.new_page()
            page.set_content(_PAGE)
            yield PlaywrightDriver("about:blank", page=page), page
        finally:
            browser.close()


@pytest.mark.web
def test_hidden_copies_neither_count_nor_become_the_target(
    driver: tuple[PlaywrightDriver, Any],
) -> None:
    drv, page = driver
    drv.tap({"css": "button.day"}, timeout=2)
    assert page.evaluate("window.clicks") == ["day"]


@pytest.mark.web
def test_two_visible_matches_fail_at_once_with_the_count(
    driver: tuple[PlaywrightDriver, Any],
) -> None:
    drv, _ = driver
    with pytest.raises(base.AmbiguousSelector, match=r"^2 elements matched css 'button\.twin'"):
        drv.tap({"css": "button.twin"}, timeout=30)


@pytest.mark.web
def test_an_overlay_sized_to_a_nameless_target_is_detected(
    driver: tuple[PlaywrightDriver, Any],
) -> None:
    drv, page = driver
    with pytest.raises(base.ElementNotTappable, match="div"):
        drv.tap({"css": "button.icon"}, timeout=0.3)
    assert page.evaluate("window.clicks") == []


@pytest.mark.web
def test_the_tap_waits_for_a_cover_to_clear(driver: tuple[PlaywrightDriver, Any]) -> None:
    drv, page = driver
    page.evaluate("setTimeout(() => document.querySelector('.overlay').remove(), 300)")
    drv.tap({"css": "button.icon"}, timeout=5)
    assert page.evaluate("window.clicks") == ["icon"]


@pytest.mark.web
def test_the_tap_waits_for_a_late_target(driver: tuple[PlaywrightDriver, Any]) -> None:
    drv, page = driver
    page.evaluate(
        "setTimeout(() => {"
        "  const b = document.createElement('button');"
        "  b.className = 'late'; b.style.left = '300px'; b.style.top = '0';"
        "  b.onclick = () => clicks.push('late');"
        "  document.body.appendChild(b);"
        "}, 300)"
    )
    drv.long_press({"css": "button.late"}, 0.0, timeout=5)
    # A long press is a down / up pair, which a <button> reports as a click.
    assert page.evaluate("window.clicks") == ["late"]


@pytest.mark.web
def test_no_match_fails_with_a_zero_count_at_the_timeout(
    driver: tuple[PlaywrightDriver, Any],
) -> None:
    drv, _ = driver
    with pytest.raises(base.ElementNotFound, match="0 visible elements matched"):
        drv.tap({"css": "button.absent"}, timeout=0.3)


@pytest.mark.web
def test_an_invalid_selector_fails_with_the_browser_reason(
    driver: tuple[PlaywrightDriver, Any],
) -> None:
    drv, _ = driver
    with pytest.raises(base.SelectorError, match="invalid css selector"):
        drv.tap({"css": "button["}, timeout=5)


@pytest.mark.web
def test_a_copy_with_zero_height_alone_does_not_count(driver: tuple[PlaywrightDriver, Any]) -> None:
    # Width and height must both be above zero, as Playwright's `visible` requires; a copy with a
    # width but no height would count under the element query's looser either-axis filter.
    drv, page = driver
    drv.double_tap({"css": "button.day"}, timeout=2)
    assert "flat" not in page.evaluate("window.clicks")


@pytest.mark.web
def test_an_off_viewport_target_fails_instead_of_clicking_nothing(
    driver: tuple[PlaywrightDriver, Any],
) -> None:
    # A click off the viewport lands on nothing, and no `scroll` step can name a css target, so the
    # tap fails loudly rather than passing having done nothing.
    drv, page = driver
    with pytest.raises(base.ElementNotTappable, match="outside the viewport"):
        drv.tap({"css": "button.far"}, timeout=0.3)
    assert page.evaluate("window.clicks") == []


# --- BE-0542: `query_css`, the page-side read every non-point `css` position uses ---

_RICH = """
<canvas id="chart" width="80" height="40" aria-label="Sales"></canvas>
<div class="plain" style="width:30px;height:20px">Hello</div>
<div class="plain" style="display:none">gone</div>
<div class="plain" style="width:0;height:0"></div>
<input class="field" data-testid="name" value="ada" style="width:50px;height:20px">
<button class="btn" disabled style="width:40px;height:20px">Go</button>
"""


@pytest.fixture
def rich() -> Iterator[PlaywrightDriver]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page: Any = browser.new_page()
            page.set_content(_RICH)
            yield PlaywrightDriver("about:blank", page=page)
        finally:
            browser.close()


@pytest.mark.web
def test_query_css_reaches_an_element_the_tree_never_lists(rich: PlaywrightDriver) -> None:
    (canvas,) = rich.query_css(["#chart"])
    assert isinstance(canvas, list)
    assert len(canvas) == 1
    assert canvas[0]["label"] is None or canvas[0]["label"] == "Sales"
    assert all(e["identifier"] != "chart" for e in rich.query())


@pytest.mark.web
def test_query_css_counts_only_visible_boxes(rich: PlaywrightDriver) -> None:
    (plain,) = rich.query_css([".plain"])
    assert isinstance(plain, list)
    assert [e["label"] for e in plain] == ["Hello"]


@pytest.mark.web
def test_query_css_builds_fields_as_the_tree_does(rich: PlaywrightDriver) -> None:
    field, button = rich.query_css([".field", ".btn"])
    assert isinstance(field, list) and isinstance(button, list)
    assert field[0]["identifier"] == "name"
    assert field[0]["value"] == "ada"
    assert base.Trait.NOT_ENABLED in button[0]["traits"]


@pytest.mark.web
def test_query_css_reports_an_invalid_string_without_a_browser_fault(
    rich: PlaywrightDriver,
) -> None:
    bad, ok = rich.query_css(["div[", "#chart"])
    assert isinstance(bad, base.SelectorError)
    assert "invalid css selector 'div['" in str(bad)
    assert isinstance(ok, list) and len(ok) == 1


@pytest.mark.web
def test_a_css_selector_drives_a_text_target(rich: PlaywrightDriver) -> None:
    rich.tap({"css": ".field"}, timeout=2)
    rich.type_text("x")
    (field,) = rich.query_css([".field"])
    assert isinstance(field, list)
    assert field[0]["value"] == "adax"


@pytest.mark.web
def test_read_attributes_resolves_a_css_selector_in_the_same_page_call(
    rich: PlaywrightDriver,
) -> None:
    got, one_visible, many, none, bad, plain = rich.read_attributes(
        [
            ({"css": ".field"}, "value"),
            ({"css": ".plain"}, "class"),
            ({"css": "div, input"}, "class"),
            ({"css": ".absent"}, "class"),
            ({"css": "div["}, "class"),
            ({"id": "name"}, "value"),
        ]
    )
    assert got == "ada"
    assert one_visible == "plain"  # the hidden and zero-size twins do not count
    assert isinstance(many, base.AmbiguousSelector)
    assert isinstance(none, base.ElementNotFound)
    assert isinstance(bad, base.SelectorError) and "invalid css selector" in str(bad)
    assert plain == "ada"
