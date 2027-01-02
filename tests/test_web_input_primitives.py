"""Which primitive a web gesture takes per browser kind, and the refusal where none exists."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

import pytest
from _playwright_fakes import fake_page_driver

from bajutsu.common.capability import capability_preflight
from bajutsu.common.config import Effective
from bajutsu.common.config.effective import WebConfig
from bajutsu.common.drivers import base
from bajutsu.common.drivers.playwright import PlaywrightDriver
from bajutsu.common.runner.pipeline import _step_value_problems
from bajutsu.common.scenario import Scenario


def _touch_context(kind: str, device_mode: str) -> tuple[PlaywrightDriver, Any]:
    drv, page = fake_page_driver([])
    drv._browser_kind, drv._device_mode = kind, device_mode
    drv._device_kwargs = {"has_touch": True}
    return drv, page


@pytest.mark.parametrize("kind", ["webkit", "firefox"])
def test_a_touch_context_outside_chromium_swipes_with_the_mouse(kind: str) -> None:
    drv, page = _touch_context(kind, "iPhone 13")
    drv.swipe((5.0, 40.0), (5.0, 10.0))
    assert [c[0] for c in page.mouse.calls] == ["move", "down", "move", "up"]
    assert page.cdp.calls == []


def test_a_touch_context_outside_chromium_wheels_where_the_wheel_exists() -> None:
    drv, page = _touch_context("firefox", "Some touch preset")
    drv.scroll((5.0, 40.0), (5.0, 10.0))
    assert page.mouse.calls == [("move", 5.0, 40.0), ("wheel", 0.0, 30.0)]


def test_a_mobile_webkit_context_refuses_to_scroll() -> None:
    drv, page = _touch_context("webkit", "iPhone 13")
    with pytest.raises(base.UnsupportedAction, match="mobile WebKit"):
        drv.scroll((5.0, 40.0), (5.0, 10.0))
    assert page.mouse.calls == []


@pytest.mark.parametrize(
    ("browser", "device_mode", "expected"),
    [
        ("webkit", "iPhone 13", False),
        ("webkit", "desktop", True),
        ("webkit", "Desktop Safari", True),
        ("chromium", "iPhone 13", True),
        ("firefox", "desktop", True),
    ],
)
def test_can_scroll(browser: str, device_mode: str, expected: bool) -> None:
    assert PlaywrightDriver.can_scroll(browser, device_mode) is expected


def test_scroll_step_locations_names_the_steps_that_scroll() -> None:
    scenario = Scenario.model_validate(
        {
            "name": "x",
            "steps": [
                {"scroll": {"to": {"id": "a"}}},
                {"swipe": {"on": {"id": "a"}, "direction": "up"}},
                {"swipe": {"from": [0, 0], "to": [1, 1]}},
                {"tap": {"id": "a"}},
            ],
        }
    )
    paths = capability_preflight.scroll_step_locations(scenario)
    assert paths == ["step 1", "step 2"]


@pytest.mark.parametrize(("device_mode", "refused"), [("iPhone 13", True), ("desktop", False)])
def test_the_run_preflight_refuses_a_scroll_a_mobile_webkit_target_cannot_do(
    device_mode: str, refused: bool
) -> None:
    eff = cast(
        Effective,
        SimpleNamespace(platform_config=WebConfig(browser="webkit", device_mode=device_mode)),
    )
    scenario = Scenario.model_validate({"name": "x", "steps": [{"scroll": {"to": {"id": "a"}}}]})
    problems = _step_value_problems("playwright", scenario, eff)
    assert ("mobile WebKit" in problems) is refused


def test_a_delayed_mock_makes_the_driver_pump_events() -> None:
    from bajutsu.common.scenario.models.mocks import Mock

    drv, page = fake_page_driver([])
    cast(Any, page).route = lambda *_: None
    drv.network_collector([Mock.model_validate({"match": {"path": "/a"}, "respond": {}})])
    assert not drv.pumps_events()
    drv.network_collector(
        [Mock.model_validate({"match": {"path": "/a"}, "respond": {"delayMs": 5}})]
    )
    assert drv.pumps_events()
