"""What one attempt at a step reads and writes, beside the run-invariant `_LoopConfig`."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from bajutsu.common.assertions import EvalContext
from bajutsu.common.drivers import base
from bajutsu.common.evidence import Artifact
from bajutsu.common.orchestrator.types import (
    AlertEvent,
    AlertGuardConfig,
    AlertTitleCheck,
    ParallelExchange,
    SelectionState,
)
from bajutsu.common.orchestrator.waits import ActuationMark, ResolvingReads, WaitTick, WaitTrace


@dataclass(frozen=True)
class _StepIO:
    """The per-step inputs of one body attempt, and the lists it reports into."""

    bindings: dict[str, str] | None = None
    ctx: EvalContext | None = None
    selection: SelectionState | None = None
    # Armed only for the first attempt, so it is not `_LoopConfig.alert_guard`: a retry passes None.
    alert_guard: AlertGuardConfig | None = None
    system_alert_title: AlertTitleCheck | None = None
    wait_trace: WaitTrace | None = None
    on_wait_tick: WaitTick | None = None
    on_interrupt_poll: Callable[[list[base.Element]], bool] | None = None
    resolving: ResolvingReads | None = None
    actuation_mark: ActuationMark | None = None
    step_id: str | None = None
    step_index: int | None = None
    secret_bearing: bool = False
    alerts: list[AlertEvent] | None = None
    system_alert_taps: list[str] | None = None
    warnings: list[str] | None = None
    exchanges: list[ParallelExchange] | None = None
    artifacts: list[Artifact] | None = None
    deferred_writes: list[Callable[[], None]] | None = None
    websocket_log: list[dict[str, Any]] | None = None
