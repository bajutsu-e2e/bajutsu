"""Check a scenario's `interrupts` handlers against already-fetched trees mid-step (BE-0314)."""

from __future__ import annotations

from dataclasses import dataclass, field

from bajutsu.common import assertions
from bajutsu.common.assertions import EvalContext, VarScope
from bajutsu.common.drivers import base
from bajutsu.common.orchestrator.substitution import (
    SubstitutedValueError,
    _interp_asserts,
    _unbound_asserts,
)
from bajutsu.common.orchestrator.types import NetworkSource
from bajutsu.common.scenario import Assertion, Interrupt

from ._shared import _ExecSteps, _with_attributes, raise_on_invalid_css

# Consecutive fires of the *same* interrupt entry allowed within one step's resolution (BE-0314). A
# mis-set entry — a condition its own `steps` never clear — must not hang the run, so after this many
# fires it goes inert and the step falls back to its ordinary outcome. In the spirit of BE-0269's
# `_GUARD_MAX_ATTEMPTS`: a small fixed ceiling that turns "the recovery didn't take" into a clean
# step failure/timeout rather than an infinite loop.
_INTERRUPT_MAX_FIRES = 3
# The per-entry cap above resets whenever an entry misses a pass, so two entries whose recoveries hand
# off to each other (A's lands on B's screen, B's back on A's) each match only every other pass and
# never trip it. Both callers therefore also fail the step once an unbroken run of recoveries (no quiet pass between) passes the
# per-entry cap times the entry count. The comparison is strict (`>`) on purpose: a single entry that
# never clears must still go inert at its own cap and fall through, not fail with the handoff message.


@dataclass
class _InterruptGuard:
    """Checks a scenario's `interrupts` handlers against already-fetched trees mid-step (BE-0314).

    Analogous to `waits._AlertGuardGate`, but for in-tree interstitial screens the assertion DSL can
    see (not out-of-process system alerts): each entry's `condition` is evaluated against a tree the
    loop already holds — a `wait`'s poll tick, or an act step's pre-action read — and its `steps` run
    to clear the screen when it matches, wherever in the sequence it surfaced. It is the deterministic
    trigger only; `condition` is a machine predicate, never a model call (prime directive 1).

    One guard is built per step, so `_fires` — the per-entry consecutive-fire counter — resets each
    step; an entry that keeps matching (its recovery didn't clear it) goes inert at
    `_INTERRUPT_MAX_FIRES` and the step falls through to its ordinary outcome. A non-matching entry
    resets its own counter, so "consecutive" stays honest. `failure` records a recovery step's
    failure so the caller fails the step loudly rather than swallowing it (determinism first).
    """

    interrupts: list[Interrupt]
    driver: base.Driver
    network: NetworkSource
    bindings: dict[str, str]
    run_recovery: _ExecSteps
    # The live variables a `var` condition reads (BE-0541); without it such a condition never holds.
    scope: VarScope | None = None
    _fires: dict[int, int] = field(default_factory=dict)
    _total_fires: int = 0
    failure: str | None = None
    # Conditions interpolated once against the step's bindings (below), not per poll: `observe` runs
    # every wait tick, and re-interpolating a `${...}`-free condition there re-serializes it each time
    # for no change. The bindings a guard sees are the step's, fixed for its lifetime.
    _conditions: list[Assertion] = field(init=False)
    # Entries naming a variable this step has no value for. Such an entry never fires: a later step
    # may bind it, and a literal token would satisfy a `notExists` condition on every screen.
    _unbound: set[int] = field(init=False)

    def __post_init__(self) -> None:
        self._unbound = {
            i
            for i, e in enumerate(self.interrupts)
            if _unbound_asserts([e.condition], self.bindings) is not None
        }
        try:
            # An unbound entry is never evaluated, so it is kept as written rather than
            # re-validated half-substituted.
            self._conditions = [
                e.condition
                if i in self._unbound
                else _interp_asserts([e.condition], self.bindings)[0]
                for i, e in enumerate(self.interrupts)
            ]
        except SubstitutedValueError as e:
            self._conditions = []
            self.failure = f"interrupts: {e}"

    def _fire_once(self, elements: list[base.Element]) -> bool:
        """Run one pass over the entries against `elements`; return whether any recovery ran."""
        fired = False
        net = self.network()
        for i, condition in enumerate(self._conditions):
            if self.failure is not None:
                return fired
            if i in self._unbound or self._fires.get(i, 0) >= _INTERRUPT_MAX_FIRES:
                continue
            # An `attribute` condition reads its element beside this tree, so it repeats each tick.
            ctx = _with_attributes(EvalContext(vars=self.scope), self.driver, [condition])
            try:
                raise_on_invalid_css(ctx)
            except base.SelectorError as e:
                self.failure = f"interrupt condition: {e}"
                return fired
            if not assertions.passed(assertions.evaluate(elements, [condition], net, ctx=ctx)):
                self._fires[i] = 0
                continue
            self._fires[i] = self._fires.get(i, 0) + 1
            self._total_fires += 1
            failure = self.run_recovery(self.interrupts[i].steps, self.driver)
            if failure is not None:
                self.failure = failure
                return fired
            fired = True
        if not fired:
            # A quiet pass means the screen settled, so only an unbroken run of recoveries reads as
            # a handoff; a legitimately recurring interstitial starts over on its own budget.
            self._total_fires = 0
        return fired

    def _budget_spent(self) -> bool:
        """Fail the step when handing-off entries keep resetting one another's consecutive count."""
        if self._total_fires <= _INTERRUPT_MAX_FIRES * len(self.interrupts):
            return False
        if self.failure is None:
            # A recovery's own failure or a selector error is the specific reason: do not mask it.
            self.failure = (
                f"interrupt recoveries did not settle the screen after {self._total_fires} "
                "fires (entries may be handing off to each other)"
            )
        return True

    def observe(self, elements: list[base.Element]) -> bool:
        """Check the entries against one poll's tree; return whether the wait should abort now.

        A `True` return means a recovery step just failed (`self.failure` is now set): the outcome
        is already decided, so `_wait`/`_wait_settled` end the poll immediately instead of burning
        the rest of the timeout on a wait that can no longer pass — the caller (the run loop) reads
        `self.failure` for the real reason once `_run_step_body` returns (BE-0314)."""
        self._fire_once(elements)
        self._budget_spent()
        return self.failure is not None

    def clear_before_act(self, seed: list[base.Element]) -> list[base.Element]:
        """Before a UI act, clear any matching interstitial, re-reading until settled or capped.

        `seed` is the pre-action tree the loop already read for the step (a `screenChanged` step's
        `before`, or the one extra query an interrupts-declaring scenario pays for a bare act). Each
        fired recovery actuates, so the new screen is re-read and re-checked — the loop a `wait` gets
        for free from its own polling.

        Returns the settled pre-act tree — the last one read, so it reflects the screen *after* any
        interstitial was cleared. The caller re-baselines its `screenChanged` `before` from it, so a
        recovery's own screen mutation is not misattributed to the step's action (the return is `seed`
        unchanged when nothing fired).
        """
        elements = seed
        while self.failure is None and self._fire_once(elements):
            if self._budget_spent():
                break
            elements = self.driver.query()
        return elements
