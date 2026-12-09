"""The `rotate` action: a two-finger rotation by an angle."""

from __future__ import annotations

from pydantic import Field

from bajutsu.common.scenario.models._base import _Model
from bajutsu.common.scenario.models.element_selector import ElementSelector


class Rotate(_Model):
    """Two-finger rotation. radians > 0 rotates clockwise."""

    sel: ElementSelector = Field(description="Selector of the element to rotate.")
    radians: float = Field(description="Rotation angle; a positive angle rotates clockwise.")
