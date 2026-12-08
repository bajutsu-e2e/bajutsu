"""The `while` step: a bounded loop that repeats a body while an assertion holds (BE-0566)."""

from __future__ import annotations

from pydantic import Field

from bajutsu.common.scenario.models._base import _Model
from bajutsu.common.scenario.models.assertions import Assertion

from .step import Step

# The grammar's ceiling: a reviewer reads the worst case off the diff, so it must stay finite.
MAX_WHILE_ITERATIONS = 100


class While(_Model):
    """Repeat ``steps`` while ``condition`` holds, at most ``maxIterations`` times.

    The condition is read fresh before every run of the body, the same single read `if` uses. A
    condition still true after the last allowed run fails the step rather than passing.
    """

    condition: Assertion
    max_iterations: int = Field(alias="maxIterations", ge=1, le=MAX_WHILE_ITERATIONS)
    steps: list[Step] = Field(min_length=1)
