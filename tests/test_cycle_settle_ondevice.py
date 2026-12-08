"""BE-0562's on-device check on the iOS Simulator (never in the fast gate)."""

from __future__ import annotations

import os
from collections.abc import Iterator

import cycle_settle_ondevice_cases as cases
import pytest

pytestmark = [pytest.mark.ondevice]

_udid = os.environ.get("BAJUTSU_CONFORMANCE_UDID")
if not _udid:
    pytest.skip(
        "needs BAJUTSU_CONFORMANCE_UDID (a booted Simulator with the showcase app built)",
        allow_module_level=True,
    )
UDID: str = _udid


@pytest.fixture
def app(request: pytest.FixtureRequest) -> Iterator[cases.CycleScreen]:
    screen = cases.CycleScreen("xcuitest", UDID, "showcase-swiftui", request.param)
    try:
        yield screen
    finally:
        screen.close()


@pytest.mark.parametrize("app", ["blink"], indirect=True)
def test_render_settled_passes_on_a_blink_it_used_to_fail(app: cases.CycleScreen) -> None:
    cases.check_render_settled_passes_on_a_blink_it_used_to_fail(app)


@pytest.mark.parametrize("app", ["blink"], indirect=True)
def test_settled_returns_about_one_window_into_a_blink(app: cases.CycleScreen) -> None:
    cases.check_settled_returns_about_one_window_into_a_blink(app)


@pytest.mark.parametrize("app", ["pulse"], indirect=True)
def test_render_settled_passes_on_a_stepped_pulse(app: cases.CycleScreen) -> None:
    cases.check_render_settled_passes_on_a_stepped_pulse(app)


@pytest.mark.parametrize("app", ["progress"], indirect=True)
def test_neither_wait_returns_before_a_bar_stops_filling(app: cases.CycleScreen) -> None:
    cases.check_neither_wait_returns_before_a_bar_stops_filling(app)
