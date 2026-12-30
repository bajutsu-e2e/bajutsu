"""`selectOption` and delayed mocks against a real headless Chromium.

Both behaviours live in the browser (event order, `:disabled`, request timing), which no fake page
shows. The `web` marker keeps this out of `make check`.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Iterator
from typing import Any

import pytest

from bajutsu.common.drivers import base
from bajutsu.common.drivers.playwright import PlaywrightDriver
from bajutsu.common.scenario.models.mocks import Mock

if importlib.util.find_spec("playwright") is None:
    pytest.skip("Playwright (the web extra) is not installed", allow_module_level=True)

_SELECTS = """
<select data-testid="s">
  <option value="a">a</option><option value="b">b</option>
  <option value="off" disabled>off</option>
  <optgroup label="g" disabled><option value="grouped">grouped</option></optgroup>
</select>
<fieldset disabled><select data-testid="locked"><option value="a">a</option></select></fieldset>
<script>
  window.events = [];
  for (const type of ['input', 'change'])
    document.querySelector('[data-testid=s]').addEventListener(type, () => events.push(type));
</script>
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


@pytest.mark.web
def test_select_option_fires_input_then_change(page: Any) -> None:
    page.set_content(_SELECTS)
    PlaywrightDriver("about:blank", page=page).select_option({"id": "s"}, "b")
    assert page.evaluate("window.events") == ["input", "change"]


@pytest.mark.web
@pytest.mark.parametrize(("testid", "value"), [("s", "off"), ("s", "grouped"), ("locked", "a")])
def test_select_option_refuses_what_a_user_could_not_pick(
    page: Any, testid: str, value: str
) -> None:
    page.set_content(_SELECTS)
    with pytest.raises(base.ElementNotFound, match="disabled"):
        PlaywrightDriver("about:blank", page=page).select_option({"id": testid}, value)
    assert page.evaluate("window.events") == []


@pytest.mark.web
def test_a_delayed_mock_holds_only_its_own_response(page: Any) -> None:
    driver = PlaywrightDriver("about:blank", page=page)
    collector = driver.network_collector(
        [
            Mock.model_validate(
                {"match": {"path": "/"}, "respond": {"body": "<p>x</p>", "delayMs": 50}}
            ),
            Mock.model_validate(
                {"match": {"path": "/slow"}, "respond": {"body": "s", "delayMs": 1500}}
            ),
            Mock.model_validate(
                {"match": {"path": "/fast"}, "respond": {"body": "f", "delayMs": 100}}
            ),
        ]
    )
    page.goto("http://mock.test/")
    page.evaluate(
        "() => { window.done = [];"
        " for (const u of ['/slow', '/fast']) fetch(u).then(() => window.done.push(u)); }"
    )
    # The page still runs while both responses are held.
    assert page.evaluate("window.done") == []
    driver.idle(0.5)
    assert page.evaluate("window.done") == ["/fast"]
    driver.idle(2.0)
    assert page.evaluate("window.done") == ["/fast", "/slow"]
    assert [ex.path for ex in collector.snapshot()][-2:] == ["/fast", "/slow"]
