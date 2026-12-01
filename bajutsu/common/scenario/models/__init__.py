"""Scenario spec models — the structure normalized from natural language.

Validated strictly with pydantic (extra="forbid" rejects unknown keys). The deterministic
runner executes this structure with no AI. The models are split by domain so a new action,
assertion, or evidence rule adds to one focused module instead of a single large file (BE-0043):

- ``_base``      — the strict pydantic base, shared validators, token grammars
- ``selector``   — how a step/assertion addresses an element
- ``actions``    — one-shot device actions (gestures, text, device control, http)
- ``assertions`` — machine checks and the wait conditions that reuse them
- ``steps``      — the step aggregator, the macro/extract modifiers, if/forEach control flow
- ``evidence``   — capturePolicy triggers/rules, redaction, network filter
- ``mocks``      — deterministic network stubs
- ``scenario``   — preconditions, the scenario, its component, the scenario-file wrapper

The full public API is re-exported here, so ``from bajutsu.common.scenario.models import X`` (and
``from bajutsu.common.scenario import X``) keep working unchanged.
"""

from __future__ import annotations

from bajutsu.common.scenario.models._base import Point
from bajutsu.common.scenario.models.actions import (
    Background,
    ClearClipboard,
    ClearKeychain,
    ClearStatusBar,
    DatetimeValue,
    Drag,
    Email,
    EmailExtract,
    EmailMatch,
    Eval,
    EvalTarget,
    Foreground,
    Generate,
    HandleSystemAlert,
    HttpRequest,
    InstallApp,
    LongPress,
    Manual,
    Navigate,
    OpenUrl,
    Otp,
    OverrideStatusBar,
    ParseJson,
    ParseJsonField,
    Paste,
    Pinch,
    Push,
    RandomValue,
    Relaunch,
    Rotate,
    Scroll,
    SelectOption,
    SelectPhotos,
    SetClipboard,
    SetLocation,
    SetPickerValue,
    SetPrimaryTarget,
    SetViewport,
    Sleep,
    Swipe,
    TapPoint,
    Totp,
    TypeText,
    VarTarget,
)
from bajutsu.common.scenario.models.assertions import _ASSERTION_KINDS as ASSERTION_KINDS
from bajutsu.common.scenario.models.assertions import (
    Assertion,
    AttributeMatch,
    ClipboardMatch,
    CountMatch,
    CountOp,
    EventMatch,
    ExcludeRegion,
    Exists,
    GoldenMatch,
    Gone,
    RequestMatch,
    ResponseSchemaMatch,
    SelectorRegion,
    TextMatch,
    VisualMatch,
    Wait,
    WaitRequest,
)
from bajutsu.common.scenario.models.evidence import (
    CaptureRule,
    Network,
    NetworkFilter,
    Redact,
    Trigger,
)
from bajutsu.common.scenario.models.mocks import Mock, MockResponse
from bajutsu.common.scenario.models.point_selector import PointSelector
from bajutsu.common.scenario.models.scenario import (
    Component,
    Preconditions,
    Scenario,
    ScenarioFile,
    ScenarioHooks,
    SystemAlertRule,
)
from bajutsu.common.scenario.models.scenario import (
    _check_open_urls as _check_open_urls,
)
from bajutsu.common.scenario.models.scenario import (
    _check_target_requirements as _check_target_requirements,
)
from bajutsu.common.scenario.models.scenario import (
    _expand_target_groups as _expand_target_groups,
)
from bajutsu.common.scenario.models.scenario import (
    _scenarios_declaring_targets as _scenarios_declaring_targets,
)
from bajutsu.common.scenario.models.selector import Selector
from bajutsu.common.scenario.models.steps import _STEP_ACTIONS as STEP_ACTIONS
from bajutsu.common.scenario.models.steps import (
    App,
    CleanupRule,
    Extract,
    ForEach,
    Group,
    If,
    Interrupt,
    InterruptEntry,
    Parallel,
    Step,
    SystemAlertInterrupt,
    TipKitInterrupt,
    Use,
    Web,
    check_interrupt_entries,
    screen_entries,
    system_alert_entries,
    tip_kit_entry,
)

__all__ = [
    "ASSERTION_KINDS",
    "STEP_ACTIONS",
    "App",
    "Assertion",
    "AttributeMatch",
    "Background",
    "CaptureRule",
    "CleanupRule",
    "ClearClipboard",
    "ClearKeychain",
    "ClearStatusBar",
    "ClipboardMatch",
    "Component",
    "CountMatch",
    "CountOp",
    "DatetimeValue",
    "Drag",
    "Email",
    "EmailExtract",
    "EmailMatch",
    "Eval",
    "EvalTarget",
    "EventMatch",
    "ExcludeRegion",
    "Exists",
    "Extract",
    "ForEach",
    "Foreground",
    "Generate",
    "GoldenMatch",
    "Gone",
    "Group",
    "HandleSystemAlert",
    "HttpRequest",
    "If",
    "InstallApp",
    "Interrupt",
    "InterruptEntry",
    "LongPress",
    "Manual",
    "Mock",
    "MockResponse",
    "Navigate",
    "Network",
    "NetworkFilter",
    "OpenUrl",
    "Otp",
    "OverrideStatusBar",
    "Parallel",
    "ParseJson",
    "ParseJsonField",
    "Paste",
    "Pinch",
    "Point",
    "PointSelector",
    "Preconditions",
    "Push",
    "RandomValue",
    "Redact",
    "Relaunch",
    "RequestMatch",
    "ResponseSchemaMatch",
    "Rotate",
    "Scenario",
    "ScenarioFile",
    "ScenarioHooks",
    "Scroll",
    "SelectOption",
    "SelectPhotos",
    "Selector",
    "SelectorRegion",
    "SetClipboard",
    "SetLocation",
    "SetPickerValue",
    "SetPrimaryTarget",
    "SetViewport",
    "Sleep",
    "Step",
    "Swipe",
    "SystemAlertInterrupt",
    "SystemAlertRule",
    "TapPoint",
    "TextMatch",
    "TipKitInterrupt",
    "Totp",
    "Trigger",
    "TypeText",
    "Use",
    "VarTarget",
    "VisualMatch",
    "Wait",
    "WaitRequest",
    "Web",
    "check_interrupt_entries",
    "screen_entries",
    "system_alert_entries",
    "tip_kit_entry",
]
