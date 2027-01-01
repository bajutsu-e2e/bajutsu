"""How an assertion compares text: equals, contains, or a regular expression."""

from __future__ import annotations

from typing import Self

from pydantic import Field, ValidationInfo, model_validator

from bajutsu.common.scenario.models._base import _Model, check_regex
from bajutsu.common.scenario.models.assertions._non_empty import reject_empty
from bajutsu.common.scenario.models.element_selector import ElementSelector


class TextMatch(_Model):
    """`value` / `label`: exactly one of equals / contains / matches."""

    sel: ElementSelector = Field(description="Selector of the element whose text is read.")
    equals: str | None = Field(default=None, description="The text must equal this.")
    contains: str | None = Field(default=None, description="The text must contain this.")
    matches: str | None = Field(default=None, description="Regex the text must match.")

    @model_validator(mode="after")
    def _one_op(self, info: ValidationInfo) -> Self:
        if sum(o is not None for o in (self.equals, self.contains, self.matches)) != 1:
            raise ValueError(
                "value/label requires exactly one of equals/contains/matches (see docs/reference/scenario/assertions.md)"
            )
        reject_empty(info, contains=self.contains, matches=self.matches)
        if self.matches:
            check_regex(self.matches, "matches")
        return self
