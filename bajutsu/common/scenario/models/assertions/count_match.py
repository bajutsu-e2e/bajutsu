"""The `count` assertion: how many elements a selector resolves to."""

from __future__ import annotations

from typing import Self

from pydantic import Field, model_validator

from bajutsu.common.scenario.models._base import Count, _Model
from bajutsu.common.scenario.models.element_selector import ElementSelector


class CountMatch(_Model):
    """`count`: exactly one of equals / atLeast / atMost."""

    sel: ElementSelector = Field(description="Selector whose matches are counted.")
    equals: Count | None = Field(default=None, description="The number of matches must equal this.")
    at_least: Count | None = Field(
        default=None, alias="atLeast", description="The number of matches must be at least this."
    )
    at_most: Count | None = Field(
        default=None, alias="atMost", description="The number of matches must be at most this."
    )

    @model_validator(mode="after")
    def _one_op(self) -> Self:
        if sum(o is not None for o in (self.equals, self.at_least, self.at_most)) != 1:
            raise ValueError(
                "count requires exactly one of equals/atLeast/atMost (see docs/reference/scenario/assertions.md)"
            )
        return self
