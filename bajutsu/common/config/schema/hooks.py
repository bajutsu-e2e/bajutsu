"""The steps that wrap every scenario of a target, as written under `hooks:` (BE-0452)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Self

from pydantic import Field, ValidationInfo, model_validator

from bajutsu.common.scenario import (
    CleanupRule,
    Interrupt,
    InterruptEntry,
    Step,
    check_interrupt_entries,
    screen_entries,
)
from bajutsu.common.scenario.models._base import check_expanded
from bajutsu.common.scenario.models.hook_component import HookUse
from bajutsu.common.scenario.step_walk import nested_steps, reject_scenario_only

from ._model import _Model
from .hook_command import (
    HookCommand,
    HookSandbox,
    HookWhen,
    reject_outcome_on_before,
    reject_run_level_exclude_only,
)

# The four external-command lists (BE-0491), in the order one run meets them.
COMMAND_LISTS: tuple[str, ...] = ("beforeRun", "beforeScenario", "afterScenario", "afterRun")


class Hooks(_Model):
    """`hooks`: the steps that wrap every scenario of the target.

    `setup` runs ahead of a scenario's own setup and `cleanup` behind its own, so a scenario releases
    what it created before the app-wide teardown closes around it; `interrupts` lists every handler
    the target applies on its own, layered under the scenario's (BE-0473). The names match the scenario's own `setup` and `cleanup`, so one pair of words
    names the phases at both levels.

    A step may call a component with `use:`, resolved when the config loads against the config
    file's directory and kept inside the suite root (BE-0174); `with` values substitute then, and
    `${secrets.*}` and `${vars.*}` still resolve when the step runs.
    """

    setup: list[Step] = Field(
        default_factory=list, description="Steps that run ahead of every scenario's own `setup`."
    )
    cleanup: list[CleanupRule] = Field(
        default_factory=list, description="Rules that run after every scenario's own `cleanup`."
    )
    # The three forms a scenario's own `interrupts` takes (BE-0473): a screen, an OS prompt for the
    # reactive guard, and Apple's TipKit popover.
    interrupts: list[InterruptEntry] = Field(
        default_factory=list,
        description="Screens, system prompts, and the TipKit popover the target handles on its own, layered under the scenario's.",
    )
    # The four external-command lists (BE-0491). Unlike `setup` / `cleanup`, which hold scenario
    # steps, these hold commands the machine running the run executes: data a scenario needs seeded,
    # a file placed, or the app's own server brought up — the bring-up `services.server` once did.
    before_run: list[HookCommand] = Field(
        default_factory=list, alias="beforeRun", description="Commands run once before the run."
    )
    after_run: list[HookCommand] = Field(
        default_factory=list, alias="afterRun", description="Commands run once after the run."
    )
    before_scenario: list[HookCommand] = Field(
        default_factory=list,
        alias="beforeScenario",
        description="Commands run before each scenario.",
    )
    after_scenario: list[HookCommand] = Field(
        default_factory=list, alias="afterScenario", description="Commands run after each scenario."
    )
    # `hooks` components the target applies (BE-0512), expanded into the lists above and `setup` /
    # `cleanup` when the config loads, which then empties this list.
    use: list[HookUse] = Field(
        default_factory=list,
        description="`hooks` components the target applies, expanded into the lists above when the config loads.",
    )
    # How the container those commands run in is built, for a worker whose policy sandboxes them.
    sandbox: HookSandbox | None = Field(
        default=None,
        description="How the container the commands run in is built, for a worker whose policy sandboxes them.",
    )

    @property
    def command_lists(self) -> dict[str, list[HookCommand]]:
        """The four external-command lists keyed by the name a report and a log path use."""
        return {
            "beforeRun": self.before_run,
            "beforeScenario": self.before_scenario,
            "afterScenario": self.after_scenario,
            "afterRun": self.after_run,
        }

    @model_validator(mode="after")
    def _expand_uses(self, info: ValidationInfo) -> Self:
        # Ahead of `_check_command_lists`, so a name a component brings meets the same uniqueness
        # rule as a direct entry's. The list empties once expanded, so a config dumped and loaded
        # again never applies a component twice.
        if not self.use:
            return self
        config_dir = _config_dir(info, "hooks apply a hooks component (`use`)")
        # Imported here for the reason `_resolve_components` gives.
        from bajutsu.common.scenario.hook_components import (
            apply_hook_component,
            reject_repeated,
            wrap_cleanup,
            wrap_commands,
            wrap_setup,
        )

        applications = [
            apply_hook_component(u, config_dir=config_dir, base=config_dir) for u in self.use
        ]
        reject_repeated(applications, "hooks.use")
        self.before_run = wrap_commands(applications, "beforeRun", self.before_run)
        self.before_scenario = wrap_commands(applications, "beforeScenario", self.before_scenario)
        self.after_scenario = wrap_commands(applications, "afterScenario", self.after_scenario)
        self.after_run = wrap_commands(applications, "afterRun", self.after_run)
        self.setup = wrap_setup(applications, self.setup)
        self.cleanup = wrap_cleanup(applications, self.cleanup)
        self.use = []
        return self

    @model_validator(mode="after")
    def _check_command_lists(self) -> Self:
        # A `before` entry has no verdict to answer, and a name shared by two entries of one target
        # would make `${hooks.<name>.<key>}` ambiguous. Uniqueness *across* targets is checked where
        # the run knows which targets it drives, since one target cannot see another's config here.
        reject_outcome_on_before(self.before_run, "hooks.beforeRun")
        reject_outcome_on_before(self.before_scenario, "hooks.beforeScenario")
        reject_run_level_exclude_only(self.before_run, "hooks.beforeRun")
        reject_run_level_exclude_only(self.after_run, "hooks.afterRun")
        seen: dict[str, str] = {}
        for list_name, entries in self.command_lists.items():
            for entry in entries:
                if (name := entry.qualified_name) is None:
                    continue
                if (first := seen.get(name)) is not None:
                    hint = "; give one hooks.use application an `as`" if entry.origin else ""
                    raise ValueError(
                        f"hooks.{list_name}: two entries are named {name!r} (also in "
                        f"hooks.{first}); a hook name must be unique so ${{hooks.{name}.*}} names "
                        f"one command{hint}"
                    )
                seen[name] = list_name
        return self

    def conditions(self) -> Iterator[tuple[str, HookWhen]]:
        """Every `when` this block declares, each with where it sits (BE-0497, BE-0513)."""
        for list_name, entries in self.command_lists.items():
            for i, entry in enumerate(entries):
                if entry.when is not None:
                    yield f"hooks.{list_name}[{i}].when", entry.when
        for i, step in enumerate(self.setup):
            if step.when is not None:
                yield f"hooks.setup[{i}].when", step.when
        for i, rule in enumerate(self.cleanup):
            if rule.when is not None:
                yield f"hooks.cleanup[{i}].when", rule.when

    @property
    def screens(self) -> list[Interrupt]:
        """The screen entries of `interrupts`, in order."""
        return screen_entries(self.interrupts)

    def _all_steps(self) -> list[Step]:
        return [
            *nested_steps(self.setup),
            *(s for rule in self.cleanup for s in nested_steps(rule.steps)),
            *(s for entry in self.screens for s in nested_steps(entry.steps)),
        ]

    @model_validator(mode="after")
    def _resolve_components(self, info: ValidationInfo) -> Self:
        # `group:` folds steps under a report heading of one scenario, and `setMocks` arms the
        # control channel `run` sets up per scenario (BE-0365 unit 4); neither has a meaning for every
        # scenario of a target, so both fail here rather than reach the step loop unarmed.
        reject_scenario_only(self._all_steps(), "hooks")
        if not any(s.use is not None for s in self._all_steps()):
            return self
        config_dir = _config_dir(info, "hooks call a component (`use`)")
        # Imported here: the resolver reaches the scenario loader, which this schema module keeps
        # off its import path at load.
        from bajutsu.common.scenario import ComponentResolver, expand_steps

        resolver = ComponentResolver({}, config_dir=config_dir, base=config_dir, source=None)
        try:
            self.setup = expand_steps(self.setup, resolver)
            for rule in self.cleanup:
                rule.steps = expand_steps(rule.steps, resolver)
            for entry in self.screens:
                entry.steps = expand_steps(entry.steps, resolver)
        except OSError as e:
            raise ValueError(f"hooks: cannot read a component: {e}") from e
        reject_scenario_only(self._all_steps(), "hooks", " (through a component)")
        return self

    @model_validator(mode="after")
    def _check_literal_regexes(self) -> Self:
        # Nothing expands a `${params.*}` / `${row.*}` token written in the config itself.
        check_expanded([*self.setup, *self.cleanup, *self.screens])
        return self

    @model_validator(mode="after")
    def _no_target_in_interrupts(self) -> Self:
        # An entry here already belongs to the target this block configures, so a `target` on it
        # could only repeat that name or contradict it (BE-0438). Its recovery steps are checked
        # too, nested ones included: a target config never passes through the scenario-side
        # `_check_target_requirements`, so an unchecked `steps[0].target: ios` under a web target
        # would load cleanly and then dispatch to the ios runner.
        check_interrupt_entries(self.interrupts, "hooks.interrupts")
        for entry in self.screens:
            if entry.target is not None:
                raise ValueError(
                    "hooks.interrupts entries cannot set `target`: the entry already belongs to "
                    "the target this block configures"
                )
            if any(s.target is not None for s in nested_steps(entry.steps)):
                raise ValueError(
                    "a step under hooks.interrupts cannot set `target`: recovery steps run on the "
                    "target this block configures"
                )
        return self

    @model_validator(mode="after")
    def _resolve_fixtures(self, info: ValidationInfo) -> Self:
        # After the component passes, so a fixture a `hooks.use` file brings resolves beside that
        # file; the config's own steps resolve beside the config, both bounded by its directory
        # (BE-0535). A config carries no data rows, so nothing is left to substitute first.
        steps = self._all_steps()
        if not any(
            s.choose_files is not None
            or (s.http is not None and s.http.sends_files)
            or (s.websocket is not None and s.websocket.sends_files)
            for s in steps
        ):
            return self
        config_dir = _config_dir(info, "hooks send a fixture file")
        from bajutsu.common.scenario.fixture_refs import resolve_step_fixtures

        try:
            resolve_step_fixtures(self.setup, root=config_dir, base=config_dir)
            for rule in self.cleanup:
                resolve_step_fixtures(rule.steps, root=config_dir, base=config_dir)
            for entry in self.screens:
                resolve_step_fixtures(entry.steps, root=config_dir, base=config_dir)
        except ValueError as e:
            raise ValueError(f"hooks: {e}") from e
        return self

    @model_validator(mode="after")
    def _blocks_at_setup_top(self) -> Self:
        # A conditional block (BE-0513) is decided once, before the scenario's first step, so it
        # may stand only where that decision is whole: the top level of `setup`. Run after the
        # component pass, so a block a component produced is held to the same rule.
        top = {id(step) for step in self.setup}
        for step in self._all_steps():
            if step.when is not None and id(step) not in top:
                raise ValueError(
                    "hooks: a conditional block (`when` with `steps`) belongs at the top level of "
                    "hooks.setup; it cannot sit inside a block, a target group, `cleanup`, an "
                    "`interrupts` entry, or an `if` / `forEach` step"
                )
        return self


def _config_dir(info: ValidationInfo, what: str) -> Path:
    """The config file's directory, which bounds the components its hooks call (BE-0549).

    A Git source holds more above that directory, and the checkout does not widen it.

    Raises:
        ValueError: The config was loaded without its path, so *what* has nothing to resolve against.
    """
    context = info.context if isinstance(info.context, dict) else {}
    config_path = context.get("config_path")
    if not isinstance(config_path, Path):
        raise ValueError(  # noqa: TRY004 - Pydantic turns only ValueError into a field error
            f"{what}, which resolves against the config file's directory, but this config was "
            "loaded without its path"
        )
    return config_path.parent
