"""Iframes that are removed or cannot be placed, against a real headless Chromium.

Only the real client shows what these guard: Playwright keeps a removed iframe in `child_frames`
for the life of the page, and the split between an iframe that draws nothing and one a transform
keeps from being placed lives in page script. Like `test_css_selector_web.py`, the `web` marker
keeps them out of `make check` and `web-e2e.yml` runs them.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from bajutsu.common import assertions
from bajutsu.common.drivers import base
from bajutsu.common.drivers.playwright import PlaywrightDriver
from bajutsu.common.scenario import Assertion

if importlib.util.find_spec("playwright") is None:
    pytest.skip("Playwright (the web extra) is not installed", allow_module_level=True)

_PAGE = """
<button data-testid="main">main</button>
<iframe id="f" srcdoc="<button data-testid='inner'>inner</button>"></iframe>
"""


@pytest.fixture
def page() -> Iterator[Any]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            yield browser.new_page()
        finally:
            browser.close()


@pytest.fixture
def driver(page: Any) -> tuple[PlaywrightDriver, Any]:
    page.set_content(_PAGE)
    return PlaywrightDriver("about:blank", page=page), page


def _ids(drv: PlaywrightDriver) -> list[str | None]:
    return [el["identifier"] for el in drv.query() if el["identifier"]]


@pytest.mark.web
def test_query_reads_the_page_after_its_iframe_is_removed(
    driver: tuple[PlaywrightDriver, Any],
) -> None:
    drv, page = driver
    assert _ids(drv) == ["main", "inner"]
    page.evaluate("document.getElementById('f').remove()")
    assert _ids(drv) == ["main"]


@pytest.mark.web
def test_full_page_capture_works_after_an_iframe_is_removed(
    driver: tuple[PlaywrightDriver, Any], tmp_path: Path
) -> None:
    drv, page = driver
    page.evaluate("document.getElementById('f').remove()")
    drv.capture_full_page(str(tmp_path / "page.png"), max_pixels=50_000_000)
    assert (tmp_path / "page.png").exists()


def _read(page: Any, style: str, wrapper: str = "") -> list[base.Element]:
    page.set_content(
        f'<div style="{wrapper}"><iframe style="{style}" '
        "srcdoc=\"<button data-testid='inner'>inner</button>\"></iframe></div>"
    )
    return PlaywrightDriver("about:blank", page=page).query()


@pytest.mark.web
@pytest.mark.parametrize(
    ("style", "wrapper"),
    [
        ("transform: scale(0.5)", ""),
        ("", "transform: rotate(180deg)"),
        ("scale: 0.8", ""),
        ("zoom: 2", ""),
    ],
)
def test_not_exists_fails_over_a_drawn_iframe_that_cannot_be_placed(
    page: Any, style: str, wrapper: str
) -> None:
    elements = _read(page, style, wrapper)
    result = assertions.evaluate_one(
        elements, Assertion.model_validate({"exists": {"sel": {"id": "inner"}, "negate": True}})
    )
    assert not result.ok
    assert result.reason == base.INCOMPLETE_REASON


@pytest.mark.web
@pytest.mark.parametrize(
    ("style", "wrapper"),
    [
        ("display: none", ""),
        ("visibility: hidden", ""),
        ("", "display: none"),
        ("width: 0; height: 0", ""),
        ("transform: scale(0)", ""),
        ("width: 0; height: 0; transform: rotate(45deg)", ""),
    ],
)
def test_an_iframe_that_draws_nothing_leaves_the_snapshot_complete(
    page: Any, style: str, wrapper: str
) -> None:
    assert not isinstance(_read(page, style, wrapper), base.IncompleteElements)


@pytest.mark.web
def test_a_translated_iframe_is_read(page: Any) -> None:
    elements = _read(page, "transform: translate(10px, 10px)")
    assert "inner" in [el["identifier"] for el in elements]
    assert not isinstance(elements, base.IncompleteElements)
