"""How an assertion compares text: equals, contains, or a regular expression."""

from __future__ import annotations

from typing import Self

from pydantic import Field, model_validator

from bajutsu.common.scenario.models._base import _Model
from bajutsu.common.scenario.models.element_selector import ElementSelector


class TextMatch(_Model):
    """`value` / `label`: exactly one of equals / contains / matches."""

    sel: ElementSelector = Field(description="Selector of the element whose text is read.")
    equals: str | None = Field(default=None, description="The text must equal this.")
    contains: str | None = Field(default=None, description="The text must contain this.")
    matches: str | None = Field(default=None, description="Regex the text must match.")

    @model_validator(mode="after")
    def _one_op(self) -> Self:
        if sum(o is not None for o in (self.equals, self.contains, self.matches)) != 1:
            raise ValueError("value/label requires exactly one of equals/contains/matches (§6.4)")
        return self
