"""The luminance grid and its comparison (BE-0547), over synthetic grids."""

from __future__ import annotations

import pytest

from bajutsu.common.drivers import base
from bajutsu.common.drivers.tracing import _TRACED_METHODS


def _grid(*rows: list[int], cell_points: int = 4) -> base.RenderGrid:
    return base.RenderGrid(
        cell_points=cell_points,
        columns=len(rows[0]),
        rows=len(rows),
        luma=bytes(v for row in rows for v in row),
        captured_at=0,
    )


def test_identical_grids_report_no_change() -> None:
    grid = _grid([10, 20], [30, 40])
    assert base.changed_area(grid, grid, tolerance=0) == base.ChangedArea(0.0, None)


def test_a_difference_equal_to_the_tolerance_is_not_a_change() -> None:
    before = _grid([100, 100])
    after = _grid([103, 97])
    assert base.changed_area(before, after, tolerance=3).fraction == 0.0
    assert base.changed_area(before, after, tolerance=2).fraction == 1.0


def test_the_box_bounds_every_changed_cell() -> None:
    before = _grid([0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0])
    after = _grid([0, 0, 0, 0], [0, 0, 0, 9], [0, 9, 0, 0])
    assert base.changed_area(before, after, tolerance=0) == base.ChangedArea(2 / 12, (1, 1, 3, 2))


def test_a_single_changed_cell_has_a_one_cell_box() -> None:
    before = _grid([0, 0], [0, 0])
    after = _grid([0, 0], [255, 0])
    assert base.changed_area(before, after, tolerance=0) == base.ChangedArea(0.25, (0, 1, 1, 1))


@pytest.mark.parametrize(
    "after",
    [
        _grid([0], [0]),  # rotated: same cell count, swapped shape
        _grid([0, 0, 0]),  # resized
        _grid([0, 0], cell_points=8),  # same shape, different cells
    ],
)
def test_grids_of_different_shapes_are_a_full_change(after: base.RenderGrid) -> None:
    before = _grid([0, 0])
    assert base.changed_area(before, after, tolerance=255) == base.ChangedArea(
        1.0, (0, 0, after.columns, after.rows)
    )


@pytest.mark.parametrize("luma", [b"\x00", b"\x00" * 5])
def test_a_payload_that_does_not_match_the_shape_is_rejected(luma: bytes) -> None:
    with pytest.raises(ValueError, match="2x2 cells"):
        base.RenderGrid(cell_points=4, columns=2, rows=2, luma=luma, captured_at=0)


@pytest.mark.parametrize(("cell_points", "columns", "rows"), [(0, 1, 1), (4, 0, 1), (4, 1, 0)])
def test_a_non_positive_dimension_is_rejected(cell_points: int, columns: int, rows: int) -> None:
    with pytest.raises(ValueError, match="positive dimensions"):
        base.RenderGrid(
            cell_points=cell_points, columns=columns, rows=rows, luma=b"", captured_at=0
        )


def test_a_driver_opts_in_by_implementing_render_grid() -> None:
    class Capturing:
        def render_grid(self, cell_points: int) -> base.RenderGrid:
            return _grid([0], cell_points=cell_points)

        def render_clock_ms(self) -> int | None:
            return None

    assert isinstance(Capturing(), base.RenderGridProvider)
    assert not isinstance(object(), base.RenderGridProvider)
    assert Capturing().render_grid(8).cell_points == 8


def test_render_grid_is_traced() -> None:
    # `_TRACED_METHODS` is hand-maintained, so nothing else notices if the capture drops out.
    assert {"render_grid", "render_clock_ms"} <= set(_TRACED_METHODS)


def test_a_region_outside_the_grid_never_reads_as_unchanged() -> None:
    grid = _grid([0, 0, 0, 0])

    assert base.changed_area(grid, grid, 0, (0, 99, 2, 2)).fraction == 1.0
