"""A fake driver whose render grid follows a clock, for the render-settle wait tests."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from _orch import FakeClock

from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.scenario import RenderSettle

CELLS = 100


# Screen contents: `IDLE` is the resting screen, and `MOVED` differs from it in most cells.
IDLE = bytes(CELLS)


MOVED = bytes([200] * 60 + [0] * 40)


class GridDriver(FakeDriver):
    """A `FakeDriver` whose screen is whatever `screen(t)` says at the clock's current time."""

    def __init__(self, clock: FakeClock, screen: Callable[[float], bytes], capture_s: float = 0.1):
        super().__init__([])
        self.clock = clock
        self.pixels = screen
        self.capture_s = capture_s
        self.captures = 0

    def render_grid(self, cell_points: int) -> base.RenderGrid:
        self.clock.sleep(self.capture_s)
        self.captures += 1
        return base.RenderGrid(
            cell_points=cell_points,
            columns=10,
            rows=10,
            luma=self.pixels(self.clock.now()),
            captured_at=int(self.clock.now() * 1000),
        )

    def render_clock_ms(self) -> int | None:
        return int(self.clock.now() * 1000)

    def capabilities(self) -> set[str]:
        return {*super().capabilities(), base.Capability.RENDER_GRID}


def render_params(**overrides: Any) -> RenderSettle:
    # One cell of 100 is 1% of the screen: below `quietArea`, above `onsetArea`.
    values: dict[str, Any] = {"onsetArea": 0.005, "quietArea": 0.05, "quietWindow": 0.5}
    values.update(overrides)
    return RenderSettle(**values)
