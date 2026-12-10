"""A rectangle a visual comparison ignores — a clock, a status bar."""

from __future__ import annotations

from pydantic import Field

from bajutsu.common.scenario.models._base import _Model


class ExcludeRegion(_Model):
    """A rectangular region to ignore during visual comparison (e.g. status bar, clock).

    Coordinates are in screenshot pixels — a fixed box, stable only while the layout is.
    Use `SelectorRegion` to mask by element instead, which survives reflow and resolution changes.
    """

    x: float = Field(description="Left edge in screenshot pixels.")
    y: float = Field(description="Top edge in screenshot pixels.")
    w: float = Field(description="Width in screenshot pixels.")
    h: float = Field(description="Height in screenshot pixels.")
