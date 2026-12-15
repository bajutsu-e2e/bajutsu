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
    # The app's UI orientation, in `UIInterfaceOrientation`'s case names, which swap the two
    # landscapes against the device's. None where the backend does not read it.
    interface: str | None = None
    # Whether this device turns its UI upside down, as an iPad does.
    turns_upside_down: bool = False
