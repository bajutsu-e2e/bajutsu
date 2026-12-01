"""How much of the rendered screen differs between two luminance grids (BE-0547).

Arithmetic over captured bytes only, so a verdict built on it stays deterministic.
"""

from __future__ import annotations

from dataclasses import dataclass

from .render_grid import RenderGrid


@dataclass(frozen=True)
class ChangedArea:
    """The part of the screen that differs between two grids."""

    # Changed cells as a fraction of all cells, from 0.0 to 1.0.
    fraction: float
    # The box around the changed cells as (column, row, columns, rows), or `None` with no change.
    box: tuple[int, int, int, int] | None


def changed_area(a: RenderGrid, b: RenderGrid, tolerance: int) -> ChangedArea:
    """Compare two captures cell by cell.

    Args:
        a: The earlier grid.
        b: The later grid; the box of a full change is measured on this one.
        tolerance: A cell counts as changed only when its luminance differs by *more* than this,
            which absorbs rendering noise.

    Returns:
        The changed area. Grids of different shapes, or of different cell sizes, count as a full
        change; the former covers a rotation between captures.
    """
    if (a.cell_points, a.columns, a.rows) != (b.cell_points, b.columns, b.rows):
        return ChangedArea(1.0, (0, 0, b.columns, b.rows))
    changed = [
        i for i, (x, y) in enumerate(zip(a.luma, b.luma, strict=True)) if abs(x - y) > tolerance
    ]
    if not changed:
        return ChangedArea(0.0, None)
    columns = [i % b.columns for i in changed]
    left, right = min(columns), max(columns)
    # Indices ascend in row order, so the first and last changed cells bound the rows.
    top, bottom = changed[0] // b.columns, changed[-1] // b.columns
    return ChangedArea(len(changed) / len(b.luma), (left, top, right - left + 1, bottom - top + 1))
