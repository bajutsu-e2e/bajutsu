"""Every step kind the schema declares has a place in each codegen target's table."""

from __future__ import annotations

import pytest

from bajutsu.codegen import playwright, uiautomator, xcuitest
from bajutsu.codegen.common import StepEmitters
from bajutsu.common.scenario import STEP_ACTIONS


@pytest.mark.parametrize(
    "table",
    [xcuitest._STEP_EMITTERS, playwright._STEP_EMITTERS, uiautomator._STEP_EMITTERS],
    ids=["xcuitest", "playwright", "uiautomator"],
)
def test_every_step_kind_is_in_the_table(table: StepEmitters) -> None:
    assert set(table) == set(STEP_ACTIONS)
