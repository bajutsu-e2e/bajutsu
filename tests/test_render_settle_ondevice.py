"""BE-0547's on-device check on the iOS Simulator (never in the fast gate)."""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
import render_settle_ondevice_cases as cases

pytestmark = [pytest.mark.ondevice]

_udid = os.environ.get("BAJUTSU_CONFORMANCE_UDID")
if not _udid:
    pytest.skip(
        "needs BAJUTSU_CONFORMANCE_UDID (a booted Simulator with the showcase app built)",
        allow_module_level=True,
    )
UDID: str = _udid


@pytest.fixture
def app() -> Iterator[cases.Showcase]:
    showcase = cases.Showcase("xcuitest", UDID, "showcase-swiftui")
    try:
        yield showcase
    finally:
        showcase.close()


def test_a_wait_returns_once_a_transition_ends(app: cases.Showcase) -> None:
    cases.check_a_wait_returns_once_a_transition_ends(app)


def test_a_wait_fails_naming_the_area_that_keeps_changing(app: cases.Showcase) -> None:
    cases.check_a_wait_fails_naming_the_area_that_keeps_changing(app)


def test_a_scroll_judges_a_screen_with_a_caret(app: cases.Showcase) -> None:
    cases.check_a_scroll_judges_a_screen_with_a_caret(app)
