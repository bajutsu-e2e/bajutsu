"""The recurrence tracker over synthetic state sequences (BE-0562 unit 3)."""

from __future__ import annotations

import operator
from typing import Any

import pytest

from bajutsu.common.orchestrator.waits.recurrence import RecurrenceTracker
from bajutsu.common.scenario import CycleSettle


def _tracker(**overrides: Any) -> RecurrenceTracker[str]:
    values: dict[str, Any] = {"window": 2.0, "minRecurrences": 2, "maxStates": 4}
    floors = {k: overrides.pop(k) for k in ("window_floor_s", "min_samples") if k in overrides}
    values.update(overrides)
    return RecurrenceTracker(CycleSettle(**values), operator.eq, **floors)


def _feed(tracker: RecurrenceTracker[str], states: str, *, step_ms: int = 500) -> list[int]:
    """Observe one character per step; return the times at which the tracker held."""
    held = []
    for index, state in enumerate(states):
        at = index * step_ms
        tracker.observe(state, at)
        if tracker.holds(at):
            held.append(at)
    return held


def test_a_two_state_blink_holds_once_the_window_has_passed_the_second_state() -> None:
    tracker = _tracker()

    # B first appears at 500 ms, so the window closes the set at 2500 ms and not before.
    assert _feed(tracker, "ABABAB")[0] == 2500


def test_a_three_state_cycle_holds() -> None:
    assert _feed(_tracker(), "ABCABCABC")


def test_a_progression_with_no_return_never_holds() -> None:
    assert _feed(_tracker(maxStates=100), "ABCDEFGHIJ") == []


def test_a_progression_that_stops_never_holds() -> None:
    # Resting on the last state is the quiet rule's to pass, not this one's.
    tracker = _tracker()

    assert _feed(tracker, "ABCCCCCCCCCC") == []
    assert tracker.summary().recurrences == 0


def test_one_state_never_holds() -> None:
    assert _feed(_tracker(), "AAAAAAAAAA") == []


def test_a_late_new_state_restarts_the_window_and_the_count() -> None:
    tracker = _tracker()
    _feed(tracker, "ABABAB")

    tracker.observe("C", 3000)

    assert not tracker.holds(3000)
    assert tracker.summary().recurrences == 0
    assert tracker.summary().last_new_ms == 3000


def test_an_overflow_keeps_the_latest_state_and_cannot_hold_until_the_set_closes() -> None:
    tracker = _tracker(maxStates=2)

    tracker.observe("A", 0)
    tracker.observe("B", 100)
    tracker.observe("C", 200)

    assert tracker.summary().overflows == 1
    assert tracker.summary().states == 3
    assert not tracker.holds(10_000)
    tracker.observe("D", 300)
    tracker.observe("C", 2400)
    tracker.observe("D", 2500)
    assert tracker.holds(2500)


@pytest.mark.parametrize(("floor", "first_hold"), [(0.0, 2500), (3.0, 3500)])
def test_the_window_floor_stretches_the_window(floor: float, first_hold: int) -> None:
    assert _feed(_tracker(window_floor_s=floor), "AB" * 5)[0] == first_hold


def test_the_sample_floor_counts_observations_since_the_last_new_state() -> None:
    assert _feed(_tracker(min_samples=6), "AB" * 5)[0] == 3500


def test_a_state_that_fits_the_current_one_is_not_a_recurrence() -> None:
    # A tolerant rule can match two representatives; staying put must not count as returning.
    tracker: RecurrenceTracker[int] = RecurrenceTracker(CycleSettle(), lambda a, b: abs(a - b) <= 1)

    tracker.observe(0, 0)
    tracker.observe(2, 100)
    tracker.observe(1, 200)

    assert tracker.summary().recurrences == 0
