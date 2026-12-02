"""Generated code never passes `renderSettled` off as a backend's own auto-wait (BE-0547)."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from bajutsu.codegen import playwright, uiautomator, xcuitest
from bajutsu.common.scenario import Step, Wait

_WAIT = Wait.model_validate({"until": "renderSettled", "timeout": 5})


@pytest.mark.parametrize("emit", [playwright._emit_wait, uiautomator._emit_wait])
def test_the_wait_is_left_as_a_todo(emit: Callable[[Wait], list[str]]) -> None:
    (line,) = emit(_WAIT)
    assert line.startswith("// TODO: wait until renderSettled")


def test_xcuitest_leaves_a_todo_too() -> None:
    step = Step.model_validate({"wait": {"until": "renderSettled", "timeout": 5}})

    (line,) = xcuitest._emit_step(step)

    assert line.startswith("// TODO: wait until renderSettled")
