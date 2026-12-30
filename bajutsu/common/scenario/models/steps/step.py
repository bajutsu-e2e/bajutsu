"""One step: exactly one action, plus its optional modifiers."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Self

from pydantic import Field, PrivateAttr, field_validator, model_validator
from pydantic.json_schema import SkipJsonSchema

from bajutsu.common.scenario.models._base import (
    _CONTROL_FLOW_ACTIONS,
    _exactly_one,
    _Model,
    _validate_capture,
)
from bajutsu.common.scenario.models.actions import (
    Back,
    Background,
    ChooseFiles,
    Clear,
    ClearClipboard,
    ClearKeychain,
    ClearStatusBar,
    Copy,
    Delete,
    Drag,
    Email,
    Eval,
    Foreground,
    Generate,
    HandleSystemAlert,
    HttpRequest,
    InstallApp,
    LongPress,
    Manual,
    Navigate,
    OpenUrl,
    Orientation,
    Otp,
    OverrideStatusBar,
    ParseJson,
    Paste,
    Pinch,
    Press,
    Push,
    Relaunch,
    Rotate,
    Scroll,
    SelectOption,
    SelectPhotos,
    SelectText,
    SetClipboard,
    SetLocation,
    SetPickerValue,
    SetPosture,
    SetPrimaryTarget,
    SetViewport,
    Sleep,
    Swipe,
    TapPoint,
    Totp,
    TypeText,
    Websocket,
)
from bajutsu.common.scenario.models.assertions import Assertion, Wait
from bajutsu.common.scenario.models.hook_command import HookWhen
from bajutsu.common.scenario.models.mocks import Mock
from bajutsu.common.scenario.models.point_selector import PointSelector

from ._shared import _MODIFIERS
from .extract import Extract
from .use import Use

if TYPE_CHECKING:
    from .app import App
    from .for_each import ForEach
    from .group import Group
    from .if_ import If
    from .parallel import Parallel
    from .web import Web
    from .while_ import While


# `name` becomes a filesystem path segment twice over — the run's step_id
# (`orchestrator/loop.py`) and the editor's artifact lookup (`serve/operations/reads.py`) both
# build `f"{sid}/{name}"` and join it onto a real directory with no confinement check downstream.
# Rejecting a path separator or a bare `.`/`..` here, once, at load time, closes the traversal for
# every consumer instead of patching each join site.
_UNSAFE_STEP_NAME_CHARS = ("/", "\\")


class Step(_Model):
    """One action plus optional modifiers (capture / name / extract)."""

    # The three point actions take a `PointSelector`: an `ElementSelector` that also bears a `timeout` (BE-0525).
    tap: PointSelector | None = Field(
        default=None,
        description="Tap the element the selector resolves to; the selector may carry a `timeout` for the wait.",
    )
    tap_point: TapPoint | None = Field(
        default=None,
        alias="tapPoint",
        description="Tap a screen location given by normalized coordinates (0 to 1) rather than a selector.",
    )
    double_tap: PointSelector | None = Field(
        default=None,
        alias="doubleTap",
        description="Double-tap the element the selector resolves to.",
    )
    long_press: LongPress | None = Field(
        default=None,
        alias="longPress",
        description="Press and hold an element for a duration in seconds.",
    )
    type: TypeText | None = Field(
        default=None, description="Enter text, optionally into a selector."
    )
    select: SelectText | None = Field(
        default=None,
        description="Select a field's content before a consuming action such as copy or typing over it.",
    )
    clear: Clear | None = Field(
        default=None, description="Clear the field's entire current content."
    )
    delete: Delete | None = Field(
        default=None, description="Remove a number of characters from the end of the field."
    )
    # `copy_` (alias `copy`) mirrors `assert_` / `if_` / `from_`: the YAML key is `copy`, but the
    # Python field is suffixed so it doesn't shadow pydantic `BaseModel.copy`.
    copy_: Copy | None = Field(
        default=None, alias="copy", description="Copy the active selection to the clipboard."
    )
    paste: Paste | None = Field(
        default=None, description="Focus the field, then paste the clipboard into it."
    )
    # One key from a fixed vocabulary, gated per key by a `pressKey.<Key>` token (BE-0527).
    press: Press | None = Field(
        default=None,
        description="Send a key from a fixed vocabulary to the focused element a number of times.",
    )
    select_option: SelectOption | None = Field(
        default=None,
        alias="selectOption",
        description="Set a native `<select>` to the option with the given value (web).",
    )
    select_photos: SelectPhotos | None = Field(
        default=None,
        alias="selectPhotos",
        description="Pick one or more images from an open system photo picker grid.",
    )
    set_picker_value: SetPickerValue | None = Field(
        default=None,
        alias="setPickerValue",
        description="Move a picker wheel to the row with the given value.",
    )
    # A web-only step gated by the `chooseFiles` capability (BE-0535): hands fixture files to a
    # file input without opening the OS dialog.
    choose_files: ChooseFiles | None = Field(
        default=None,
        alias="chooseFiles",
        description="Set the files of a web file input without opening the OS dialog.",
    )
    swipe: Swipe | None = Field(
        default=None, description="Swipe on an element in a direction, or between two points."
    )
    drag: Drag | None = Field(
        default=None, description="Drag an element with a real pointer in a direction."
    )
    scroll: Scroll | None = Field(
        default=None,
        description="Scroll a region until the target is on screen, failing at the scroll bound.",
    )
    back: Back | None = Field(
        default=None, description="Navigate back one level with the platform's own primitive."
    )
    # A web-only step gated by the `urlNavigation` capability (BE-0464); the YAML value is a plain
    # string, which `Navigate` maps to its `url` field and dumps back.
    navigate: Navigate | None = Field(
        default=None,
        description="Load a URL in the current page, resolved against the target's `baseUrl` (web).",
    )
    # The mobile counterpart, gated by the `openUrl` capability (BE-0487): hands an absolute URL to
    # the OS for the app the driver addresses. A plain string too, mapped to `OpenUrl.url`.
    open_url: OpenUrl | None = Field(
        default=None,
        alias="openUrl",
        description="Hand an absolute URL to the OS for the app the driver addresses.",
    )
    # A web-only resize gated by the `viewportResize` capability (BE-0528), which waits for the page
    # to report the new size before the next step.
    set_viewport: SetViewport | None = Field(
        default=None,
        alias="setViewport",
        description="Resize the page to a width and height in CSS pixels, then wait for the page to report the new size (web).",
    )
    pinch: Pinch | None = Field(
        default=None,
        description="Two-finger magnify: a scale above 1 zooms in, between 0 and 1 zooms out.",
    )
    rotate: Rotate | None = Field(
        default=None,
        description="Two-finger rotation: a positive angle in radians rotates clockwise.",
    )
    wait: Wait | None = Field(
        default=None,
        description="Block until a selector appears or a condition holds, bounded by `timeout`; a timeout fails the step, except `until: settled`, which proceeds with the current screen.",
    )
    # A fixed pause, the one exception to condition-only waits: capped, with a mandatory reason, and
    # surfaced in the report and the determinism audit (`Sleep`).
    sleep: Sleep | None = Field(
        default=None,
        description="Pause for a capped number of seconds with a mandatory reason; the one fixed pause, listed by the determinism audit.",
    )
    assert_: list[Assertion] | None = Field(
        default=None,
        alias="assert",
        description="Assertions checked at this point in the run; the step fails when one does not hold.",
    )
    relaunch: Relaunch | None = Field(
        default=None,
        description="Restart the app process, optionally overriding its launch environment and arguments.",
    )
    set_location: SetLocation | None = Field(
        default=None, alias="setLocation", description="Override the device's GPS location."
    )
    set_posture: SetPosture | None = Field(
        default=None,
        alias="setPosture",
        description="Pose the hinge of a foldable simulator by a named pose or an angle in degrees.",
    )
    set_orientation: Orientation | None = Field(
        default=None,
        alias="setOrientation",
        description="Rotate a simulator to `portrait`, `portraitUpsideDown`, `landscapeLeft`, "
        "or `landscapeRight`, and wait for the app's screen to follow.",
    )
    push: Push | None = Field(
        default=None, description="Deliver a simulated push notification to the app under test."
    )
    use: Use | None = Field(
        default=None,
        description="Expand a reusable component with its params filled in, before the run.",
    )
    http: HttpRequest | None = Field(
        default=None,
        description="Issue an HTTP request, for test-data setup, webhook triggers, or API calls.",
    )
    # A runner-side protocol step beside `http` (BE-0533).
    websocket: Websocket | None = Field(
        default=None,
        description="Open a WebSocket, send frames in order, and receive until a frame satisfies a condition.",
    )
    totp: Totp | None = Field(
        default=None,
        description="Generate an RFC 6238 time-based one-time password into `${vars.*}`, or register a named generator a later `otp` step reads.",
    )
    otp: Otp | None = Field(
        default=None,
        description="Write the current code of a named TOTP generator into `${vars.*}`.",
    )
    generate: Generate | None = Field(
        default=None, description="Compute a random or current-datetime value into `${vars.*}`."
    )
    # `eval_` (alias `eval`) for the same reason as `copy_`: the Python name would shadow a builtin.
    eval_: Eval | None = Field(
        default=None,
        alias="eval",
        description="Run a list of operations over a string and store the result in `${vars.*}`.",
    )
    parse_json: ParseJson | None = Field(
        default=None,
        alias="parseJson",
        description="Read JSON text and copy the values at the given paths into `${vars.*}`.",
    )
    email: Email | None = Field(
        default=None,
        description="Poll a mailbox until a matching message arrives and extract a value into `${vars.*}`.",
    )
    clear_keychain: ClearKeychain | None = Field(
        default=None, alias="clearKeychain", description="Reset the Simulator's keychain."
    )
    clear_clipboard: ClearClipboard | None = Field(
        default=None, alias="clearClipboard", description="Clear the Simulator's pasteboard."
    )
    set_clipboard: SetClipboard | None = Field(
        default=None,
        alias="setClipboard",
        description="Seed the device clipboard with text, for paste flows.",
    )
    # Replaces the app's whole stub table mid-scenario over the in-app control channel (BE-0365
    # unit 4); `[]` removes every stub. A list rather than a wrapper model, so each entry is exactly
    # a scenario-level `mocks` entry.
    set_mocks: list[Mock] | None = Field(
        default=None,
        alias="setMocks",
        description="Replace the app's whole stub table mid-scenario; `[]` removes every stub.",
    )
    background: Background | None = Field(
        default=None, description="Send the app to the background, as the Home button does."
    )
    foreground: Foreground | None = Field(
        default=None, description="Resume a backgrounded app without terminating it."
    )
    # Install another device-group member's build on the step's device, and move the target an
    # omitted `target` resolves to (BE-0447). Both answer to a scenario's device groups, which the
    # scenario's own validator checks; `Step` alone cannot see them.
    install_app: InstallApp | None = Field(
        default=None,
        alias="installApp",
        description="Install the build of another device-group member onto the device this step runs against.",
    )
    set_primary_target: SetPrimaryTarget | None = Field(
        default=None,
        alias="setPrimaryTarget",
        description="From this step on, a step, `interrupts` entry, or `expect` entry that omits `target` runs on the named target.",
    )
    override_status_bar: OverrideStatusBar | None = Field(
        default=None,
        alias="overrideStatusBar",
        description="Override the Simulator's status bar for deterministic screenshots.",
    )
    clear_status_bar: ClearStatusBar | None = Field(
        default=None, alias="clearStatusBar", description="Remove any status bar overrides."
    )
    handle_system_alert: HandleSystemAlert | None = Field(
        default=None,
        alias="handleSystemAlert",
        description="Tap a button on an OS permission prompt, named either by a label selector or by a covered prompt plus a `grant`/`deny` choice.",
    )
    web: Web | None = Field(
        default=None, description="Enter a native WebView and run the inner steps against its DOM."
    )
    app: App | None = Field(
        default=None, description="Activate another app and run the inner steps against its own UI."
    )
    # A target group (BE-0437): names `target` once for a run of ordinary nested steps, expanded
    # away at load time (`_expand_target_groups`) into the same flat, per-step `target:` form
    # BE-0428 already validates and runs. An action, like `web`/`app`, so it obeys the one-action
    # rule — a step cannot combine `steps` with a leaf action.
    steps: list[Step] | None = Field(
        default=None,
        description="Nested steps that share one `target`, expanded into per-step `target` entries at load time.",
    )
    # A human-takeover marker (BE-0185): an operation the AI could not perform, recorded during
    # `record` and — because it has no deterministic run-time equivalent — failing loudly at `run`
    # time rather than faking a pass. A leaf action, so it obeys the one-action rule like the rest.
    manual: Manual | None = Field(
        default=None,
        description="Marker for an operation a human performed during `record`; it fails at `run` time because it has no deterministic equivalent.",
    )
    if_: If | None = Field(
        default=None,
        alias="if",
        description="Run the `then` steps when a condition holds, otherwise the `else` steps.",
    )
    for_each: ForEach | None = Field(
        default=None,
        alias="forEach",
        description="Run the nested steps once per element matching a selector.",
    )
    # A bounded loop (BE-0566): `maxIterations` is mandatory, so the worst case is in the diff.
    while_: While | None = Field(
        default=None,
        alias="while",
        description="Repeat the nested steps while a condition holds, up to a mandatory maximum number of iterations.",
    )
    group: Group | None = Field(
        default=None,
        description="A named run of steps, expanded in place before `run` and folded together in the report.",
    )
    # `http` steps released together (BE-0522).
    parallel: Parallel | None = Field(
        default=None,
        description="`http` steps released together; the step waits until every one has finished.",
    )
    capture: list[str] | None = Field(
        default=None,
        description="Evidence tokens to capture around this step, such as `screenshot.after`.",
    )
    extract: dict[str, Extract] | None = Field(
        default=None,
        description="Element properties to capture into runtime variables, keyed by variable name.",
    )
    name: str | None = Field(default=None, description="Label shown for the step in the report.")
    # Provenance (BE-0044): the natural-language phrase `record` normalized this step from. Pure
    # authoring metadata — `run` never reads it. A modifier, not an action, so it doesn't disturb
    # the one-action rule; allowed on every step but `use`, control-flow included.
    from_: str | None = Field(
        default=None,
        alias="from",
        description="The natural-language phrase `record` normalized this step from; `run` never reads it.",
    )
    # Which of the enclosing scenario's `targets` this step runs against (BE-0428). A modifier, not
    # an action, like `from_` above — required or optional depending on how many names
    # `scenario.target_names` holds, a rule `Step` itself cannot enforce since it cannot see the
    # enclosing scenario
    # (`_check_target_requirements` does, from `Scenario`'s own validator).
    target: str | None = Field(
        default=None,
        description="Which of the scenario's declared `targets` this step runs against.",
    )
    # Turns a `steps` group into a conditional block of a `setup` list (BE-0513): its steps run only
    # where the condition holds, decided before the scenario's first step from the same facts a
    # hook command reads, never the screen. `target` is then optional. Allowed only at the top
    # level of a `setup` list, which the scenario and the target's `hooks` check.
    when: HookWhen | None = Field(
        default=None,
        description="Condition, decided before the first step from the facts a hook command reads, that makes a `setup` block run; allowed only at the top level of a `setup` list.",
    )
    # Report-internal: which `group` (and which occurrence of it) `expand()` pulled this step out
    # of, so `report.html` can fold it back together. Never exposed in `bajutsu schema`
    # (`SkipJsonSchema` keeps both off the authoring surface), but not rejected on ordinary
    # `model_validate` either: `expand()` sets these via `model_copy(update=...)`, which makes both
    # a *set*, non-default field, so a dump the run path re-validates (`redact_totp_secrets`,
    # `load_run`'s reload of its own `scenario.yaml`) carries a real value neither `exclude_none`
    # nor `exclude_defaults` drops. Rejecting that value on re-validation — as an earlier version of
    # this field did — broke exactly that round trip; see `serialize.py`'s `redact_totp_secrets`
    # docstring for the matching BE-0401 precedent this field now follows instead.
    report_group: SkipJsonSchema[str | None] = Field(
        default=None,
        alias="_reportGroup",
        description="Report-internal: the `group` this step was expanded out of; not part of the authoring surface.",
    )
    report_group_id: SkipJsonSchema[int | None] = Field(
        default=None,
        alias="_reportGroupId",
        description="Report-internal: which occurrence of that group the step belongs to; not part of the authoring surface.",
    )
    # Report-internal, like the two above: the `hooks` component file that added this step to a
    # `setup` or `cleanup` list (BE-0512), so the report can name it beside the step.
    component: SkipJsonSchema[str | None] = Field(
        default=None,
        alias="_component",
        description="Report-internal: the `hooks` component file that added this step to a `setup` or `cleanup` list.",
    )
    # The scenario's `primaryTarget` an omitted `target` resolved to at load time (BE-0436). Private
    # rather than written back onto `target`, so `model_dump()` — the serve editor's splice and the
    # run's `scenario.yaml` snapshot — keeps the step as terse as the author wrote it.
    _resolved_target: str | None = PrivateAttr(default=None)
    # The directory a fixture ref in this step resolves against, when that is not the scenario
    # file's: a `hooks.use` component file's own (BE-0535). Private, since the report reads
    # `_component` and a file's directory is no part of what the author wrote.
    _fixture_base: Path | None = PrivateAttr(default=None)

    @property
    def fixture_base(self) -> Path | None:
        """The directory this step's fixture refs resolve against, or None for the scenario's own."""
        return self._fixture_base

    def set_fixture_base(self, base: Path | None) -> None:
        """Record the directory this step's fixture refs resolve against (BE-0535)."""
        self._fixture_base = base

    @property
    def resolved_target(self) -> str | None:
        """The target this step runs against: its own `target`, else the primary it resolved to."""
        return self.target or self._resolved_target

    def resolve_target(self, target: str | None) -> None:
        """Record the primary target an omitted `target` defaults to, or None for none (BE-0436)."""
        self._resolved_target = target

    @field_validator("capture")
    @classmethod
    def _cap(cls, v: list[str] | None) -> list[str] | None:
        return _validate_capture(v) if v is not None else v

    @field_validator("assert_")
    @classmethod
    def _assert_not_empty(cls, v: list[Assertion] | None) -> list[Assertion] | None:
        # An empty list asserts nothing yet reads as a check that passed.
        if v is not None and not v:
            raise ValueError("assert must list at least one assertion")
        return v

    @field_validator("name")
    @classmethod
    def _safe_name(cls, v: str | None) -> str | None:
        if v is not None and (any(c in v for c in _UNSAFE_STEP_NAME_CHARS) or v in (".", "..")):
            raise ValueError(
                f"name must not contain a path separator or be '.'/'..' (see docs/reference/scenario/steps-input.md): {v!r}"
            )
        return v

    @field_validator("navigate", mode="before")
    @classmethod
    def _navigate_is_a_string(cls, v: object) -> object:
        # The authored form is a plain string; see `Navigate` for why a mapping is refused here.
        if v is not None and not isinstance(v, (str, Navigate)):
            # pydantic turns only a ValueError into a ValidationError naming the field.
            raise ValueError("navigate takes a URL string, e.g. `navigate: /settings`")
        return v

    @field_validator("open_url", mode="before")
    @classmethod
    def _open_url_is_a_string(cls, v: object) -> object:
        # The authored form is a plain string; see `OpenUrl` for why a mapping is refused here.
        if v is not None and not isinstance(v, (str, OpenUrl)):
            raise ValueError('openUrl takes a URL string, e.g. `openUrl: "myapp://orders/42"`')
        return v

    @model_validator(mode="after")
    def _one_action(self) -> Self:
        _exactly_one(self, _STEP_ACTIONS, "see docs/reference/scenario/steps-input.md")
        return self

    @model_validator(mode="after")
    def _no_modifiers_on_control_flow(self) -> Self:
        action = next((a for a in _CONTROL_FLOW_ACTIONS if getattr(self, a) is not None), None)
        if action is not None:
            if self.capture is not None:
                raise ValueError(f"capture is not supported on {action} steps")
            if self.extract is not None:
                raise ValueError(f"extract is not supported on {action} steps")
        return self

    @model_validator(mode="after")
    def _target_group(self) -> Self:
        # A target group (BE-0437) never reaches the runner — expansion replaces it with its own
        # nested steps before the scenario finishes loading. `target` is what it exists to fix
        # once, so it is required unconditionally, not only once the scenario declares two or more
        # targets like a leaf action's. Every other modifier (`_MODIFIERS` minus `target`) is read
        # off the one step the runner executes; setting one here would vanish with expansion,
        # silently, so it is refused at load time instead.
        if self.steps is None:
            if self.when is not None:
                raise ValueError(
                    "when: a step takes `when` only as a conditional block of `setup`, holding "
                    "`when` and `steps`; branch on the screen with an `if` step instead"
                )
            return self
        if "when" in self.model_fields_set and self.when is None:
            # `when:` with its body commented out would otherwise turn the block into a target
            # group that runs everywhere, the case a cleanup rule's `when` refuses too.
            raise ValueError(
                "steps: a conditional block's `when` cannot be null; leave it out for a target group"
            )
        block = self.when is not None
        kind = "conditional block" if block else "target group"
        if not block and not self.target:
            raise ValueError(
                "steps: target is required on a target group (see docs/reference/scenario/steps-input.md)"
            )
        if not self.steps:
            raise ValueError(
                f"steps: a {kind}'s steps must not be empty (see docs/reference/scenario/steps-input.md)"
            )
        for field in _MODIFIERS:
            if field in ("target", "when"):
                continue
            if getattr(self, field) is not None:
                alias = type(self).model_fields[field].alias or field
                raise ValueError(
                    f"steps: {alias} is not supported on a {kind} (see docs/reference/scenario/steps-input.md)"
                )
        for child in self.steps:
            if child.steps is not None:
                inner = "conditional block" if child.when is not None else "target group"
                article = "another" if inner == kind else "a"
                raise ValueError(
                    f"steps: a {inner} cannot nest directly inside {article} {kind} (see docs/reference/scenario/steps-input.md)"
                )
            if self.target is not None and child.target is not None:
                raise ValueError(
                    f"steps: a step nested directly inside a {kind} must omit target — "
                    f"the {kind} already fixed it (see docs/reference/scenario/steps-input.md)"
                )
        return self

    @model_validator(mode="after")
    def _no_target_on_set_primary_target(self) -> Self:
        # `setPrimaryTarget` takes its target as an argument, never as the step modifier: a modifier
        # would say which device the step runs on, which a routing-only step has none of (BE-0447).
        if self.set_primary_target is not None and self.target is not None:
            raise ValueError(
                "setPrimaryTarget takes its target as an argument — "
                "write setPrimaryTarget: { target: ... }, not a target modifier"
            )
        return self

    @model_validator(mode="after")
    def _no_modifiers_on_use(self) -> Self:
        # `target` is the one exception: expansion stamps it onto every step the component
        # produces instead of dropping it (BE-0446).
        if self.use is not None:
            present = [
                (field.alias or name)
                for name, field in type(self).model_fields.items()
                if name in _MODIFIERS and name != "target" and getattr(self, name) is not None
            ]
            if present:
                raise ValueError(
                    f"use steps take no modifiers, got {', '.join(present)} — expansion replaces "
                    "the step with the component's own steps, which would silently discard them"
                )
        return self


_STEP_ACTIONS = tuple(f for f in Step.model_fields if f not in _MODIFIERS)
