"""The mutable context a run's step loop carries across its recursive descent."""

from __future__ import annotations

from dataclasses import dataclass, field

from bajutsu.common.drivers import base
from bajutsu.common.evidence import Artifact
from bajutsu.common.orchestrator.types import DerivedSecrets, SelectionState, StepOutcome
from bajutsu.common.orchestrator.waits import ActuationMark

from ._step_counter import _StepCounter
from .app_crash_latches import AppCrashLatches
from .target_roster import TargetRoster


@dataclass
class StepLoopState:
    """The mutable context a run's step loop carries across its recursive descent.

    Aggregates what the loop used to smuggle through closure `nonlocal`s and free variables, so a
    single object threads the shared state through nested `if` / `forEach` / `web` groups and an
    interrupt's recovery — all of which run through the same step loop and must see the same
    counter, outcomes, bindings, and screen-read bookkeeping.
    """

    counter: _StepCounter
    outcomes: list[StepOutcome]
    # `bindings` is a mutable dict (guaranteed by `run_scenario`) — extract steps add `vars.*`
    # entries so that subsequent steps and scenario-level `expect` can reference them.
    bindings: dict[str, str]
    # Scenario-scoped like `bindings`, and for the same reason: `run_scenario` creates one and hands
    # every phase the same object, so what a failing `relaunch` in `steps` latched still suppresses
    # the probe for a `cleanup: on: failure` rule dispatched afterward (BE-0424).
    app_crash: AppCrashLatches
    # One selection tracker per run, shared across the recursive step loop (like `_StepCounter`), so
    # a `copy` sees the selection a prior `select` left — and any action in between clears it (BE-0265).
    selection: SelectionState = field(default_factory=SelectionState)
    # Scenario-scoped like `bindings` and shared by every phase the same way: a `cleanup` step that
    # reads a variable `steps` derived from a secret must still know it is secret (BE-0472).
    derived: DerivedSecrets = field(default_factory=DerivedSecrets)
    # `prev_after` carries a step's post-step tree to the next step's `before` (BE-0234 Unit 2):
    # nothing actuates between the two, so they observe the same device state and the `before` read
    # is skipped. It holds only a tree we actually read; a step that took no read leaves it None so
    # the next `before` reads fresh, and a `web` block resets it (the tree is a different driver's).
    prev_after: list[base.Element] | None = None
    # Whether the scenario's first step has run the guard once before acting (`_clear_entry_alert`).
    # Scenario-scoped like the counter, so a nested group's first step does not run it again.
    entry_alert_checked: bool = False
    # The previous step's `after.png` artifact, reused as this step's `before.png` (BE-0407 Unit 1)
    # instead of a fresh `driver.screenshot()`: nothing actuates between the two, so they are the
    # identical pixels. Set only when the shutter actually wrote a screenshot (a `NullSink` writes
    # nothing, so this stays `None` under it); `_handle_action` additionally forces it to `None` for
    # a recovery step, a `handleSystemAlert` step, or any scenario declaring `interrupts` — the
    # cases where an asynchronous interstitial could have arrived since, which the "nothing
    # actuated" premise does not rule out. Unlike `prev_after`, a `web` block does *not* reset this:
    # the shutter always targets the native driver, so the screen it captures is the same one
    # throughout, web block or not.
    prev_after_screenshot: Artifact | None = None
    # The declared target the *previous* top-level-routed step ran against (BE-0428) — "" before any
    # such step has run. `_StepRunner._route` resets `prev_after`/`prev_after_screenshot` when a
    # step's own target differs from this, not when it differs from `self` (the runner driving the
    # current loop): the loop always starts on the primary, so comparing against `self` alone misses
    # a switch *back* to the primary after a detour through another target (`app, web, app`), the
    # third step then wrongly reusing the second step's device state as its own `before`.
    last_target: str = ""
    total_reads: int = 0  # runner-issued screen reads, the BE-0234 read-count yardstick (Unit 1)
    # True while an interrupt's own recovery steps run (BE-0314). Those steps go through the step loop
    # too, so without this an interrupt whose recovery targets the very screen its `condition` matches
    # would re-trigger itself on each recovery step and recurse without end. Suppressing the guard
    # while recovery runs also keeps a run's interrupt handling to the outermost screen, not the
    # handlers reacting to each other mid-recovery.
    running_recovery: bool = False
    # When the proactive notification-banner sweep (BE-0416 Unit 8) last actually queried the
    # backend, in `clock.now()` units — `None` before the run's first step. Rate-limits that query
    # to the resolved poll interval, decoupled from how often a step runs, the same way the
    # runner rate-limits its own SpringBoard check (BE-0461).
    last_notification_banner_poll_at: float | None = None
    # Which declared targets can take a step and which one is the primary now (BE-0447). Shared by
    # every phase like `app_crash`; `None` for a scenario declaring no targets.
    roster: TargetRoster | None = None
    # Whether a `run --step` gate has already stopped on this run's failure. A failing step inside an
    # `if` / `forEach` / `web` block hands its reason back through every enclosing step, so without
    # this latch the operator would be stopped once per level for the one failure that ends the run.
    failure_paused: bool = False
    # The last actuating step's mark per target, which opens a `renderSettled` wait's onset window
    # (BE-0547). Shared by every phase like `app_crash`; None for a scenario with no such wait, so
    # no other run pays the clock read.
    actuation_marks: dict[str, ActuationMark] | None = None
