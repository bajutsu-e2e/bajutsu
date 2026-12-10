"""The tagged query against a real headless Chromium (BE-0577).

Visibility, the element name, nested `<iframe>` documents, and the hit check are all evaluated by
the page, so only a real DOM pins them. Like `test_css_selector_web.py`, the `web` marker keeps it
out of `make check`; `web-e2e.yml` runs it.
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

# A page whose structure carries no `data-testid`: a dialog with a heading and a button, a nav, a
# hidden copy of each, an overlay that shares a button's rect and name, and an iframe with a heading of its own.
_PAGE = """
<style>
  nav { height: 30px }
  dialog { position: absolute; left: 50px; top: 80px; width: 200px; height: 120px }
  .wrap { position: absolute; left: 300px; top: 80px; width: 80px; height: 30px }
  .wrap button { width: 80px; height: 30px; padding: 0; border: 0 }
</style>
<nav>menu</nav>
<nav style="display:none">hidden menu</nav>
<dialog open><h2>Confirm</h2><button onclick="clicks.push('ok')">OK</button></dialog>
<dialog style="visibility:hidden"><h2>Ghost</h2></dialog>
<div class="wrap"><button data-testid="wrapped" onclick="clicks.push('wrapped')">Go</button></div>
<button id="under" style="position:absolute;left:400px;top:80px;width:60px;height:30px;padding:0;border:0">Go</button>
<div id="cover" style="position:absolute;left:400px;top:80px;width:60px;height:30px">Go</div>
<iframe srcdoc="<h3>Inner</h3>" style="position:absolute;top:300px;left:0;width:200px;height:100px"></iframe>
<canvas style="position:absolute;top:420px;left:0;width:50px;height:50px"></canvas>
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


def _tagged(drv: PlaywrightDriver) -> list[base.Element]:
    drv.set_tagged_reads(True)
    return drv.query()


@pytest.mark.web
def test_the_page_query_alone_never_lists_a_dialog_or_a_nav(
    driver: tuple[PlaywrightDriver, Any],
) -> None:
    drv, _ = driver
    elements = drv.query()
    assert not isinstance(elements, base.TaggedElements)
    assert not any(e.get("tagOnly") for e in elements)


@pytest.mark.web
def test_a_tag_selector_reaches_elements_the_page_query_does_not_list(
    driver: tuple[PlaywrightDriver, Any],
) -> None:
    drv, _ = driver
    snap = _tagged(drv)
    assert isinstance(snap, base.TaggedElements)
    for name in ("nav", "dialog", "h2", "canvas"):
        assert len(base.find_all(snap, {"tag": name})) == 1, name


@pytest.mark.web
def test_a_hidden_element_does_not_count(driver: tuple[PlaywrightDriver, Any]) -> None:
    drv, _ = driver
    snap = _tagged(drv)
    # Two `<nav>` and two `<dialog>` exist, one of each hidden; the hidden `h2` is not listed either.
    assert len(base.find_all(snap, {"tag": "nav"})) == 1
    assert [e["label"] for e in base.find_all(snap, {"tag": "h2"})] == ["Confirm"]


@pytest.mark.web
def test_tag_combines_with_label_and_within(driver: tuple[PlaywrightDriver, Any]) -> None:
    drv, _ = driver
    snap = _tagged(drv)
    sel: base.Selector = {"tag": "h2", "label": "Confirm", "within": {"tag": "dialog"}}
    assert len(base.find_all(snap, sel)) == 1
    assert base.find_all(snap, {"tag": "h2", "label": "Confirm", "within": {"tag": "nav"}}) == []


@pytest.mark.web
def test_the_read_follows_iframes_the_page_query_walks(
    driver: tuple[PlaywrightDriver, Any],
) -> None:
    drv, _ = driver
    snap = _tagged(drv)
    (inner,) = base.find_all(snap, {"tag": "h3"})
    assert inner["label"] == "Inner" and inner["frame"][1] >= 300


@pytest.mark.web
def test_a_tag_selector_without_the_mode_still_resolves_for_a_tap(
    driver: tuple[PlaywrightDriver, Any],
) -> None:
    drv, page = driver
    drv.tap({"tag": "button", "within": {"tag": "dialog"}})
    assert page.evaluate("clicks") == ["ok"]


@pytest.mark.web
def test_ambiguous_tags_fail_fast_and_index_picks_one(
    driver: tuple[PlaywrightDriver, Any],
) -> None:
    drv, page = driver
    with pytest.raises(base.AmbiguousSelector):
        drv.tap({"tag": "button"})
    drv.tap({"tag": "button", "id": "wrapped"})
    assert page.evaluate("clicks") == ["wrapped"]


@pytest.mark.web
def test_the_hit_check_pins_the_element_name_so_a_same_named_cover_is_not_the_target(
    driver: tuple[PlaywrightDriver, Any],
) -> None:
    # The `div` overlay shares the button's rect and its accessible name, so a rect-and-name match
    # alone would call the overlay the target; the tag is what tells them apart.
    drv, _ = driver
    snap = _tagged(drv)
    (button,) = [e for e in base.find_all(snap, {"tag": "button"}) if e["frame"][0] == 400.0]
    hit = drv._point_hits(base.frame_center(button["frame"]), button)
    assert hit.ok is False
    (cover,) = [e for e in base.find_all(snap, {"tag": "div"}) if e["frame"][0] == 400.0]
    assert drv._point_hits(base.frame_center(cover["frame"]), cover).ok is True


@pytest.mark.web
def test_the_attribute_read_resolves_a_tag_selector_in_the_same_call(
    driver: tuple[PlaywrightDriver, Any],
) -> None:
    drv, _ = driver
    out = drv.read_attributes(
        [({"tag": "dialog"}, "open"), ({"id": "wrapped"}, "data-testid"), ({"tag": "table"}, "x")]
    )
    assert out[0] == ""
    assert out[1] == "wrapped"
    assert isinstance(out[2], base.ElementNotFound)


@pytest.mark.web
def test_a_page_with_no_tagged_element_still_yields_a_tagged_snapshot() -> None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page: Any = browser.new_page()
            page.set_content("<html><body></body></html>")
            drv = PlaywrightDriver("about:blank", page=page)
            drv.set_tagged_reads(True)
            snap = drv.query()
            assert isinstance(snap, base.TaggedElements)
            assert base.find_all(snap, {"tag": "dialog"}) == []
        finally:
            browser.close()
