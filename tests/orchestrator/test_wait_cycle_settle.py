"""`settled` and `renderSettled` on a screen that repeats its states (BE-0562 units 5 and 6)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from _orch import FakeClock, _scenario
from test_wait_render_settled import IDLE, MOVED, GridDriver, _params

from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.evidence import FileSink
from bajutsu.common.orchestrator import run_scenario
from bajutsu.common.orchestrator.waits import (
    WaitTrace,
    _wait,
    settle_after_alert_dismiss,
    wait_render_settled,
)
from bajutsu.common.scenario import CycleSettle, Wait


def _blink(t: float) -> bytes:
    """Idle until the action lands, then two states swapping every half second."""
    if t < 0.3:
        return IDLE
    return MOVED if int((t - 0.3) / 0.5) % 2 == 0 else IDLE


def _progress(t: float) -> bytes:
    filled = min(int(t * 10), 100)
    return bytes([200] * filled + [0] * (100 - filled))


def _render(
    screen: Callable[[float], bytes], *, timeout: float = 8.0, cycle: CycleSettle | None = None
) -> tuple[bool, str, WaitTrace, FakeClock]:
    clock = FakeClock()
    trace = WaitTrace()
    ok, reason = wait_render_settled(
        GridDriver(clock, screen),
        _params(),
        timeout,
        clock,
        trace=trace,
        cycle=cycle or CycleSettle(),
    )
    return ok, reason, trace, clock


def test_render_settled_passes_once_a_blink_has_repeated() -> None:
    ok, reason, trace, clock = _render(_blink)

    assert ok, reason
    assert trace.closed_by == "cycle"
    assert (trace.cycle_states, trace.cycle_overflows) == (2, 0)
    assert clock.now() < 4


def test_render_settled_still_times_out_on_a_blink_when_disabled() -> None:
    ok, reason, trace, _ = _render(_blink, cycle=CycleSettle(enabled=False))

    assert not ok
    assert "states seen" not in reason
    assert trace.closed_by is None


def test_render_settled_waits_out_a_progress_bar() -> None:
    ok, reason, trace, clock = _render(_progress, timeout=15)

    assert ok, reason
    assert trace.closed_by == "quiet"
    # The bar fills until 10 s.
    assert clock.now() >= 10


def test_render_settled_timeout_names_what_the_tracker_saw() -> None:
    ok, reason, _, _ = _render(_progress, timeout=3)

    assert not ok
    assert "states seen, last new state" in reason
    assert "0 of 2 recurrences" in reason


def test_render_settled_timeout_reports_an_overflow() -> None:
    ok, reason, _, _ = _render(_progress, timeout=3, cycle=CycleSettle(maxStates=3))

    assert not ok
    assert "maxStates (3) overflowed" in reason


def test_the_tracker_never_beats_the_quiet_window_on_small_motion() -> None:
    caret = bytes([200] + [0] * 99)
    ok, reason, trace, _ = _render(lambda t: caret if int(t * 10) % 2 else IDLE)

    assert ok, reason
    assert trace.closed_by == "quiet"


def _element(label: str, identifier: str = "banner") -> base.Element:
    return {
        "identifier": identifier,
        "label": label,
        "value": "",
        "traits": [],
        "frame": (0.0, 0.0, 10.0, 10.0),
        "nativeZ": None,
    }


class TreeDriver(FakeDriver):
    """A `FakeDriver` whose tree is `tree(n)` on its n-th read, each read taking half a second."""

    def __init__(self, clock: FakeClock, tree: Callable[[int], list[base.Element]]) -> None:
        super().__init__([])
        self.clock = clock
        self.tree = tree
        self.reads = 0

    def query(self) -> list[base.Element]:
        self.clock.sleep(0.5)
        self.reads += 1
        return self.tree(self.reads)


def _blinking_tree(read: int) -> list[base.Element]:
    return [_element("on" if read % 2 else "off")]


def _settled(
    tree: Callable[[int], list[base.Element]], **kwargs: Any
) -> tuple[bool, WaitTrace, FakeClock]:
    clock = FakeClock()
    trace = WaitTrace()
    ok, _, _ = _wait(
        TreeDriver(clock, tree),
        Wait.model_validate({"until": "settled", "timeout": 10}),
        clock,
        trace=trace,
        **kwargs,
    )
    return ok, trace, clock


def test_settled_returns_about_one_window_after_a_blinks_second_state() -> None:
    ok, trace, clock = _settled(_blinking_tree)

    assert ok
    assert trace.settle
    assert trace.closed_by == "cycle"
    # The second state arrives on the second read, 1 s in; the 2 s window runs from there.
    assert 3 <= clock.now() < 4


def test_settled_spends_its_timeout_on_a_blink_when_disabled() -> None:
    ok, trace, clock = _settled(_blinking_tree, cycle_settle=CycleSettle(enabled=False))

    assert ok
    assert not trace.settle
    assert clock.now() >= 10


def test_settled_never_passes_on_a_tree_without_an_identifier() -> None:
    ok, trace, clock = _settled(lambda n: [_element("on" if n % 2 else "off", identifier="")])

    assert ok
    assert trace.closed_by is None
    assert clock.now() >= 10


def test_settled_does_not_return_before_a_progression_stops() -> None:
    ok, trace, clock = _settled(lambda n: [_element(f"{min(n, 12)}")])

    assert ok
    assert trace.closed_by == "quiet"
    assert clock.now() >= 6


def test_the_post_alert_settle_keeps_the_tree_rule_alone() -> None:
    clock = FakeClock()

    settle_after_alert_dismiss(TreeDriver(clock, _blinking_tree), clock)

    # `_DISMISS_SETTLE_TIMEOUT` is 1 s: the blink spends it and no longer.
    assert clock.now() < 2


@pytest.mark.parametrize(("enabled", "recorded"), [(True, True), (False, False)])
def test_a_run_hands_the_targets_values_to_the_wait_and_records_the_cycle(
    tmp_path: Path, enabled: bool, recorded: bool
) -> None:
    clock = FakeClock()
    scenario = _scenario(
        {"name": "s", "steps": [{"wait": {"until": "settled", "timeout": 10}}]},
    )

    result = run_scenario(
        TreeDriver(clock, _blinking_tree),
        scenario,
        clock=clock,
        sink=FileSink(tmp_path),
        cycle_settle=CycleSettle(enabled=enabled),
    )

    assert result.ok, result.failure
    assert [p.name for p in tmp_path.rglob("settle.json")] == (["settle.json"] if recorded else [])
