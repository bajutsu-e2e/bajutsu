"""Lint a scenario file against the targets it will run on, before any device work (BE-0467).

`bajutsu lint` alone validates the schema and reads no config, so it cannot see that a target's
route lacks a step's capability or cannot apply a setting. Given the config, this resolves each
scenario's targets the way `run` does and asks the same three questions the run asks before it
leases a device: the BE-0082 step check over the steps routed to each target, the BE-0467 settings
check, and the BE-0452 precondition check. One answer for the lint and the run means a lint that
passes predicts a preflight that passes.

Pure: no device, no clock, no network. The actuator is the first implemented one the target's
backend names, the one `run` selects when every actuator is available.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from bajutsu.common.backends import IMPLEMENTED, capabilities_for_run, resolve_actuators
from bajutsu.common.capability import capability_preflight
from bajutsu.common.capability.settings_support import check_settings
from bajutsu.common.config.preconditions import check_preconditions, resolve_preconditions
from bajutsu.common.drivers import base
from bajutsu.common.scenario import (
    ComponentResolver,
    Scenario,
    declared_name,
    expand_components,
    load_expanded_scenarios,
    load_scenario_file,
    scenario_sources,
    tip_kit_entry,
)
from bajutsu.common.scenario.component_file import NO_CONFIG, ConfigDir

if TYPE_CHECKING:
    from bajutsu.common.capability.route_tokens import KindTokens
    from bajutsu.common.config import Effective

# A finding on a main `steps` entry starts with its 1-based index (`_walk_steps`); the lifecycle
# phases carry a `setup ` / `cleanup[i] ` prefix and keep no line.
_STEP_PATH = re.compile(r"^step (\d+)\b")


class TargetRequired(ValueError):
    """A scenario declares no `targets` and no `--target` names one to check it against."""


@dataclass(frozen=True)
class TargetFinding:
    """One reason a scenario cannot run on a target, anchored to its source line when known.

    Attributes:
        scenario: The (expanded) scenario's name.
        target: The target the finding is about; every driven target for a precondition finding.
        message: What the target cannot do, naming the step path or the setting.
        line: The 1-based line of the authored step (a component's `use:` line for a step it
            produced), or None for a finding on the scenario as a whole.
    """

    scenario: str
    target: str
    message: str
    line: int | None = None


def offline_actuator(eff: Effective, backends: Sequence[str] | None = None) -> str | None:
    """The actuator a run of *eff* selects when every one is available, or None for none yet.

    Args:
        eff: The target's effective config.
        backends: The backend list in force (a checked `--backend`); the target's own if None.
    """
    tokens = list(eff.backend if backends is None else backends)
    return next((a for a in resolve_actuators(tokens) if a in IMPLEMENTED), None)


def lint_against_targets(
    text: str,
    path: Path,
    effective: Callable[[str], Effective],
    target: str | None,
    *,
    root: Path | None = None,
    config_dir: ConfigDir = NO_CONFIG,
) -> list[TargetFinding]:
    """Every reason a scenario in *path* cannot run on the targets it would run on.

    Args:
        text: The scenario file's content, already schema-valid.
        path: Where the file lives (or would): its component and data refs resolve beside it.
        effective: Resolves a target name to its effective config; raises for an unknown name.
        target: The target a scenario declaring no `targets` runs on; None when none was named.
        root: The containment root for data refs and seed photos; the file's own directory if None.
        config_dir: The directory every component file ref must stay inside (BE-0549).

    Raises:
        TargetRequired: A scenario declares no `targets` and *target* is None.
        OSError: A referenced component or CSV cannot be read.
        ValueError: A component or data ref does not expand.
    """
    expanded = load_expanded_scenarios(path, root, config_dir=config_dir, text=text)
    lines = _step_lines(text, path, config_dir, expanded)
    findings: list[TargetFinding] = []
    # Lint has no `--backend` or `--udid` to place a target on a route, so every conditional
    # block counts as kept and its steps are checked whatever route a run picks (BE-0513).
    for plan in _plans(expanded, effective, target, keep_all=True):
        s = plan.scenario
        findings += [
            TargetFinding(scenario=s.name, target=", ".join(plan.effs), message=problem)
            for problem in check_preconditions(
                s.preconditions,
                list(plan.effs.values()),
                tip_kit=tip_kit_entry(s.interrupts) is not None,
            )
        ]
        step_lines = lines.get(declared_name(s.name))
        for name, eff in plan.effs.items():
            findings += _target_findings(
                plan.folded,
                name,
                eff,
                routed=plan.declared,
                grouped=name in plan.grouped,
                step_lines=step_lines,
            )
    return findings


def required_route_tokens(
    text: str,
    path: Path,
    effective: Callable[[str], Effective],
    target: str,
    *,
    root: Path | None = None,
    config_dir: ConfigDir = NO_CONFIG,
    backend: str = "",
    tags: Sequence[str] = (),
    exclude: Sequence[str] = (),
    grid: bool = False,
    fan_out: bool = False,
    kind_tokens: KindTokens | None = None,
) -> dict[str, list[str]]:
    """The `cap:`, `setting:`, and `route:` tokens a job running *path* needs, each with what needs it (BE-0467).

    serve routes the job by these, so it reaches only a worker whose routes can run every step and
    apply every setting it puts in effect — the same two checks the run preflight makes.

    Args:
        text: The scenario file's content.
        path: Where the file lives (or would): its component and data refs resolve beside it.
        effective: Resolves a target name to its effective config.
        target: The job's `--target`, which a scenario declaring no `targets` runs on.
        root: The containment root for data refs and seed photos; the file's own directory if None.
        config_dir: The directory every component file ref must stay inside (BE-0549).
        backend: The job's checked `--backend`; a fake backend has no route and needs no token.
        tags: The job's `--tag` selection; empty runs every scenario.
        exclude: The job's `--exclude` selection.
        grid: Whether the job runs on an Appium grid, which puts its iOS targets on the live route.
        fan_out: Whether the job is a `run-set` fan-out, which adds each route's `kind:` token.
        kind_tokens: What the server adds to each candidate route of a `kind: any` target.

    Raises:
        OSError: A referenced component or CSV cannot be read.
        ValueError: The file does not load or expand.
    """
    from bajutsu.common.backends import backend_override
    from bajutsu.common.capability.route_tokens import route_set_token, target_route_options
    from bajutsu.common.scenario import select_scenarios

    expanded = load_expanded_scenarios(path, root, config_dir=config_dir, text=text)
    if tags or exclude:
        expanded = select_scenarios(expanded, list(tags), list(exclude))
    needs: dict[str, list[str]] = {}
    for plan in _plans(expanded, effective, target, backend=backend, grid=grid):
        for name, eff in plan.effs.items():
            actuator = offline_actuator(eff, backend_override(backend, eff.backend))
            options = target_route_options(
                plan.folded,
                name,
                actuator,
                eff,
                routed=plan.declared,
                grouped=name in plan.grouped,
                grid=grid,
                fan_out=fan_out,
                kind_tokens=kind_tokens,
            )
            # One candidate route is plain tokens; several are one group, which a worker meets by
            # holding every token of any one of them (BE-0518).
            found = options[0] if len(options) == 1 else {}
            if len(options) > 1:
                found = {route_set_token(options): [f"target '{name}': kind any"]}
            for token, why in found.items():
                needs.setdefault(token, []).extend(f"{plan.scenario.name}: {w}" for w in why)
    return needs


# Stands for the endpoint an Appium grid's worker supplies (BE-0467), which the config does not
# name: any WebDriver URL puts an iOS target on the live route, as `target_route_needs` does too.
_GRID_UDID = "http://grid.invalid"


@dataclass(frozen=True)
class _Plan:
    """One expanded scenario with the targets it runs on, as the run resolves them."""

    scenario: Scenario
    folded: Scenario  # with the targets' lifecycle hooks folded in
    effs: dict[str, Effective]
    declared: bool
    grouped: frozenset[str]


def _plans(
    expanded: list[Scenario],
    effective: Callable[[str], Effective],
    target: str | None,
    *,
    backend: str = "",
    grid: bool = False,
    keep_all: bool = False,
) -> list[_Plan]:
    """Each scenario paired with its declared targets, or *target* for one declaring none.

    For `serve` routing, the fold decides each conditional setup block and cleanup rule as the run
    would (BE-0513), from the routes *backend* and *grid* put each target on. The environment is the
    worker's, which nothing here can see, so a condition on `env` counts as holding and its block
    keeps its needs. *keep_all*, for `lint`, keeps every block, since lint knows no route at all.
    """
    from bajutsu.common.backends import backend_override
    from bajutsu.common.runner.conditions import ConditionContext, condition_context
    from bajutsu.common.runner.pipeline import with_lifecycle_phases

    plans: list[_Plan] = []
    for s in expanded:
        names = list(s.target_names) or ([target] if target else [])
        if not names:
            raise TargetRequired(
                f"{s.name}: declares no targets; pass --target <name> to check it against one"
            )
        effs = {name: effective(name) for name in names}
        declared = bool(s.target_names)
        udids = dict.fromkeys(names, _GRID_UDID) if grid else None
        conditions = (
            ConditionContext.every_block()
            if keep_all
            else condition_context(
                effs,
                actuators={
                    name: offline_actuator(eff, backend_override(backend, eff.backend))
                    for name, eff in effs.items()
                },
                udids=udids,
                known_env=False,
            )
        )
        folded = with_lifecycle_phases(
            effs[names[0]], [s], effs if declared else None, conditions=conditions
        )[0]
        grouped = frozenset(n for g in s.device_groups if len(g) >= 2 for n in g)
        plans.append(_Plan(s, folded, effs, declared, grouped))
    return plans


def _target_findings(
    s: Scenario,
    name: str,
    eff: Effective,
    *,
    routed: bool,
    grouped: bool,
    step_lines: list[int] | None,
) -> list[TargetFinding]:
    """The step and settings findings for one target, mirroring the run preflight's per-target check."""
    actuator = offline_actuator(eff)
    out: list[TargetFinding] = []
    if actuator is not None:
        caps = capabilities_for_run(actuator, eff)
        if grouped and base.Capability.DEVICE_GROUP not in caps:
            out.append(
                TargetFinding(
                    scenario=s.name,
                    target=name,
                    message=f"a device group needs '{base.Capability.DEVICE_GROUP}', which "
                    f"backend '{actuator}' lacks",
                )
            )
        narrowed = capability_preflight.steps_for_target(s, name) if routed else s
        # The narrowed scenario numbers only the steps routed here, so map each back to its place
        # among all the scenario's steps before reading the authored line.
        kept = [
            i for i, st in enumerate(s.steps) if not routed or st.resolved_target in {name, None}
        ]
        out += [
            TargetFinding(
                scenario=s.name,
                target=name,
                message=reason,
                line=_line_of(reason, kept, step_lines),
            )
            for reason in (
                *capability_preflight.unsupported(narrowed, caps),
                *capability_preflight.declared_version_reasons(narrowed, eff),
            )
        ]
    check = check_settings(
        actuator, eff, resolve_preconditions(eff, s.preconditions), s.permissions
    )
    out += [
        TargetFinding(scenario=s.name, target=name, message=problem) for problem in check.problems()
    ]
    return out


def _line_of(reason: str, kept: list[int], step_lines: list[int] | None) -> int | None:
    """The authored line of the main step *reason* names, or None when it names none."""
    match = _STEP_PATH.match(reason)
    if match is None or step_lines is None:
        return None
    index = int(match.group(1)) - 1
    if index >= len(kept) or kept[index] >= len(step_lines):
        return None
    return step_lines[kept[index]]


def _step_lines(
    text: str, path: Path, config_dir: ConfigDir, expanded: list[Scenario]
) -> dict[str, list[int]]:
    """Each scenario's authored line per *expanded* main step, keyed by its declared name.

    A step a component produced reports the line of the `use:` that pulled it in. Each authored step
    is expanded on its own to count what it becomes; a scenario whose counts do not add up to its
    expanded step list, or whose single-step expansion fails, keeps no lines, since a wrong line
    would be worse than none.
    """
    raw_file = load_scenario_file(text)
    base_dir = path.parent
    resolver = ComponentResolver(
        raw_file.components, config_dir=config_dir, base=base_dir, source=path
    )
    counts_by_name = {s.name: len(s.steps) for s in expanded}
    out: dict[str, list[int]] = {}
    for s, raw in zip(raw_file.scenarios, scenario_sources(text), strict=True):
        lines: list[int] = []
        try:
            for step, line in zip(s.steps, raw.step_lines, strict=True):
                probe = s.model_copy(
                    update={"steps": [step], "setup": [], "cleanup": [], "interrupts": []},
                    deep=True,
                )
                expand_components([probe], resolver, check_nonempty=False)
                lines += [line] * len(probe.steps)
        except (OSError, ValueError):
            continue
        counts = {n for name, n in counts_by_name.items() if declared_name(name) == s.name}
        if counts == {len(lines)}:
            out[s.name] = lines
    return out
