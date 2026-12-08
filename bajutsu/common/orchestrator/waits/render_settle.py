"""`until: renderSettled`: wait for the rendered screen to change, then to stop (BE-0547).

Two phases, both timed on the device's own clock (`RenderGrid.captured_at`), so a slow capture
counts by when its pixels were taken rather than by when they arrived. The verdict is arithmetic
over captured bytes and the target's `renderSettle` numbers (prime directive 1). Phase 2 also passes
once a repeating screen has closed its set of states (BE-0562).
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from bajutsu.common.cancellation import CancelSource, RunCancelled, not_cancelled
from bajutsu.common.drivers import base
from bajutsu.common.evidence.network import TransitionSource, _no_transitions
from bajutsu.common.orchestrator.types import Clock
from bajutsu.common.scenario import CycleSettle, RenderSettle

from ._heartbeat import _Heartbeat
from .recurrence import RecurrenceTracker
from .wait_trace import WaitTrace

# The floor between two captures. A capture itself usually takes longer, so this only keeps a fake or
# very fast backend from spinning.
_POLL = 0.05


@dataclass(frozen=True)
class ActuationMark:
    """When the last actuating step returned, on both clocks the onset window needs."""

    # The device clock `captured_at` counts on, None when the backend could not read it.
    device_ms: int | None
    # The runner's own clock, which a screen-transition report is stamped with: when that step began.
    host_s: float


@dataclass
class _QuietWindow:
    """Phase 2's state: the window anchored at the last grid that changed too much."""

    params: RenderSettle
    anchor: base.RenderGrid
    latest: base.RenderGrid
    comparisons: int = 0

    def __post_init__(self) -> None:
        # (captured_at, area against the anchor of that moment) for the trailing `quietWindow`.
        self.recent: deque[tuple[int, base.ChangedArea]] = deque()

    def restart(self, grid: base.RenderGrid) -> None:
        self.anchor = self.latest = grid
        self.comparisons = 0

    def add(self, grid: base.RenderGrid) -> None:
        # Against the window's first grid, not the neighbor, so a slow fade adds up across the
        # window instead of hiding under the tolerance.
        area = base.changed_area(self.anchor, grid, self.params.tolerance)
        self.recent.append((grid.captured_at, area))
        horizon = grid.captured_at - self.params.quiet_window * 1000
        while self.recent[0][0] < horizon:
            self.recent.popleft()
        if area.fraction >= self.params.quiet_area:
            self.restart(grid)
        else:
            self.latest = grid
            self.comparisons += 1

    @property
    def elapsed_s(self) -> float:
        return (self.latest.captured_at - self.anchor.captured_at) / 1000

    def holds(self) -> bool:
        """The window has run, and enough comparisons stand behind it.

        The floor stretches the window on a slow machine instead of calling it quiet after one
        comparison.
        """
        return (
            self.comparisons >= self.params.min_samples
            and self.elapsed_s >= self.params.quiet_window
        )

    def worst(self) -> base.ChangedArea | None:
        return max((area for _, area in self.recent), key=lambda a: a.fraction, default=None)


def wait_render_settled(
    driver: base.Driver,
    params: RenderSettle,
    timeout: float,
    clock: Clock,
    *,
    mark: ActuationMark | None = None,
    transitions: TransitionSource = _no_transitions,
    cancelled: CancelSource = not_cancelled,
    hb: _Heartbeat | None = None,
    trace: WaitTrace | None = None,
    cycle: CycleSettle | None = None,
) -> tuple[bool, str]:
    """Wait for a first change on screen (onset), then for no large change (quiet) or no new state.

    Reads no element tree, so the alert guard and a scenario's `interrupts` do not run during it.

    Args:
        driver: A backend advertising `Capability.RENDER_GRID`.
        timeout: The step's own deadline in seconds, on the runner's clock.
        mark: The last actuation of an earlier step, which opens the onset window; None opens it at
            the first capture of this wait.
        transitions: The screen-transition reports that also end phase 1, where a platform has them.
        cycle: The target's `cycleSettle`; None (or disabled) leaves the quiet window alone to pass.

    Returns:
        `(ok, reason)`. A failure names the largest changed area of the last quiet window, and what
        the recurrence tracker had seen.

    Raises:
        base.UnsupportedAction: The backend cannot capture the rendered screen, or a capture failed.
        RunCancelled: The run was cancelled while waiting.
    """
    if not isinstance(driver, base.RenderGridProvider):
        raise base.UnsupportedAction("renderSettled needs a backend that captures a render grid")
    start = clock.now()
    deadline = start + timeout
    if trace is not None:
        trace.render = True
        trace.timeout_s = timeout
    first = driver.render_grid(params.cell_size)
    if mark is not None and mark.device_ms is not None:
        opened_ms, opened_host = mark.device_ms, mark.host_s
    else:
        opened_ms, opened_host = first.captured_at, start
    quiet = _QuietWindow(params, anchor=first, latest=first)
    tracker = _tracker(params, cycle)
    # A window that ran past the cap before this wait began leaves phase 1 nothing to do.
    onset = _onset_exit(params, first, first, False, opened_ms)
    _observe(tracker, onset, first)
    newest = first
    captures = 1
    while True:
        closed = _closed_by(onset, quiet, tracker, newest.captured_at)
        if closed is not None:
            _record(trace, onset, captures, quiet, tracker, closed)
            return True, ""
        if cancelled():
            raise RunCancelled
        if clock.now() >= deadline:
            _record(trace, onset, captures, quiet, tracker, None)
            reason = _timeout_reason(driver, params, timeout, onset, quiet)
            return False, reason + _cycle_note(tracker, newest.captured_at)
        if hb is not None:
            hb.tick(clock.now())
        before = clock.now()
        grid = newest = driver.render_grid(params.cell_size)
        captures += 1
        ended = None
        if onset is None:
            transitioned = any(received >= opened_host for _, received in transitions())
            ended = onset = _onset_exit(params, first, grid, transitioned, opened_ms)
        if ended in ("change", "transition"):
            # Phase 2 counts only grids that follow the change, and a timeout must not blame the
            # change that ended phase 1.
            quiet.restart(grid)
            quiet.recent.clear()
        else:
            quiet.add(grid)
        _observe(tracker, onset, grid)
        remaining = _POLL - (clock.now() - before)
        if remaining > 0:
            clock.sleep(remaining)


def _tracker(
    params: RenderSettle, cycle: CycleSettle | None
) -> RecurrenceTracker[base.RenderGrid] | None:
    if cycle is None or not cycle.enabled:
        return None

    def same(a: base.RenderGrid, b: base.RenderGrid) -> bool:
        return base.changed_area(a, b, params.tolerance).fraction < params.onset_area

    return RecurrenceTracker(
        cycle, same, window_floor_s=params.quiet_window, min_samples=params.min_samples
    )


def _observe(
    tracker: RecurrenceTracker[base.RenderGrid] | None, onset: str | None, grid: base.RenderGrid
) -> None:
    # Phase 2 alone: a grid from before the action's effect must not count toward its set.
    if tracker is not None and onset is not None:
        tracker.observe(grid, grid.captured_at)


def _closed_by(
    onset: str | None,
    quiet: _QuietWindow,
    tracker: RecurrenceTracker[base.RenderGrid] | None,
    now_ms: int,
) -> str | None:
    if onset is None:
        return None
    if quiet.holds():
        return "quiet"
    if tracker is not None and tracker.holds(now_ms):
        return "cycle"
    return None


def _cycle_note(tracker: RecurrenceTracker[base.RenderGrid] | None, now_ms: int) -> str:
    if tracker is None:
        return ""
    seen = tracker.summary()
    if seen.last_new_ms is None:
        return ""
    note = (
        f"; {seen.states} states seen, last new state {(now_ms - seen.last_new_ms) / 1000:.1f}s ago, "
        f"{seen.recurrences} of {tracker.params.min_recurrences} recurrences"
    )
    if seen.overflows:
        note += f", maxStates ({tracker.params.max_states}) overflowed {seen.overflows}x"
    return note


def _onset_exit(
    params: RenderSettle,
    first: base.RenderGrid,
    grid: base.RenderGrid,
    transitioned: bool,
    opened_ms: int,
) -> str | None:
    """What ends phase 1 at this capture: a change, a transition report, or the cap; else None."""
    if base.changed_area(first, grid, params.tolerance).fraction >= params.onset_area:
        return "change"
    if transitioned:
        return "transition"
    if grid.captured_at - opened_ms >= params.onset_timeout * 1000:
        return "cap"
    return None


def _record(
    trace: WaitTrace | None,
    onset: str | None,
    captures: int,
    quiet: _QuietWindow,
    tracker: RecurrenceTracker[base.RenderGrid] | None,
    closed_by: str | None,
) -> None:
    if trace is None:
        return
    worst = quiet.worst()
    trace.render = True
    trace.polls = captures
    trace.onset_exit = onset
    trace.quiet_comparisons = quiet.comparisons
    trace.max_changed_fraction = None if worst is None else worst.fraction
    trace.closed_by = closed_by
    if tracker is not None:
        trace.record_cycle(tracker.summary())


def _timeout_reason(
    driver: base.Driver,
    params: RenderSettle,
    timeout: float,
    onset: str | None,
    quiet: _QuietWindow,
) -> str:
    head = f"wait timeout: renderSettled ({timeout:g}s)"
    worst = quiet.worst()
    if worst is not None and worst.box is not None and worst.fraction >= params.quiet_area:
        percent = worst.fraction * 100
        shown = f"{percent:.0f}" if percent >= 10 else f"{percent:.1f}"
        # The unit of element frames: points on iOS, device pixels where the backend reports a scale.
        scale = driver.display_scale() if isinstance(driver, base.DisplayScaleProvider) else 1.0
        column, row, columns, rows = worst.box
        edge = base.cell_edge(params.cell_size, scale)
        left, top = column * edge, row * edge
        right, bottom = (column + columns) * edge, (row + rows) * edge
        return f"{head}: {shown}% of the screen still changing in ({left},{top})–({right},{bottom})"
    if onset is None:
        return (
            f"{head}: no first change, and onsetTimeout ({params.onset_timeout:g}s) had not elapsed"
        )
    return (
        f"{head}: the quiet window did not complete — {quiet.comparisons} of "
        f"{params.min_samples} comparisons over {quiet.elapsed_s:.1f}s of {params.quiet_window:g}s"
    )
