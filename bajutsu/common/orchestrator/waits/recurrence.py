"""Whether a repeating screen has closed its set of states (BE-0562).

The test estimates no cycle length: it asks whether new states stopped arriving while the screen
kept returning to ones it had shown. It knows nothing about grids or element trees — the caller
supplies each state, its matching rule, and its clock — so it is arithmetic over its inputs alone
(prime directive 1).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from bajutsu.common.scenario import CycleSettle


@dataclass(frozen=True)
class CycleSummary:
    """What a tracker has seen, for a wait's trace and timeout reason."""

    # Every new state, counting those an overflow dropped.
    states: int
    # Since the last new state.
    recurrences: int
    overflows: int
    # None before the first observation.
    last_new_ms: int | None


class RecurrenceTracker[S]:
    """The representative states of one wait, and how long since the last new one."""

    def __init__(
        self,
        params: CycleSettle,
        match: Callable[[S, S], bool],
        *,
        window_floor_s: float = 0.0,
        min_samples: int = 0,
    ) -> None:
        """Track states for one wait.

        Args:
            params: The target's `cycleSettle`.
            match: Whether two observations are the same state.
            window_floor_s: A window the joined wait's own quiet rule already demands, so the
                tracker never closes sooner than that rule would on a screen that rule passes.
            min_samples: Observations required since the last new state, for the same reason.
        """
        self.params = params
        self._match = match
        self._window_ms = max(params.window, window_floor_s) * 1000
        self._min_samples = min_samples
        self._states: list[S] = []
        self._current = 0
        self._seen = 0
        self._recurrences = 0
        self._samples = 0
        self._overflows = 0
        self._last_new_ms: int | None = None

    def observe(self, state: S, at_ms: int) -> None:
        """Record one observation taken at `at_ms` on the caller's clock."""
        index = self._find(state)
        if index is None:
            if len(self._states) >= self.params.max_states:
                self._states = []
                self._overflows += 1
            self._states.append(state)
            self._current = len(self._states) - 1
            self._seen += 1
            self._recurrences = 0
            self._samples = 0
            self._last_new_ms = at_ms
            return
        if index != self._current:
            self._recurrences += 1
            self._current = index
        self._samples += 1

    def _find(self, state: S) -> int | None:
        # The current state first: a tolerant `match` can fit two representatives, and picking the
        # other one would count a screen that did not move as a recurrence.
        if self._states and self._match(self._states[self._current], state):
            return self._current
        for index, representative in enumerate(self._states):
            if index != self._current and self._match(representative, state):
                return index
        return None

    def holds(self, at_ms: int) -> bool:
        """Whether the set of states has closed as of `at_ms`.

        A screen with one state is left to the quiet rule, so this only ever adds a pass.
        """
        return (
            len(self._states) >= 2
            and self._last_new_ms is not None
            and at_ms - self._last_new_ms >= self._window_ms
            and self._recurrences >= self.params.min_recurrences
            and self._samples >= self._min_samples
        )

    def summary(self) -> CycleSummary:
        """The counts so far."""
        return CycleSummary(self._seen, self._recurrences, self._overflows, self._last_new_ms)
