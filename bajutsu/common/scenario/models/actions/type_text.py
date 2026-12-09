"""The `type` action: enter text, optionally into a selector."""

from __future__ import annotations

from pydantic import Field

from bajutsu.common.scenario.models._base import _Model
from bajutsu.common.scenario.models.element_selector import ElementSelector


class TypeText(_Model):
    """`type` action — enter text, optionally into a selector."""

    text: str = Field(description="Text to enter.")
    into: ElementSelector | None = Field(
        default=None,
        description="Selector of the field to type into; the focused element when omitted.",
    )
