"""One scenario: the unit `run` executes and returns a verdict for."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Self

from pydantic import (
    Field,
    PrivateAttr,
    field_validator,
    model_validator,
)

from bajutsu.common.deprecations import reject_renamed_key
from bajutsu.common.drivers.base import PERMISSION_SERVICES
from bajutsu.common.scenario.models._base import _Model
from bajutsu.common.scenario.models.assertions import Assertion
from bajutsu.common.scenario.models.evidence import CaptureRule, Network, Redact
from bajutsu.common.scenario.models.mocks import Mock
from bajutsu.common.scenario.models.steps import (
    CleanupRule,
    Interrupt,
    InterruptEntry,
    Step,
    check_interrupt_entries,
    screen_entries,
    system_alert_entries,
    tip_kit_entry,
)

from ._group_nesting import _check_no_nested_group
from ._navigate_urls import _check_navigate_urls
from ._open_urls import _check_open_urls
from ._stream_names import _check_stream_names
from ._targets import _check_target_requirements, _expand_target_groups
from .preconditions import Preconditions
from .scenario_hooks import ScenarioHooks

# The grant/revoke actions a `permissions` entry may take (BE-0276); the service side of the
# vocabulary (`PERMISSION_SERVICES`) lives in `drivers.base` since every backend's capability
# advertisement already depends on it — reused here rather than duplicated.
_PERMISSION_ACTIONS = ("grant", "revoke")


class Scenario(_Model):
    """One scenario."""

    name: str = Field(description="Name that identifies the scenario in reports and listings.")
    description: str | None = Field(
        default=None, description="Free-text note on what the scenario covers, shown in listings."
    )
    # Provenance (BE-0044): the original natural-language goal `record` authored this scenario
    # from. Authoring metadata only — `run` never reads it. Kept None (pruned) when unset.
    from_: str | None = Field(
        default=None,
        alias="from",
        description="The natural-language goal `record` authored this scenario from; `run` never reads it.",
    )
    tags: list[str] = Field(
        default_factory=list,
        description="Labels that include or exclude scenarios in a run and that hook conditions can test.",
    )
    # Every target this scenario drives (BE-0428): each entry names a `targets.<name>` config unit,
    # launched before the first step and torn down together with the rest after the last one. Empty
    # (the default) is today's single-target scenario, resolved entirely from the CLI's `--target` —
    # a per-step `target` is then optional and, if set, must name that one target. An element may
    # also be an array of two or more names, a device group whose members share one device
    # (BE-0447); a bare name is a group of one. Inside a group, only the primary and the members
    # `installs` lists launch before the first step; the others wait for an `installApp` step, so
    # the launch-everything rule above holds for a bare name alone. Code that needs the names alone
    # reads `target_names`, never this field, since an element may be a list.
    targets: list[str | list[str]] = Field(
        default_factory=list,
        description="Names of the `targets.<name>` config units this scenario drives; an element may be a list of names that share one device, of which only the primary and the names `installs` lists launch before the first step, while a later member waits for an `installApp` step.",
    )
    # The target a step or top-level `expect` entry runs against when it omits `target` under two
    # or more declared `targets` (BE-0436). Pinned to the first member of the first group, the entry
    # the runner already leases and resolves evidence for as the primary, so the file's "primary"
    # and the runner's can never diverge. Unset keeps BE-0428's rule: every step names its own
    # `target`.
    primary_target: str | None = Field(
        default=None,
        alias="primaryTarget",
        description="The target a step or top-level `expect` entry runs against when it omits `target` under several declared targets; it must name the first declared target.",
    )
    # The members of a device group that install and launch before the first step besides the
    # primary, which always does (BE-0447). A member of a group of two or more left out of this list
    # is a later member: it comes alive only through an `installApp` step. Empty (the default)
    # prunes from a dump.
    installs: list[str] = Field(
        default_factory=list,
        description="Members of a device group, besides the primary, that install and launch before the first step.",
    )
    # Per-scenario OS permission state (BE-0276), applied before the app process starts: grant or
    # revoke a permission up front so the runtime prompt never appears (iOS `simctl privacy`,
    # Android `pm grant`/`pm revoke`). Deterministic and ahead of the prompt, unlike a `systemAlert`
    # entry in `interrupts` below, which reacts to a prompt only after it appears. Kept as a
    # plain `dict[str, str]` (validated below against the vocabulary) rather than a `Literal`-keyed
    # dict, so it stays assignable to the `Mapping[str, str]` the platform-lifecycle `start()` seam
    # expects.
    permissions: dict[str, str] = Field(
        default_factory=dict,
        description="OS permissions applied before the app starts, keyed by service, each set to `grant` or `revoke`.",
    )
    # What the run clears on its own when it surfaces mid-scenario (BE-0314, BE-0473): a screen in
    # the app's tree (`condition` + `steps`), checked opportunistically against trees the runner has
    # already fetched; an OS prompt (`systemAlert` + `choice`) for the reactive guard; or Apple's
    # TipKit popover (`tipKit`). Layered over the target's `hooks.interrupts`: screens concatenate
    # (target entries first), a prompt's entry here replaces the target's for that prompt, and a
    # `tipKit` entry here replaces the target's. Empty (the default) prunes from a dump.
    interrupts: list[InterruptEntry] = Field(
        default_factory=list,
        description="Screens, system prompts, and the TipKit popover the run clears on its own when they appear mid-scenario, layered over the target's `hooks.interrupts`.",
    )
    # `minItems` is published for schema-driven clients; `_one_data_source` enforces it with a
    # message that names the cause, which a plain `min_length` would replace with a generic one.
    data: list[dict[str, str]] | None = Field(
        default=None,
        json_schema_extra={"minItems": 1},
        description="Rows of values that expand the scenario into one run per row, substituted as `${row.<column>}`; at least one row; exclusive with `dataFile`.",
    )
    data_file: str | None = Field(
        default=None,
        alias="dataFile",
        description="Path to a CSV file whose rows expand the scenario into one run per row; exclusive with `data`.",
    )
    preconditions: Preconditions = Field(
        default_factory=Preconditions,
        description="Environment setup for this scenario: overrides of the target's launch and install fields, and device state.",
    )
    # Setup that runs as its own phase before `steps` (BE-0392): it gets its own report section, and
    # its failure aborts the scenario before `steps` runs rather than surfacing as an ordinary step
    # failure. Runs after the target config's own `hooks.setup`, the config-then-scenario order
    # `interrupts` follows. Named `before` until BE-0452, which gave the target and the scenario one
    # pair of words for the phases. Empty (the default) prunes from a dump.
    setup: list[Step] = Field(
        default_factory=list,
        description="Steps that run as their own phase before `steps`; a failure aborts the scenario before `steps` runs.",
    )
    steps: list[Step] = Field(description="The steps the scenario runs, in order.")
    expect: list[Assertion] = Field(
        default_factory=list,
        description="Assertions checked after the steps; the scenario passes only when all hold.",
    )
    # Teardown rules keyed to the run's own verdict (BE-0392), run after `steps`/`expect` on every
    # path out of them — including the one a failing step took, which trailing `steps` never reach.
    # Merged scenario-then-config, the reverse of `setup`: this scenario's own cleanup releases what
    # it created before the app-wide one tears down around it. Named `after` until BE-0452.
    cleanup: list[CleanupRule] = Field(
        default_factory=list,
        description="Rules that run after `steps` and `expect` on every path out of them, each keyed to the scenario's own outcome.",
    )
    # External commands that run around this scenario, outside the app session (BE-0501): what only
    # this scenario needs seeded, nested inside the target's own `beforeScenario` / `afterScenario`.
    hooks: ScenarioHooks | None = Field(
        default=None,
        description="External commands that run around this scenario, outside the app session.",
    )
    capture_policy: list[CaptureRule] = Field(
        default_factory=list,
        alias="capturePolicy",
        description="Rules that capture extra evidence when a trigger fires during a step.",
    )
    network: Network | None = Field(
        default=None, description="Network evidence settings for this scenario."
    )
    mocks: list[Mock] = Field(
        default_factory=list,
        description="Deterministic network stubs the app under test calls instead of the real service.",
    )
    redact: Redact | None = Field(
        default=None,
        description="Redaction this scenario adds to the config's; it can only widen masking, so `patterns` and the `unmask*` keys are accepted in config only.",
    )
    # Load-time provenance (BE-0417), set by a file loader after parsing. A `PrivateAttr` rather
    # than an ordinary field so it never leaks into `model_dump()` as part of the authored schema.
    _source_stem: str | None = PrivateAttr(default=None)
    # The file itself, whose directory a hook entry's relative `cwd` resolves against (BE-0501).
    _source_path: Path | None = PrivateAttr(default=None)
    # The primary in force after the last top-level step, which a `setPrimaryTarget` may have moved
    # (BE-0447); recorded by the target walk, never authored.
    _final_primary: str | None = PrivateAttr(default=None)
    # The setup blocks and cleanup rules whose `when` did not hold for this run (BE-0513), as the
    # report lists them; recorded when the run decides them, never authored.
    _skipped_blocks: list[dict[str, str]] = PrivateAttr(default_factory=list)

    @property
    def device_groups(self) -> list[list[str]]:
        """Every device group in declared order, a bare name read as a group of one (BE-0447)."""
        return [[t] if isinstance(t, str) else list(t) for t in self.targets]

    @property
    def target_names(self) -> list[str]:
        """Every declared target name in declared order, device groups flattened (BE-0447)."""
        return [name for group in self.device_groups for name in group]

    @property
    def later_targets(self) -> list[str]:
        """The device-group members that start with nothing installed, in declared order (BE-0447).

        A member of a group of two or more that is neither the primary (the first declared name) nor
        listed in `installs`: it comes alive only through an `installApp` step and a `foreground`.
        """
        names = self.target_names
        starting = {names[0], *self.installs} if names else set()
        return [
            name
            for group in self.device_groups
            if len(group) >= 2
            for name in group
            if name not in starting
        ]

    @property
    def final_primary(self) -> str | None:
        """The primary in force after the last top-level step: what an omitted `expect` target names."""
        return self._final_primary or self.primary_target

    def record_final_primary(self, name: str | None) -> None:
        """Record the primary the target walk ended on (BE-0447)."""
        self._final_primary = name

    @property
    def skipped_blocks(self) -> list[dict[str, str]]:
        """The setup blocks and cleanup rules the run skipped for their `when` (BE-0513)."""
        return self._skipped_blocks

    def record_skipped_blocks(self, skipped: list[dict[str, str]]) -> None:
        """Record what the run's condition decision dropped from this scenario."""
        self._skipped_blocks = skipped

    @property
    def screens(self) -> list[Interrupt]:
        """The screen entries of `interrupts` (`condition` + `steps`), in order."""
        return screen_entries(self.interrupts)

    @property
    def dismisses_tips(self) -> bool:
        """Whether the scenario's `interrupts` carries `- tipKit: dismiss` (BE-0473).

        The run writes the target's and the flag's choice onto this entry before the scenario runs,
        so it is the one value the loop reads.
        """
        entry = tip_kit_entry(self.interrupts)
        return entry is not None and entry.tip_kit == "dismiss"

    @property
    def source_stem(self) -> str | None:
        """The stem of the file this scenario was loaded from, or `None` outside a file loader."""
        return self._source_stem

    def set_source_stem(self, stem: str) -> None:
        """Record the stem of the file this scenario was loaded from (BE-0417)."""
        self._source_stem = stem

    @property
    def source_path(self) -> Path | None:
        """The file this scenario was loaded from, or `None` outside a file loader."""
        return self._source_path

    def set_source_path(self, path: Path) -> None:
        """Record the file this scenario was loaded from (BE-0501).

        Made absolute here, since a hook command that receives it runs in a directory of its own.
        """
        self._source_path = path.absolute()

    @model_validator(mode="before")
    @classmethod
    def _reject_renamed_alert_keys(cls, data: Any) -> Any:
        # `systemAlertHandling` renamed `alertHandling`, which had itself renamed `dismissAlerts`
        # (BE-0317 / BE-0327), and BE-0473 turned the declaration into `interrupts` entries; name the
        # destination here instead of leaving Pydantic's generic extra-field error.
        moved = {
            "alertHandling": "a `- systemAlert: <prompt>` entry with its `choice`",
            "dismissAlerts": "a `- systemAlert: <prompt>` entry with its `choice`",
            "systemAlertHandling": "a `- systemAlert: <prompt>` entry with its `choice`",
            "iosTipKitHandling": "a `- tipKit: dismiss` entry",
        }
        if isinstance(data, dict):
            for old, new in moved.items():
                if old in data:
                    raise ValueError(
                        f"scenario field '{old}' was removed; write {new} in the scenario's "
                        "`interrupts` (BE-0473)"
                    )
        # The lifecycle phases took the target's words (BE-0452), and old keys are not read.
        reject_renamed_key(data, surface="scenario", old="before", new="setup")
        reject_renamed_key(data, surface="scenario", old="after", new="cleanup")
        return data

    @field_validator("permissions")
    @classmethod
    def _validate_permissions(cls, v: dict[str, str]) -> dict[str, str]:
        for service, action in v.items():
            if service not in PERMISSION_SERVICES:
                raise ValueError(f"unknown permission service: {service!r}")
            if action not in _PERMISSION_ACTIONS:
                raise ValueError(f"unknown permission action: {action!r} (expected grant|revoke)")
        return v

    @model_validator(mode="after")
    def _one_entry_per_prompt(self) -> Self:
        check_interrupt_entries(self.interrupts, "interrupts")
        # A scenario entry that answers nothing has no bound to tune, and no layer below it inherits
        # from the scenario, so the value would be read by nothing. A target's `leave` entry may
        # carry one, since a scenario entry for the same prompt inherits it.
        for entry in system_alert_entries(self.interrupts):
            if entry.choice == "leave" and entry.frozen_screen_timeout is not None:
                raise ValueError(
                    f"interrupts: the {entry.system_alert} entry leaves its prompt, so its "
                    "frozenScreenTimeout would tune nothing; drop it, or answer the prompt"
                )
        return self

    @model_validator(mode="after")
    def _scenario_redact_only_widens(self) -> Self:
        # A scenario's `redact` adds element labels, headers, and fields on top of the config's
        # (`Redact.extended_by`). Shape `patterns` stay config-only (BE-0539), and an `unmask*`
        # opt-out would lower the config's protection, so both are refused. The loader reports the
        # error with the file's path.
        r = self.redact
        if r is None:
            return self
        if r.patterns:
            raise ValueError(
                "redact.patterns is not allowed in a scenario; declare it under the config's "
                "`evidence.redact.patterns`"
            )
        if r.unmask_headers or r.unmask_secure_fields or r.unmask_credential_names:
            raise ValueError(
                "redact.unmaskHeaders / unmaskSecureFields / unmaskCredentialNames are not allowed "
                "in a scenario; a scenario can only add masking, so release a default under the "
                "config's `evidence.redact`"
            )
        return self

    @model_validator(mode="after")
    def _one_data_source(self) -> Self:
        if self.data is not None and self.data_file is not None:
            raise ValueError("data and dataFile are mutually exclusive")
        # Refused here, not only at expansion, so `lint` and the editor catch it without a run.
        # `expand_data` covers the `dataFile` side, whose row count needs the file.
        if self.data is not None and not self.data:
            raise ValueError("data has no rows")
        return self

    @model_validator(mode="after")
    def _target_requirements(self) -> Self:
        # Extracted into `_check_target_requirements` (BE-0428) so `expand_components` and
        # `with_lifecycle_phases` — which each rebuild an already-validated `Scenario` in a way
        # Pydantic never re-validates — can run the same check again on their own result.
        # `_expand_target_groups` (BE-0437) runs first, so a target group is already gone by the
        # time the check walks the tree.
        _expand_target_groups(self)
        _check_target_requirements(self)
        return self

    @model_validator(mode="after")
    def _no_nested_group(self) -> Self:
        _check_no_nested_group(self)
        return self

    @model_validator(mode="after")
    def _navigate_urls(self) -> Self:
        _check_navigate_urls(self)
        return self

    @model_validator(mode="after")
    def _open_urls(self) -> Self:
        _check_open_urls(self)
        return self

    @model_validator(mode="after")
    def _stream_names(self) -> Self:
        _check_stream_names(self)
        return self
