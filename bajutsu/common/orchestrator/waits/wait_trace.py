"""A wait's poll-by-poll record, filled in place so a timeout is diagnosable (BE-0231)."""

from __future__ import annotations

from dataclasses import dataclass

from .recurrence import CycleSummary


@dataclass
class WaitTrace:
    """Poll-by-poll record of a `for` wait, filled in place so a timeout is diagnosable (BE-0231).

    On a first-wait timeout these fields separate the candidate causes: a tree that never became
    non-empty (`first_nonempty_s is None`) points at "nothing rendered / transient-empty"; a
    non-empty tree with `elements_at_timeout` content but a still-unmet target points at "the awaited
    element didn't render / readyWhen mismatch"; a large `first_nonempty_s` points at a slow
    cold-boot render. Pure diagnosis — it never enters a verdict (prime directive 1).

    A `renderSettled` wait fills the render fields instead, and is written whatever its outcome, so
    a pass that spent the onset cap is visible too. A `settled` wait fills the cycle fields, and is
    written when the repeating-screen rule closed it or it ran out of time (BE-0562).
    """

    target: str = ""
    timeout_s: float = 0.0
    polls: int = 0
    first_nonempty_s: float | None = None
    elements_at_timeout: int = 0
    # A `renderSettled` wait (BE-0547): what ended phase 1 (`change`, `transition`, or `cap`; None
    # when it never ended), the quiet phase's comparisons, and the largest changed fraction of the
    # last quiet window. `polls` counts its captures.
    render: bool = False
    onset_exit: str | None = None
    quiet_comparisons: int = 0
    max_changed_fraction: float | None = None
    # A `settled` wait's tree-diff path with the recurrence tracker on.
    settle: bool = False
    # What ended a settling wait: `quiet` (the screen held still), `cycle` (its set of states
    # closed), or None when neither did.
    closed_by: str | None = None
    cycle_states: int = 0
    cycle_recurrences: int = 0
    cycle_overflows: int = 0

    def record_cycle(self, seen: CycleSummary) -> None:
        """Copy the recurrence tracker's counts."""
        self.cycle_states = seen.states
        self.cycle_recurrences = seen.recurrences
        self.cycle_overflows = seen.overflows
