"""The `if` step: deterministic conditional execution."""

from __future__ import annotations

from pydantic import Field

from bajutsu.common.scenario.models._base import _Model
from bajutsu.common.scenario.models.assertions import Assertion

from .step import Step


class If(_Model):
    """Conditional execution.

    Evaluate an assertion as the condition, then run ``then`` steps if it passes or ``else`` steps
    otherwise.
    """

    condition: Assertion = Field(description="Assertion read once to choose a branch.")
    then: list[Step] = Field(
        default_factory=list, description="Steps run when the condition passes."
    )
    else_: list[Step] | None = Field(
        default=None, alias="else", description="Steps run when the condition does not pass."
    )
