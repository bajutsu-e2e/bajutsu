"""Tests for the scenario action models."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from bajutsu.common.scenario import (
    LongPress,
    Swipe,
)
from bajutsu.common.scenario.models.actions import MAX_LONG_PRESS_SECONDS


def test_swipe_forms() -> None:
    assert Swipe.model_validate({"on": {"id": "list"}, "direction": "up"}).direction == "up"
    assert Swipe.model_validate({"from": [1, 2], "to": [3, 4]}).to == (3, 4)
    with pytest.raises(ValidationError):  # mixing not allowed
        Swipe.model_validate({"on": {"id": "list"}, "from": [1, 2], "to": [3, 4]})


@pytest.mark.parametrize("duration", [0, -1, MAX_LONG_PRESS_SECONDS + 0.5])
def test_long_press_rejects_a_duration_outside_the_range(duration: float) -> None:
    # Backends disagree on a zero or negative hold, and an unbounded one is an uncapped fixed pause.
    with pytest.raises(ValidationError):
        LongPress.model_validate({"sel": {"id": "row"}, "duration": duration})


@pytest.mark.parametrize("duration", [0.1, 2, MAX_LONG_PRESS_SECONDS])
def test_long_press_accepts_a_duration_inside_the_range(duration: float) -> None:
    assert (
        LongPress.model_validate({"sel": {"id": "row"}, "duration": duration}).duration == duration
    )
