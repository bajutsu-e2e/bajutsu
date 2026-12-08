"""The `type` action: enter text, optionally into a selector and optionally submitting."""

from __future__ import annotations

from pydantic import Field

from bajutsu.common.scenario.models._base import _Model
from bajutsu.common.scenario.models.element_selector import ElementSelector


class TypeText(_Model):
    """`type` action — enter text, optionally into a selector and optionally submitting after."""

    text: str = Field(description="Text to enter.")
    into: ElementSelector | None = Field(
        default=None,
        description="Selector of the field to type into; the focused element when omitted.",
    )
    submit: bool = Field(
        default=False, description="Accepted but not read by any backend: typing does not submit."
    )
