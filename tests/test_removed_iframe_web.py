"""A removed `<iframe>` must not break later reads, against a real headless Chromium.

Only the real client shows the behavior this guards: Playwright keeps a removed iframe in
`child_frames` for the life of the page. Like `test_css_selector_web.py`, the `web` marker keeps it
out of `make check` and `web-e2e.yml` runs it.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from bajutsu.common.drivers.playwright import PlaywrightDriver

if importlib.util.find_spec("playwright") is None:
    pytest.skip("Playwright (the web extra) is not installed", allow_module_level=True)

_PAGE = """
<button data-testid="main">main</button>
<iframe id="f" srcdoc="<button data-testid='inner'>inner</button>"></iframe>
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
