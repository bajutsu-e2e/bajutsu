"""Orchestrator — the deterministic Tier-2 run loop.

Each step runs as act -> (wait) -> verify. Pass/fail comes from machine assertions only; no AI
is involved. Execution stops at the first failure.

Split by concern (BE-0043): `types` (results/protocols), `actions` (one-shot effects), `waits`
(condition polling), `substitution` (${...} tokens), `evidence_rules` (capturePolicy / extract),
and `loop` (the run loop itself). The public API — and the internals the test suite drives
directly — are re-exported here, so `from bajutsu.common.orchestrator import ...` is unchanged.
"""

from __future__ import annotations

from bajutsu.common.orchestrator.actions import _action_of, _do_action
from bajutsu.common.orchestrator.loop import MemberStatus, TargetRoster, run_scenario
from bajutsu.common.orchestrator.substitution import _interp_asserts, _interp_step
from bajutsu.common.orchestrator.types import (
    DEFAULT_ALERT_POLL_INTERVAL,
    DEFAULT_FROZEN_SCREEN_TIMEOUT,
    AlertEvent,
    AlertGuardConfig,
    BeforeScreenshot,
    BlockedHandler,
    Clock,
    DeviceControl,
    IgnoredSetting,
    InjectedContext,
    MailboxReader,
    MailboxTimeout,
    MaskingProgress,
    NetworkSource,
    ParallelExchange,
    ProgressFn,
    RealClock,
    RelaunchFn,
    RunResult,
    SkippedCapture,
    StepOutcome,
    SystemAlertTap,
    TargetDeviceInfo,
    TargetRuntime,
    app_text,
    drain_banner_dismissals,
    drain_interruptions,
    push_interruption_policy,
    sanitize_source_stem,
    scenario_slug,
)
from bajutsu.common.orchestrator.waits import _POLL, _wait

__all__ = [
    "DEFAULT_ALERT_POLL_INTERVAL",
    "DEFAULT_FROZEN_SCREEN_TIMEOUT",
    "_POLL",
    "AlertEvent",
    "AlertGuardConfig",
    "BeforeScreenshot",
    "BlockedHandler",
    "Clock",
    "DeviceControl",
    "IgnoredSetting",
    "InjectedContext",
    "MailboxReader",
    "MailboxTimeout",
    "MaskingProgress",
    "MemberStatus",
    "NetworkSource",
    "ParallelExchange",
    "ProgressFn",
    "RealClock",
    "RelaunchFn",
    "RunResult",
    "SkippedCapture",
    "StepOutcome",
    "SystemAlertTap",
    "TargetDeviceInfo",
    "TargetRoster",
    "TargetRuntime",
    "_action_of",
    "_do_action",
    "_interp_asserts",
    "_interp_step",
    "_wait",
    "app_text",
    "drain_banner_dismissals",
    "drain_interruptions",
    "push_interruption_policy",
    "run_scenario",
    "sanitize_source_stem",
    "scenario_slug",
]
