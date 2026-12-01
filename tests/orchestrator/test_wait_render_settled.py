"""`wait until: renderSettled` over a driver that replays luminance grids (BE-0547)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from _orch import FakeClock, _scenario

from bajutsu.common.cancellation import RunCancelled
from bajutsu.common.capability import capability_preflight
from bajutsu.common.config import load_config
from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.evidence.network import ScreenTransition
from bajutsu.common.orchestrator import run_scenario
from bajutsu.common.orchestrator.waits import ActuationMark, WaitTrace, wait_render_settled
from bajutsu.common.scenario import RenderSettle

_CELLS = 100
# Screen contents: `IDLE` is the resting screen, `TOGGLE` differs in 1 cell (1%... see `_params`),
# `MOVED` in most of them.
IDLE = bytes(_CELLS)
CARET = bytes([200] + [0] * (_CELLS - 1))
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


def _params(**overrides: Any) -> RenderSettle:
    # One cell of 100 is 1% of the screen: below `quietArea`, above `onsetArea`.
    values: dict[str, Any] = {"onsetArea": 0.005, "quietArea": 0.05, "quietWindow": 0.5}
    values.update(overrides)
    return RenderSettle(**values)


def _run(
    screen: Callable[[float], bytes],
    *,
    timeout: float = 5.0,
    params: RenderSettle | None = None,
    capture_s: float = 0.1,
    **kwargs: Any,
) -> tuple[bool, str, WaitTrace, FakeClock]:
    clock = FakeClock()
    trace = WaitTrace()
    ok, reason = wait_render_settled(
        GridDriver(clock, screen, capture_s),
        params or _params(),
        timeout,
        clock,
        trace=trace,
        **kwargs,
    )
    return ok, reason, trace, clock


def test_passes_after_a_transition_ends() -> None:
    ok, reason, trace, clock = _run(lambda t: MOVED if t >= 0.3 else IDLE)

    assert ok, reason
    assert trace.onset_exit == "change"
    # The change landed at 0.3 s and the quiet window follows it, not the wait's start.
    assert clock.now() >= 0.8


def test_a_screen_that_keeps_changing_fails_and_names_the_area_in_cells() -> None:
    frames = [MOVED, IDLE]
    ok, reason, trace, _ = _run(lambda t: frames[round(t * 10) % 2], timeout=2)

    assert not ok
    assert reason == (
        "wait timeout: renderSettled (2s): 60% of the screen still changing in (0,0)–(40,24)"
    )
    assert trace.max_changed_fraction == 0.6


def test_the_box_uses_the_backends_frame_unit() -> None:
    class Scaled(GridDriver):
        def display_scale(self) -> float:
            return 2.5

    clock = FakeClock()
    frames = [MOVED, IDLE]
    ok, reason = wait_render_settled(
        Scaled(clock, lambda t: frames[round(t * 10) % 2]), _params(), 1, clock
    )

    assert not ok
    assert reason.endswith("(0,0)–(100,60)")


def test_small_motion_below_the_quiet_area_does_not_hold_the_wait() -> None:
    ok, reason, _, _ = _run(lambda t: CARET if int(t * 10) % 2 else IDLE)

    assert ok, reason


def test_an_action_with_no_visible_effect_passes_through_the_cap() -> None:
    ok, reason, trace, clock = _run(lambda _t: IDLE, params=_params(onsetTimeout=1.0), timeout=1.2)

    assert ok, reason
    assert trace.onset_exit == "cap"
    # The quiet window overlapped the onset phase, so a timeout below their sum still passes.
    assert clock.now() < 1.5


def test_a_timeout_shorter_than_the_onset_cap_fails_naming_the_missing_change() -> None:
    ok, reason, trace, _ = _run(lambda _t: IDLE, params=_params(onsetTimeout=3), timeout=1)

    assert not ok
    assert "no first change" in reason
    assert trace.onset_exit is None


def test_a_window_already_past_the_cap_ends_phase_one_at_once() -> None:
    clock = FakeClock()
    clock.sleep(10)
    trace = WaitTrace()
    ok, reason = wait_render_settled(
        GridDriver(clock, lambda _t: IDLE),
        _params(),
        5,
        clock,
        mark=ActuationMark(device_ms=0, host_s=0.0),
        trace=trace,
    )

    assert ok, reason
    assert trace.onset_exit == "cap"
    assert clock.now() < 11


def test_a_transition_report_after_the_window_opens_ends_phase_one() -> None:
    ok, _, trace, _ = _run(
        lambda _t: IDLE,
        params=_params(onsetTimeout=10),
        transitions=lambda: [(ScreenTransition(), 0.2)],
    )

    assert ok
    assert trace.onset_exit == "transition"


def test_a_transition_reported_before_the_window_is_ignored() -> None:
    clock = FakeClock()
    clock.sleep(1)
    trace = WaitTrace()
    ok, _ = wait_render_settled(
        GridDriver(clock, lambda _t: IDLE),
        _params(onsetTimeout=2),
        5,
        clock,
        mark=ActuationMark(device_ms=1000, host_s=1.0),
        transitions=lambda: [(ScreenTransition(), 0.5)],
        trace=trace,
    )

    assert ok
    assert trace.onset_exit == "cap"


def test_a_slow_fade_adds_up_across_the_window_and_cannot_hide() -> None:
    # Each capture is within the tolerance of the one before it, but not of the window's first.
    def fade(t: float) -> bytes:
        return bytes([min(255, int(t * 30))] * _CELLS)

    ok, reason, _, _ = _run(fade, timeout=3)

    assert not ok
    assert "still changing" in reason


def test_a_slow_machine_stretches_the_window_to_the_comparison_floor() -> None:
    ok, reason, trace, clock = _run(
        lambda t: MOVED if t >= 0.3 else IDLE, capture_s=1.0, params=_params(minSamples=3)
    )

    assert ok, reason
    assert trace.quiet_comparisons == 3
    assert clock.now() >= 4.0


def test_a_cancelled_run_leaves_the_wait() -> None:
    with pytest.raises(RunCancelled):
        _run(lambda _t: IDLE, cancelled=lambda: True)


def test_a_backend_without_the_capture_is_refused() -> None:
    with pytest.raises(base.UnsupportedAction, match="render grid"):
        wait_render_settled(FakeDriver([]), _params(), 1, FakeClock())


_STEPS: dict[str, object] = {
    "name": "s",
    "steps": [
        {"tapPoint": {"x": 0.5, "y": 0.5}},
        {"wait": {"until": "renderSettled", "timeout": 5}},
    ],
}


def test_the_run_opens_the_onset_window_at_the_last_actuation() -> None:
    clock = FakeClock()
    driver = GridDriver(clock, lambda t: MOVED if t >= 0.2 else IDLE)

    result = run_scenario(driver, _scenario(_STEPS), clock=clock, render_settle=_params())

    assert result.ok, result.failure
    assert driver.captures > 1


def test_a_run_without_the_wait_never_reads_the_device_clock() -> None:
    class NoClock(GridDriver):
        def render_clock_ms(self) -> int | None:
            raise AssertionError("a scenario with no renderSettled wait pays no clock read")

    clock = FakeClock()
    scenario = _scenario({"name": "s", "steps": [{"tapPoint": {"x": 0.5, "y": 0.5}}]})

    assert run_scenario(NoClock(clock, lambda _t: IDLE), scenario, clock=clock).ok


def test_preflight_refuses_a_backend_without_the_capability() -> None:
    reasons = capability_preflight.unsupported(
        _scenario(_STEPS), {base.Capability.QUERY, base.Capability.ELEMENTS}
    )

    assert any("renderSettled" in reason and "renderGrid" in reason for reason in reasons)


def test_the_onset_timeout_is_capped() -> None:
    with pytest.raises(ValueError, match="onsetTimeout"):
        RenderSettle(onsetTimeout=11)


def test_a_timeout_names_what_kept_moving_rather_than_the_onset_change() -> None:
    # The screen changes once, in a large area, then keeps flickering in a smaller one.
    def screen(t: float) -> bytes:
        if t < 0.25:
            return IDLE
        flicker = 255 if round(t * 10) % 2 else 120
        return bytes([200] * 60 + [flicker] * 10 + [0] * 30)

    ok, reason, _, _ = _run(screen, timeout=0.6)

    assert not ok
    assert "10% of the screen still changing" in reason


def test_a_web_target_cannot_declare_the_wait_in_a_config_interrupt() -> None:
    with pytest.raises(ValueError, match="captures no render grid"):
        load_config(
            "targets:\n  w:\n    platform: web\n    subject: {url: 'https://example.com'}\n"
            "    hooks:\n      interrupts:\n"
            "        - condition: {exists: {id: x}}\n"
            "          steps:\n            - wait: {until: renderSettled, timeout: 1}\n"
        )
