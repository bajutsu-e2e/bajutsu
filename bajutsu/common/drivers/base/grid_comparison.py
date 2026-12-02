"""How much of the rendered screen differs between two luminance grids (BE-0547).

Arithmetic over captured bytes only, so a verdict built on it stays deterministic.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .render_grid import RenderGrid


@dataclass(frozen=True)
class ChangedArea:
    """The part of the screen that differs between two grids."""

    # Changed cells as a fraction of all cells, from 0.0 to 1.0.
    fraction: float
    # The box around the changed cells as (column, row, columns, rows), or `None` with no change.
    box: tuple[int, int, int, int] | None


def cell_edge(cell_points: int, scale: float) -> int:
    """The edge of one cell in the unit of element frames, given the backend's units per point.

    A backend that works in pixels rounds the cell to whole pixels before it captures, so a box or a
    region converted with the unrounded product would drift by a fraction of a cell per cell.
    """
    return max(1, round(cell_points * scale))


def changed_area(
    a: RenderGrid, b: RenderGrid, tolerance: int, region: tuple[int, int, int, int] | None = None
) -> ChangedArea:
    """Compare two captures cell by cell.

    Args:
        a: The earlier grid.
        b: The later grid; the box of a full change is measured on this one.
        tolerance: A cell counts as changed only when its luminance differs by *more* than this,
            which absorbs rendering noise.
        region: (column, row, columns, rows) to compare alone, its fraction taken over those cells;
            clipped to the grid. None compares the whole screen.

    Returns:
        The changed area. Grids of different shapes, or of different cell sizes, count as a full
        change; the former covers a rotation between captures.
    """
    if (a.cell_points, a.columns, a.rows) != (b.cell_points, b.columns, b.rows):
        return ChangedArea(1.0, (0, 0, b.columns, b.rows))
    cells: Sequence[int] = range(len(b.luma))
    if region is not None:
        left, top, width, height = region
        cells = [
            row * b.columns + column
            for row in range(max(0, top), min(b.rows, top + height))
            for column in range(max(0, left), min(b.columns, left + width))
        ]
        if not cells:
            # A region wholly outside the grid says nothing about the screen, so it counts as a full
            # change, as a shape mismatch does, rather than reading as a still one.
            return ChangedArea(1.0, (0, 0, b.columns, b.rows))
    changed = [i for i in cells if abs(a.luma[i] - b.luma[i]) > tolerance]
    if not changed:
        return ChangedArea(0.0, None)
    columns = [i % b.columns for i in changed]
    left, right = min(columns), max(columns)
    # Indices ascend in row order, so the first and last changed cells bound the rows.
    top, bottom = changed[0] // b.columns, changed[-1] // b.columns
    return ChangedArea(len(changed) / len(cells), (left, top, right - left + 1, bottom - top + 1))
