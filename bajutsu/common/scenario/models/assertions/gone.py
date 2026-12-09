"""The `gone` assertion: an element has left the screen."""

from __future__ import annotations

from pydantic import Field

from bajutsu.common.scenario.models._base import _Model
from bajutsu.common.scenario.models.element_selector import ElementSelector


class Gone(_Model):
    """`until: { gone: <ElementSelector> }` — wait until a selector no longer matches any element."""

    gone: ElementSelector = Field(description="Selector that must no longer match any element.")
