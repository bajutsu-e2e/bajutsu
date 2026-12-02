"""The `type` action: enter text, optionally into a selector and optionally submitting."""

from __future__ import annotations

from bajutsu.common.scenario.models._base import _Model
from bajutsu.common.scenario.models.element_selector import ElementSelector


class TypeText(_Model):
    """`type` action — enter text, optionally into a selector and optionally submitting after."""

    text: str
    into: ElementSelector | None = None
    submit: bool = False
