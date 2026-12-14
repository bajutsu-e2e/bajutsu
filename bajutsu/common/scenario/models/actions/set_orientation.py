"""The `setOrientation` action's value: the orientations a scenario can name (BE-0585)."""

from __future__ import annotations

from typing import Literal

# The device's orientation with `XCUIDevice`'s meaning: `landscapeLeft` puts the home indicator on
# the right.
Orientation = Literal["portrait", "portraitUpsideDown", "landscapeLeft", "landscapeRight"]
