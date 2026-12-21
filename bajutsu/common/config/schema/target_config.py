"""One app's block under `targets.<name>` — where every per-app difference is declared (BE-0452)."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Any

from pydantic import Field, ValidationError, model_validator

from bajutsu.common.scenario import (
    Assertion,
    CycleSettle,
    Interrupt,
    Posture,
    RenderSettle,
    find_css,
    find_tag,
    tip_kit_entry,
)
from bajutsu.common.scenario.step_walk import nested_steps

from ._model import _Model
from .ai_settings import AiSettings
from .evidence import Evidence
from .hooks import Hooks
from .paths import Paths
from .platform._shared import ANY_KIND, AppCommon
from .platform.ios import IosDriver, IosRunsOn
from .platform.registry import schema_for, validate_group
from .services import Services

# The twelve keys a target accepts, in the order the documentation lists them.
TARGET_KEYS: tuple[str, ...] = (
    "platform",
    "subject",
    "runsOn",
    "driver",
    "services",
    "hooks",
    "evidence",
    "paths",
    "ai",
    "renderSettle",
    "cycleSettle",
    "posture",
)

# A key a target no longer accepts, and where its value goes now. The loader reads none of them, so
# the error is the whole migration path an author gets.
MOVED_TARGET_KEYS: dict[str, str] = {
    "app": "`subject`, the thing under test; the fields inside keep their names (BE-0470)",
    "notify": "the top-level `notify` list, which alone says where results go; an endpoint's "
    "`targets:` narrows it to scenario names (BE-0473)",
}

# Where each field of the removed `run` group went (BE-0473), for a target, `defaults`, and
# `defaults.platforms.<platform>` alike. Pydantic's generic extra-field error names no replacement.
MOVED_RUN_KEYS: dict[str, str] = {
    # `defaults` has no `subject`, so a shared erase goes under its platform block.
    "erase": "subject.reinstall: erase (in defaults, platforms.<platform>.subject.reinstall)",
    "network": "evidence.collectNetwork",
    "visualCompare": "evidence.visualCompare",
    "secrets": "evidence.secrets",
    "systemAlertHandling": "hooks.interrupts: one `- systemAlert: <prompt>` entry with its `choice` "
    "per rule, carrying pollInterval and frozenScreenTimeout on the entries they serve",
    "tipKitHandling": "hooks.interrupts: `- tipKit: dismiss`",
    "ignoredSettings": "runsOn.ignoredSettings",
}


# A value that switched something off has no entry to move to, so its message names what remains.
_OFF_MOVES: dict[str, str] = {
    "systemAlertHandling": "has no config form: the guard is on unless --no-system-alert-handling is "
    "passed to run, record, or crawl; to leave one prompt alone, write `- systemAlert: <prompt>` "
    "with `choice: leave` in hooks.interrupts",
    "tipKitHandling": "has no config form to keep: TipKit is off unless a `- tipKit: dismiss` entry "
    "asks for it, so delete the key",
}


def run_moves(where: str, run: Any, *, per_platform: bool = False) -> str:
    """The message naming where each key of a removed `run` block went (BE-0473).

    A `false` that switched the guard or TipKit off is named with what remains of it, since deleting
    the key would otherwise turn the guard back on in `record` and `crawl` without a word. Under
    `defaults.platforms.<platform>` (*per_platform*), which holds no `hooks`, an interrupts entry is
    sent to each target of the platform instead.
    """
    if not isinstance(run, dict):
        return f"{where} was removed"
    moves: list[str] = []
    for key in (k for k in run if k in MOVED_RUN_KEYS):
        if run[key] is False and key in _OFF_MOVES:
            moves.append(f"{where}.{key}: false {_OFF_MOVES[key]}")
        elif per_platform and MOVED_RUN_KEYS[key].startswith("hooks.interrupts"):
            moves.append(
                f"{where}.{key} moved to {MOVED_RUN_KEYS[key]}, written on each target of the "
                "platform or a template they extend; defaults.platforms has no hooks"
            )
        else:
            moves.append(f"{where}.{key} moved to {MOVED_RUN_KEYS[key]}")
    return "; ".join(moves) or f"{where} was removed"


def _validated(where: str, validate: Callable[[], _Model]) -> _Model:
    # A group's own failure (a missing `subject.id`, say) reads as `subject.id: Field required` rather than
    # as a nested Pydantic report, so the target's location prefix stays the only one shown.
    try:
        return validate()
    except ValidationError as exc:
        raise ValueError(
            "\n".join(
                f"{'.'.join(str(p) for p in (where, *e['loc']))}: {e['msg']}" for e in exc.errors()
            )
        ) from None


def _interrupt_assertions(entry: Interrupt) -> list[Assertion]:
    """Every assertion an interrupt polls or runs: its condition and its recovery steps' checks."""
    conditions = [entry.condition]
    for step in nested_steps(entry.steps):
        conditions.extend(step.assert_ or [])
        if step.if_ is not None:
            conditions.append(step.if_.condition)
        if step.while_ is not None:
            conditions.append(step.while_.condition)
    return conditions


class TargetConfig(_Model):
    """One app's config under `targets.<name>`, after `defaults` has been merged into it.

    `platform` decides the actuator and selects the models that validate the three platform-shaped
    groups (`subject`, `runsOn`, and `driver`) from the registry, so the core names no platform here. Every model forbids extra keys, so a key another platform takes
    fails as unknown, with the accepted fields listed.
    """

    platform: str = Field(
        description="Platform of the target; it selects the models that validate `subject`, `runsOn`, and `driver`."
    )
    # Validated by the registered model for `platform`; the concrete type is that model.
    subject: _Model = Field(description="The app under test, validated by the model of `platform`.")
    runs_on: _Model = Field(
        alias="runsOn",
        description="The destination the target runs on, validated by the model of `platform`.",
    )
    driver: _Model = Field(description="Driver settings, validated by the model of `platform`.")
    services: Services = Field(default_factory=Services, description="Services the run depends on.")
    hooks: Hooks = Field(
        default_factory=Hooks,
        description="Steps and commands that wrap every scenario of the target.",
    )
    evidence: Evidence = Field(
        default_factory=Evidence, description="Evidence the run captures and the values it masks."
    )
    paths: Paths = Field(
        default_factory=Paths,
        description="Directories the target reads, relative to the config file.",
    )
    # Per-target AI provider/model/endpoint/key (BE-0047), overriding `defaults.ai` field by field.
    ai: AiSettings | None = Field(
        default=None,
        description="AI settings for this target, overriding `defaults.ai` field by field.",
    )
    # Thresholds of the rendered-screen settle signal (BE-0547), for this app alone.
    render_settle: RenderSettle = Field(
        default_factory=RenderSettle,
        alias="renderSettle",
        description="Thresholds of the rendered-screen settle signal for this target.",
    )
    # When a repeating screen counts as settled (BE-0562), for this app alone.
    cycle_settle: CycleSettle = Field(
        default_factory=CycleSettle,
        alias="cycleSettle",
        description="When a screen that repeats the same states counts as settled for this target.",
    )

    # How `setPosture` poses a foldable simulator (BE-0582), for this app alone.
    posture: Posture = Field(
        default_factory=Posture,
        description="The route the `setPosture` step poses a foldable Simulator's hinge through for this target.",
    )

    @model_validator(mode="after")
    def _attribute_needs_web(self) -> TargetConfig:
        # The capability preflight reads the scenario alone, so a config-declared interrupt is checked
        # here instead (BE-0466). On the merged target, not on `Hooks`, which carries no platform —
        # and `defaults.hooks` has already merged in, so both shapes are judged under this platform.
        if schema_for(self.platform).element_attribute:
            return self
        for i, entry in enumerate(self.hooks.interrupts):
            if not isinstance(entry, Interrupt):
                continue
            conditions = _interrupt_assertions(entry)
            if any(a.attribute is not None for a in conditions):
                raise ValueError(
                    f"hooks.interrupts[{i}]: an `attribute` assertion needs a web target; "
                    f"platform {self.platform!r} cannot read an HTML attribute (BE-0466)"
                )
        return self

    @model_validator(mode="after")
    def _version_hook_is_readable(self) -> TargetConfig:
        # A `from: hook` version names a `beforeRun` entry of this target, and the stamp is plain
        # metadata that several writers copy, so a masked entry's value must not enter it (BE-0532).
        version = getattr(self.subject, "version", None)
        if version is None or version.source != "hook":
            return self
        entry = next((e for e in self.hooks.before_run if e.qualified_name == version.hook), None)
        if entry is None:
            raise ValueError(
                f"subject.version.hook names {version.hook!r}, which is no hooks.beforeRun entry "
                "of this target"
            )
        if entry.mask:
            raise ValueError(
                f"subject.version.hook names {version.hook!r}, which sets `mask: true`; a masked "
                "value must not enter the provenance stamp"
            )
        return self

    @model_validator(mode="after")
    def _css_needs_web(self) -> TargetConfig:
        # Like `attribute` above: a `css` selector in the readiness condition or a config-declared
        # interrupt is read by no scenario-side preflight, so it is refused here (BE-0542).
        if schema_for(self.platform).css_selector:
            return self
        where = None
        if isinstance(self.subject, AppCommon) and find_css(self.subject.start_when) is not None:
            where = "subject.startWhen"
        else:
            where = next(
                (
                    f"hooks.interrupts[{i}]"
                    for i, entry in enumerate(self.hooks.interrupts)
                    if isinstance(entry, Interrupt) and find_css(entry) is not None
                ),
                None,
            )
        if where is not None:
            raise ValueError(
                f"{where}: a `css` selector is web-only (capability `cssSelector`); "
                f"platform {self.platform!r} cannot resolve one (BE-0542)"
            )
        return self

    @model_validator(mode="after")
    def _tag_needs_web(self) -> TargetConfig:
        # As `_css_needs_web`: the readiness condition and a config-declared interrupt are read by
        # no scenario-side preflight (BE-0577).
        if schema_for(self.platform).tag_selector:
            return self
        where = None
        if isinstance(self.subject, AppCommon) and find_tag(self.subject.start_when) is not None:
            where = "subject.startWhen"
        else:
            where = next(
                (
                    f"hooks.interrupts[{i}]"
                    for i, entry in enumerate(self.hooks.interrupts)
                    if isinstance(entry, Interrupt) and find_tag(entry) is not None
                ),
                None,
            )
        if where is not None:
            raise ValueError(
                f"{where}: a `tag` selector is web-only (capability `tagSelector`); "
                f"platform {self.platform!r} cannot resolve one (BE-0577)"
            )
        return self

    @model_validator(mode="after")
    def _no_full_page_in_interrupts(self) -> TargetConfig:
        # Refused on every platform, not only off the web (BE-0536): the per-kind narrowing and the
        # multi-kind refusal both read the scenario alone, and this keeps either from needing the
        # config's interrupts as well.
        for i, entry in enumerate(self.hooks.interrupts):
            if not isinstance(entry, Interrupt):
                continue
            conditions = _interrupt_assertions(entry)
            if any(a.visual is not None and a.visual.full_page for a in conditions):
                raise ValueError(
                    f"hooks.interrupts[{i}]: a visual assertion with `fullPage: true` cannot sit in "
                    "a target's interrupts; put it in the scenario (BE-0536)"
                )
        return self

    @model_validator(mode="after")
    def _render_settled_needs_the_grid(self) -> TargetConfig:
        # The capability preflight reads the scenario alone, so a config-declared interrupt is
        # checked here: otherwise the wait fails only once the interrupt fires (BE-0547).
        if self.platform in ("ios", "android"):
            return self
        for i, entry in enumerate(self.hooks.interrupts):
            if isinstance(entry, Interrupt) and any(
                step.wait is not None and step.wait.until == "renderSettled"
                for step in nested_steps(entry.steps)
            ):
                raise ValueError(
                    f"hooks.interrupts[{i}]: `wait until: renderSettled` needs an iOS or Android "
                    f"target; platform {self.platform!r} captures no render grid (BE-0547)"
                )
        return self

    @model_validator(mode="after")
    def _tip_kit_needs_ios(self) -> TargetConfig:
        # TipKit is Apple's, so the entry has nothing to dismiss on another platform.
        if self.platform != "ios" and tip_kit_entry(self.hooks.interrupts) is not None:
            raise ValueError(
                f"hooks.interrupts: a `tipKit` entry needs an iOS target; platform "
                f"{self.platform!r} shows no TipKit popover"
            )
        return self

    @model_validator(mode="after")
    def _prestart_needs_ios(self) -> TargetConfig:
        # Android and web already start their video before launch, so the key would promise nothing.
        if self.platform != "ios" and self.evidence.prestart:
            raise ValueError(
                f"evidence.prestart needs an iOS target; platform {self.platform!r} decides for "
                "itself when its captures start (BE-0586)"
            )
        return self

    @model_validator(mode="after")
    def _any_kind_names_no_runner(self) -> TargetConfig:
        # Under `any` the free devices pick the kind, so one prebuilt runner would pass or break by
        # chance (BE-0518). A list names every kind it runs, so it keeps accepting the key.
        if (
            isinstance(self.runs_on, IosRunsOn)
            and self.runs_on.ios.kind == ANY_KIND
            and isinstance(self.driver, IosDriver)
            and self.driver.runner.test_runner is not None
        ):
            raise ValueError(
                "driver.runner.testRunner names one prebuilt runner, which a target whose "
                "runsOn.ios.kind is any cannot declare: the run picks the kind from the free devices"
            )
        return self

    @model_validator(mode="after")
    def _hid_taps_need_a_simulator(self) -> TargetConfig:
        # A real device's HID event system refuses the runner, so `hid` could only fail at spawn;
        # it fails at load instead (BE-0409).
        if (
            isinstance(self.runs_on, IosRunsOn)
            and "device" in self.runs_on.ios.kinds
            and isinstance(self.driver, IosDriver)
            and self.driver.runner.tap_synthesis == "hid"
        ):
            raise ValueError(
                "driver.runner.tapSynthesis hid injects touches into the Simulator's HID event "
                "system, which a target whose runsOn.ios.kind is any or includes device cannot "
                "declare: use inApp on a real device"
            )
        return self

    @model_validator(mode="before")
    @classmethod
    def _platform_groups(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        if "run" in data:
            raise ValueError(run_moves("targets.<name>.run", data["run"]) + " (BE-0473)")
        for old, new in MOVED_TARGET_KEYS.items():
            if old in data:
                raise ValueError(f"targets.<name>.{old} moved to {new}")
        unknown = [k for k in data if k not in TARGET_KEYS]
        if unknown:
            raise ValueError(
                f"unknown target field(s) {', '.join(map(repr, unknown))}; a target accepts "
                f"{', '.join(TARGET_KEYS)} (BE-0452 regrouped the flat keys)"
            )
        platform = data.get("platform")
        if not isinstance(platform, str):
            raise ValueError(  # noqa: TRY004 - Pydantic turns only ValueError into a field error
                "a target needs `platform`: one of ios, android, web, or fake"
            )
        schema_for(platform)  # an unknown platform fails here, listing the registered ones
        out = dict(data)
        for group in ("subject", "runsOn", "driver"):
            out[group] = _validated(
                group, partial(validate_group, platform, group, data.get(group), where=group)
            )
        return out
