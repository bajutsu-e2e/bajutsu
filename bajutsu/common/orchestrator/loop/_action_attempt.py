"""The state one leaf step carries between the phases of `_StepRunner._handle_action`."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from bajutsu.common.assertions import AssertionResult
from bajutsu.common.drivers import base
from bajutsu.common.orchestrator.step_exchanges import StepExchangeRecorder
from bajutsu.common.orchestrator.substitution import SubstitutedValueError, UnresolvedToken
from bajutsu.common.orchestrator.types import (
    AlertEvent,
    AlertTitleCheck,
    StepOutcome,
    UndeclaredInterruption,
)
from bajutsu.common.orchestrator.waits import ResolvingReads, WaitTick, WaitTrace
from bajutsu.common.scenario import Interrupt, Step

from ._interrupt_guard import _InterruptGuard
from .before_capture import BeforeCapture


@dataclass
class _BodyResult:
    """What one run of a step's body decided, and the tree it settled on."""

    ok: bool
    reason: str
    results: list[AssertionResult]
    snapshot: list[base.Element] | None


@dataclass
class _ActionAttempt:
    """One leaf step in flight: the handler's inputs, then what each phase leaves for the next."""

    step: Step
    driver: base.Driver
    idx: int
    kind: str
    outcome: StepOutcome
    start: float
    step_id: str
    # Set only for an `http` step: the recorder its exchange is read back from (BE-0524).
    exchanges: StepExchangeRecorder | None

    # Preparation.
    resolving: ResolvingReads | None
    interrupts: list[Interrupt]
    interp_step: Step
    # Why a token or substituted value stops this step before it can act.
    unrunnable: UnresolvedToken | SubstitutedValueError | None = None
    before_shot: BeforeCapture = field(init=False)
    proof: str | None = None
    pre_query_was_fresh: bool = False
    parse_json_names: list[str] = field(default_factory=list)

    # The screen before the action.
    before: list[base.Element] | None = None
    before_is_fresh: bool = False
    # Set when the step's own app is not in front before it acts (BE-0447).
    front_failure: str | None = None
    front_tree: list[base.Element] | None = None
    guard: _InterruptGuard | None = None
    tip_poll: Callable[[list[base.Element]], bool] | None = None

    # Execution.
    wait_trace: WaitTrace | None = None
    wait_tick: WaitTick | None = None
    secret_bearing: bool = False
    system_alert_title: AlertTitleCheck | None = None
    # Filled only when the alert reservation pushes (a `prompt`/`choice` `handleSystemAlert` step).
    reserved_alerts: list[AlertEvent] = field(default_factory=list)
    reserved_undeclared: list[UndeclaredInterruption] = field(default_factory=list)
    # The label a `handleSystemAlert` step tapped, for `outcome.system_alert` (BE-0445).
    system_alert_taps: list[str] = field(default_factory=list)
    # Non-fatal notes the step's body left for the report, e.g. a `totp` wall-clock jump (BE-0474).
    step_warnings: list[str] = field(default_factory=list)
    # Evidence writes the step body queued until its secrets are registered (BE-0524).
    deferred_writes: list[Callable[[], None]] = field(default_factory=list)
    # Every frame a `websocket` step sent or received, for the secret registration.
    websocket_log: list[dict[str, Any]] = field(default_factory=list)
