"""The on-device cases of BE-0562, shared by the iOS and Android modules.

Each case drives one of the showcase app's repeating screens (SPEC §5.4) with the product's own
defaults: the four outcomes the item's Motivation lists.
"""

from __future__ import annotations

import itertools
import time
from collections.abc import Callable
from typing import Any

from render_settle_ondevice_cases import _CONFIG, RealClock

from bajutsu.common.config import Effective, load_config_file, resolve, resolve_preconditions
from bajutsu.common.drivers import base
from bajutsu.common.orchestrator.waits import ActuationMark, WaitTrace, _wait, wait_render_settled
from bajutsu.common.platform_lifecycle import environment_for
from bajutsu.common.scenario import CycleSettle, RenderSettle, Wait

# How long one read or capture of the blink waits for the banner to flip. Past it the read is
# returned as it is, so a banner that stopped blinking fails the case instead of hanging it.
_FLIP_S = 5.0

# The step by which the pause between two tries at that read grows. Any one pause, added to the
# read's own duration, can equal the blink period and keep landing in the same phase.
_RETRY_STEP_S = 0.13

# The showcase banner switches this often (`CycleView.swift`, `CycleScreen.kt`).
_HALF_BLINK_S = 0.5


class CycleScreen:
    """The showcase app launched on one repeating screen."""

    def __init__(
        self,
        actuator: str,
        udid: str,
        target: str,
        screen: str,
        *,
        adjust: Callable[[Effective], Effective] = lambda eff: eff,
    ) -> None:
        self.eff = adjust(
            resolve(load_config_file(_CONFIG), target).rebased(
                _CONFIG.parent.resolve(), confine=False
            )
        )
        self.env = environment_for(actuator, udid)
        self.driver: Any = self.env.start(
            self.eff,
            resolve_preconditions(self.eff),
            extra_env={"SHOWCASE_UITEST": "1", "SHOWCASE_CYCLE": screen},
        )
        self.element("cycle.title")

    def close(self) -> None:
        self.env.teardown(self.driver, self.eff)

    def element(self, identifier: str) -> base.Element:
        deadline = time.monotonic() + 30
        while True:
            try:
                return base.resolve_unique(self.driver.query(), {"id": identifier})
            except base.ElementNotFound:
                if time.monotonic() > deadline:
                    raise

    def render_settled(
        self,
        cycle: CycleSettle,
        *,
        driver: Any = None,
        timeout: float = 15,
        mark: ActuationMark | None = None,
    ) -> tuple[bool, str, WaitTrace]:
        trace = WaitTrace()
        ok, reason = wait_render_settled(
            driver or self.driver,
            RenderSettle(),
            timeout,
            RealClock(),
            mark=mark,
            trace=trace,
            cycle=cycle,
        )
        return ok, reason, trace

    def settled(
        self, cycle: CycleSettle, *, driver: Any = None, timeout: float = 15
    ) -> tuple[float, WaitTrace]:
        trace, begun = WaitTrace(), time.monotonic()
        _wait(
            driver or self.driver,
            Wait.model_validate({"until": "settled", "timeout": timeout}),
            RealClock(),
            trace=trace,
            cycle_settle=cycle,
        )
        return time.monotonic() - begun, trace

    def bar_value(self) -> str | None:
        """The bar's value now, past the stale tree the first read after a wait can return (#3334).

        The second read counts only while both landed too soon for the bar to have filled much
        further. That is not a given: `query` re-reads a tree the device reports unsettled, which a
        filling bar is, so a slow pair could read the end after a genuine early return.
        """
        begun = time.monotonic()
        first = self.element("cycle.progress")["value"]
        second = self.element("cycle.progress")["value"]
        return second if time.monotonic() - begun < 1 else first

    def start_bar(self) -> ActuationMark:
        self.element("cycle.start")
        self.driver.tap({"id": "cycle.start"})
        return ActuationMark(self.driver.render_clock_ms(), time.monotonic())


class _AlternatingReads:
    """Tree reads that each catch the banner in the other phase from the read before.

    Reads spaced by the clock alias with the one-second blink on a slow device, see one phase three
    times running, and settle without the tracker.
    """

    def __init__(self, driver: Any) -> None:
        self.driver = driver
        self.last: str | None = None

    def query(self) -> list[base.Element]:
        deadline = time.monotonic() + _FLIP_S
        for attempt in itertools.count():
            elements: list[base.Element] = self.driver.query()
            value = base.resolve_unique(elements, {"id": "cycle.banner"})["value"]
            if value != self.last or time.monotonic() > deadline:
                self.last = value
                return elements
            time.sleep(_RETRY_STEP_S * (attempt % 4))
        raise AssertionError("unreachable")


class _AlternatingGrids:
    """Screen captures that each catch the banner in the other phase from the capture before.

    Captures alias with the blink as tree reads do (`_AlternatingReads`), and then pass the quiet
    window on a screen that never stops. Each one starts half a blink period out of step with the
    last, so a slow capture does not have to be repeated until the banner flips, which would spend
    the wait's own timeout.
    """

    def __init__(self, driver: Any) -> None:
        self.driver = driver
        self.last: base.RenderGrid | None = None
        self.begun = 0.0

    def render_grid(self, cell_points: int) -> base.RenderGrid:
        params = RenderSettle()
        deadline = time.monotonic() + _FLIP_S
        for attempt in itertools.count():
            if self.last is not None:
                # Half a period lands in the other phase wherever in its own phase the last capture
                # fell; a retry means the captures' own jitter ate that, so it aims a quarter period
                # to either side. A whole period would aim at that same phase again.
                offset = _HALF_BLINK_S * (1 + (0.0, 0.5, -0.5)[attempt % 3])
                time.sleep((self.begun + offset - time.monotonic()) % (2 * _HALF_BLINK_S))
            begun = time.monotonic()
            grid: base.RenderGrid = self.driver.render_grid(cell_points)
            flipped = self.last is None or (
                base.changed_area(self.last, grid, params.tolerance).fraction >= params.quiet_area
            )
            if flipped or time.monotonic() > deadline:
                self.last, self.begun = grid, begun
                return grid
        raise AssertionError("unreachable")

    def render_clock_ms(self) -> int | None:
        clock_ms: int | None = self.driver.render_clock_ms()
        return clock_ms

    def display_scale(self) -> float:
        # Bound here rather than through `__getattr__`: `isinstance` against a runtime-checkable
        # protocol resolves members with `getattr_static`, which never sees a proxy's `__getattr__`.
        # 1.0 is what `_timeout_reason` falls back to for a backend that reports no scale.
        scale = getattr(self.driver, "display_scale", None)
        return 1.0 if scale is None else float(scale())


def check_render_settled_passes_on_a_blink_it_used_to_fail(app: CycleScreen) -> None:
    grids = _AlternatingGrids(app.driver)
    ok, reason, _ = app.render_settled(CycleSettle(enabled=False), driver=grids, timeout=6)
    assert not ok, "the blink passed without the tracker"
    assert "of the screen still changing in" in reason, reason

    ok, reason, trace = app.render_settled(CycleSettle(), driver=grids)

    assert ok, reason
    assert trace.closed_by == "cycle"
    assert trace.cycle_overflows == 0


def check_settled_returns_about_one_window_into_a_blink(app: CycleScreen) -> None:
    reads = _AlternatingReads(app.driver)
    seconds, _ = app.settled(CycleSettle(enabled=False), driver=reads, timeout=8)
    assert seconds >= 8, f"the blink settled without the tracker after {seconds:.1f}s"

    seconds, trace = app.settled(CycleSettle(), driver=reads)

    assert trace.closed_by == "cycle", f"after {seconds:.1f}s: {trace}"
    assert seconds < 6, f"after {seconds:.1f}s: {trace}"


def check_render_settled_passes_on_a_stepped_pulse(app: CycleScreen) -> None:
    ok, reason, trace = app.render_settled(CycleSettle())

    assert ok, reason
    assert trace.closed_by == "cycle"
    assert trace.cycle_overflows == 0


def check_neither_wait_returns_before_a_bar_stops_filling(app: CycleScreen) -> None:
    mark = app.start_bar()
    ok, reason, trace = app.render_settled(CycleSettle(), mark=mark)
    assert ok, reason
    value = app.bar_value()
    assert value == "1000", f"renderSettled returned at {value}: {trace}"

    app.start_bar()
    seconds, trace = app.settled(CycleSettle())

    value = app.bar_value()
    assert value == "1000", f"settled returned at {value} after {seconds:.1f}s: {trace}"
