"""Shared types for the orchestrator: protocols, result dataclasses, and injected callables.

These carry no run logic, so they can be imported by every other orchestrator module (and by
the runner) without a cycle.
"""

from ._functions import _BLOCKED_SCREEN_NOTE as _BLOCKED_SCREEN_NOTE
from ._functions import _UNCLEARED_PROMPT_NOTE as _UNCLEARED_PROMPT_NOTE
from ._functions import _UNDECLARED_INTERRUPTION_NOTE as _UNDECLARED_INTERRUPTION_NOTE
from ._functions import _UNHANDLED_ALERT_NOTE as _UNHANDLED_ALERT_NOTE
from ._functions import (
    AlertTitleCheck,
    alert_block_note,
    channel_degraded,
    collapsed_tree_note,
    drain_actuations,
    drain_banner_dismissals,
    drain_channel_notes,
    drain_interruptions,
    drain_page_events,
    observed_alert_labels,
    prompt_title_check,
    push_interruption_policy,
    sanitize_source_stem,
    scenario_slug,
    selector_names_button,
    step_dir_name,
    uncleared_prompt_note,
    undeclared_interruption_note,
)
from ._functions import _alert_button as _alert_button
from ._functions import _no_network as _no_network
from ._shared import (
    BlockedHandler,
    MaskingProgress,
    NetworkSource,
    ProgressFn,
    RelaunchFn,
    WallClock,
    app_text,
)
from .alert_event import AlertEvent
from .alert_guard_config import (
    DEFAULT_ALERT_POLL_INTERVAL,
    DEFAULT_FROZEN_SCREEN_TIMEOUT,
    AlertGuardConfig,
)
from .before_screenshot import BeforeScreenshot, BeforeScreenshotSource
from .clock import Clock
from .derived_secrets import DerivedSecrets, mask_derived_text
from .device_control import DeviceControl
from .drained_interruption_events import DrainedInterruptionEvents
from .ignored_setting import IgnoredSetting
from .injected_context import InjectedContext
from .mailbox_reader import MailboxReader, MailboxTimeout
from .parallel_exchange import ParallelExchange
from .real_clock import RealClock
from .resolved_alert_rule import ResolvedAlertRule
from .run_result import RunResult
from .selection_state import SelectionState
from .skipped_capture import SkippedCapture
from .step_gate import StepGate, StepPause
from .step_outcome import StepOutcome
from .system_alert_tap import SystemAlertTap
from .target_device_info import TargetDeviceInfo

# Imported after the plain result types above: `TargetRuntime` carries the live driver and evidence
# sink a run binds per target, so it depends on layers those types do not.
from .target_runtime import TargetRuntime
from .undeclared_interruption import UndeclaredInterruption

__all__ = [
    "DEFAULT_ALERT_POLL_INTERVAL",
    "DEFAULT_FROZEN_SCREEN_TIMEOUT",
    "AlertEvent",
    "AlertGuardConfig",
    "AlertTitleCheck",
    "BeforeScreenshot",
    "BeforeScreenshotSource",
    "BlockedHandler",
    "Clock",
    "DerivedSecrets",
    "DeviceControl",
    "DrainedInterruptionEvents",
    "IgnoredSetting",
    "InjectedContext",
    "MailboxReader",
    "MailboxTimeout",
    "MaskingProgress",
    "NetworkSource",
    "ParallelExchange",
    "ProgressFn",
    "RealClock",
    "RelaunchFn",
    "ResolvedAlertRule",
    "RunResult",
    "SelectionState",
    "SkippedCapture",
    "StepGate",
    "StepOutcome",
    "StepPause",
    "SystemAlertTap",
    "TargetDeviceInfo",
    "TargetRuntime",
    "UndeclaredInterruption",
    "WallClock",
    "alert_block_note",
    "app_text",
    "channel_degraded",
    "collapsed_tree_note",
    "drain_actuations",
    "drain_banner_dismissals",
    "drain_channel_notes",
    "drain_interruptions",
    "drain_page_events",
    "mask_derived_text",
    "observed_alert_labels",
    "prompt_title_check",
    "push_interruption_policy",
    "sanitize_source_stem",
    "scenario_slug",
    "selector_names_button",
    "step_dir_name",
    "uncleared_prompt_note",
    "undeclared_interruption_note",
]
