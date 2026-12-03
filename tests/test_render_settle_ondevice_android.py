"""BE-0547's on-device check on an Android emulator (never in the fast gate)."""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
import render_settle_ondevice_cases as cases

pytestmark = [pytest.mark.ondevice]

_serial = os.environ.get("BAJUTSU_CONFORMANCE_SERIAL")
if not _serial:
    pytest.skip(
        "needs BAJUTSU_CONFORMANCE_SERIAL (a booted emulator, showcase and resident server built)",
        allow_module_level=True,
    )
SERIAL: str = _serial


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> Iterator[cases.Showcase]:
    # The suite's autouse fixture pins a fresh clone with no resident server (BE-0245); the grid
    # comes from that server, so ask for it here.
    monkeypatch.setenv("BAJUTSU_ADB_RESIDENT", "1")
    showcase = cases.Showcase("adb", SERIAL, "showcase-compose")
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
