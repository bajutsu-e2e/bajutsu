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

# How long one read of the blink waits for the banner to flip. Past it the read is returned as it
# is, so a banner that stopped blinking fails the case instead of hanging it.
_FLIP_S = 5.0

# The step by which the pause between two tries at that read grows. Any one pause, added to the
# read's own duration, can equal the blink period and keep landing in the same phase.
_RETRY_STEP_S = 0.13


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
        self, cycle: CycleSettle, *, timeout: float = 15, mark: ActuationMark | None = None
    ) -> tuple[bool, str, WaitTrace]:
        trace = WaitTrace()
        ok, reason = wait_render_settled(
            self.driver,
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

    def bar_afterwards(self) -> str:
        """Where the bar got to after an early return: a paused frame clock or a stopped one (#3334)."""
        begun = time.monotonic()
        while True:
            try:
                value = self.element("cycle.progress")["value"]
            except Exception as exc:
                # This runs inside an assertion message, which a raise here would replace.
                return f"unread ({exc!r}) {time.monotonic() - begun:.1f}s later"
            waited = time.monotonic() - begun
            if value == "1000" or waited > 10:
                return f"{value} {waited:.1f}s later"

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


def check_render_settled_passes_on_a_blink_it_used_to_fail(app: CycleScreen) -> None:
    ok, reason, _ = app.render_settled(CycleSettle(enabled=False), timeout=6)
    assert not ok, "the blink passed without the tracker"
    assert "of the screen still changing in" in reason, reason

    ok, reason, trace = app.render_settled(CycleSettle())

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
    value = app.element("cycle.progress")["value"]
    assert value == "1000", (
        f"renderSettled returned at {value}, then {app.bar_afterwards()}: {trace}"
    )

    app.start_bar()
    seconds, trace = app.settled(CycleSettle())

    value = app.element("cycle.progress")["value"]
    assert value == "1000", (
        f"settled returned at {value} after {seconds:.1f}s, then {app.bar_afterwards()}: {trace}"
    )
