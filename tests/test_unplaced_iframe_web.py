"""Which iframes mark a snapshot incomplete, against a real headless Chromium.

The split between an iframe that draws nothing and one a transform keeps from being placed lives in
page script, so only a real engine shows it. The `web` marker keeps this out of `make check`.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Iterator
from typing import Any

import pytest

from bajutsu.common import assertions
from bajutsu.common.drivers import base
from bajutsu.common.drivers.playwright import PlaywrightDriver
from bajutsu.common.scenario import Assertion

if importlib.util.find_spec("playwright") is None:
    pytest.skip("Playwright (the web extra) is not installed", allow_module_level=True)


@pytest.fixture
def page() -> Iterator[Any]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            yield browser.new_page()
        finally:
            browser.close()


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
