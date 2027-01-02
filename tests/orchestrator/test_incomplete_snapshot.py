"""A snapshot that left an iframe out refuses every check that passes on absence."""

from __future__ import annotations

from typing import Any

import pytest
from _fakes.elements import el
from _orch import FakeClock

from bajutsu.common import assertions
from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.orchestrator import _wait
from bajutsu.common.scenario import Assertion, Wait

_ELEMENTS = [el("main", "Main")]


def _check(assertion: dict[str, Any], *, incomplete: bool = True) -> assertions.AssertionResult:
    elements = base.IncompleteElements(_ELEMENTS) if incomplete else list(_ELEMENTS)
    return assertions.evaluate_one(elements, Assertion.model_validate(assertion))


@pytest.mark.parametrize(
    "assertion",
    [
        {"exists": {"sel": {"id": "gone"}, "negate": True}},
        {"count": {"sel": {"id": "gone"}, "equals": 0}},
        {"count": {"sel": {"id": "main"}, "atMost": 1}},
        {"count": {"sel": {"id": "main"}, "equals": 1}},
    ],
)
def test_a_check_passing_on_absence_fails_on_an_incomplete_snapshot(
    assertion: dict[str, Any],
) -> None:
    assert _check(assertion, incomplete=False).ok
    result = _check(assertion)
    assert not result.ok
    assert result.reason == base.INCOMPLETE_REASON


@pytest.mark.parametrize(
    "assertion",
    [
        {"exists": {"sel": {"id": "main"}}},
        {"count": {"sel": {"id": "main"}, "atLeast": 1}},
    ],
)
def test_a_positive_check_stays_valid_on_an_incomplete_snapshot(
    assertion: dict[str, Any],
) -> None:
    assert _check(assertion).ok


class _UnreadFrameDriver(FakeDriver):
    def query(self) -> list[base.Element]:
        return base.IncompleteElements(super().query())


def test_wait_until_gone_times_out_on_an_incomplete_snapshot() -> None:
    wait = Wait.model_validate({"until": {"gone": {"id": "spinner"}}, "timeout": 0.2})
    ok, reason, _ = _wait(_UnreadFrameDriver(list(_ELEMENTS)), wait, FakeClock())
    assert not ok
    assert base.INCOMPLETE_REASON in reason


def test_the_tagged_mark_survives_an_incomplete_snapshot() -> None:
    marked = base.IncompleteTaggedElements(_ELEMENTS)
    assert isinstance(marked, base.TaggedElements)
    assert isinstance(marked, base.IncompleteElements)
