"""The `pinch` action: a two-finger magnify, in or out."""

from __future__ import annotations

from typing import Self

from pydantic import Field, model_validator

from bajutsu.common.scenario.models._base import _Model
from bajutsu.common.scenario.models.element_selector import ElementSelector


class Pinch(_Model):
    """Two-finger magnify. scale > 1 zooms in, 0 < scale < 1 zooms out."""

    sel: ElementSelector = Field(description="Selector of the element to pinch.")
    scale: float = Field(description="Scale factor: above 1 zooms in, between 0 and 1 zooms out.")

    @model_validator(mode="after")
    def _positive(self) -> Self:
        if self.scale <= 0:
            raise ValueError(
                "pinch scale must be positive (>1 zooms in, <1 zooms out) (see docs/reference/scenario/steps-input.md)"
            )
        return self
