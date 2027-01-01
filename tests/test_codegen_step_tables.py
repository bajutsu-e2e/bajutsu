"""Every step kind the schema declares has a place in each codegen target's table."""

from __future__ import annotations

from typing import get_args, get_type_hints

import pytest

from bajutsu.codegen import playwright, uiautomator, xcuitest
from bajutsu.codegen.common import StepEmitters, unsupported_step
from bajutsu.common.scenario import STEP_ACTIONS, Step


@pytest.mark.parametrize(
    "table",
    [xcuitest._STEP_EMITTERS, playwright._STEP_EMITTERS, uiautomator._STEP_EMITTERS],
    ids=["xcuitest", "playwright", "uiautomator"],
)
def test_every_step_kind_is_in_the_table(table: StepEmitters) -> None:
    assert set(table) == set(STEP_ACTIONS)


@pytest.mark.parametrize(
    "table",
    [xcuitest._STEP_EMITTERS, playwright._STEP_EMITTERS, uiautomator._STEP_EMITTERS],
    ids=["xcuitest", "playwright", "uiautomator"],
)
def test_every_emitter_takes_the_action_its_key_names(table: StepEmitters) -> None:
    # The table's value type accepts any emitter under any key, so pin each row here.
    for kind, emit in table.items():
        if emit is unsupported_step:
            continue
        param = next(hint for name, hint in get_type_hints(emit).items() if name != "return")
        annotation = Step.model_fields[kind].annotation
        assert param == annotation or param in get_args(annotation), kind
