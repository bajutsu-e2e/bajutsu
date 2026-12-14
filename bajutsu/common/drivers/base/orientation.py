"""What a backend reads back about a device's orientation (BE-0585)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class OrientationReading:
    """The device's orientation, and the app screen's size in the backend's own units."""

    orientation: str
    width: float
    height: float
    # A foldable's inner display is wider than tall in portrait, so its shape alone says nothing.
    foldable: bool = False
