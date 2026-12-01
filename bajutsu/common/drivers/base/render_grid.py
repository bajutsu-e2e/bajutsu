"""The rendered screen reduced to one luminance byte per cell (BE-0547)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RenderGrid:
    """One capture of the rendered screen, averaged cell by cell.

    The device computes the grid, so only these bytes cross the transport. Cells are measured in
    density-independent units (points on iOS, dp on Android), so one configured threshold means the
    same area on every display density.

    Raises:
        ValueError: A dimension is not positive, or `luma` does not hold one byte per cell.
    """

    cell_points: int
    columns: int
    rows: int
    # Mean luminance of each cell, in row order.
    luma: bytes
    # The device's monotonic clock at capture, in milliseconds.
    captured_at: int

    def __post_init__(self) -> None:
        if self.cell_points <= 0 or self.columns <= 0 or self.rows <= 0:
            raise ValueError(
                f"render grid needs positive dimensions: cell_points={self.cell_points},"
                f" columns={self.columns}, rows={self.rows}"
            )
        # A short or long payload would shift every later cell, so reject it rather than compare it.
        if len(self.luma) != self.columns * self.rows:
            raise ValueError(
                f"render grid holds {len(self.luma)} bytes for {self.columns}x{self.rows} cells"
            )
