"""The `extract` modifier: capture an element's property into a runtime variable."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from bajutsu.common.scenario.models._base import _Model
from bajutsu.common.scenario.models.element_selector import ElementSelector


class Extract(_Model):
    """Capture a UI element's property into a runtime variable (``vars.*``)."""

    sel: ElementSelector = Field(description="Selector of the element to read.")
    prop: Literal["value", "label", "identifier"] = Field(
        default="value", description="Which property to read: `value`, `label`, or `identifier`."
    )
