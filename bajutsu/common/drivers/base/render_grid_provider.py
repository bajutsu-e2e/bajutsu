"""The seam for a backend that can capture the rendered screen as a luminance grid (BE-0547)."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from .render_grid import RenderGrid


@runtime_checkable
class RenderGridProvider(Protocol):
    """A backend that advertises `Capability.RENDER_GRID`.

    A narrow opt-in like `ViewportProvider`, not a `Driver` requirement: a backend without a
    device-side capture does not implement it.
    """

    def render_grid(self, cell_points: int) -> RenderGrid:
        """Capture the screen now, with cells `cell_points` density-independent units on a side."""
        ...
