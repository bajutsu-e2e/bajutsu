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

    def render_clock_ms(self) -> int | None:
        """The clock `RenderGrid.captured_at` counts on, read now; None if it cannot be read.

        The runner takes it right after an actuation, so a later wait's onset window is measured on
        the same clock as its captures.
        """
        ...
