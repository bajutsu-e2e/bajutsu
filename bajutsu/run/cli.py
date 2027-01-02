"""`bajutsu run` — execute a scenario deterministically (the Tier-2 CI gate)."""

from __future__ import annotations

import inspect
import logging
import os
import select
import sys
import time
import typing
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, NamedTuple, NoReturn, cast

if TYPE_CHECKING:
    from bajutsu.common.doctor import Score

from enum import StrEnum

import typer

from bajutsu.cli._shared import (
    DEFAULT_CONFIG,
    LoadedConfig,
    _backends,
    _effective_for,
    _install_command_gate_or_exit,
    _load_config_with_source,
    _load_device_worker_or_exit,
    _log_subsystem_default,
    _precondition_checks,
    _refuse_bad_preconditions,
    _reject_unmet_hook_conditions,
    _reject_unmet_run_conditions,
    _reject_url_udid,
    _resolve_browser,
    _resolve_kind,
    _select_actuator_or_exit,
    _with_erase_flag,
    _with_headed,
    _with_worker_device,
    _without_engine_condition,
    _worker_backends,
    check_listed_browsers,
    close_pools,
    parse_engine_flag,
    resolve_system_alert_handling_flag,
)
from bajutsu.cli.options import ConfigOption, ConfigSourceOption, UdidOption, WorkerConfigOption
from bajutsu.common.assertions import GoldenContext
from bajutsu.common.backends import (
    capabilities_for_run,
    current_host_os,
    default_available,
    ensure_web_runtime,
    platform_of,
    select_actuator,
    select_actuator_for_scenario,
)
from bajutsu.common.cancellation import (
    CANCELLED_FAILURE,
    CancelSource,
    cancelled_teardown_seconds,
    grace_seconds,
    graceful_sigterm,
    not_cancelled,
)
from bajutsu.common.capability import capability_preflight, secret_scope, webcam_preflight
from bajutsu.common.capability.command_gate import CommandGate
from bajutsu.common.capability.command_policy import OPERATOR
from bajutsu.common.capability.worker_capability import WorkerCapability
from bajutsu.common.config import (
    AndroidConfig,
    Effective,
    IosConfig,
)
from bajutsu.common.deprecations import warn_once
from bajutsu.common.devices import errors as device_errors
from bajutsu.common.devices import facts as device_facts
from bajutsu.common.devices.browsers import BROWSER_KINDS
from bajutsu.common.drivers import base
from bajutsu.common.evidence.patterns import PatternCounter, PatternMasker
from bajutsu.common.github import actions as github_actions
from bajutsu.common.orchestrator import (
    DEFAULT_ALERT_POLL_INTERVAL,
    DEFAULT_FROZEN_SCREEN_TIMEOUT,
    AlertGuardConfig,
    RunResult,
)
from bajutsu.common.orchestrator.types import ResolvedAlertRule, StepGate
from bajutsu.common.platform_lifecycle import ProvisionProfile, environment_for
from bajutsu.common.report import ScenarioPlanSource
from bajutsu.common.report.archive import archive_run_dir
from bajutsu.common.report.manifest import (
    MAX_LABEL_LENGTH,
    NOT_FOUND_MESSAGE,
    RerunRecord,
    _run_backend,
    not_found_name,
    run_cancelled,
    run_ok,
)
from bajutsu.common.run_identity.attestation import attest_in_place
from bajutsu.common.run_identity.stamp import RunIdentity, read_run_identity
from bajutsu.common.run_meta.files import DEFAULT_RUNS_DIR
from bajutsu.common.run_meta.id import claim_run_id, reserve_run_id, valid_run_id
from bajutsu.common.runner import (
    device_pool,
    prepare_run_dir,
    report_run_matrix,
    reroot_evidence,
    run_all,
    run_and_report,
    run_matrix_and_report,
)
from bajutsu.common.runner.build import BuildError, build_app
from bajutsu.common.runner.conditions import ConditionContext, condition_context
from bajutsu.common.runner.device_provider import (
    DeviceLease,
    LeaseEnvConflictError,
    acquire_device,
    merge_lease_env,
)
from bajutsu.common.runner.device_provider.lease_command import declared_models
from bajutsu.common.runner.device_provider.tagged_udid import entries_for_platform
from bajutsu.common.runner.hook_session import HookSession, phases_of, run_tags, start_session
from bajutsu.common.runner.pipeline import with_lifecycle_phases
from bajutsu.common.runner.scenario_hooks import (
    component_targets,
    driven_targets,
    run_hook_refusal,
    sandbox_targets,
)
from bajutsu.common.runner.types import AlertGuardFor, LeaseFn, TargetPool
from bajutsu.common.runner.web_context_tokens import context_hook_names
from bajutsu.common.scenario import (
    ComponentResolver,
    RawScenario,
    RedactPattern,
    Scenario,
    Step,
    SystemAlertInterrupt,
    SystemAlertRule,
    TipKitInterrupt,
    _scenarios_declaring_targets,
    contained_ref,
    declared_name,
    dump_mocks,
    expand_components,
    expand_data,
    load_scenario_file,
    read_csv,
    scenario_sources,
    select_scenarios,
    system_alert_entries,
    tip_kit_entry,
)
from bajutsu.common.scenario.component_file import NO_CONFIG, ConfigDir
from bajutsu.common.scenario.fixture_refs import resolve_scenario_fixtures
from bajutsu.common.scenario.hook_components import expand_scenario_hook_uses
from bajutsu.common.scenario.step_walk import iter_steps, step_bodies
from bajutsu.common.scenario.system_alerts import (
    UncoveredSystemAlertLocale,
    alert_surfaces,
    covered_languages,
    system_alert_shapes,
)
from bajutsu.run import ASSIGNED_RUN_ID_ENV, abort
from bajutsu.run.device_matrix import (
    Cell,
    DeviceMatrix,
    TargetLanes,
    any_conditions,
    apply_kind,
    condition_problems,
    installed_browser,
    not_applicable_record,
    participants_of,
    read_pool_facts,
    render_not_applicable,
)
from bajutsu.run.device_matrix import plan as plan_device_matrix
from bajutsu.run.extras import websocket_problem
from bajutsu.run.maestro_source import MaestroRun, maestro_run_or_exit
from bajutsu.run.pool_demand import pool_demand
from bajutsu.run.rerun import (
    EarlierRun,
    RerunCell,
    RerunError,
    allowed_coordinates,
    changed_definitions,
    engine_indexes,
    read_earlier_run,
    snapshot_hashes,
    unformed_cells,
)
from bajutsu.run.rerun import (
    select as select_rerun,
)
from bajutsu.run.step_gate import PromptStepGate

_logger = logging.getLogger(__name__)


def _parse_browsers(browsers: str) -> list[str]:
    """Parse `--browsers` into an ordered, de-duplicated list of `runsOn.browser.kind` values.

    The cross-browser matrix axis (BE-0076): a comma list (`chromium,firefox,webkit`) trimmed of
    blanks and de-duped while keeping order. Empty means no matrix (the run uses the single-engine
    path); `--browsers chromium` is exactly `--browser chromium`. Each entry is read as the target's
    own field reads it, so an unknown engine exits 2 before it reaches Playwright, as `--browser`
    does.

    Raises:
        typer.Exit: an entry isn't one of the known engines (exit code 2).
    """
    engines = list(dict.fromkeys(b.strip() for b in browsers.split(",") if b.strip()))
    for engine in engines:
        parse_engine_flag("--browsers", engine)
    return engines


def _resolve_lanes(
    actuator: str,
    udid: str,
    workers: int,
    resolve_udid: Callable[[str], str],
) -> tuple[list[str], int]:
    """Resolve the device pool and worker count for the selected actuator.

    Web has no simctl udid: each lane is a near-free BrowserContext, so `--workers N` alone is
    N parallel lanes (BE-0054), keyed by synthetic udids. For idb, `--udid` is a comma list of
    concrete devices and `--workers` is capped to that pool size.
    """
    if actuator == "playwright":
        workers = max(1, workers)
        return [f"web-{i}" for i in range(workers)], workers
    udids = [resolve_udid(u.strip()) for u in udid.split(",") if u.strip()]
    return udids, max(1, min(workers, len(udids)))


def _resolve_dir(
    flag: str, config_value: str | None, scenario_file: Path, default_name: str
) -> Path:
    """Resolve an evidence dir: --flag > config value > `default_name`/ beside the scenario.

    Shared by the baselines / schemas / goldens dirs, which differ only in their config field and
    the directory name used for the scenario-local default.
    """
    if flag:
        return Path(flag)
    if config_value:
        return Path(config_value)
    return scenario_file.parent / default_name


def _declared_targets_in(path: Path) -> list[str]:
    """Every target the scenarios in *path* declare, in declared order, read before expansion.

    `run` has to know whether a file is self-declaring (BE-0428) before it can resolve `--target`
    into the `Effective` the ordinary load needs, so this reads the file on its own rather than
    waiting for `_load_scenarios`. Parse and schema errors exit 2 here the same way they would
    there; the file is parsed again by the ordinary load, which is cheap next to a device run.
    """
    try:
        scenarios = load_scenario_file(path.read_text(encoding="utf-8")).scenarios
    except (OSError, ValueError) as e:
        typer.echo(f"scenario の読み込みに失敗 ({path}): {e}")
        raise typer.Exit(2) from None
    seen: dict[str, None] = {}
    for s in scenarios:
        seen.update(dict.fromkeys(s.target_names))
    return list(seen)


def _resolve_primary_target(target_name: str, scenario: list[str]) -> str:
    """The target `run` resolves its config, pool, and legacy scenarios against.

    `--target` when given, unchanged. Omitted, the run is driven entirely by self-declaring
    scenarios (BE-0428): at least one `--scenario` is required, since the directory-glob shorthand
    belongs to one target, every named file must declare its own `targets`, and the first file's
    first declared name becomes the primary — the one whose pool, secrets, and evidence dirs stand
    for the run, with every other declared target resolved alongside it.
    """
    if target_name:
        return target_name
    if not scenario:
        typer.echo(
            "--target is required unless every --scenario file declares its own targets; "
            "pass --target <name>, or name self-declaring files with --scenario"
        )
        raise typer.Exit(2)
    primary = ""
    for raw in scenario:
        path = Path(raw)
        if not path.exists():
            typer.echo(f"scenario not found: {path}")
            raise typer.Exit(2)
        declared = _declared_targets_in(path)
        if not declared:
            typer.echo(
                f"--target is required: {path} declares no targets of its own, so there is "
                "nothing to resolve it from — pass --target <name>, or give that file a "
                "`targets:` field"
            )
            raise typer.Exit(2)
        primary = primary or declared[0]
    return primary


def _take_run_id(runs_dir: str | Path, assigned: str | None) -> str:
    """This run's id, its directory claimed: the one a server assigned, else a freshly minted one."""
    if not assigned:
        return reserve_run_id(runs_dir)
    if not valid_run_id(assigned):
        typer.echo(
            f"error: the assigned run id {assigned!r} is not a safe directory name", err=True
        )
        raise typer.Exit(2)
    try:
        claim_run_id(runs_dir, assigned)
    except FileExistsError:
        typer.echo(
            f"error: the assigned run id {assigned!r} already has a directory under {runs_dir}",
            err=True,
        )
        raise typer.Exit(2) from None
    return assigned


@dataclass
class _RerunRun:
    """What `--rerun-failed` adds to a run, inert (and every method a no-op) without the flag.

    Held as one object so `run_body` calls it unconditionally instead of branching on the flag at
    each of the six points a rerun differs from an ordinary run (BE-0531).
    """

    earlier: EarlierRun | None = None
    # The earlier run's cells the current suite cannot match, set by `select`.
    not_found: list[RerunCell] = field(default_factory=list)

    def select(self, scenarios: list[Scenario]) -> list[Scenario]:
        """Narrow the expanded suite to the earlier run's cells, noting the ones it cannot match.

        Raises:
            typer.Exit: A recorded name matches more than one current scenario (exit 2).
        """
        if self.earlier is None:
            return scenarios
        try:
            selection = select_rerun(scenarios, self.earlier.cells)
        except RerunError as e:
            typer.echo(f"--rerun-failed: {e}")
            raise typer.Exit(2) from None
        self.not_found[:] = selection.not_found
        return selection.scenarios

    def allow(self) -> dict[str, set[str]] | None:
        """The coordinates each scenario's runs may take, for `plan` to form no others."""
        return allowed_coordinates(self.earlier.cells) if self.earlier is not None else None

    def engine_scenarios(
        self, scenarios: list[Scenario], engines: list[str]
    ) -> dict[str, list[int]] | None:
        """For a `--browsers` rerun, the indexes into *scenarios* each engine runs."""
        if self.earlier is None or len(engines) < 2:
            return None
        return engine_indexes(scenarios, self.earlier.cells, engines)

    def stop_if_nothing_selected(
        self,
        scenarios: list[Scenario],
        eff: Effective,
        *,
        runs_dir: Path,
        source_name: str,
        description: str | None,
        plan_sources: Mapping[str, ScenarioPlanSource],
        config_source: dict[str, str] | None,
        label: str,
        assigned_run_id: str | None,
    ) -> None:
        """Record a rerun none of whose cells is in the current suite, then exit 1.

        Nothing the earlier run left unpassed exists now, or `--tag` / `--exclude` skipped what
        does. The run is still written, with the list, since a rerun that quietly ran nothing would
        read as the cells having passed.
        """
        if self.earlier is None or scenarios:
            return
        _fail_before_scenarios(
            _UnstartedRun(
                eff=eff,
                scenarios=[],
                runs_dir=runs_dir,
                run_id=_take_run_id(runs_dir, assigned_run_id),
                secret_values=[],
                source_name=source_name,
                description=description,
                plan_sources=plan_sources,
                config_source=config_source,
                label=label,
                gate=None,
                rerun=self.record(scenarios, None),
            ),
            "\n".join(f"not found: {c.label()}" for c in self.not_found),
            exit_code=1,
        )

    def record(self, scenarios: list[Scenario], matrix: DeviceMatrix | None) -> RerunRecord | None:
        """The manifest's `rerunOf` and `notFound`, or None for an ordinary run.

        A cell with coordinates that the suite or the device pool no longer forms has nothing to
        rerun. It is listed with the cells no scenario matched, never dropped.
        """
        if self.earlier is None:
            return None
        formed = (
            {(scenarios[r.scenario].name, r.combination.label) for r in matrix.records}
            if matrix is not None
            else set()
        )
        found = {s.name for s in scenarios}
        missing = [
            *self.not_found,
            *(c for c in unformed_cells(self.earlier.cells, formed) if c.scenario in found),
        ]
        return RerunRecord(self.earlier.run_id, tuple(c.record() for c in missing))

    def warn_changed_definitions(
        self,
        eff: Effective,
        scenarios: list[Scenario],
        target_effs: Mapping[str, Effective],
        *,
        skip: Mapping[int, str],
        conditions: ConditionContext,
    ) -> None:
        """Warn, on stderr, about each scenario whose executed definition differs from the earlier run's.

        Both sides hash the definition that ran, after the target's `setup` / `cleanup` folded in
        and the conditional blocks were decided, so the earlier snapshot is the comparand. The
        run's single `scenarioHash` covers the whole list and cannot say which scenario changed.
        The rerun goes ahead either way: checking a fix is the usual reason to rerun.
        """
        if self.earlier is None or (hashes := snapshot_hashes(self.earlier.snapshot)) is None:
            return
        folded = with_lifecycle_phases(
            eff, scenarios, target_effs, skip=skip, conditions=conditions
        )
        if not (changed := changed_definitions(folded, hashes)):
            return
        typer.echo(
            f"warning: the definition that ran differs from run {self.earlier.run_id}'s for: "
            f"{', '.join(changed)}\n"
            "  possible causes: an edit to the scenario or to the target's setup / cleanup steps, "
            "a run flag that rewrites the scenario (--erase, the TipKit option), or a different "
            "condition outcome",
            err=True,
        )


def _all_self_declaring(scenario: Sequence[str]) -> bool:
    """Whether `--scenario` names files that each declare their own `targets` (BE-0428)."""
    paths = [Path(raw) for raw in scenario]
    return bool(paths) and all(p.exists() and _declared_targets_in(p) for p in paths)


def _prepare_rerun(
    ref: str,
    runs_dir: Path,
    *,
    target_name: str,
    scenario: Sequence[str],
    browser: str,
    browsers: str,
) -> tuple[_RerunRun, str, str]:
    """Read the run `--rerun-failed` names, and settle the target and engines it reruns on (BE-0531).

    The target is `--target` or the earlier run's recorded one. A scenario that declares its own
    `targets` derives its primary as an ordinary run does, since the earlier run derived its
    recorded target the same way and passing that back could refuse a later file. A `--target`
    naming another app is refused, as the rerun would confirm an app that did not fail. The engines
    come from the cells that did not pass, so a flag that names others is refused too.

    Returns:
        The rerun (inert for an empty *ref*), the target name to resolve (empty to derive it), and
        the `--browsers` list.

    Raises:
        typer.Exit: The run cannot be read, the target or engines conflict with it (exit 2), or
            nothing in it needs a rerun (exit 0).
    """
    if not ref:
        return _RerunRun(), target_name, browsers
    try:
        earlier = read_earlier_run(ref, runs_dir)
    except RerunError as e:
        typer.echo(f"--rerun-failed: {e}")
        raise typer.Exit(2) from None
    if not earlier.cells and earlier.aborted:
        # Exit 0 would read as that run having passed.
        typer.echo(
            f"--rerun-failed: run {earlier.run_id} aborted after every scenario passed, so no "
            "scenario marks what failed; run the suite again"
        )
        raise typer.Exit(2)
    if not earlier.cells:
        typer.echo(
            f"run {earlier.run_id}: every scenario passed and none was not applicable; "
            "nothing to rerun"
        )
        raise typer.Exit(0)
    if not _all_self_declaring(scenario):
        if earlier.target is None:
            typer.echo(
                f"--rerun-failed: run {earlier.run_id} recorded no target, so the rerun cannot "
                "confirm it runs the same app; rerun it with --scenario files that declare their "
                "own targets"
            )
            raise typer.Exit(2)
        if target_name and target_name != earlier.target:
            typer.echo(
                f"--rerun-failed: run {earlier.run_id} ran target '{earlier.target}', not "
                f"'{target_name}'; a rerun confirms the app that did not pass"
            )
            raise typer.Exit(2)
        target_name = earlier.target
    if earlier.engines:
        if browser or browsers:
            typer.echo(
                f"--rerun-failed: the engines come from run {earlier.run_id}'s cells "
                f"({', '.join(earlier.engines)}); drop --browser / --browsers"
            )
            raise typer.Exit(2)
        browsers = ",".join(earlier.engines)
    return _RerunRun(earlier), target_name, browsers


@dataclass(frozen=True)
class _RunFlags:
    """The web and kind flags `_reject_bad_run_setup` checks against every target."""

    headed: bool | None
    browser: str
    browsers: str
    kind: str


def _reject_bad_run_setup(
    target_effs: Mapping[str, Effective],
    effs: Mapping[str, Effective],
    scenarios: list[Scenario],
    all_scenarios: list[Scenario],
    engines: list[str],
    target_name: str,
    *,
    flags: _RunFlags,
) -> None:
    """Exit 2 on a flag, a hook, or a matrix this run's targets cannot honor, before any build."""
    _reject_web_flags_across_targets(
        target_effs, headed=flags.headed, browser=flags.browser, browsers=flags.browsers
    )
    _reject_kind_across_targets(target_effs, kind=flags.kind)
    # Every scenario, not only the runnable ones: the matrix still carries the failed ones to the
    # pipeline, whose own guard would otherwise raise mid-run instead of this clean exit 2.
    _reject_browser_matrix_conflicts(all_scenarios, effs, engines)
    _reject_bad_target_config_hooks(target_effs, scenarios, target_name)
    _reject_unknown_hook_tokens(effs, all_scenarios, target_name)


def _reject_self_declaring_in_dir(scenarios: list[Scenario], target_name: str) -> None:
    """Refuse a self-declaring scenario reached through the target's scenarios dir (BE-0428).

    The directory glob is `run`'s only whole-suite shorthand and it belongs to one target, so a
    file declaring its own `targets` can only ever run through an explicit `--scenario`. Rejecting
    it keeps the two bad outcomes off the table regardless of where the file sits: a mismatching
    name would fail every other scenario in the batch alongside it, and a matching one would
    silently launch every other target that file declares. It runs over the scenarios left after
    `--tag`/`--exclude`, so a suite that selects such a file away runs the rest unchanged — the
    showcase's own `--exclude multi-target` lanes depend on that. The file is named from the
    scenario's load-time source stem (BE-0417) rather than its name, which a data row renames and
    two files can share; the directory glob reads only `*.yaml`, so the stem fixes the file.
    """
    for s in scenarios:
        if s.target_names:
            where = f"{s.source_stem}.yaml" if s.source_stem else s.name
            typer.echo(
                f"{where} declares its own targets, so it cannot run through target "
                f"'{target_name}'s scenarios dir — name it with --scenario instead"
            )
            raise typer.Exit(2)


def _scenario_files(
    eff: Effective, scenario: list[str], target_name: str
) -> tuple[list[Path], bool]:
    """The scenario files `run` should load.

    The `--scenario` files when given (an explicit override — repeat the flag to run several in one
    process, sharing one warm runner), else every `*.yaml` in the target's configured `scenarios`
    dir. Returns `(files, single)` where `single` flags the lone-file override (so the report can
    carry that file's name/description); an explicit list of two or more is not `single`.
    """
    if scenario:
        paths = [Path(s) for s in scenario]
        for path in paths:
            if not path.exists():
                typer.echo(f"scenario not found: {path}")
                raise typer.Exit(2)
        return paths, len(paths) == 1
    if eff.evidence_dirs.scenarios is None:
        typer.echo(
            f"target '{target_name}' has no scenarios dir "
            f"(set targets.{target_name}.scenarios, or pass --scenario)"
        )
        raise typer.Exit(2)
    scenarios_dir = Path(eff.evidence_dirs.scenarios)
    if not scenarios_dir.is_dir():
        typer.echo(f"scenarios dir not found: {eff.evidence_dirs.scenarios}")
        raise typer.Exit(2)
    files = sorted(scenarios_dir.glob("*.yaml"))
    if not files:
        typer.echo(f"no scenarios found in {eff.evidence_dirs.scenarios}")
        raise typer.Exit(2)
    return files, False


def _expand_file(
    path: Path, root: Path, *, config_dir: ConfigDir = NO_CONFIG, text: str | None = None
) -> tuple[list[Scenario], str | None, dict[str, ScenarioPlanSource]]:
    """Load one scenario file and expand its component and data refs.

    Each ref is resolved relative to THIS file's directory, so a multi-file dir run keeps every
    file's refs local. Data refs and seed photos are confined to *root* (the suite dir, or the
    file's own dir for a single-file run), so a scenario cannot read outside its suite (BE-0174);
    component refs are confined to *config_dir* (BE-0549). Returns
    the expanded scenarios, the file-level description, and — keyed by each *expanded* scenario's
    declared name — its report plan source: the scenario's own verbatim YAML as authored
    in *path*, and its steps' original line numbers there. A scenario whose component
    expansion changed its step count keeps the verbatim text but drops its line numbers, since a
    wrong line would be worse than none. A data-driven scenario (`data`/`dataFile`) drops the
    verbatim text entirely: `expand_data` substitutes `${row.*}` per row without changing the step
    count, so the guard above would not catch it, and every row would otherwise share one
    unsubstituted template — showing none of them what actually ran.
    """
    text = path.read_text(encoding="utf-8") if text is None else text
    try:
        scenario_file = load_scenario_file(text)
    except ValueError as e:
        typer.echo(f"scenario の読み込みに失敗 ({path}): {e}")
        raise typer.Exit(2) from None
    scenarios = scenario_file.scenarios
    raw_sources = scenario_sources(text)

    def _plan_source(s: Scenario, raw: RawScenario) -> ScenarioPlanSource:
        if s.data is not None or s.data_file is not None:
            return ScenarioPlanSource(file_name=path.name, text=None, step_lines=[])
        return ScenarioPlanSource(file_name=path.name, text=raw.text, step_lines=raw.step_lines)

    plan_by_name = {
        s.name: _plan_source(s, raw) for s, raw in zip(scenarios, raw_sources, strict=True)
    }
    # Refs (use/data) resolve relative to this scenario file's own directory.
    base_dir = path.parent

    try:
        expand_scenario_hook_uses(scenarios, config_dir=config_dir, base=base_dir)
        expand_components(
            scenarios,
            ComponentResolver(
                scenario_file.components, config_dir=config_dir, base=base_dir, source=path
            ),
        )
    except (OSError, ValueError) as e:
        typer.echo(f"component の展開に失敗: {e}")
        raise typer.Exit(2) from None
    try:
        scenarios = expand_data(
            scenarios,
            lambda ref: read_csv(contained_ref(root, base_dir, ref).read_text(encoding="utf-8")),
        )
    except (OSError, ValueError) as e:
        typer.echo(f"data の展開に失敗: {e}")
        raise typer.Exit(2) from None
    try:
        resolve_scenario_fixtures(scenarios, root=root, base=base_dir)
    except ValueError as e:
        typer.echo(f"fixture の解決に失敗: {e}")
        raise typer.Exit(2) from None
    plan_sources: dict[str, ScenarioPlanSource] = {}
    for s in scenarios:
        s.set_source_stem(path.stem)
        s.set_source_path(path)
        s.preconditions.resolve_seed_photos(lambda ref: str(contained_ref(root, base_dir, ref)))
        base_name = declared_name(s.name)
        plan = plan_by_name.get(base_name)
        if plan is None:
            # `declared_name` strips a `[row N]`-shaped suffix unconditionally, so a scenario
            # authored with a literal name that happens to match it (not one `expand_data` added)
            # strips to a name `plan_by_name` never had. That is a valid scenario file, not a bug
            # here, so this scenario simply gets no recovered plan rather than crashing the run.
            continue
        # A target group (BE-0437), and `expand_components`, can each change the
        # step count against `plan.step_lines`'s raw, one-entry-per-YAML-item count (captured
        # before any of that ran) — when they do, this scenario's line numbers no longer line up
        # with its executed steps (data-row expansion never changes the count, so a row keeps
        # them, and its `step_lines` is already `[]`).
        if len(plan.step_lines) != len(s.steps):
            plan = ScenarioPlanSource(file_name=plan.file_name, text=plan.text, step_lines=[])
        plan_sources[base_name] = plan
    return scenarios, scenario_file.description, plan_sources


def _resolve_config_and_engines(
    config: str,
    target_name: str,
    *,
    offline: bool,
    require_pinned: bool,
    headed: bool | None,
    browser: str,
    browsers: str,
    kind: str = "",
) -> tuple[LoadedConfig, Effective, dict[str, str] | None, list[str]]:
    """Resolve the effective config and the engine list.

    Applies `--headed`, `--kind`, and `--browser`, then parses `--browsers` into the cross-browser
    matrix axis (BE-0076). Each flag picks among the kinds or browsers the target lists (BE-0468).
    Returns the loaded config itself — so a multi-target scenario resolves every other
    name it declares against the same materialized file (BE-0428) — the resolved config for
    *target_name*, its Git source provenance (None for a local config), and
    the requested engines exactly as `--browsers` gave them: empty when `--browsers` is absent, a
    single entry — already collapsed onto `eff.browser`, the single-engine path — for one engine, or
    every listed engine for several. Only `len(...) > 1` takes the matrix path downstream.
    """
    loaded = _load_config_with_source(config, offline=offline, require_pinned=require_pinned)
    eff = _effective_for(loaded, target_name)
    config_source = loaded.source
    # --headed/--no-headed overrides the target's `driver.headless` (web only; iOS ignores it).
    eff = _with_headed(eff, headed)
    # --kind narrows the target's `runsOn.<platform>.kind` to the kinds it names (iOS and Android;
    # BE-0468, BE-0518).
    eff = _resolve_kind(eff, kind)
    # --browsers is the multi-engine spelling of the same axis: a comma list fans the run out across
    # engines into a matrix. One engine collapses to the single-engine path (set as --browser would);
    # >1 takes the matrix branch. Validated up front (unknown → 2), and against the target's own list
    # before --browser replaces that list.
    engines = _parse_browsers(browsers)
    check_listed_browsers(eff, "--browsers", engines)
    # --browser overrides the target's `runsOn.browser.kind` (web only; flag > config > chromium).
    eff = _resolve_browser(eff, browser)
    if len(engines) == 1:
        eff = _resolve_browser(eff, engines[0])
    elif engines:
        eff = _without_engine_condition(eff)  # each matrix pass sets its own engine (`run_pass`)
    return loaded, eff, config_source, engines


def _maestro_or_dump(
    flow_run: MaestroRun | None,
    scenario: list[str] | None,
    *,
    dump: bool,
    config: str,
    target_name: str,
    offline: bool,
    require_pinned: bool,
) -> tuple[MaestroRun | None, list[str] | None, str]:
    """The `--maestro` run, the scenario list it loads, and the primary target.

    A given flow stands in as the scenario list (BE-0567).

    Raises:
        typer.Exit: `--maestro-dump` printed the translation, so nothing runs.
    """
    if flow_run is None:
        return None, scenario, _resolve_primary_target(target_name, scenario or [])
    if dump:
        loaded = _load_config_with_source(config, offline=offline, require_pinned=require_pinned)
        typer.echo(flow_run.translate(_effective_for(loaded, target_name)), nl=False)
        raise typer.Exit(0)
    return flow_run, [str(flow_run.flow)], target_name


def _resolve_secrets(
    effs: Iterable[Effective], environ: Mapping[str, str] | None = None
) -> tuple[dict[str, str], list[str]]:
    """Resolve declared secrets from the environment into ${secrets.X} bindings and mask values.

    Only secrets actually present in *environ* are bound; the process environment when None. A run
    passes the environment its config's source may name (`secret_scope.config_named_env`), so a
    name outside it stays unbound. The literal values are collected so
    evidence and run-level artifacts can mask them (the scenario definition keeps the token, never
    the value). Every declared target's own `secrets` names are read (BE-0428), so a `${secrets.X}`
    a step routed to a non-primary target uses still binds — `X` may be declared only on that
    target's own config, not the primary's.
    """
    env = os.environ if environ is None else environ
    names = dict.fromkeys(n for eff in effs for n in eff.secrets)  # ordered-unique across targets
    bindings = {f"secrets.{n}": env[n] for n in names if n in env}
    return bindings, list(bindings.values())


def _scoped_secrets(
    effs: Collection[Effective], source: str, worker: WorkerCapability
) -> tuple[dict[str, str], list[str], list[dict[str, str]]]:
    """`_resolve_secrets` under the secret scope of a config from *source* on this worker.

    A config from a source this worker does not trust with its own environment names only the
    job's stored secrets, never a variable of the worker's own. The declared names the scope left
    unbound are printed, so the run that follows is not mistaken for a config typo: names only,
    and the same whether or not this worker sets them.
    """
    execution = worker.command_execution
    declared = [n for eff in effs for n in eff.secrets]
    records = secret_scope.unbound_records(
        secret_scope.withheld_names(declared, source, execution), source
    )
    for notice in secret_scope.unbound_notices(records):
        typer.echo(f"note: {notice}")
    bindings, values = _resolve_secrets(effs, secret_scope.config_named_env(source, execution))
    return bindings, values, records


def _ref_root(eff: Effective, scenario: Sequence[str], files: Sequence[Path]) -> Path:
    """The containment root a scenario file's refs resolve inside (BE-0174).

    The single file's own directory for a lone `--scenario` override; the common parent of an
    explicit multi-file `--scenario` list; else the configured scenarios dir for a whole-suite run.
    """
    if scenario and len(files) == 1:
        return files[0].parent
    if scenario:
        return Path(os.path.commonpath([str(f.parent) for f in files]))
    return Path(eff.evidence_dirs.scenarios or files[0].parent)


def _load_scenarios(
    eff: Effective,
    scenario: list[str],
    target_name: str,
    *,
    config_dir: Path,
    maestro: MaestroRun | None = None,
) -> tuple[list[Scenario], str | None, str, list[Path], dict[str, ScenarioPlanSource]]:
    """Load and fully expand the run's scenarios: the `--scenario` files, or the target's dir.

    Each file's setup/component/data refs resolve relative to its own directory, then the expanded
    scenarios concatenate into one run. Returns the scenarios, the single-file description (None for
    a multi-file or directory run), the report's source label, the source files, and every
    scenario's report plan source — see `_expand_file`.
    """
    files, single = _scenario_files(eff, scenario, target_name)
    root = _ref_root(eff, scenario, files)
    scenarios: list[Scenario] = []
    description: str | None = None
    plan_sources: dict[str, ScenarioPlanSource] = {}
    # Two files can declare the same scenario name — nothing upstream enforces uniqueness across
    # files, only within one (`_expand_file`'s own dict). `plan_sources` is keyed by that name, so a
    # collision here cannot tell the two scenarios' panels apart; the ambiguous name is dropped
    # rather than let one file's source silently attach to the other file's scenario.
    ambiguous: set[str] = set()
    for path in files:
        # A Maestro flow stands in for its own file: refs, baselines, and the report keep its path,
        # and only the text loaded from it is the translation (BE-0567).
        expanded, file_desc, file_plan_sources = _expand_file(
            path,
            root,
            config_dir=config_dir,
            text=None if maestro is None else maestro.translate(eff),
        )
        scenarios.extend(expanded)
        ambiguous.update(file_plan_sources.keys() & plan_sources.keys())
        plan_sources.update(file_plan_sources)
        if single:
            description = file_desc
    for name in ambiguous:
        del plan_sources[name]
    # The report's source label: the single file's name, else the root dir's name.
    source_name = files[0].name if single else root.name
    return scenarios, description, source_name, files, plan_sources


def _check_target_membership(
    scenarios: list[Scenario], target_name: str, *, explicit: bool
) -> None:
    """Refuse an explicit `--target` that no longer names one of a scenario's own targets.

    A self-declaring scenario resolves its own targets, so `--target` is redundant beside it — but
    ignoring it would let a stale flag, left over from editing the scenario, silently select a
    target the file no longer expects. Checked for membership instead: matching any one declared
    name is fine, naming none is an error (BE-0428). A primary this command derived itself, from
    the scenarios rather than from a flag, is not checked — a batch's later file may legitimately
    declare a disjoint target set from the first file's.
    """
    if not explicit:
        return
    for s in scenarios:
        if s.target_names and target_name not in s.target_names:
            typer.echo(
                f"--target '{target_name}' is not one of scenario '{s.name}'s declared targets "
                f"{s.target_names} — drop --target, or name one of them"
            )
            raise typer.Exit(2)


def _reject_legacy_without_target(
    scenarios: list[Scenario], target_name: str, *, explicit: bool
) -> None:
    """Refuse a legacy (targetless) scenario in a batch that supplied no `--target` (BE-0428).

    A scenario with no `targets` of its own has nothing to resolve a target from but the
    invocation's single `--target`, exactly as today. `_resolve_primary_target` already catches the
    files named on the command line; this catches the ones a `setup`/`use` expansion or a data-row
    fan-out produced after that pre-pass, so no scenario ever runs against a target it never named.
    """
    if explicit:
        return
    orphans = [s.name for s in scenarios if not s.targets]
    if orphans:
        typer.echo(
            f"--target is required: scenario(s) {', '.join(orphans)} declare no targets of their "
            f"own, so '{target_name}' would be resolved from another file — pass --target, or "
            "give them a `targets:` field"
        )
        raise typer.Exit(2)


def _uses_target(scenarios: list[Scenario], target: str) -> bool:
    """Whether any scenario runs on *target*: it declares it, or declares none and so runs on it."""
    return any(not s.target_names or target in s.target_names for s in scenarios)


def _worker_capability_failures(
    loaded: LoadedConfig,
    scenarios: list[Scenario],
    primary_eff: Effective,
    backend: str,
    worker: WorkerCapability,
) -> dict[int, str]:
    """The scenarios this worker cannot run, keyed by index, each with its prefixed reason (BE-0450).

    Judged before any target is resolved for the run or any device acquired, so a failed scenario's
    targets never reserve a device and never count toward a pool's demand. Each scenario is judged
    on its own declared targets, read from the configuration, so a later file in an inferred-target
    batch is not judged on the first file's targets.
    """
    per_target: dict[str, list[str]] = {}

    def backends_for(target: str | None) -> list[str]:
        if target is None:
            return _backends(backend, primary_eff.backend)
        if target not in per_target:
            per_target[target] = _backends(backend, _effective_for(loaded, target).backend)
        return per_target[target]

    host = current_host_os()
    failures: dict[int, str] = {}
    for i, s in enumerate(scenarios):
        reasons = capability_preflight.worker_capability_unsupported(s, backends_for, worker, host)
        if reasons:
            failures[i] = capability_preflight.worker_capability_failure(reasons)
    return failures


def _resolve_target_effs(
    loaded: LoadedConfig,
    scenarios: list[Scenario],
    primary: str,
    primary_eff: Effective,
    *,
    headed: bool | None = None,
    browser: str = "",
) -> dict[str, Effective]:
    """One already-rebased `Effective` per target any scenario in this run declares (BE-0428).

    Resolved through the same chain the primary target goes through, so a second target's relative
    `appPath` / `baselines` / `goldens` resolve against the config file's own directory rather than
    the caller's working directory (BE-0242). An unknown name exits 2 here, before any device work,
    the same way an unknown `--target` already does. The primary's own entry reuses the
    already-resolved `Effective` so the run's `--headed` / `--browser` overrides are not applied
    twice; every other target gets them applied here, so a run's single web target still sees them
    when it is not the primary — `_reject_web_flags_across_targets` is what refuses them outright
    once a run declares two web targets, since which one they would mean has no answer there.

    Two targets defining one `redact.patterns` rule differently exits 2 here too (BE-0539).
    """
    effs = {primary: primary_eff}
    for s in scenarios:
        for name in s.target_names:
            if name not in effs:
                effs[name] = _resolve_browser(
                    _with_headed(_effective_for(loaded, name), headed), browser
                )
    _reject_redact_pattern_conflict(effs)
    return effs


def _printed_masker(effs: Mapping[str, Effective]) -> PatternMasker:
    """The run's `redact.patterns` rules for app text leaving by a route other than a run artifact."""
    from bajutsu.common.runner.pipeline import union_redact_patterns

    return PatternMasker(union_redact_patterns(effs.values()))


def _outbound_text(effs: Mapping[str, Effective], secret_values: list[str]) -> Callable[[str], str]:
    """The masking for text that leaves the run: the secret values, then `redact.patterns`."""
    from bajutsu.common.evidence.redaction import Redactor

    values = Redactor(None, values=secret_values)
    rules = _printed_masker(effs)

    def mask(text: str) -> str:
        text = values.redact_values(values.redact_quoted(text))
        return rules.mask(text) if rules else text

    return mask


def _reject_redact_pattern_conflict(target_effs: Mapping[str, Effective]) -> None:
    """Exit 2, before any device work, when two targets define one masking rule differently."""
    from bajutsu.common.runner.pipeline import RedactPatternConflict, union_redact_patterns

    try:
        union_redact_patterns(target_effs.values())
    except RedactPatternConflict as e:
        typer.echo(str(e))
        raise typer.Exit(2) from None


def _reject_two_grid_targets(
    scenarios: list[Scenario], target_effs: Mapping[str, Effective], primary: str
) -> None:
    """Refuse a scenario that sends two targets to one Appium grid, which counts as one device.

    How many sessions one endpoint holds is left to a later item (BE-0452), so a second grid target
    would share the first one's device without saying so.

    Raises:
        typer.Exit: A scenario declares more than one target the grid serves (exit code 2).
    """
    for s in scenarios:
        names = s.target_names or [primary]
        grid = [
            n
            for n in names
            if (provider := target_effs[n].device_provider) is not None
            and provider.kind == "appium"
        ]
        if len(grid) > 1:
            typer.echo(
                f"scenario '{s.name}' sends targets {', '.join(grid)} to one appium grid, whose "
                "endpoint counts as one device; split the scenario"
            )
            raise typer.Exit(2)


def _reject_kind_across_targets(target_effs: Mapping[str, Effective], *, kind: str) -> None:
    """Refuse `--kind` when the run declares more than one iOS or Android target (BE-0468, BE-0518).

    The flag narrows the command's own target, so with a second such target it would leave that
    target's kinds as they are without a word; which target it means has no answer, as for the web
    flags (`_reject_web_flags_across_targets`).
    """
    kinded = sorted(n for n, eff in target_effs.items() if eff.platform in ("ios", "android"))
    if kind and len(kinded) > 1:
        typer.echo(
            f"--kind applies to a run's single iOS or Android target, but this run declares "
            f"{len(kinded)}: {', '.join(kinded)} — set each target's own runsOn.<platform>.kind "
            "instead"
        )
        raise typer.Exit(2)


def _reject_web_flags_across_targets(
    target_effs: Mapping[str, Effective], *, headed: bool | None, browser: str, browsers: str
) -> None:
    """Refuse the web engine flags when the run declares more than one web-platform target.

    `--headed` / `--browser` / `--browsers` each apply to a run's single web target, and this item
    leaves that axis untouched: which of two declared web targets they mean has no answer, so a
    scenario naming both rejects them outright rather than having one silently picked (BE-0428).
    """
    web = sorted(name for name, eff in target_effs.items() if eff.platform == "web")
    if len(web) < 2:
        return
    if headed is not None or browser or browsers:
        typer.echo(
            "--headed / --browser / --browsers apply to a run's single web target, but this run "
            f"declares {len(web)}: {', '.join(web)} — set each target's own `headless` / `browser` "
            "config instead"
        )
        raise typer.Exit(2)


# How often a `--step` prompt waiting on the terminal checks whether the run was cancelled.
_STEP_CANCEL_POLL_SECONDS = 0.2

# Bytes read from standard input past the last `--step` answer, kept for the next prompt. The prompt
# reads the descriptor itself rather than through `sys.stdin`: `select` sees only the descriptor, so
# an answer held in `sys.stdin`'s own buffer would be invisible to it and the prompt would wait on
# input already read.
_STEP_INPUT = bytearray()


class _LateCancel:
    """A `CancelSource` the run binds once its SIGTERM handler is up, after the step gate is built."""

    def __init__(self) -> None:
        self.source: CancelSource = not_cancelled

    def __call__(self) -> bool:
        return self.source()


def _read_step_line(prompt: str, cancelled: CancelSource = not_cancelled) -> str:
    """One line for the `--step` prompt, written to stderr so stdout stays the PASS/FAIL line.

    A cancel ends the wait as end of input does, which the prompt reads as `quit`. The run behind
    the public wrapper sits in a session of its own and learns of a Ctrl-C as a SIGTERM (BE-0449),
    whose handler only sets a flag: a read blocked on the terminal would otherwise hold the run past
    its grace window. The terminal is checked in short slices for that reason.
    """
    typer.echo(prompt, nl=False, err=True)
    if os.name == "nt":
        # `select` takes only sockets on Windows, where the run is never behind the wrapper anyway.
        line = sys.stdin.readline()
        if not line:
            raise EOFError
        return line
    fd = sys.stdin.fileno()
    while b"\n" not in _STEP_INPUT:
        if not select.select([fd], [], [], _STEP_CANCEL_POLL_SECONDS)[0]:
            if cancelled():
                raise EOFError
            continue
        chunk = os.read(fd, 4096)
        if not chunk:
            break
        _STEP_INPUT.extend(chunk)
    if not _STEP_INPUT:
        raise EOFError
    end = _STEP_INPUT.find(b"\n")
    cut = len(_STEP_INPUT) if end < 0 else end + 1
    line_bytes = bytes(_STEP_INPUT[:cut])
    del _STEP_INPUT[:cut]
    return line_bytes.decode(sys.stdin.encoding or "utf-8", errors="replace")


def _build_step_gate(
    *,
    step: bool,
    break_at: list[str],
    break_on_fail: bool,
    scenarios: list[Scenario],
    engines: list[str],
    workers: int,
    cancelled: CancelSource = not_cancelled,
) -> PromptStepGate | None:
    """The prompt `--step` / `--break` / `--break-on-fail` ask for, or `None` when none was given.

    Refused with exit 2 before any device is leased when the run could not honor it: a prompt needs
    a person at a terminal, and it holds one scenario on one device, so a suite, a cross-browser
    matrix, or several workers would leave all but one of them waiting on a prompt nobody sees.
    """
    if not (step or break_at or break_on_fail):
        return None
    problems: list[str] = []
    if not (sys.stdin.isatty() and sys.stderr.isatty()):
        problems.append("needs an interactive terminal on stdin and stderr")
    if len(scenarios) != 1:
        problems.append(f"needs exactly one scenario (this run has {len(scenarios)})")
    if len(engines) > 1:
        problems.append("cannot combine with a --browsers matrix")
    if workers > 1:
        problems.append("cannot combine with --workers > 1")
    if problems:
        typer.echo("--step / --break / --break-on-fail " + "; ".join(problems))
        raise typer.Exit(2)
    return PromptStepGate(
        pause_first=step,
        breaks=break_at,
        break_on_fail=break_on_fail,
        read_line=lambda prompt: _read_step_line(prompt, cancelled),
        say=lambda line: typer.echo(line, err=True),
    )


def _reject_cross_browser_matrix_with_targets(
    scenarios: list[Scenario], engines: list[str]
) -> None:
    """Refuse `--browsers <2 engines>` on a scenario declaring `targets` (BE-0428).

    The matrix path (`run_matrix_and_report` / `_dispatch_matrix`) runs one full pass per engine
    against one pool and carries no per-target map, so it cannot launch a scenario's other declared
    targets at all. Without this check, `run_all` would raise a bare `ValueError` well after every
    device was already leased, instead of the clean exit 2 every other multi-target refusal gives.
    Extending the matrix axis to a multi-target run is separate work.
    """
    if len(engines) < 2:
        return
    affected = _scenarios_declaring_targets(scenarios)
    if affected:
        typer.echo(
            "--browsers cannot fan out a scenario declaring targets: (BE-0428); "
            f"affected scenario(s): {', '.join(affected)}"
        )
        raise typer.Exit(2)


def _reject_browser_matrix_conflicts(
    scenarios: list[Scenario], effs: Mapping[str, Effective], engines: list[str]
) -> None:
    """Refuse what a run across several browser kinds cannot carry, before any device is leased."""
    _reject_cross_browser_matrix_with_targets(scenarios, engines)
    _reject_full_page_across_kinds(scenarios, effs, engines)


def _reject_full_page_across_kinds(
    scenarios: list[Scenario], effs: Mapping[str, Effective], engines: list[str]
) -> None:
    """Refuse a `fullPage` visual assertion on a run that spans more than one browser kind (BE-0536).

    Engines differ in whether a full-page capture widens past the viewport, so one baseline would
    differ in size across them, and each approve would overwrite it with another engine's image. The
    capability preflight cannot see this: it judges one resolved `runsOn.browser.kind`. So the check
    sits here, where the kinds are still a list — `--browsers`, or a target's listed
    `runsOn.browser.kind` that the device matrix (BE-0452) fans out. `chromium` and `chrome` count as
    two, though they share an engine. The check is deliberately run-wide: kinds pool across every
    target the run declares, as the matrix itself fans out per run, not per scenario.
    """
    kinds = list(engines) if len(engines) > 1 else []
    for eff in effs.values():
        listed = eff.conditions.get("browser.kind")
        if isinstance(listed, list) and len(listed) > 1:
            kinds.extend(k for k in listed if k not in kinds)
    if len(kinds) < 2:
        return
    paths = [
        f"{s.name}: {path}"
        for s in scenarios
        for path in capability_preflight.full_page_locations(s)
    ]
    if paths:
        typer.echo(
            f"a visual assertion with fullPage: true cannot run across browser kinds "
            f"({', '.join(kinds)}): one baseline would differ in size per engine (BE-0536); "
            f"pick one kind with --browser. Affected: {'; '.join(paths)}"
        )
        raise typer.Exit(2)


def _reject_bad_device_groups(
    scenarios: list[Scenario],
    target_effs: Mapping[str, Effective],
    *,
    checkout_root: Path | None,
    rebuild: bool = False,
    built: set[str] | None = None,
    worker: WorkerCapability | None = None,
) -> None:
    """Refuse, before any device work, a device group the config cannot honor (BE-0447).

    The scenario model checks a group's shape; only the config can say whether its members can
    actually share one device and whether the builds it installs exist. Each refusal names its
    cause and exits 2, the way every other multi-target refusal here does.
    """
    problems = [
        f"scenario '{s.name}': {problem}"
        for s in scenarios
        for problem in _device_group_problems(s, target_effs)
    ]
    # Each build once for the whole run, however many scenarios install it: a failing build would
    # otherwise be retried once per scenario.
    built = set() if built is None else built
    members = sorted(
        {
            step.install_app.from_
            for s in scenarios
            for step in _install_steps(s)
            if step.install_app and target_effs[step.install_app.from_].platform != "web"
        }
    )
    for member in members:
        problems += _build_problems(
            target_effs[member],
            member,
            checkout_root=checkout_root,
            label=f"installApp from {member!r}",
            rebuild=rebuild,
            built=built,
            worker=worker,
        )
    # A group's other starting members install at lease time too, so their builds are made and
    # checked here as well; the run's primary already was. One that names no `appPath` is expected
    # on the device already, as for any target (BE-0447).
    starting = sorted(
        {
            name
            for s in scenarios
            for g in s.device_groups
            if len(g) >= 2
            for name in g
            if name != s.target_names[0] and name not in set(s.later_targets)
        }
        - set(members)
    )
    for member in starting:
        if _app_path(target_effs[member]) is not None:
            problems += _build_problems(
                target_effs[member],
                member,
                checkout_root=checkout_root,
                label=f"starting member {member!r}",
                rebuild=rebuild,
                built=built,
                worker=worker,
            )
    if problems:
        typer.echo("device group preflight failed (BE-0447):\n  " + "\n  ".join(problems))
        raise typer.Exit(2)


def _device_group_problems(s: Scenario, effs: Mapping[str, Effective]) -> Iterator[str]:
    later = set(s.later_targets)
    for group in s.device_groups:
        if len(group) < 2:
            continue
        yield from _sharing_problems(s, group, effs)
        starting = [m for m in group if m not in later]
        seen: dict[str, str] = {}
        for member in starting:
            identifier = effs[member].app_identifier
            if identifier is not None and identifier in seen:
                yield (
                    f"starting members {seen[identifier]!r} and {member!r} share the identifier "
                    f"{identifier!r}, so installing both would leave one build on the device — "
                    "start one and install the other with installApp"
                )
            elif identifier is not None:
                seen[identifier] = member
    yield from _retired_primary_problems(s, effs)


def _sharing_problems(
    s: Scenario, group: list[str], effs: Mapping[str, Effective]
) -> Iterator[str]:
    # Members share one device, so they need one platform, one route to the device, and one
    # system locale, which iOS pins Simulator-wide.
    for member in group:
        if effs[member].platform == "web":
            yield f"web target {member!r} has no device to share, so it cannot join a device group"
            return
    first, *rest = group

    def route(eff: Effective) -> tuple[object, ...]:
        config = eff.platform_config
        xcuitest = config.xcuitest if isinstance(config, IosConfig) else None
        return (
            eff.platform,
            # One device answers to one backend: `pool_demand` charges the group to its first
            # member's pool, so a member resolving to another actuator would draw from a pool
            # nothing counted.
            tuple(eff.backend),
            eff.device_provider,
            xcuitest.device_type if xcuitest is not None else None,
        )

    def locale(eff: Effective) -> str:
        return s.preconditions.resolved_locale(eff.locale, eff.platform)

    for member in rest:
        if route(effs[member]) != route(effs[first]):
            yield (
                f"device group [{', '.join(group)}]: {member!r} differs from {first!r} in platform, "
                "backend, or device route (device provider, runsOn.ios.kind), so they "
                "cannot share a device"
            )
        if locale(effs[member]) != locale(effs[first]):
            yield (
                f"device group [{', '.join(group)}]: {member!r} runs under locale {locale(effs[member])!r} but "
                f"{first!r} under {locale(effs[first])!r}, and a shared device has one system locale"
            )


def _app_path(eff: Effective) -> str | None:
    """*eff*'s `appPath`, or None for a target that names none (a web target included)."""
    config = eff.platform_config
    return config.app_path if isinstance(config, IosConfig | AndroidConfig) else None


def _build_command(eff: Effective) -> str | None:
    """The target's `subject.build` command, or None for a target that declares none (or a web one)."""
    config = eff.platform_config
    return config.build if isinstance(config, IosConfig | AndroidConfig) else None


def _build_target(
    eff: Effective,
    name: str,
    *,
    checkout_root: Path | None,
    rebuild: bool,
    built: set[str],
    worker: WorkerCapability | None = None,
) -> None:
    """Build *name*'s app when it is missing, or always under *rebuild* — once per run.

    The command runs where its relative parts are rooted: a Git checkout's root (BE-0063), else the
    local config file's own directory, the anchor `rebased` already resolved `subject.path` against.
    A build the run needs must be one *worker* declares it can make (`worker.yaml` `build`), so a
    machine without the platform's toolchain stops with the reason instead of a failing build.

    Raises:
        BuildError: The build was needed and failed, the worker cannot build the target's platform,
            or the worker's command policy does not run it.
    """
    command = _build_command(eff)
    if command is None:
        return
    if eff.device_provider is not None and eff.device_provider.kind != "local":
        # Every provider a worker hands out — `devicefarm-host`, `appium` — gives the device over
        # with the app already installed, so a local build would be installed nowhere; on a Device
        # Farm host the package even leaves `subject.path` out on purpose (BE-0465).
        if rebuild:
            raise BuildError(
                f"--rebuild: target '{name}' takes its device from the "
                f"'{eff.device_provider.kind}' provider, which installs the app itself"
            )
        return
    cwd = checkout_root or eff.base_dir or Path.cwd()
    force = rebuild and name not in built
    app_path = _app_path(eff)
    needed = force or (app_path is not None and not Path(app_path).exists())
    if needed and worker is not None and not worker.can_build(eff.platform):
        raise BuildError(
            f"its {eff.platform} app needs a build, but this worker cannot build {eff.platform} "
            f"apps: its worker.yaml `build` lists {list(worker.buildable)}"
        )
    config = eff.platform_config
    assert isinstance(config, IosConfig | AndroidConfig)  # `command` came from one
    build_app(command, app_path, cwd=cwd, force=force, timeout=config.build_timeout)
    if force:
        built.add(name)


def _build_primary_or_exit(
    eff: Effective,
    name: str,
    *,
    checkout_root: Path | None,
    rebuild: bool,
    built: set[str],
    worker: WorkerCapability | None,
) -> None:
    """Build the run's primary target's app as `_build_target` does, or exit 2 with the reason.

    *built* collects the targets a forced build covered, so a device-group member that is also the
    primary is not built twice in one run.

    Raises:
        typer.Exit: `--rebuild` on a target with no `subject.build`, or a needed build that failed
            or that this worker cannot make (exit code 2).
    """
    if rebuild and _build_command(eff) is None:
        # A forced build of nothing would read as a rebuild the run never made.
        typer.echo(f"--rebuild needs target '{name}' to declare subject.build")
        raise typer.Exit(2)
    try:
        _build_target(
            eff, name, checkout_root=checkout_root, rebuild=rebuild, built=built, worker=worker
        )
    except BuildError as e:
        typer.echo(f"target '{name}': {e}")
        raise typer.Exit(2) from None


def _build_targets_or_exit(
    target_effs: Mapping[str, Effective],
    primary: str,
    *,
    checkout_root: Path | None,
    rebuild: bool,
    built: set[str],
    worker: WorkerCapability | None,
) -> None:
    """Build the app of every target the run drives: the primary first, then the others by name.

    Each declared target installs its own `subject.path` on its device, so a flat multi-target
    scenario's second target needs its build as much as the primary does. `--rebuild` requires a
    `subject.build` of the primary alone; another target without one keeps its existing app.

    Raises:
        typer.Exit: A build the run needs failed or cannot run here (exit code 2).
    """
    _build_primary_or_exit(
        target_effs[primary],
        primary,
        checkout_root=checkout_root,
        rebuild=rebuild,
        built=built,
        worker=worker,
    )
    for name in sorted(set(target_effs) - {primary}):
        try:
            _build_target(
                target_effs[name],
                name,
                checkout_root=checkout_root,
                rebuild=rebuild,
                built=built,
                worker=worker,
            )
        except BuildError as e:
            typer.echo(f"target '{name}': {e}")
            raise typer.Exit(2) from None


def _build_problems(
    eff: Effective,
    name: str,
    *,
    checkout_root: Path | None,
    label: str,
    rebuild: bool,
    built: set[str],
    worker: WorkerCapability | None = None,
) -> Iterator[str]:
    # The scenario names a target, never a path, so the build a member puts on the device is that
    # target's `appPath`, built where the run already builds the primary's.
    app_path = _app_path(eff)
    if app_path is None:
        yield f"{label}: that target defines no appPath to install"
        return
    try:
        _build_target(
            eff, name, checkout_root=checkout_root, rebuild=rebuild, built=built, worker=worker
        )
    except BuildError as e:
        yield f"{label}: {e}"
        return
    if not Path(app_path).exists():
        yield f"{label}: its appPath {app_path!r} does not exist"


def _retired_primary_problems(s: Scenario, effs: Mapping[str, Effective]) -> Iterator[str]:
    # Retirement follows the identifier, which only the config holds, so the scenario model left
    # this to run time; walked here in step order, it is refused before any device is leased.
    installed = {m for m in s.target_names if m not in set(s.later_targets)}
    retired: set[str] = set()
    # `setup` runs ahead of `steps`, so an install there retires a member just the same. A
    # conditional block is still undecided here (BE-0513), so its steps count as if it ran.
    setup = [inner for step in s.setup for inner in (step.steps if step.when else [step]) or []]
    for step in [*setup, *s.steps]:
        if step.install_app is not None:
            member = step.install_app.from_
            identifier = effs[member].app_identifier
            group = next(g for g in s.device_groups if member in g)
            retired |= (
                set()
                if identifier is None
                else {
                    m
                    for m in group
                    if m != member and m in installed and effs[m].app_identifier == identifier
                }
            )
            installed.add(member)
        elif step.set_primary_target is not None and step.set_primary_target.target in retired:
            yield (
                f"setPrimaryTarget {step.set_primary_target.target!r}: an earlier installApp "
                "retired that member, so name the member that installed its replacement"
            )


def _install_steps(s: Scenario) -> Iterator[Step]:
    """Every `installApp` step *s* holds, nested ones included."""

    def walk(steps: list[Step]) -> Iterator[Step]:
        # A `web:` / `app:` block or a `parallel` step cannot hold one, and expansion has removed
        # every `group`. A bare `steps` list is a conditional setup block, still undecided before
        # the run (BE-0513), so this walk keeps it.
        for _, step in iter_steps(steps, skip={"context", "parallel", "group"}):
            if step.install_app is not None:
                yield step

    yield from walk(s.steps)
    yield from walk(s.setup)
    for rule in s.cleanup:
        yield from walk(rule.steps)
    for entry in s.screens:
        yield from walk(entry.steps)


def _reject_bad_target_config_hooks(
    target_effs: Mapping[str, Effective], scenarios: list[Scenario], primary: str
) -> None:
    """Fail fast, with a clean CLI message, on a `target` mismatch folded in from config (BE-0428).

    `with_lifecycle_phases` re-validates its own folded result already — but only `run_all` calls
    it, deep inside a path this command's own `try` doesn't catch (its `finally` only releases the
    device lease). A `targets.<name>.hooks.setup`/`cleanup` hook step carrying a `target` that disagrees
    with the scenario it folds into would otherwise reach the operator as a raw traceback instead
    of the clean exit 2 every other scenario-loading error gets. Calling it here again, and
    discarding the result, is redundant with `run_all`'s own call on the same inputs — cheap, and
    it means passing this check guarantees `run_all` will too.
    """
    try:
        # Every conditional block counts as kept (BE-0513): the routes are not known yet, and a
        # superset of the steps any run could fold in keeps the guarantee below.
        with_lifecycle_phases(
            target_effs[primary],
            scenarios,
            target_effs,
            conditions=ConditionContext.every_block(),
        )
    except ValueError as e:
        typer.echo(f"config-level before/after hook: {e}")
        raise typer.Exit(2) from None


def _reject_unknown_hook_tokens(
    target_effs: Mapping[str, Effective], scenarios: list[Scenario], primary: str
) -> None:
    """Fail fast on a `${hooks.<name>.<key>}` token that can never resolve, then scope the rest.

    Checked when the run loads, before any device work: a token naming no `beforeRun` or
    `beforeScenario` entry of a target the scenario drives would otherwise fail halfway through the
    suite, and so would one naming a `beforeScenario` entry the scenario skips through
    `preconditions.inheritSetup: false`. Whether each *key* was written can only be known once the
    command has run, which the run loop checks per scenario. A hook name two visible entries share
    fails the same way (BE-0501).
    """
    from bajutsu.common.runner.scenario_hooks import scenario_hook_error, scope_hook_tokens

    for s in scenarios:
        if (why := scenario_hook_error(s, target_effs, primary)) is not None:
            typer.echo(f"scenario {s.name!r}: {why}")
            raise typer.Exit(2)
        # Checked above on a copy, so this cannot fail: a token reading a target's hooks component
        # now names that target's scope, under which the run stores its values (BE-0512).
        scope_hook_tokens(s, target_effs, primary)


def _reject_unmatchable_conditions(
    scenarios: list[Scenario],
    target_effs: Mapping[str, Effective],
    primary: str,
    engines: list[str],
    *,
    engine_flag: bool,
) -> None:
    """Refuse, before any device work, a condition no device of the run can be matched against.

    A physical iPhone and a target an `appium` grid serves have no pool to read, and the members of
    a device group must agree on their conditions (`condition_problems`). A `--browsers` engine list
    beside any remaining condition is refused too: engines number their versions differently, so
    the pair a target cannot write at load is not formed at run time either (BE-0452).

    Raises:
        typer.Exit: Any scenario has such a condition (exit code 2).
    """
    problems = condition_problems(scenarios, target_effs, primary, engine_flag=engine_flag)
    if len(engines) > 1:
        lanes = {n: TargetLanes(n, e, "", ()) for n, e in target_effs.items()}
        if any_conditions(scenarios, lanes, primary, engine_flag=True):
            problems.append(
                "--browsers forms an engine list, which cannot be combined with a runsOn condition "
                "such as browser.version: each engine numbers its versions differently"
            )
    if problems:
        for problem in problems:
            typer.echo(problem)
        raise typer.Exit(2)


def _web_backends(setups: Mapping[str, _TargetSetup]) -> list[str]:
    """The backend list of the run's web target, which provisions an engine before it launches."""
    return next((s.backends for s in setups.values() if s.actuator == "playwright"), ["web"])


def _plan_device_runs(
    scenarios: list[Scenario],
    setups: Mapping[str, _TargetSetup],
    primary: str,
    *,
    engine_flag: bool,
    skip: Mapping[int, str],
    step_gate: StepGate | None,
    read_facts: Callable[[TargetLanes], list[device_facts.DeviceFacts]] = read_pool_facts,
    read_browser: Callable[[str], device_facts.DeviceFacts] | None = None,
    allow: Mapping[str, Collection[str]] | None = None,
) -> DeviceMatrix | None:
    """The runs the scenarios' `runsOn` conditions form, or None when no scenario declares one.

    None keeps today's single-engine and `--browsers` paths unchanged for a run without conditions.

    Raises:
        typer.Exit: A pool's devices could not be read, or `--step` meets more than one run
            (exit code 2).
    """
    lanes = {
        name: TargetLanes(name, setup.eff, setup.actuator, tuple(setup.udids))
        for name, setup in setups.items()
    }
    runnable = [s for i, s in enumerate(scenarios) if i not in skip]
    if not any_conditions(runnable, lanes, primary, engine_flag=engine_flag):
        return None
    # A target's config-level setup / cleanup hooks fold into each scenario only later, in `run_all`,
    # but their steps need capabilities too: a `kind: any` target must choose its kind with them in
    # view. Every conditional block counts as kept, a superset that keeps the choice safe (BE-0518).
    folded = with_lifecycle_phases(
        setups[primary].eff,
        scenarios,
        {name: setup.eff for name, setup in setups.items()},
        skip=skip,
        conditions=ConditionContext.every_block(),
    )
    try:
        matrix = plan_device_matrix(
            folded,
            lanes,
            primary,
            engine_flag=engine_flag,
            read_facts=read_facts,
            read_browser=read_browser or installed_browser(_web_backends(setups)),
            skip=skip,
            allow=allow,
        )
    except device_errors.DeviceError as e:
        typer.echo(str(e))
        raise typer.Exit(2) from None
    if step_gate is not None and len(matrix.records) > 1:
        typer.echo(
            "--step needs exactly one run, but the scenario's runsOn conditions form several"
        )
        raise typer.Exit(2)
    return matrix


def _filter_scenarios(
    scenarios: list[Scenario],
    tag: str,
    exclude: str,
    erase: bool | None,
    ios_tipkit_handling: bool | None = None,
    target_ios_tipkit_handling: bool = False,
    check: Callable[[list[Scenario]], None] | None = None,
    check_all: Callable[[list[Scenario], list[Scenario]], None] | None = None,
    allow_empty: bool = False,
) -> list[Scenario]:
    """Apply `--tag`/`--exclude` selection and apply `--erase` / `--no-erase` to each scenario.

    *check_all* sees every scenario and the selected ones, for a defect in the files themselves.
    Selection runs over the combined set; an empty result, filtered or not, is a usage error (exit 2). *check* then
    sees the selected scenarios as written, before any run default is filled in, so a field the
    scenario never wrote cannot trip it (BE-0452). The flag moves `preconditions.subject.reinstall` along
    its ladder (BE-0473): `--erase` makes it `erase`, and `--no-erase` lowers the scenario's own
    `erase` to `clean`. A target's own `erase` is lowered on its `Effective` instead
    (`_with_erase_flag`), since each target a scenario drives merges its own `subject.reinstall`.
    The scenario's `tipKit` interrupt entry resolves by the same precedence — the flag, then the
    scenario's own entry, then the target's `dismiss` — and is written only when it ends on or the
    flag names it, so a scenario that drives no iOS target never gains the iOS-only entry.
    """
    everything = scenarios
    include = [t.strip() for t in tag.split(",") if t.strip()]
    excluded = [t.strip() for t in exclude.split(",") if t.strip()]
    if include or excluded:
        scenarios = select_scenarios(scenarios, include, excluded)
    if not scenarios and not allow_empty:
        filtered = include or excluded
        typer.echo("no scenarios match --tag/--exclude" if filtered else "no scenarios to run")
        raise typer.Exit(2)
    if check_all is not None:
        check_all(everything, scenarios)
    if check is not None:
        check(scenarios)
    for s in scenarios:
        subject = s.preconditions.subject
        if erase:
            subject.reinstall = "erase"
        elif erase is False and subject.reinstall == "erase":
            subject.reinstall = "clean"
        if ios_tipkit_handling is not None:
            _set_tip_kit(s, "dismiss" if ios_tipkit_handling else "leave")
        elif tip_kit_entry(s.interrupts) is None and target_ios_tipkit_handling:
            _set_tip_kit(s, "dismiss")
    return scenarios


def _set_tip_kit(s: Scenario, value: str) -> None:
    """Make *value* the scenario's one `tipKit` entry, replacing any it wrote."""
    others = [e for e in s.interrupts if not isinstance(e, TipKitInterrupt)]
    s.interrupts = [*others, TipKitInterrupt.model_validate({"tipKit": value})]


def _check_preconditions_or_exit(
    loaded: LoadedConfig,
    scenarios: list[Scenario],
    target_name: str,
    eff: Effective,
    *,
    erase: bool | None,
) -> None:
    """Refuse a scenario whose preconditions no driven target can honor, before any device work.

    Each scenario is checked against every target it drives: its declared `targets`, else the run's
    own (`_precondition_checks`; `_refuse_bad_preconditions` says what is checked).

    Raises:
        typer.Exit: Any scenario has a problem (exit code 2).
    """
    _refuse_bad_preconditions(
        _precondition_checks(loaded, scenarios, target_name, eff), erase=erase
    )


def _select_actuator(
    backend: str, eff: Effective, engines: list[str], worker: WorkerCapability | None = None
) -> tuple[str, list[str]]:
    """Select the actuator for the requested backends, provisioning any web runtime, then validate.

    Validates the backend before touching the Simulator CLIs, so an unknown/unavailable actuator
    exits cleanly (2) rather than crashing on a missing `xcrun`/`simctl` — mirroring `doctor`.
    Auto-installs Playwright and each requested engine for a web run (idempotent). A multi-engine
    `--browsers` matrix on a non-web actuator is a user error caught up front. Returns the resolved
    actuator and the ordered backend list.
    """
    actuator, backends = _select_actuator_or_exit(backend, eff, engines, worker)
    # --browsers is a web-only axis: a multi-engine matrix on a non-web actuator is a user error,
    # caught up front rather than after building an iOS pool that ignores the engine list.
    if len(engines) > 1 and actuator != "playwright":
        typer.echo(f"--browsers is web-only; backend '{actuator}' has a single engine")
        raise typer.Exit(2)
    return actuator, backends


def _resolve_rules(rules: list[SystemAlertRule], locale: str) -> list[ResolvedAlertRule]:
    """Each rule's prompt resolved to one entry per rendering it has under `locale`.

    A prompt renders as more than one shape when the operating system varies its buttons by context
    or by version, so one scenario rule can resolve to several matchable rules (BE-0406). Each
    carries its prompt's `AlertSurfaces` record, which is what decides later whether the in-tree
    paths may arm on it and whether it may be pushed to the interruption monitor.

    Raises:
        UncoveredSystemAlertLocale: a rule names a prompt the label table has no entry for under
            `locale`'s language — the same fail-loudly choice `handleSystemAlert`'s own
            `prompt`/`choice` resolution makes, rather than guessing at a label. Re-raised naming
            *this* surface, since the lookup's own message is phrased for that step.
    """
    resolved: list[ResolvedAlertRule] = []
    for rule in rules:
        try:
            shapes = system_alert_shapes(rule.prompt, rule.choice, locale)
        except UncoveredSystemAlertLocale as exc:
            # The lookup's message names `handleSystemAlert` and offers its `sel.label` remedy —
            # neither of which a scenario reaching here need have written. Re-scope it to the guard
            # and to the two remedies that remain for it, so a loud failure names the surface that
            # actually failed.
            covered = ", ".join(covered_languages(rule.prompt))
            raise UncoveredSystemAlertLocale(
                f"interrupts systemAlert: {rule.prompt} has no known button labels for "
                f"locale {locale!r}; covered: {covered}. Answer that prompt with a "
                "handleSystemAlert step instead, which falls back to the button's position "
                "(BE-0445), add the language to bajutsu/common/scenario/system_alerts/_functions.py, or pin a "
                "locale the table covers"
            ) from exc
        surfaces = alert_surfaces(rule.prompt)
        resolved.extend(
            ResolvedAlertRule(
                identifying_labels=shape.identifying_labels,
                tap_label=shape.tap_label,
                excluded_labels=shape.excluded_labels,
                native=surfaces["native"],
                in_tree=surfaces["in_tree"],
            )
            for shape in shapes
        )
    return resolved


def _check_flag_poll_interval(poll_interval: float | None) -> None:
    """Refuse a non-positive `--alert-poll-interval`, as a CLI error rather than a traceback.

    Raises:
        typer.Exit: The value is zero or negative.
    """
    if poll_interval is not None and poll_interval <= 0:
        typer.echo("invalid --alert-poll-interval: it must be positive")
        raise typer.Exit(2)


def _warn_target_rules_reach(
    s: Scenario,
    scenario_entries: list[SystemAlertInterrupt],
    target_entries: list[SystemAlertInterrupt],
) -> None:
    """Notice each target entry that will answer a prompt inside a scenario answering for itself.

    Composition restores a case BE-0382 removed on purpose. The behavior is correct under the
    specificity ladder — a scenario's entry replaces the target's for its own prompt, and the
    target's answer every other — but BE-0382's objection was that it is *silent*: a project-wide
    edit changes a scenario that already declares for itself. The notice keeps the composition and
    removes the silence. Only a prompt the scenario does not already name is reported, and a target
    entry that leaves its prompt answers nothing, so it is not reported either.

    Keyed on the scenario *and* the prompt, not the prompt alone: `warn_once` dedupes for the whole
    process, so a prompt-only code would warn for the first affected scenario of a run and pass over
    the rest in the very silence this removes.
    """
    if not target_entries or not scenario_entries:
        return
    named = {e.system_alert for e in scenario_entries}
    for entry in target_entries:
        if entry.system_alert in named or entry.choice == "leave":
            continue
        warn_once(
            f"interrupts.targetSystemAlert.{s.name}.{entry.system_alert}",
            f"scenario {s.name!r} declares its own systemAlert entries, and the target config's "
            f"entry for the {entry.system_alert} prompt still answers it ({entry.choice}); "
            "write the scenario's own entry for that prompt (`choice: leave` to answer nothing) "
            "to override it.",
        )


def _merged_system_alerts(
    scenario_entries: list[SystemAlertInterrupt], target_entries: list[SystemAlertInterrupt]
) -> list[SystemAlertInterrupt]:
    """The `systemAlert` entries in effect: the scenario's per prompt, then the target's (BE-0473).

    A scenario entry replaces the target's `choice` for the same prompt and inherits an omitted
    `frozenScreenTimeout` from it, since that value describes the app rather than the scenario. The
    scenario's entries come first: matching returns on the first rule whose prompt it identifies, and
    `_widest_first` keeps that order for two layers' copies of one shape.
    """
    by_prompt = {e.system_alert: e for e in target_entries}
    merged: list[SystemAlertInterrupt] = []
    for entry in scenario_entries:
        target = by_prompt.pop(entry.system_alert, None)
        inherit = entry.frozen_screen_timeout is None and target is not None
        merged.append(
            entry.model_copy(update={"frozen_screen_timeout": target.frozen_screen_timeout})
            if inherit and target is not None
            else entry
        )
    return [*merged, *by_prompt.values()]


def _layer_poll_interval(entries: list[SystemAlertInterrupt]) -> float | None:
    """One layer's `pollInterval`: the smallest its entries set, or None when none sets one.

    A shorter interval satisfies every entry that asked for a longer one, so the smallest never
    weakens another entry's request (BE-0473).
    """
    return min((e.poll_interval for e in entries if e.poll_interval is not None), default=None)


def _frozen_screen_timeout(answered: list[SystemAlertInterrupt]) -> float:
    """The guard-wide frozen-screen bound from the entries that answer a prompt.

    The guard has one bound, so the most tolerant entry wins: the largest value, and 0 (the stop
    turned off) over any value. A stricter bound would stop the wait on the screen another entry's
    app was declared to hold that long.
    """
    values = [e.frozen_screen_timeout for e in answered if e.frozen_screen_timeout is not None]
    if not values:
        return DEFAULT_FROZEN_SCREEN_TIMEOUT
    return 0.0 if 0 in values else max(values)


def _alert_guard_factory(
    eff: Effective, *, enabled: bool | None, flag_poll_interval: float | None
) -> AlertGuardFor | None:
    """Build a per-scenario alert-guard factory, or None when `--no-system-alert-handling` is passed.

    Each scenario gets its own `AlertGuardConfig`, which since BE-0402 is deterministic throughout:
    the native path (BE-0315, reusing BE-0316's `handle_system_alert`) and the in-tree dismiss, and
    nothing else. `run` reaches no model here under any flag, so no AI credential is consulted and
    none is needed.

    The guard is on unless the flag turns it off. Its answers come from the `systemAlert` entries of
    the scenario's `interrupts` layered over the target's `hooks.interrupts` (BE-0473,
    `_merged_system_alerts`); an entry whose `choice` is `leave` answers nothing. `pollInterval`
    resolves layer by layer, the scenario, then *flag_poll_interval*, then the target, and within a
    layer takes the smallest value (`_layer_poll_interval`).

    Raises:
        typer.Exit: *flag_poll_interval* is not positive.
    """
    _check_flag_poll_interval(flag_poll_interval)
    if enabled is False:
        return None
    target_entries = eff.run_defaults.system_alerts

    def _guard_for(s: Scenario) -> AlertGuardConfig | None:
        scenario_entries = system_alert_entries(s.interrupts)
        poll_interval = next(
            (
                v
                for v in (
                    _layer_poll_interval(scenario_entries),
                    flag_poll_interval,
                    _layer_poll_interval(target_entries),
                )
                if v is not None
            ),
            DEFAULT_ALERT_POLL_INTERVAL,
        )
        # The notice reads the scenario's own entries, not the merge below: that carries the
        # target's *own* entries, which would make a scenario that declares nothing look like one
        # answering for itself.
        _warn_target_rules_reach(s, scenario_entries, target_entries)
        answered = [
            e
            for e in _merged_system_alerts(scenario_entries, target_entries)
            if e.choice != "leave"
        ]
        # Resolved against this scenario's own locale — the same value the run pins the Simulator's
        # system language to — so a rule's labels are the ones actually on screen; an uncovered
        # language raises here, before this scenario's device work (caught by the runner as a
        # scenario failure).
        locale = s.preconditions.resolved_locale(eff.locale, eff.platform)
        rules = _resolve_rules(
            [
                SystemAlertRule(prompt=e.system_alert, choice=e.choice)
                for e in answered
                if e.choice != "leave"
            ],
            locale,
        )
        return AlertGuardConfig(
            rules=rules,
            poll_interval=poll_interval,
            frozen_screen_timeout=_frozen_screen_timeout(answered),
        )

    return _guard_for


def _resolve_network(network: bool | None, target_network: bool) -> bool:
    """Resolve network collection: `--network/--no-network` > `evidence.collectNetwork` > on."""
    return network if network is not None else target_network


def _reject_network_reads_without_collection(
    scenarios: list[Scenario],
    target_effs: Mapping[str, Effective],
    primary: str,
    *,
    conditions: ConditionContext,
    skip: Collection[int],
) -> None:
    """Exit 2 when a scenario reads the network on a run that collects none.

    Judged on what will execute: each target's `hooks.setup` / `hooks.cleanup` folded in and its
    `hooks.interrupts` added.

    Raises:
        typer.Exit: Any scenario that will run reads the network (exit code 2).
    """
    folded = with_lifecycle_phases(
        target_effs[primary], scenarios, target_effs, skip=skip, conditions=conditions
    )
    problems: list[str] = []
    for i, s in enumerate(folded):
        if i in skip:
            continue
        app_wide = [
            entry
            for name in driven_targets(s, primary)
            for entry in target_effs[name].run_defaults.interrupts
        ]
        one = s.model_copy(update={"interrupts": [*s.interrupts, *app_wide]})
        if paths := capability_preflight.network_read_locations(one):
            problems.append(f"  {s.name}: {', '.join(paths)}")
    if not problems:
        return
    typer.echo(
        "network collection is off, so these checks would read no traffic:\n"
        + "\n".join(problems)
        + "\nEnable it: drop --no-network (or pass --network), or remove "
        f"`targets.{primary}.evidence.collectNetwork: false`."
    )
    raise typer.Exit(2)


def _apply_mocks(scenarios: list[Scenario], network: bool) -> None:
    """Bake each scenario's mocks into its launch env so BajutsuKit stubs matching requests.

    Mocks ride the network channel (so the network is deterministic, and still observed) — a no-op
    under `--no-network`. They're per-scenario and device-independent; the per-device collector url
    is injected by the pool at lease time.
    """
    if not network:
        return
    for s in scenarios:
        if s.mocks:
            s.preconditions.subject.launch.env.setdefault("BAJUTSU_MOCKS", dump_mocks(s.mocks))


def _walk_visual_steps(steps: list[Step]) -> Iterator[Step]:
    """Every step reachable at runtime that a step-level `visual` assertion could sit in.

    Recurses into `if` / `forEach` / `app` — `app:` blocks run inner steps on the native driver, the
    same one a step-level `visual` capture reads. `web:` blocks are deliberately excluded: a `web:`
    step's active driver is a `WebContextDriver`, whose `screenshot` always raises
    `UnsupportedAction`, so a `visual` assertion nested there fails loudly rather than needing the
    marker channel this function decides.
    """
    for step in steps:
        yield step
        for container, body in step_bodies(step, skip={"parallel", "group"}):
            if not container.dom:
                yield from _walk_visual_steps(body)


def _visual_asserting_scenarios(scenarios: list[Scenario]) -> set[int]:
    """`id()`s of the scenarios whose verdict reads a screenshot, from `expect` or from any step.

    Keyed by object identity, not `.name`: nothing enforces unique scenario names across a
    multi-file run (`_load_scenarios` just concatenates each file's own scenarios), and a
    name-keyed set would conflate two same-named scenarios that need different answers below.

    Walks every lifecycle phase (`setup`, `steps`, each `cleanup` rule), every `interrupts` entry's
    own recovery `steps`, and the full step tree within each — not only the scenario's own top-level
    `steps` — since a step-level `visual` assertion can sit anywhere in that tree. An interrupt's
    recovery steps run through the same `exec_steps` machinery as any other step (`_run_recovery`),
    so a `visual` assertion there takes a real step-level capture exactly like one in `steps` does.
    """
    visual = set()
    for s in scenarios:
        all_steps = [
            *s.setup,
            *s.steps,
            *(step for rule in s.cleanup for step in rule.steps),
            *(step for entry in s.screens for step in entry.steps),
        ]
        step_assertions = [a for step in _walk_visual_steps(all_steps) for a in step.assert_ or []]
        if any(a.visual is not None for a in [*s.expect, *step_assertions]):
            visual.add(id(s))
    return visual


def _apply_touch_markers(
    scenarios: list[Scenario],
    enabled: bool,
    *,
    channel_available: Callable[[Scenario], bool],
    target_launch_env: Mapping[str, str] | None = None,
) -> None:
    """Ask BajutsuKit to draw a marker at each touch the app receives, via the launch env.

    Off unless asked for: the marker is drawn inside the app under test, so it belongs to a run
    someone is investigating rather than to every run. A scenario that already sets the variable
    keeps its own value, like the mocks above.

    A scenario whose verdict compares a screenshot additionally needs the in-app control channel
    (BE-0365), which the run loop uses to hide the markers for exactly that capture and restore
    them after. The markers persist until the next gesture by design, so the image a `visual`
    assertion reads would otherwise carry a circle and a trail its baseline does not; masking
    cannot rescue that, since the marker follows the gesture instead of occupying a fixed region.

    `channel_available` is the caller's own answer to whether a *given scenario* can carry the
    channel — the `xcuitest` actuator (a real Simulator process) with network collection on, since
    the channel rides the network collector and the app-side poll loop BajutsuKit runs only there,
    never under `fake` (nothing polls its collector) or a backend with no such collector at all. It
    takes a scenario rather than a run-level bool because the actuator itself is chosen per scenario
    once the resolved backends hold more than one candidate (BE-0240, `select_actuator_for_scenario`):
    a run-level answer would arm the channel on a scenario that escalated to a backend whose
    collector deliberately carries none, failing it on a wait no app there will ever answer. The
    caller's own answer has to stay run-aware as well as per-scenario, since the collectors
    themselves are provisioned from the run-level actuator — see `_channel_available_for`.
    Where the channel cannot be carried, this reverts to the pre-BE-0365 behavior instead: that
    scenario's markers stay off, at the same per-scenario granularity
    (`docs/guides/evidence.md` — a relaunched process is unaffected by another
    scenario's own launch env either way).

    Where these partitions read a launch env they read `target_launch_env` merged with the
    scenario's own, the same merge `_hides_touch_markers` performs and the same order the launch
    itself merges them in — so a target that pins the marker key for every scenario is decided for
    here exactly as the app that launches sees it, not as if every scenario had pinned nothing.
    `target_launch_env` is the target's own `subject.launch.env` (`Effective.launch_env`); a caller that
    omits it sees only each scenario's own launch env, as before.

    Every internal decision here is keyed by scenario object identity, never by `.name`: nothing
    enforces unique scenario names across a multi-file run, and a name-keyed lookup would let two
    same-named scenarios that resolve to different actuators share one verdict on whether either
    can carry the channel — arming it on one that structurally cannot.

    Every outcome says so on stderr, since all six are silent in the evidence otherwise: where
    the channel is available, one of its two gates is a build setting bajutsu cannot see from
    here, so this says what an app that answers nothing will fail with; where it is unavailable or
    declined, the markers an investigator asked for simply do not appear — unless the merged env
    already pins `BAJUTSU_TOUCH_MARKERS` to `"1"` (the scenario's own pin, which `setdefault` never
    overrides, or its target's, which the write loop below skips outright since there is nothing
    of the scenario's own for `setdefault` to leave alone). That one keeps drawing markers nothing
    here can hide, *unless* the merged env also pins `BAJUTSU_CONTROL_CHANNEL` to `"1"` on a run
    that cannot carry it — the run loop reads both keys off that same merged env with no memory of
    this function's own prediction, so that combination fails the scenario loudly instead. The
    sixth is the mirror of that one: a scenario with no `visual` verdict whose merged env pins
    `BAJUTSU_CONTROL_CHANNEL` to `"1"` *and leaves the marker key unset* gets none from here, since
    writing it is what would complete the pair and hand that same failure to a scenario this
    function was never deciding for. One whose merged env already pins both keys is outside this
    guard — the pair already exists, nothing here made it, and there is no note.
    """
    if not enabled:
        return
    target_env = target_launch_env or {}

    def _env(s: Scenario) -> Mapping[str, str]:
        # Same merge and order the launch itself performs, so a target-level pin reads here
        # exactly as the app that launches sees it, not as a scenario that pinned nothing.
        return {**target_env, **s.preconditions.subject.launch.env}

    visual_scenarios = _visual_asserting_scenarios(scenarios)
    # A scenario (or its target) that pinned the marker value to "0" draws no markers at all, so it
    # needs neither the channel nor the note below — arming either for it would start the app-side
    # poll timer for a scenario that opted out of the very thing the channel exists to correct
    # (golden_xcuitest.yaml pins this on the scenario itself). This is also what the write loop at
    # the bottom skips: `setdefault` is a no-op once the scenario's own dict already carries "0",
    # but a target-only "0" leaves that dict empty, so the loop has to check the merged value
    # itself rather than lean on `setdefault`'s own idempotence.
    merged_off = {id(s) for s in scenarios if _env(s).get("BAJUTSU_TOUCH_MARKERS", "1") != "1"}
    # Every partition below is keyed by `id(scenario)`, for the same reason
    # `_visual_asserting_scenarios` is: two scenarios can share a `.name` across a multi-file run.
    wants_markers = [s for s in scenarios if id(s) in visual_scenarios and id(s) not in merged_off]
    wants_marker_ids = {id(s) for s in wants_markers}
    # A scenario (or its target) can decline the channel the same way, by pinning
    # BAJUTSU_CONTROL_CHANNEL to anything but "1". Drawing markers with no channel to hide them
    # would fail its `visual` comparison silently and for a reason that has nothing to do with the
    # app — the one failure mode this channel exists to rule out — so a decline here falls back the
    # same way an unavailable channel does: no markers at all, announced below, rather than markers
    # arming a channel bajutsu was told not to use.
    declines_channel = {
        id(s) for s in wants_markers if _env(s).get("BAJUTSU_CONTROL_CHANNEL", "1") != "1"
    }
    needs_channel = [s for s in wants_markers if id(s) not in declines_channel]
    armed = {id(s) for s in needs_channel if channel_available(s)}
    # Both partitions can be non-empty in one run: availability follows the actuator each scenario
    # resolved to, so a target whose platform resolves to more than one actuator can arm one scenario and skip
    # the next.
    channel_less = {id(s) for s in needs_channel if id(s) not in armed}
    # `setdefault` below never overrides a key a scenario already set, so a scenario (or target)
    # that pinned `BAJUTSU_TOUCH_MARKERS: "1"` keeps drawing markers regardless of what this
    # function decides. What that actually leads to still depends on `BAJUTSU_CONTROL_CHANNEL`,
    # which `_hides_touch_markers` (`orchestrator/loop.py`) reads from the same merged env, with no
    # memory of this function's own prediction:
    #   - pinned `"1"` and declined (`declines_channel`), or pinned `"1"` with the channel unset
    #     and unavailable (`channel_less`): the channel is never invoked (one of its two keys is
    #     not `"1"` at launch), so the markers just go unhidden — no failure.
    #   - pinned `"1"` *and* `BAJUTSU_CONTROL_CHANNEL` also pinned `"1"`, landing in
    #     `channel_less`: both keys read `"1"` at launch, so the run loop invokes the channel
    #     anyway, and `apply_capability` fails the scenario loudly against a collector that
    #     structurally cannot answer — this function's own "can't carry it" verdict never reaches
    #     the launch env to stop it.
    touch_pinned_on = {id(s) for s in wants_markers if _env(s).get("BAJUTSU_TOUCH_MARKERS") == "1"}
    channel_pinned_on = {
        id(s) for s in wants_markers if _env(s).get("BAJUTSU_CONTROL_CHANNEL") == "1"
    }
    channel_less_will_fail = channel_less & touch_pinned_on & channel_pinned_on
    # A scenario with no `visual` verdict is in none of the partitions above, so the loop below would
    # `setdefault` its marker key like any other. That is wrong for one of them: a scenario whose
    # merged env already pins `BAJUTSU_CONTROL_CHANNEL` to `"1"` (on the scenario itself or its
    # target) already carries half the pair `_hides_touch_markers` reads, and that predicate reads
    # the merged launch env alone — it never consults `visual`. Writing the marker key would
    # complete that pair and make the run loop invoke the channel on a scenario that asked for
    # neither, failing it against a collector that may carry none. Nothing here can take that pin
    # back, so the markers stay off instead, announced below.
    marker_would_arm_unasked = {
        id(s)
        for s in scenarios
        if id(s) not in wants_marker_ids
        and "BAJUTSU_TOUCH_MARKERS" not in _env(s)
        and _env(s).get("BAJUTSU_CONTROL_CHANNEL") == "1"
    }
    pinned_unhidden = (touch_pinned_on & declines_channel) | (
        touch_pinned_on & (channel_less - channel_less_will_fail)
    )
    channel_less_drops = channel_less - channel_less_will_fail - pinned_unhidden
    declines_drops = declines_channel - pinned_unhidden
    if armed:
        typer.echo(
            "note: the scenario(s) whose verdict compares a screenshot need the in-app control "
            "channel, so the markers can be hidden for that one capture; the app must be built "
            "with -DBAJUTSU_ENABLE_CONTROL_CHANNEL or the scenario fails saying so: "
            f"{', '.join(s.name for s in needs_channel if id(s) in armed)}",
            err=True,
        )
    if channel_less_drops:
        typer.echo(
            "note: --touch-markers stays off for the scenario(s) whose verdict compares a "
            "screenshot, since the in-app control channel that would hide the markers for that "
            "one capture is not available here (it needs the xcuitest actuator, resolved per "
            "scenario, with network collection on): "
            f"{', '.join(s.name for s in needs_channel if id(s) in channel_less_drops)}",
            err=True,
        )
    if declines_drops:
        declined_names = sorted(s.name for s in wants_markers if id(s) in declines_drops)
        typer.echo(
            "note: --touch-markers stays off for the scenario(s) whose effective launch "
            "environment already declines BAJUTSU_CONTROL_CHANNEL (a pin on the scenario itself "
            "or its target), since nothing would then hide the markers for the capture their "
            f"`visual` verdict compares: {', '.join(declined_names)}",
            err=True,
        )
    if pinned_unhidden:
        pinned_names = sorted(s.name for s in wants_markers if id(s) in pinned_unhidden)
        typer.echo(
            "note: the scenario(s) whose effective launch environment already pins "
            "BAJUTSU_TOUCH_MARKERS (on the scenario itself or its target) keep drawing markers "
            "even though nothing here can hide them for the capture their `visual` verdict "
            f"compares: {', '.join(pinned_names)}",
            err=True,
        )
    if channel_less_will_fail:
        failing_names = sorted(s.name for s in wants_markers if id(s) in channel_less_will_fail)
        typer.echo(
            "note: the scenario(s) whose effective launch environment already pins both "
            "BAJUTSU_TOUCH_MARKERS and BAJUTSU_CONTROL_CHANNEL (on the scenario itself or its "
            "target) will fail: the run loop reads both keys and tries the channel regardless of "
            f"this run's own actuator, which cannot carry it: {', '.join(failing_names)}",
            err=True,
        )
    if marker_would_arm_unasked:
        unasked_names = sorted(s.name for s in scenarios if id(s) in marker_would_arm_unasked)
        typer.echo(
            "note: --touch-markers stays off for the scenario(s) whose effective launch "
            "environment already pins BAJUTSU_CONTROL_CHANNEL (on the scenario itself or its "
            "target) but have no `visual` verdict to correct, since adding the marker key would "
            "complete the pair the run loop reads and invoke the channel on any such scenario "
            "whose `expect` runs against a baselines directory, which asked for neither: "
            f"{', '.join(unasked_names)}",
            err=True,
        )
    _write_touch_marker_env(
        scenarios,
        # The merged env already pins the marker key to "1": a scenario's own pin makes `setdefault`
        # a no-op, and a target-only pin needs nothing written to the scenario at all.
        pinned_unhidden
        | channel_less_will_fail
        # No channel to hide the markers: no markers, matching the notes above.
        | declines_channel
        | channel_less
        # Setting the marker key here is what would arm the channel: leave it unset.
        | marker_would_arm_unasked
        # The merged env already resolves the marker key to "0" — the scenario's own pin (a
        # `setdefault` would be a no-op anyway) or, since BE-0365 unit 3, a target-level one with
        # nothing of the scenario's own to make `setdefault` a no-op against.
        | merged_off,
        armed=armed,
    )


def _write_touch_marker_env(scenarios: list[Scenario], skip: set[int], *, armed: set[int]) -> None:
    """Default `_apply_touch_markers`' launch-env keys onto every scenario not in *skip*.

    Both sets hold scenario object ids (`id(s)`), for the same reason `_apply_touch_markers` keys
    every partition that way. A scenario in *armed* also gets the control-channel key.
    """
    for s in scenarios:
        if id(s) in skip:
            continue
        s.preconditions.subject.launch.env.setdefault("BAJUTSU_TOUCH_MARKERS", "1")
        if id(s) in armed:
            s.preconditions.subject.launch.env.setdefault("BAJUTSU_CONTROL_CHANNEL", "1")


# One `setMocks` step, the `web:` / `app:` block it sits in (if any), and the target it runs on.
_MockSwap = tuple[Step, str | None, str | None]


def _mock_swaps(
    steps: list[Step], block: str | None = None, target: str | None = None
) -> Iterator[_MockSwap]:
    """Every `setMocks` step under *steps*, with its enclosing block and the target it runs on.

    Recurses into `if` / `forEach` like the run loop does. A `web:` or `app:` block drives a context
    other than the app BajutsuKit runs in — a page's DOM, or a second app — so the block is what
    `_mock_swap_problem` refuses on. *target* is the one a step omitting its own inherits: an
    `interrupts` entry's watched target, or an enclosing `if` / `forEach` step's (BE-0438).
    """
    for step in steps:
        runs_on = step.target or target
        if step.set_mocks is not None:
            yield step, block, runs_on
        for container, body in step_bodies(step, skip={"parallel", "group"}):
            inner = (block or container.name) if container.kind == "context" else block
            yield from _mock_swaps(body, inner, runs_on)


def _scenario_mock_swaps(s: Scenario) -> list[_MockSwap]:
    """`_mock_swaps` over every phase of *s*, `interrupts` recovery steps included."""
    swaps = list(
        _mock_swaps([*s.setup, *s.steps, *(step for rule in s.cleanup for step in rule.steps)])
    )
    for entry in s.screens:
        swaps.extend(_mock_swaps(entry.steps, target=entry.target))
    return swaps


def _mock_swap_problem(s: Scenario, swaps: list[_MockSwap]) -> str | None:
    """Why one of *s*'s `setMocks` steps cannot reach the app it means, or None when all can.

    The channel reaches the scenario's primary app alone — the one launched with the collector and
    the channel key — so a swap inside a `web:` / `app:` block, or running on another of the
    scenario's `targets`, is refused rather than sent somewhere no stub table lives.
    """
    blocks = sorted({block for _, block, _ in swaps if block})
    if blocks:
        return f"setMocks nested in {' / '.join(f'{b}:' for b in blocks)}"
    # The first declared name is the primary: a declared `primaryTarget` is validated to equal it
    # (BE-0436).
    primary = s.target_names[0] if s.target_names else None
    others = sorted({t for _, _, t in swaps if primary and t and t != primary})
    if others:
        return f"setMocks running on a non-primary target ({', '.join(others)})"
    return None


def _arm_mock_swaps(
    scenarios: list[Scenario],
    *,
    channel_available: Callable[[Scenario], bool],
    target_launch_env: Mapping[str, str] | None = None,
) -> None:
    """Arm the in-app control channel for every scenario holding a `setMocks` step (BE-0365 unit 4).

    The step replaces the app's stub table over the channel, so the app has to be launched with
    `BAJUTSU_CONTROL_CHANNEL=1` — defaulted here like every other key bajutsu writes, never
    overriding one the scenario set. The channel reaches the scenario's primary app alone, so a swap
    placed anywhere else is refused too (`_mock_swap_problem`). A scenario that cannot carry the channel is refused before any
    device is touched rather than left to fail mid-journey: `channel_available` says no for the web
    backend (whose collector carries no channel), for `adb` / `fake` (nothing polls theirs), and
    under `--no-network`; a scenario or target that pinned the key to anything but `"1"` has
    declined the channel its own step needs. Runs after `_apply_touch_markers`, so that function's
    partitions still see only the keys the author pinned.

    Raises:
        typer.Exit: With code 2, naming each scenario that uses `setMocks` where the channel cannot
            reach the app.
    """
    target_env = target_launch_env or {}
    # Kept apart so each refusal names its own cause: a misplaced step on a run that could carry the
    # channel must not send its author to check the backend or the build flags.
    misplaced: list[str] = []
    refused: list[str] = []
    marker_pair: list[str] = []
    visual = _visual_asserting_scenarios(scenarios)
    for s in scenarios:
        swaps = _scenario_mock_swaps(s)
        if not swaps:
            continue
        if problem := _mock_swap_problem(s, swaps):
            misplaced.append(f"{s.name} ({problem})")
            continue
        pinned = {**target_env, **s.preconditions.subject.launch.env}.get(
            "BAJUTSU_CONTROL_CHANNEL", "1"
        )
        if pinned != "1":
            refused.append(f"{s.name} (BAJUTSU_CONTROL_CHANNEL is pinned to {pinned!r})")
        elif not channel_available(s):
            refused.append(s.name)
        else:
            s.preconditions.subject.launch.env.setdefault("BAJUTSU_CONTROL_CHANNEL", "1")
            # The key is also half of the pair `_hides_touch_markers` reads, so a scenario that
            # pinned BAJUTSU_TOUCH_MARKERS itself and compares a screenshot now has its markers
            # hidden for that capture. The channel is armed anyway, so hiding them is correct;
            # it is announced because the author asked for neither.
            merged = {**target_env, **s.preconditions.subject.launch.env}
            if id(s) in visual and merged.get("BAJUTSU_TOUCH_MARKERS") == "1":
                marker_pair.append(s.name)
    if marker_pair:
        typer.echo(
            "note: setMocks arms the in-app control channel, so these scenario(s), which draw "
            "touch markers, also have them hidden for each screenshot their verdict compares: "
            + ", ".join(marker_pair),
            err=True,
        )
    if misplaced:
        typer.echo(
            "error: setMocks reaches the scenario's primary app alone, so it cannot sit in a web: / "
            "app: block or name another target: " + ", ".join(misplaced),
            err=True,
        )
    if refused:
        typer.echo(
            "error: setMocks replaces the app's stub table over the in-app control channel, which "
            "only the xcuitest backend with network collection on can carry (and the app must be "
            "built with -DBAJUTSU_ENABLE_CONTROL_CHANNEL): " + ", ".join(refused),
            err=True,
        )
    if misplaced or refused:
        raise typer.Exit(2)


def _channel_available_for(
    backends: list[str], network: bool, available: Callable[[str], bool] = default_available
) -> Callable[[Scenario], bool]:
    """`channel_available` for `_apply_touch_markers` / `_arm_mock_swaps`: can *this* scenario carry
    BE-0365's channel?

    The channel rides the network collector and the app-side poll loop BajutsuKit ships only for a
    real Simulator process — the `xcuitest` actuator, not `fake`, whose collector nothing ever
    polls, not `playwright`, which observes network through the driver, and not `adb`, whose lease
    holds the same external receiver iOS reports to (BE-0283) but has no such poll loop to answer a
    command. That last one is why this selector, rather than the collector's shape, is what keeps
    the channel to `xcuitest` (`_hides_touch_markers`, `orchestrator/loop.py`).

    Both selectors have to answer `xcuitest`, because a run whose resolved backends hold more than one
    candidate can disagree with itself in either direction and only one of the two answers provisions a collector.
    `select_actuator_for_scenario` is the per-scenario one the run loop resolves each actuator with
    (BE-0240), given the requested `backends` rather than the run-level first choice, so a scenario
    escalating *away* from `xcuitest` is not armed for an acknowledgement its collector will never
    send. `select_actuator` is the run-level one `runner/pool.py` pre-starts the collectors from
    (`if network and not pool_env.observes_network_via_driver()`): a scenario escalating *toward*
    `xcuitest` under a run whose first choice observes network through the driver leases a `None` collector out of that never-filled dict, so arming it there would
    fail the scenario on a channel that structurally cannot exist. The conjunct is deliberately
    stricter than that one condition: requiring `xcuitest` at both levels keeps this predicate from
    having to track a provisioning decision made in another module from another actuator.

    `network` is the first conjunct so `--no-network` short-circuits before either selector runs;
    neither can newly raise here, since `_select_actuator_or_exit` already ran
    `select_actuator(backends)` with the same `available` and converted its `RuntimeError` into
    `Exit(2)`.

    Args:
        available: injected by the tests, the way `select_actuator_for_scenario` takes it — the
            real predicate gates on tooling the host running the suite has no reason to carry.
    """
    return lambda s: (
        network
        and select_actuator(backends, available) == "xcuitest"
        and select_actuator_for_scenario(backends, s, available) == "xcuitest"
    )


def _resolve_evidence_dirs(
    baselines: str, schemas: str, goldens: str, eff: Effective, scenario_file: Path
) -> tuple[Path, Path, GoldenContext | None]:
    """Resolve the baselines / schemas directories and the golden context (flag > config > default).

    Each follows --flag > config > dir-beside-the-scenario. The golden context is built only when the
    goldens dir exists, so `golden` assertions can resolve their `path` within it.
    """
    baselines_dir = _resolve_dir(baselines, eff.evidence_dirs.baselines, scenario_file, "baselines")
    schemas_dir = _resolve_dir(schemas, eff.evidence_dirs.schemas, scenario_file, "schemas")
    goldens_dir = _resolve_dir(goldens, eff.evidence_dirs.goldens, scenario_file, "goldens")
    gc = GoldenContext(goldens_dir=goldens_dir) if goldens_dir.is_dir() else None
    return baselines_dir, schemas_dir, gc


@dataclass(frozen=True)
class _TargetSetup:
    """One declared target, brought up as far as `run` can before the pools exist (BE-0428).

    Everything here is resolved per target because the underlying config is: which actuator runs
    it, which device provider hands it a device, and how many lanes that device spec yields. A
    single-target run holds exactly one of these — the primary — so the path through `_dispatch` is
    the same either way.
    """

    name: str
    eff: Effective
    actuator: str
    backends: list[str]
    device: DeviceLease
    udids: list[str]
    workers: int


def _reject_preinstalled_group_builds(
    scenarios: list[Scenario], setups: Mapping[str, _TargetSetup]
) -> None:
    """Refuse a device group whose builds a device provider already holds (BE-0447, BE-0236).

    A provider that hands its device over with the app already installed keeps the binary itself,
    so the local `appPath` a later member's `installApp` or a joining member's install reads does
    not exist there. Only known once the device is reserved, so this runs inside the region that
    releases every reservation on exit.
    """
    for s in scenarios:
        grouped = {name for g in s.device_groups if len(g) >= 2 for name in g}
        for name in sorted(grouped):
            if setups[name].device.provision.app_preinstalled:
                typer.echo(
                    f"scenario '{s.name}': target '{name}' is in a device group, but its device "
                    "provider hands the device over with the app preinstalled, so there is no local "
                    "build to install beside it (BE-0447)"
                )
                raise typer.Exit(2)


def _reject_unshareable_groups(
    scenarios: list[Scenario],
    target_effs: Mapping[str, Effective],
    backend: str,
    engines: list[str],
    udid: str,
    worker: WorkerCapability | None = None,
) -> None:
    """Refuse a device group on a backend that cannot share a device, before any device work.

    The pipeline refuses the same group in its own preflight (BE-0447), but only once the run has
    reserved devices and opened pools; this answers from each member's resolved actuator alone, so
    a cloud device is never reserved for a group that could not run on it.
    """
    grouped = {name for s in scenarios for g in s.device_groups if len(g) >= 2 for name in g}
    for name in sorted(grouped):
        eff = target_effs[name]
        actuator, _ = _select_actuator(backend, eff, engines, worker)
        # A worker's borrowed list is tagged by platform (BE-0511); judge this target on its own.
        own = udid
        if (provider := eff.device_provider) is not None and provider.kind == "leased":
            try:
                own = entries_for_platform(udid, eff.platform)
            except ValueError as e:
                typer.echo(str(e))
                raise typer.Exit(2) from None
        # The run-aware set: a real iPhone and a WebDriver endpoint drop `deviceGroup` there.
        if base.Capability.DEVICE_GROUP not in capabilities_for_run(actuator, eff, own):
            typer.echo(
                f"target '{name}' is in a device group, but backend '{actuator}' cannot share a "
                "device between two apps yet (BE-0447)"
            )
            raise typer.Exit(2)


def _acquire_targets(
    target_effs: Mapping[str, Effective],
    backend: str,
    engines: list[str],
    udid: str,
    workers: int,
    worker: WorkerCapability | None = None,
) -> dict[str, _TargetSetup]:
    """Select an actuator and acquire a device for every declared target, or release what we took.

    `acquire_device` reads the target's own `deviceProvider` (BE-0236), so it runs once per target
    rather than once per run: two targets can be served by two different providers, and a cloud
    device reserved for one of them must be handed back even if a later target's acquisition fails.

    Every target's actuator is selected — and checked against the worker capability (BE-0450) —
    before the first device is acquired, so a target the worker cannot run exits 2 with nothing
    reserved yet.
    """
    selected = {
        name: _select_actuator(backend, eff, engines, worker) for name, eff in target_effs.items()
    }
    setups: dict[str, _TargetSetup] = {}
    lease_env: dict[str, str] = {}
    try:
        for name, eff in target_effs.items():
            actuator, backends = selected[name]
            try:
                # The fake driver drives no device, so a `leased` worker's run borrows none for it.
                leased = eff.device_provider is not None and eff.device_provider.kind == "leased"
                device = (
                    DeviceLease(udid_spec=udid, provision=ProvisionProfile())
                    if leased and actuator == "fake"
                    else acquire_device(eff, udid)
                )
            except ValueError as e:
                typer.echo(f"target '{name}': {e}")
                raise typer.Exit(2) from None
            try:
                # Before any device tool runs: a borrowed device may only be reachable through
                # the variables its lease names (BE-0511).
                merge_lease_env(lease_env, device.env)
                os.environ.update(device.env)
                udids, lanes = _resolve_lanes(
                    actuator,
                    device.udid_spec,
                    workers,
                    environment_for(actuator, device.udid_spec).resolve_device,
                )
            except BaseException as e:
                # Not in `setups` yet, so the cleanup below would miss it.
                device.release()
                if isinstance(e, LeaseEnvConflictError):
                    typer.echo(f"target '{name}': {e}")
                    raise typer.Exit(2) from None
                raise
            setups[name] = _TargetSetup(
                name=name,
                eff=eff,
                actuator=actuator,
                backends=backends,
                device=device,
                udids=udids,
                workers=lanes,
            )
    except BaseException:
        _release_devices(setups)
        raise
    return setups


def _resolve_multi_target_workers(
    scenarios: list[Scenario], setups: Mapping[str, _TargetSetup], workers: int
) -> int:
    """Cap `--workers` so concurrent scenarios cannot starve each other of devices (BE-0428).

    Each worker holds every one of its scenario's declared targets for that scenario's whole
    length, so N workers each needing k devices from one platform's pool need N*k devices there.
    The pools are acquired in a fixed order, which rules out a circular wait — but not a pool that
    simply never has a free device left, so the worker count is capped rather than left to block.
    Refusing outright would be worse: `--workers` is a throughput knob, and quietly running a
    correct suite more slowly beats failing a run that has enough devices to finish.
    """
    actuators = {name: setup.actuator for name, setup in setups.items()}
    for actuator, needed in pool_demand(scenarios, actuators).items():
        lanes = next(len(s.udids) for s in setups.values() if s.actuator == actuator)
        if needed > lanes:
            typer.echo(
                f"a scenario needs {needed} devices from the {actuator} pool, but only "
                f"{lanes} device lane(s) are available there — pass more devices via --udid, or "
                "raise --workers to widen a web pool"
            )
            raise typer.Exit(2)
        workers = min(workers, lanes // needed)
    return max(1, workers)


def _reject_incompatible_actuator_sharing(setups: Mapping[str, _TargetSetup]) -> None:
    """Refuse two same-actuator targets whose providers resolved different devices (BE-0428).

    `_open_pools` builds one pool per actuator from whichever target it sees first, and every
    later target sharing that actuator draws from that same pool — correct when they share one
    `deviceProvider` (the common case: both `booted`, or both naming the same explicit `--udid`),
    since they then resolve the same `udid_spec` and the pool is exactly the device catalog either
    one would have built. It is wrong when a second target's own provider (BE-0236) reserved a
    *different* device: that target would run on the first target's device instead of its own,
    with its own reservation left sitting unused (and, for a device-cloud provider, billed) for the
    whole run. Checked here, once every target's device is already resolved, rather than left to
    surface as a silently wrong device — prime directive 2 rules out the substitution outright.
    """
    seen: dict[str, tuple[str, str]] = {}  # actuator -> (first target name, its udid_spec)
    for name, setup in setups.items():
        first_name, first_spec = seen.setdefault(setup.actuator, (name, setup.device.udid_spec))
        if setup.device.udid_spec != first_spec:
            typer.echo(
                f"targets '{first_name}' and '{name}' both resolve the '{setup.actuator}' "
                f"backend, but their device providers reserved different devices "
                f"({first_spec!r} vs {setup.device.udid_spec!r}) — a run does not yet support two "
                "device pools for one actuator, so give them the same deviceProvider/udid, or "
                "put one on a different actuator"
            )
            raise typer.Exit(2)


def _release_devices(setups: Mapping[str, _TargetSetup]) -> None:
    """Hand every target's device back to its provider (a no-op for the local one).

    Warn-only, never propagated: a provider's teardown failure must not flip or mask the
    machine-only verdict, the same rule the post-verdict zip / upload steps honor — a leaked device
    is loud on stderr, not a crash. One failure never stops the remaining targets being released.
    """
    for name, setup in setups.items():
        try:
            setup.device.release()
        except Exception as exc:  # noqa: BLE001  # a provider teardown must not mask the verdict
            typer.echo(
                f"warning: device release for target '{name}' failed ({exc}); "
                "a reserved device may be leaked",
                err=True,
            )


@dataclass(frozen=True)
class _RunPlan:
    """Everything a resolved `run` needs to dispatch and report — plain data, no behavior.

    `run` fills this from the option flags via the `_resolve_*`/`_load_*` helpers, then hands it to
    `_dispatch` and `_finish`. It carries resolved inputs only (no methods, no `self`-mutation), so
    each helper stays unit-testable without a Simulator (BE-0143).
    """

    eff: Effective
    config_source: dict[str, str] | None
    target_name: str
    # Every target this run's scenarios declare, each already actuator-selected and device-leased
    # (BE-0428), keyed by name and including the primary. A run whose scenarios declare none holds
    # only the primary, and the singular fields below are its own — so the single-target path and
    # the cross-browser matrix read exactly what they always have.
    targets: dict[str, _TargetSetup]
    scenarios: list[Scenario]
    description: str | None
    source_name: str
    # Each scenario's report plan source: its own file name, verbatim YAML (comments
    # intact), and steps' original line numbers, keyed by its declared name — see `_expand_file`.
    plan_sources: dict[str, ScenarioPlanSource]
    engines: list[str]
    actuator: str
    backends: list[str]
    udids: list[str]
    # The provider's raw udid spec for this run (`lease.udid_spec`): a WebDriver URL routes to the
    # live XCUITest environment, so the pipeline's preflight narrows to that transport's set (BE-0238).
    udid_spec: str
    workers: int
    # The device provider's readiness report for this run (BE-0236); the pool threads it to each
    # environment so a cloud-provisioned device can skip its boot wait / install.
    provision: ProvisionProfile
    alert_guard_for: AlertGuardFor | None
    baselines_dir: Path
    schemas_dir: Path
    golden_context: GoldenContext | None
    secret_bindings: dict[str, str]
    secret_values: list[str]
    run_id: str
    runs_dir: Path
    network: bool
    log_predicate: str
    log_subsystem: str
    log_level: str
    progress: bool
    zip_run: bool
    evidence_store: str
    # The worker's command policy for this run's config, and the record of every governed command
    # it met (BE-0492); `manifest.json` carries the record as `commandExecutions`.
    command_gate: CommandGate
    # The declared secret names the worker's policy left unbound (`manifest.json` `unboundSecrets`).
    unbound_secrets: list[dict[str, str]]
    # The run's hook phases (BE-0491): `beforeRun` before the first scenario, `afterRun` after the
    # last, and the outputs a scenario's `${hooks.<name>.<key>}` token reads. None when no target
    # declares a hook command, so a run without them does no hook work at all.
    hooks: HookSession | None
    # The facts every `when` of this run reads (BE-0513), fixed before the first hook, so the run and
    # its report fold each scenario's conditional setup blocks and cleanup rules alike.
    conditions: ConditionContext
    # `--score`: emit the app's entry-screen convention score once (doctor's grade, inline) so CI needs
    # no separate `doctor` cold-spawn. Diagnostic only — never on the verdict path.
    score: bool
    # The run-history partition stamped into the manifest (BE-0404 unit 2). Empty = the config's own
    # name, which `serve` derives; a bare CLI run keeps whatever the operator passed.
    label: str
    # Reports whether a `SIGTERM` has asked this run to stop (BE-0370). The pipeline reads it at
    # each scenario, step, and condition-wait boundary and fails whatever it did not finish, so a
    # cancelled run still writes its manifest and report instead of vanishing from the history.
    cancelled: CancelSource
    # Scenarios the worker capability check failed before any device work (BE-0450), keyed by their
    # index in `scenarios`: reported with the prefixed reason and never leased.
    worker_failures: Mapping[int, str]
    # Whether a backend-crash-triggered retry may force `preconditions.subject.reinstall: erase`
    # (`bajutsu/common/runner/pipeline.py`'s forced-erase retry). `erase is not False` — True for the default
    # (unset) and explicit `--erase`, False only for an explicit `--no-erase` — captured here, since
    # `_filter_scenarios` moves only a scenario that erases, so no scenario's value says whether the
    # operator opted out.
    force_erase_on_retry: bool
    # `--trace-driver` (BE-0415): one `<sid>/driver_trace.json` per scenario, recording every
    # Python<->driver call. Diagnostic only, off by default, never on the verdict path.
    trace_driver: bool
    # `--step` / `--break` / `--break-on-fail`: the prompt that holds the step loop at a boundary.
    step_gate: StepGate | None = None
    # The runs `runsOn` conditions formed (BE-0452), indexed into `scenarios`; None when no scenario
    # runs any target under a condition, which keeps the single-engine and `--browsers` paths.
    matrix: DeviceMatrix | None = None
    # Which app builds and sources this run exercises (BE-0506), read once by `_dispatch`.
    identity: RunIdentity = field(default_factory=RunIdentity)
    # How often each `redact.patterns` rule matched in this run's artifacts (BE-0539).
    pattern_counter: PatternCounter = field(default_factory=PatternCounter)
    # The run this one reruns and the cells it could not find (BE-0531); None for an ordinary run.
    rerun: RerunRecord | None = None
    # For a rerun's `--browsers` pass, the indexes into `scenarios` each engine runs; None runs
    # every scenario on every engine.
    engine_scenarios: Mapping[str, Sequence[int]] | None = None


def _finish_hooks(plan: _RunPlan) -> None:
    """Run every target's `afterRun` entries after a run that did not finish (BE-0491).

    A backstop, and a no-op once the phase has run: each report path runs `afterRun` before it
    assembles the report, and a teardown run twice would undo more than its `before` entry created.
    So the paths that reach here with the phase still pending are the ones where the run never
    completed — a device failure, an exception, a cancellation — and the verdict handed to teardown
    is `failure`. Reporting `success` there would skip the `on: failure` entries that exist for a
    run that blew up, and run the `on: success` ones on a run that did not.
    """
    if plan.hooks is None or plan.hooks.finished is not None:
        return
    plan.hooks.after_run(
        "failure",
        # Bounded like the pipeline's own calls: a cancelled run that crashed before the pipeline
        # ran the phase reaches only this path, and must not be held for one `timeout` per entry.
        deadline=(
            time.monotonic() + cancelled_teardown_seconds(grace_seconds())
            if plan.cancelled()
            else None
        ),
    )


def _run_conditions_or_exit(
    effs: Mapping[str, Effective],
    setups: Mapping[str, _TargetSetup],
    scenarios: list[Scenario],
    primary: str,
    *,
    network: bool,
    skip: Collection[int],
) -> ConditionContext:
    """The facts every `when` of this run reads, or exit 2 on a token one of them leaves unset.

    The routes come from the actuator and device spec each pool runs on, the ones `run_all` reads
    from the same setups, so a hook command and a setup block decide one `when` alike (BE-0513).
    Fixed before the first hook, with the environment snapshot every condition reads, which is also
    when the run-time half of the `${hooks.*}` check can first decide `env` and `routes`. The
    optional-package check runs here too, so no hook has run when it stops the run (BE-0533), and
    so does the refusal of network checks on a run that collects no traffic.
    """
    _require_extras_or_exit(scenarios, effs)
    _require_webcam_or_exit(scenarios, effs, primary)
    conditions = condition_context(
        effs,
        actuators={name: setup.actuator for name, setup in setups.items()},
        udids={name: setup.device.udid_spec for name, setup in setups.items()},
    )
    _reject_unmet_run_conditions(scenarios, effs, primary, conditions)
    if not network:
        _reject_network_reads_without_collection(
            scenarios, effs, primary, conditions=conditions, skip=skip
        )
    return conditions


def _require_extras_or_exit(scenarios: Sequence[Scenario], effs: Mapping[str, Effective]) -> None:
    """Exit 2 when a scenario needs an optional package the install lacks (BE-0533).

    Runs ahead of the target's `hooks.setup` and every scenario's own `setup`, so the run never
    stops midway with the app already changed.
    """
    if (problem := websocket_problem(scenarios, effs)) is not None:
        typer.echo(f"error: {problem}", err=True)
        raise typer.Exit(2)


def _single_worker_for_webcam(scenarios: Sequence[Scenario], eff: Effective, workers: int) -> int:
    """Run one scenario at a time when a webcam is requested, saying so on stderr (BE-0572).

    Every worker would open the same camera, and a second concurrent avfoundation client is not
    guaranteed to get frames. Capping rather than refusing follows `--workers` being a throughput
    knob: the suite still runs, one scenario at a time.
    """
    if workers > 1 and webcam_preflight.requested(scenarios, eff):
        typer.echo(
            f"note: a webcam is requested, so the run uses 1 worker instead of {workers}: "
            "one camera records one scenario at a time",
            err=True,
        )
        return 1
    return workers


def _require_webcam_or_exit(
    scenarios: Sequence[Scenario], effs: Mapping[str, Effective], primary: str
) -> None:
    """Exit 2 when a requested webcam cannot record on this host (BE-0572).

    Before any hook, for the reason the optional-package check is: a run that starts without the
    footage it asked for cannot answer the question the footage exists for.
    """
    if (problem := webcam_preflight.webcam_problem(scenarios, effs, primary)) is not None:
        typer.echo(f"error: {problem}", err=True)
        raise typer.Exit(2)


def _bind_cancel(
    step_cancel: _LateCancel, hook_session: HookSession | None, cancelled: CancelSource
) -> None:
    """Hand the run's cancel source to the step gate and to the hook commands it must interrupt."""
    step_cancel.source = cancelled
    if hook_session is not None:
        hook_session.runner.cancelled = cancelled


def _hook_session_or_exit(
    target_effs: Mapping[str, Effective],
    *,
    run_id: str,
    runs_dir: Path,
    gate: CommandGate,
    worker: WorkerCapability | None,
    secret_values: list[str],
    pattern_counter: PatternCounter,
    base_dir: Path | None,
    scenario_targets: set[str],
    component_targets: set[str],
    tags: Mapping[str, Sequence[Sequence[str]]],
    conditions: ConditionContext,
    masked_names: Collection[str] = (),
) -> tuple[HookSession | None, ConditionContext]:
    """The run's hook session, or None when nothing in this run declares a hook command (BE-0491).

    Returned with *conditions*, the facts the session decides every `when` from (BE-0513), which
    the run and its report then fold the scenarios with too.

    The session's artifact writer is the run's own, so each command's log is copied into the run
    directory with `${secrets.*}` and every `mask: true` output value replaced. Two targets sharing
    a hook name exits 2 here, before any device work, since a `${hooks.<name>.<key>}` token could
    not say which command it meant.
    """
    from bajutsu.common.evidence.redaction import Redactor
    from bajutsu.common.evidence.sink import RunArtifactWriter
    from bajutsu.common.runner.pipeline import _union_redact

    if not phases_of(target_effs, scenario_targets):
        return None, conditions
    redactor = Redactor(
        _union_redact(target_effs.values()), values=secret_values, counter=pattern_counter
    )
    writer = RunArtifactWriter(runs_dir / run_id, redactor)
    try:
        session = start_session(
            target_effs,
            run_id=run_id,
            runs_dir=runs_dir,
            run_dir=runs_dir / run_id,
            gate=gate,
            writer=writer,
            named_commands=worker.named_commands if worker is not None else None,
            base_dir=base_dir,
            scenario_targets=scenario_targets,
            component_targets=component_targets,
            tags=tags,
            conditions=conditions,
            masked_names=masked_names,
        )
    except ValueError as e:
        typer.echo(str(e))
        raise typer.Exit(2) from None
    return session, conditions


def _print_score(score: Score) -> None:
    """Render the app's entry-screen convention score to stderr (the `run --score` inline of `doctor`).

    Written to stderr so stdout stays the machine-readable PASS/FAIL line — the same split progress and
    the AI-usage summary follow. Diagnostic only (prime directive 1): the grade never touches the run's
    exit code, which stays the assertions' machine-only verdict.
    """
    from bajutsu.common.doctor import render

    typer.echo("doctor (convention score):", err=True)
    typer.echo(render(score), err=True)


def _dispatch(plan: _RunPlan) -> tuple[list[RunResult], Path, list[dict[str, str]]]:
    """Run the `beforeRun` hooks and execute the run — single-engine, cross-browser, or device runs.

    Every target's `beforeRun` entries run before the pool leases, and its `afterRun` entries in the
    finally, so one bring-up serves every engine in a matrix run (BE-0491). Returns the per-scenario
    results, the report manifest path, and the not-applicable records (BE-0452).
    """
    # --progress streams scenario/step lines to stderr (the web UI merges them into its run log);
    # stdout stays the machine-readable final PASS/FAIL line.
    progress_fn = (
        (lambda msg: print(msg, file=sys.stderr, flush=True)) if plan.progress else None  # noqa: T201
    )
    # Webhook: 'start' notification for endpoints that subscribe to it (BE-0099).
    if plan.eff.notify:
        from bajutsu.run import notify

        notify.emit_start(
            run_id=plan.run_id,
            source_name=plan.source_name,
            target=plan.target_name,
            scenario_count=len(plan.scenarios),
            endpoints=plan.eff.notify,
            bindings=plan.secret_bindings,
        )
    abort.write_run_start(
        plan.runs_dir / plan.run_id,
        run_id=plan.run_id,
        scenarios=plan.scenarios,
        target=plan.target_name,
        source_name=plan.source_name,
        label=plan.label,
        config_source=plan.config_source,
        secret_values=plan.secret_values,
        patterns=_union_patterns(plan),
    )
    # Run every target's `beforeRun` entries, in declared order, before the pool leases: a script
    # that brings a server up has to have exited before the web driver navigates to it, and the pool
    # leases lazily, so the bring-up needs to precede the run rather than the pool (BE-0491).
    if plan.hooks is not None and not (before := plan.hooks.before_run()).ok:
        # No scenario runs. The `always` / `failure` teardown rules still do, so a script that got
        # halfway through its preparation can undo it.
        plan.hooks.after_run("failure")
        _fail_before_scenarios(
            _UnstartedRun(
                eff=plan.eff,
                scenarios=plan.scenarios,
                runs_dir=plan.runs_dir,
                run_id=plan.run_id,
                secret_values=plan.secret_values,
                source_name=plan.source_name,
                description=plan.description,
                plan_sources=plan.plan_sources,
                config_source=plan.config_source,
                label=plan.label,
                gate=plan.command_gate,
                unbound_secrets=plan.unbound_secrets,
                hooks=plan.hooks,
                pattern_counter=plan.pattern_counter,
                target_effs={name: setup.eff for name, setup in plan.targets.items()},
                rerun=plan.rerun,
            ),
            before.reason,
        )
    try:
        # Read once, here: after every build and `beforeRun` entry, either of which may write an
        # app, and before the first lease. Each binary hashes once, so a rebuild mid-run changes
        # nothing. Inside the `try`, so the `afterRun` backstop covers it too.
        plan = replace(
            plan,
            identity=read_run_identity(
                {name: setup.eff for name, setup in plan.targets.items()},
                trusted=plan.command_gate.policy.source == OPERATOR,
                outputs=plan.hooks.outputs if plan.hooks is not None else None,
            ),
        )
        if plan.matrix is not None:
            return _dispatch_runs(plan, plan.matrix, progress_fn)
        if len(plan.engines) > 1:
            return (*_dispatch_matrix(plan, progress_fn), [])
        return (*_dispatch_single(plan, progress_fn), [])
    except BaseException as e:
        # A `typer.Exit` raised below has already echoed what went wrong; an exit code alone would
        # replace that reason with nothing, so it carries no abort report of its own.
        if isinstance(e, typer.Exit):
            raise
        # A device error can quote the launch arguments or environment it was sent.
        effs = {name: setup.eff for name, setup in plan.targets.items()}
        mask = _outbound_text(effs, plan.secret_values)
        device_fault = isinstance(e, device_errors.DeviceError)
        if device_fault:
            typer.echo(mask(str(e)))
        manifest = _report_abort(plan, abort.abort_reason(e, mask))
        if manifest is not None:
            typer.echo(f"FAIL  {manifest}")
        if device_fault:
            raise typer.Exit(2) from None
        raise
    finally:
        _finish_hooks(plan)


def _union_patterns(plan: _RunPlan) -> list[RedactPattern]:
    """Every declared target's `redact.patterns`, as the run's report applies them."""
    from bajutsu.common.runner.pipeline import union_redact_patterns

    effs = {plan.target_name: plan.eff, **{n: s.eff for n, s in plan.targets.items()}}
    return union_redact_patterns(effs.values())


def _report_abort(plan: _RunPlan, reason: str) -> Path | None:
    """Make the report of an aborted run a failing one, writing it if the run had not.

    Returns the `manifest.json` path, or None when it could not be written. Nothing raised here
    replaces the abort itself.
    """
    manifest = plan.runs_dir / plan.run_id / "manifest.json"
    if manifest.exists():
        return manifest if abort.fail_written_report(manifest.parent, reason) else None
    try:
        # Before the report, so it shows the `afterRun` block, as a finished run's does (BE-0491).
        _finish_hooks(plan)
    except Exception as e:  # noqa: BLE001  # the report matters more than a second teardown fault
        _logger.warning("afterRun raised while the run was aborting (%s)", type(e).__name__)
    try:
        slots, not_applicable = _abort_slots(plan)
        results = abort.recover_results(manifest.parent, slots, reason)
        report_run_matrix(
            plan.eff,
            plan.scenarios,
            results,
            [slot.index for slot in slots],
            plan.runs_dir,
            plan.run_id,
            target_effs={name: setup.eff for name, setup in plan.targets.items()},
            not_applicable=not_applicable,
            source_name=plan.source_name,
            description=plan.description,
            plan_sources=plan.plan_sources,
            secret_values=plan.secret_values,
            pattern_counter=plan.pattern_counter,
            config_source=plan.config_source,
            identity=plan.identity,
            command_executions=plan.command_gate.records,
            unbound_secrets=plan.unbound_secrets,
            label=plan.label or None,
            worker_failures=plan.worker_failures,
            hooks=plan.hooks,
            conditions=plan.conditions,
            cancelled=plan.cancelled,
            rerun=plan.rerun,
            aborted=reason,
        )
    except Exception as e:  # noqa: BLE001  # the abort being reported must stay the error raised
        _logger.warning("could not write the aborted run's report (%s)", type(e).__name__)
    return manifest if manifest.exists() else None


def _abort_slots(plan: _RunPlan) -> tuple[list[abort.Slot], list[dict[str, str]]]:
    """Every result this run was to produce, in its report's order, and the not-applicable records.

    Each slot names where its scenario's `result.json` lands: the same directory and position the
    dispatch path for this plan's shape gives it.
    """
    failures = plan.worker_failures
    if plan.matrix is None:
        if len(plan.engines) <= 1:
            return [
                abort.Slot(i, s, position=i, failure=failures.get(i))
                for i, s in enumerate(plan.scenarios)
            ], []
        slots: list[abort.Slot] = []
        for engine in plan.engines:
            chosen = (
                range(len(plan.scenarios))
                if plan.engine_scenarios is None
                else plan.engine_scenarios[engine]
            )
            slots.extend(
                abort.Slot(
                    i,
                    plan.scenarios[i],
                    prefix=engine,
                    position=n,
                    engine=engine,
                    failure=failures.get(i),
                )
                for n, i in enumerate(chosen)
            )
        return slots, []
    ran: dict[int, tuple[str, int]] = {}  # keyed by id() of the record
    for number, cell in enumerate(plan.matrix.cells, start=1):
        for position, record in enumerate(cell.runs):
            ran[id(record)] = (f"run-{number:02d}", position)
    slots = [
        abort.Slot(i, s, failure=failures[i]) for i, s in enumerate(plan.scenarios) if i in failures
    ]
    not_applicable: list[dict[str, str]] = []
    for record in plan.matrix.records:
        s, combo = plan.scenarios[record.scenario], record.combination
        if combo.outcome == "not-applicable":
            not_applicable.append(not_applicable_record(s, plan.target_name, combo))
            continue
        where = ran.get(id(record))
        slots.append(
            abort.Slot(
                record.scenario,
                s,
                prefix=where[0] if where else "",
                position=where[1] if where else None,
                coordinates=combo.label,
                run_coordinates=combo.coordinates,
                failure=None if where else f"no device fits this run: {combo.reason}",
            )
        )
    return slots, not_applicable


@dataclass(frozen=True)
class _UnstartedRun:
    """What a run that fails before its first scenario needs to write its report (BE-0492)."""

    eff: Effective
    scenarios: list[Scenario]
    runs_dir: Path
    run_id: str
    secret_values: list[str]
    source_name: str | None
    description: str | None
    plan_sources: Mapping[str, ScenarioPlanSource]
    config_source: dict[str, str] | None
    label: str
    # None for a run that stopped before the config's commands were governed (an empty rerun).
    gate: CommandGate | None
    # The declared secret names the secret scope left unbound, recorded even when the run fails early.
    unbound_secrets: list[dict[str, str]] = field(default_factory=list)
    # The run's hook session, so a run that failed in `beforeRun` still renders the hook block and
    # the link to the log its command wrote (BE-0491).
    hooks: HookSession | None = None
    pattern_counter: PatternCounter = field(default_factory=PatternCounter)
    # Every declared target's config, so the report applies each one's `redact.patterns` (BE-0539).
    target_effs: Mapping[str, Effective] = field(default_factory=dict)
    # A rerun records the run it reran even when it stopped here (BE-0531).
    rerun: RerunRecord | None = None


def _fail_before_scenarios(run: _UnstartedRun, message: str, *, exit_code: int = 2) -> NoReturn:
    """Fail every scenario with *message*, write the run's report, and exit 2 (BE-0492).

    A rerun that found nothing to run (BE-0531) has no scenario to fail and exits *exit_code* 1, the
    code of a run whose verdict is a failure, since nothing went wrong with the environment.

    For a server command the policy refused or that failed to come up: the command's record lands
    in `manifest.json` like any run's, so an operator finds it in the history. No scenario takes a
    device, since every one fails before its first step.
    """

    def no_device(*_args: object, **_kwargs: object) -> NoReturn:
        raise AssertionError("a run whose beforeRun hooks never came up leases no device")

    from bajutsu.common.runner.pipeline import union_redact_patterns

    patterns = union_redact_patterns({run.eff.target: run.eff, **run.target_effs}.values())

    _, manifest = run_and_report(
        run.eff,
        run.scenarios,
        cast("LeaseFn", no_device),
        run.runs_dir,
        run.run_id,
        secret_values=run.secret_values,
        hooks=run.hooks,
        source_name=run.source_name,
        description=run.description,
        plan_sources=run.plan_sources,
        worker_failures=dict.fromkeys(range(len(run.scenarios)), message),
        config_source=run.config_source,
        command_executions=run.gate.records if run.gate is not None else None,
        unbound_secrets=run.unbound_secrets,
        label=run.label or None,
        pattern_counter=run.pattern_counter,
        patterns=patterns,
        rerun=run.rerun,
    )
    typer.echo(PatternMasker(patterns).mask(message))
    typer.echo(f"FAIL  {manifest}")
    raise typer.Exit(exit_code)


def _open_pools(plan: _RunPlan) -> dict[str, tuple[LeaseFn, Callable[[], None]]]:
    """One device pool per distinct platform among this run's declared targets (BE-0428).

    A pool is backend-specific, not target-specific: it resolves one `RunEnvironment`'s device
    catalog and pre-starts that backend's own collectors, so an iOS target and a web target need two
    differently-built pools. Targets that share a backend share one pool and are told apart by the
    `Effective` each hands `lease()`, which is what decides the app that lease launches. A run whose
    scenarios declare no targets opens exactly one pool, exactly as before.

    Keyed by the resolved actuator rather than by the platform the proposal names: the actuator is
    what `device_pool` builds its environment from, and it already implies the platform, so this
    separates every pair of targets a platform key would and additionally separates two actuators
    on one platform — which a shared pool would serve with the wrong environment.

    `_reject_incompatible_actuator_sharing` has already refused a same-actuator pair whose
    providers resolved different devices by the time this runs, so every target sharing a pool
    here genuinely shares one provider's device(s).
    """
    pools: dict[str, tuple[LeaseFn, Callable[[], None]]] = {}
    try:
        for setup in plan.targets.values():
            if setup.actuator in pools:
                continue
            pools[setup.actuator] = device_pool(
                setup.udids,
                setup.backends,
                setup.eff,
                plan.runs_dir / plan.run_id,
                network=plan.network,
                log_predicate=plan.log_predicate or None,
                log_subsystem=plan.log_subsystem or _log_subsystem_default(setup.eff),
                log_level=plan.log_level,
                secret_values=plan.secret_values,
                provision=setup.device.provision,
                identity=plan.identity,
                pattern_counter=plan.pattern_counter,
            )
    except BaseException:
        # `mid_run=True`: a pool that came up before a later one failed to must not have its own
        # teardown defect replace the bring-up error that's already propagating — the same
        # mask-the-real-fault risk `guarded_teardown`'s own `mid_run` flag exists to rule out.
        close_pools(pools, mid_run=True)
        raise
    return pools


def _dispatch_single(
    plan: _RunPlan,
    progress_fn: Callable[[str], None] | None,
) -> tuple[list[RunResult], Path]:
    """The single-engine path — exactly today's flow: one pool per platform, one `run_and_report`."""
    pools = _open_pools(plan)
    lease = pools[plan.actuator][0]
    try:
        return run_and_report(
            plan.eff,
            plan.scenarios,
            lease,
            plan.runs_dir,
            plan.run_id,
            targets={
                name: TargetPool(
                    eff=setup.eff,
                    lease=pools[setup.actuator][0],
                    actuator=setup.actuator,
                    udid_spec=setup.device.udid_spec,
                )
                for name, setup in plan.targets.items()
            },
            alert_guard_for=plan.alert_guard_for,
            workers=plan.workers,
            bindings=plan.secret_bindings,
            secret_values=plan.secret_values,
            pattern_counter=plan.pattern_counter,
            source_name=plan.source_name,
            description=plan.description,
            plan_sources=plan.plan_sources,
            progress=progress_fn,
            baselines_dir=plan.baselines_dir,
            schemas_dir=plan.schemas_dir,
            # Per-scenario actuator selection (BE-0240): the pipeline preflights, and the pool leases,
            # the cheapest actuator each scenario can run on — a single `[xcuitest]`/`[web]` pin still
            # collapses to that one actuator; a multi-actuator platform escalates only the scenarios
            # that need it (iOS is single-actuator since BE-0290, so `[ios]` collapses too).
            resolve_actuator=lambda s: select_actuator_for_scenario(plan.backends, s),
            worker_failures=plan.worker_failures,
            config_source=plan.config_source,
            identity=plan.identity,
            command_executions=plan.command_gate.records,
            unbound_secrets=plan.unbound_secrets,
            label=plan.label or None,
            golden_context=plan.golden_context,
            lease_udid_spec=plan.udid_spec,
            # `--score`: fold doctor's entry-screen grade into this run's own first lease, so CI reads
            # the Ready/Partial/Blocked tell without a separate `doctor` that cold-spawns a second
            # XCUITest runner. Off by default, so an ordinary run is unchanged.
            on_score=_print_score if plan.score else None,
            trace_driver=plan.trace_driver,
            force_erase_on_retry=plan.force_erase_on_retry,
            cancelled=plan.cancelled,
            step_gate=plan.step_gate,
            hooks=plan.hooks,
            conditions=plan.conditions,
            rerun=plan.rerun,
        )
    finally:
        close_pools(pools)


def _dispatch_matrix(
    plan: _RunPlan,
    progress_fn: Callable[[str], None] | None,
) -> tuple[list[RunResult], Path]:
    """The cross-browser matrix (BE-0076): one pass per engine against its own pool.

    Evidence lands under run_dir/<engine>/<sid>; the pipeline assembles ONE report whose matrix
    aggregates the per-engine verdicts (all-must-pass, machine-only).
    """

    def run_pass(engine: str, engine_run_dir: Path) -> list[RunResult]:
        if progress_fn is not None:
            progress_fn(f"━ engine {engine}")
        eff_e = _resolve_browser(plan.eff, engine)
        lease, shutdown = device_pool(
            plan.udids,
            plan.backends,
            eff_e,
            engine_run_dir,
            network=plan.network,
            log_predicate=plan.log_predicate or None,
            log_subsystem=plan.log_subsystem or _log_subsystem_default(eff_e),
            log_level=plan.log_level,
            secret_values=plan.secret_values,
            provision=plan.provision,
            identity=plan.identity,
            pattern_counter=plan.pattern_counter,
        )
        scenarios, failures = _engine_slice(plan, engine)
        try:
            return run_all(
                eff_e,
                scenarios,
                lease,
                alert_guard_for=plan.alert_guard_for,
                workers=plan.workers,
                run_dir=engine_run_dir,
                bindings=plan.secret_bindings,
                secret_values=plan.secret_values,
                pattern_counter=plan.pattern_counter,
                progress=progress_fn,
                baselines_dir=plan.baselines_dir,
                schemas_dir=plan.schemas_dir,
                actuator=plan.actuator,
                worker_failures=failures,
                golden_context=plan.golden_context,
                # Each engine pass scores its own entry screen once (`--score`); off by default.
                on_score=_print_score if plan.score else None,
                trace_driver=plan.trace_driver,
                force_erase_on_retry=plan.force_erase_on_retry,
                cancelled=plan.cancelled,
                # Each engine pass runs the scenarios again, so each runs their own
                # `beforeScenario` / `afterScenario`; the run-level pair wraps every pass once. The
                # engine names the pass's own evidence subdirectory, so one pass's hook logs never
                # overwrite another's — the same split its other evidence already gets.
                hooks=plan.hooks,
                conditions=plan.conditions,
                evidence_prefix=engine,
            )
        finally:
            # Through `close_pools`, not a bare `shutdown()`: a stashed lease-teardown defect must
            # not replace the pass's own exception (a `DeviceError` `_dispatch` reports as exit 2).
            close_pools({engine: (lease, shutdown)})

    return run_matrix_and_report(
        plan.eff,
        plan.scenarios,
        plan.engines,
        run_pass,
        plan.runs_dir,
        plan.run_id,
        source_name=plan.source_name,
        description=plan.description,
        plan_sources=plan.plan_sources,
        secret_values=plan.secret_values,
        pattern_counter=plan.pattern_counter,
        label=plan.label or None,
        config_source=plan.config_source,
        identity=plan.identity,
        command_executions=plan.command_gate.records,
        unbound_secrets=plan.unbound_secrets,
        cancelled=plan.cancelled,
        worker_failures=plan.worker_failures,
        hooks=plan.hooks,
        conditions=plan.conditions,
        engine_scenarios=plan.engine_scenarios,
        rerun=plan.rerun,
    )


def _engine_slice(plan: _RunPlan, engine: str) -> tuple[list[Scenario], Mapping[int, str]]:
    """The scenarios *engine*'s pass runs, and the worker failures renumbered to match them.

    Every scenario for an ordinary run; a rerun's engine runs only those that did not pass on it
    (BE-0531), so the failures, which index into the whole list, follow their scenarios.
    """
    if plan.engine_scenarios is None:
        return plan.scenarios, plan.worker_failures
    chosen = plan.engine_scenarios[engine]
    return (
        [plan.scenarios[i] for i in chosen],
        {n: plan.worker_failures[i] for n, i in enumerate(chosen) if i in plan.worker_failures},
    )


def _dispatch_runs(
    plan: _RunPlan,
    matrix: DeviceMatrix,
    progress_fn: Callable[[str], None] | None,
) -> tuple[list[RunResult], Path, list[dict[str, str]]]:
    """The runs `runsOn` conditions formed (BE-0452): one pass per cell, then ONE report.

    Each cell runs against pools narrowed to its eligible sets, so a run never takes a device
    outside its set; its evidence lands under `run_dir/run-NN/`, as an engine pass of `--browsers`
    does under `run_dir/<engine>/`. A run no device fits fails without a lease, and a run an open
    range left without a device is a not-applicable record, which the manifest lists apart.
    """
    # Owner-only up front (BE-0131): the sink creating run_dir/run-NN/ would otherwise materialize
    # the run directory above it at the ambient umask for the whole run.
    prepare_run_dir(plan.runs_dir, plan.run_id)
    executed: dict[int, RunResult] = {}  # keyed by id() of the record that ran
    for number, cell in enumerate(matrix.cells, start=1):
        prefix = f"run-{number:02d}"
        if plan.cancelled():
            # Every run left is failed as cancelled, never dropped, as the `--browsers` matrix does.
            for record in cell.runs:
                executed[id(record)] = RunResult(
                    scenario=plan.scenarios[record.scenario].name,
                    ok=False,
                    steps=[],
                    failure=CANCELLED_FAILURE,
                    coordinates=record.combination.label,
                    run_coordinates=record.combination.coordinates,
                )
            continue
        if progress_fn is not None:
            labels = dict.fromkeys(r.combination.label for r in cell.runs if r.combination.label)
            progress_fn(f"━ {prefix} {'; '.join(labels)}".rstrip())
        passed = _run_cell(plan, cell, prefix, progress_fn, first=number == 1)
        for record, result in zip(cell.runs, passed, strict=True):
            result.coordinates = record.combination.label
            result.run_coordinates = record.combination.coordinates
            reroot_evidence(result, prefix)
            executed[id(record)] = result
    results: list[RunResult] = []
    plan_order: list[int] = []
    for index, s in enumerate(plan.scenarios):
        if index in plan.worker_failures:
            results.append(
                RunResult(scenario=s.name, ok=False, steps=[], failure=plan.worker_failures[index])
            )
            plan_order.append(index)
    not_applicable: list[dict[str, str]] = []
    for record in matrix.records:
        s = plan.scenarios[record.scenario]
        combo = record.combination
        if combo.outcome == "not-applicable":
            not_applicable.append(not_applicable_record(s, plan.target_name, combo))
            continue
        result = executed.get(id(record)) or RunResult(
            scenario=s.name,
            ok=False,
            steps=[],
            failure=f"no device fits this run: {combo.reason}",
            coordinates=combo.label,
            run_coordinates=combo.coordinates,
        )
        results.append(result)
        plan_order.append(record.scenario)
    manifest = report_run_matrix(
        plan.eff,
        plan.scenarios,
        results,
        plan_order,
        plan.runs_dir,
        plan.run_id,
        target_effs={name: setup.eff for name, setup in plan.targets.items()},
        not_applicable=not_applicable,
        source_name=plan.source_name,
        description=plan.description,
        plan_sources=plan.plan_sources,
        secret_values=plan.secret_values,
        pattern_counter=plan.pattern_counter,
        config_source=plan.config_source,
        identity=plan.identity,
        command_executions=plan.command_gate.records,
        unbound_secrets=plan.unbound_secrets,
        label=plan.label or None,
        worker_failures=plan.worker_failures,
        hooks=plan.hooks,
        conditions=plan.conditions,
        cancelled=plan.cancelled,
        rerun=plan.rerun,
    )
    return results, manifest, not_applicable


def _run_cell(
    plan: _RunPlan,
    cell: Cell,
    prefix: str,
    progress_fn: Callable[[str], None] | None,
    *,
    first: bool,
) -> list[RunResult]:
    """Run one cell's scenarios against pools narrowed to its devices, one result per run."""
    scenarios = [plan.scenarios[record.scenario] for record in cell.runs]
    names = list(
        dict.fromkeys(
            name
            for s in scenarios
            for group in participants_of(s, plan.target_name)
            for name in group
        )
    )
    effs: dict[str, Effective] = {}
    keys: dict[str, tuple[str, tuple[str, ...], str]] = {}
    for name in names:
        setup = plan.targets[name]
        eff = setup.eff
        engine = cell.engines.get(name, "")
        if engine:
            try:
                # A listed engine may not be installed yet; the web backend installs it on demand.
                ensure_web_runtime(setup.backends, engine)
            except RuntimeError as e:
                # Raised rather than echoed and exited, so a cell that already ran still reaches
                # history, and `_dispatch` records the fault's own text.
                raise device_errors.DeviceError(str(e)) from None
            eff = _resolve_browser(eff, engine)
        kind = cell.kinds.get(name, "")
        if kind:
            eff = apply_kind(eff, kind)
        effs[name] = eff
        # A target carries a browser kind or an iOS kind, never both, so one slot tells pools apart.
        keys[name] = (setup.actuator, cell.devices.get(name, tuple(setup.udids)), engine or kind)
    run_dir = plan.runs_dir / plan.run_id / prefix
    pools: dict[tuple[str, tuple[str, ...], str], tuple[LeaseFn, Callable[[], None]]] = {}
    try:
        for name in names:
            if keys[name] in pools:
                continue
            setup = plan.targets[name]
            pools[keys[name]] = device_pool(
                list(keys[name][1]),
                setup.backends,
                effs[name],
                run_dir,
                network=plan.network,
                log_predicate=plan.log_predicate or None,
                log_subsystem=plan.log_subsystem or _log_subsystem_default(effs[name]),
                log_level=plan.log_level,
                secret_values=plan.secret_values,
                provision=setup.device.provision,
                identity=plan.identity,
                pattern_counter=plan.pattern_counter,
            )
        # Each worker holds one device per participant on a pool for the scenario's whole length.
        demand: dict[tuple[str, tuple[str, ...], str], int] = {}
        for s in scenarios:
            per_pool: dict[tuple[str, tuple[str, ...], str], int] = {}
            for group in participants_of(s, plan.target_name):
                per_pool[keys[group[0]]] = per_pool.get(keys[group[0]], 0) + 1
            for key, n in per_pool.items():
                demand[key] = max(demand.get(key, 0), n)
        workers = max(1, min([plan.workers, *(len(k[1]) // n for k, n in demand.items())]))
        lead = plan.target_name if plan.target_name in names else names[0]
        return run_all(
            effs[lead],
            scenarios,
            pools[keys[lead]][0],
            targets={
                name: TargetPool(
                    eff=effs[name],
                    lease=pools[keys[name]][0],
                    actuator=plan.targets[name].actuator,
                    udid_spec=plan.targets[name].device.udid_spec,
                )
                for name in names
            },
            alert_guard_for=plan.alert_guard_for,
            workers=workers,
            run_dir=run_dir,
            bindings=plan.secret_bindings,
            secret_values=plan.secret_values,
            pattern_counter=plan.pattern_counter,
            progress=progress_fn,
            baselines_dir=plan.baselines_dir,
            schemas_dir=plan.schemas_dir,
            resolve_actuator=lambda s: select_actuator_for_scenario(plan.backends, s),
            golden_context=plan.golden_context,
            lease_udid_spec=plan.udid_spec,
            on_score=_print_score if plan.score and first else None,
            trace_driver=plan.trace_driver,
            force_erase_on_retry=plan.force_erase_on_retry,
            cancelled=plan.cancelled,
            step_gate=plan.step_gate,
            hooks=plan.hooks,
            # Keeps one cell's hook logs and attached files from overwriting another's (BE-0546).
            evidence_prefix=prefix,
            conditions=plan.conditions,
        )
    finally:
        # The engine stays in the label: two web pools can differ only by it, and a shared label
        # would drop one pool's shutdown.
        close_pools({f"{k[0]} {','.join(k[1])} {k[2]}".rstrip(): v for k, v in pools.items()})


def _write_zip(manifest: Path) -> None:
    """Package the finished run into runs/<id>.zip, strictly after the verdict (BE-0060).

    A write failure (disk full, permissions) must not flip the verdict, so it warns on stderr rather
    than raising; stdout stays the PASS/FAIL line.
    """
    run_dir = manifest.parent
    zip_path = run_dir.parent / f"{run_dir.name}.zip"
    try:
        zip_path.write_bytes(archive_run_dir(run_dir))
        typer.echo(f"wrote {zip_path}", err=True)
    except OSError as e:
        typer.echo(f"warning: --zip failed ({e}); the run verdict stands", err=True)


def _upload_evidence(manifest: Path, evidence_store: str) -> None:
    """Upload the finished run tree to object storage, strictly after the verdict (BE-0110).

    object_store is imported lazily so the default path never loads the cloud SDKs. Any failure — a
    bad URI, a missing SDK, or missing/denied credentials — warns and never flips the exit code.
    """
    from bajutsu.common.run_meta.object_store import (
        object_store_from_uri,
        parse_store_uri,
        upload_tree,
    )

    run_dir = manifest.parent
    try:
        uri = parse_store_uri(evidence_store)
        summary = upload_tree(object_store_from_uri(uri), run_dir, uri.prefix)
    except Exception as e:  # noqa: BLE001  # a bad URI, a missing SDK, or missing/denied credentials — any of these
        # must warn, never flip the already-final verdict (BE-0110). Client construction (e.g. GCS
        # ADC) can raise SDK-specific errors, not just ValueError/ImportError.
        typer.echo(f"warning: --evidence-store failed ({e}); the run verdict stands", err=True)
    else:
        typer.echo(
            f"uploaded {summary.uploaded} file(s) to {evidence_store}"
            + (f"; {len(summary.failures)} failed" if summary.failures else ""),
            err=True,
        )
        for key, reason in summary.failures:
            typer.echo(f"  warning: upload failed for {key}: {reason}", err=True)


def _finish(
    plan: _RunPlan,
    results: list[RunResult],
    manifest: Path,
    not_applicable: Sequence[Mapping[str, str]] = (),
) -> None:
    """Emit the verdict and every post-verdict step, then exit with the machine-only code.

    Order is load-bearing: the PASS/FAIL verdict and exit code are decided first (machine-only, no
    LLM); `--zip` and `--evidence-store` run strictly after and can only warn, never flip the verdict
    (BE-0060/BE-0110). Not-applicable records (BE-0452) are listed apart; an invocation where every
    record is not applicable executed nothing, so it fails with "no run executed" rather than report
    green.
    """
    # Before the zip and the evidence store, so they carry it. A machine that holds an executor key
    # signs what it ran once the report has finished rewriting the manifest (BE-0581); it never
    # changes a result.
    attest_in_place(manifest.parent)
    for record in not_applicable:
        typer.echo(render_not_applicable(record))
    for missing in plan.rerun.not_found if plan.rerun is not None else ():
        typer.echo(f"not found: {not_found_name(missing)}\n  {NOT_FOUND_MESSAGE}")
    mask = _outbound_text(
        {name: setup.eff for name, setup in plan.targets.items()}, plan.secret_values
    )
    # The webhook and the CI job summary read each failure text outside the run directory (BE-0539).
    reported = [replace(r, failure=mask(r.failure)) if r.failure else r for r in results]
    ok = run_ok(results, not_applicable, plan.rerun)
    if plan.matrix is not None:
        passed = sum(1 for r in results if r.ok)
        typer.echo(
            f"{passed} passed, {len(results) - passed} failed, {len(not_applicable)} not applicable"
        )
        if not results:
            typer.echo("no run executed: every run was not applicable")
    # Annotations + summary in CI; a rerun's not-found cells annotate as the failures they are.
    github_actions.emit(
        reported,
        manifest.parent / "report.html",
        ok=ok,
        cancelled=run_cancelled(results, not_applicable, plan.rerun),
        unconfirmed=[
            (not_found_name(m), NOT_FOUND_MESSAGE)
            for m in (plan.rerun.not_found if plan.rerun is not None else ())
        ],
    )
    # Webhook: post-verdict notification (BE-0099).
    if plan.eff.notify:
        from bajutsu.run import notify

        # Actuator selection is per scenario (BE-0240), so report the distinct actuators that
        # actually ran — joined when a run mixed idb and XCUITest — not the single pool pick; fall
        # back to `plan.actuator` when every scenario failed before an actuator drove it. Reuses the
        # manifest's join so the dedup/order/empty-filter semantics live in one place (report/html.py
        # already imports it across the boundary the same way).
        ran = _run_backend(results)
        notify.emit(
            reported,
            run_id=plan.run_id,
            source_name=plan.source_name,
            backend=ran or plan.actuator,
            endpoints=plan.eff.notify,
            bindings=plan.secret_bindings,
            runs_dir=plan.runs_dir,
            not_applicable=not_applicable,
            ok=ok,
        )
    typer.echo(f"{'PASS' if ok else 'FAIL'}  {manifest}")
    if plan.zip_run:
        _write_zip(manifest)
    if plan.evidence_store:
        _upload_evidence(manifest, plan.evidence_store)
    # A failed teardown leaves every scenario's verdict alone and fails the run itself, as a failed
    # `beforeRun` does (BE-0491). Checked after `--zip` and `--evidence-store`, which a run whose
    # teardown misbehaved is exactly the run someone wants the evidence of.
    teardown = plan.hooks.finished if plan.hooks is not None else None
    if teardown is not None and not teardown.ok:
        typer.echo(f"afterRun failed: {mask(teardown.reason)}")
        raise typer.Exit(2)
    raise typer.Exit(0 if ok else 1)


class DeviceLogLevel(StrEnum):
    """The `--log-level` choices, which are `log stream --level`'s own values."""

    DEFAULT = "default"
    INFO = "info"
    DEBUG = "debug"


def _check_label(value: str) -> str:
    """Refuse an over-long `--label` while the command line is parsed (BE-0404 unit 2).

    Rejected, never truncated: an operator learns the label was refused instead of finding a
    silently shortened one in the history. Checked at parse time rather than in the body, so the
    public wrapper refuses it before it spawns the internal run (BE-0449).
    """
    if len(value) > MAX_LABEL_LENGTH:
        raise typer.BadParameter(
            f"a label must be at most {MAX_LABEL_LENGTH} characters", param_hint="--label"
        )
    return value


def device_demand(params: Mapping[str, Any]) -> dict[str, Any]:
    """What a run with the flags *params* takes from a lease broker, before any device exists.

    For each platform the worker's broker lends: how many devices one scenario needs at once
    (`pool_demand`), and the models the targets' `runsOn` names. Loads exactly as `run_body` does,
    and resolves no device (BE-0511).

    Args:
        params: The parsed flags of `bajutsu run`, keyed by `run_body`'s parameter names.

    Returns:
        ``{"pools": [{"platform", "count", "models", "unnamed"}], "workers": N}``.

    Raises:
        typer.Exit: The config or the scenarios do not load, as the run itself would report.
    """
    worker_file = params["worker_config"]
    worker = _load_device_worker_or_exit(Path(worker_file) if worker_file else None)
    files = list(params["scenario"] or [])
    flow_run = maestro_run_or_exit(
        Path(params["maestro"]) if params.get("maestro") else None,
        dump=bool(params.get("maestro_dump")),
        timeout=params.get("maestro_timeout"),
        while_max=params.get("maestro_while_max"),
        target_name=params["target_name"],
        scenario=files,
    )
    if flow_run is not None:
        files = [str(flow_run.flow)]
    explicit = bool(params["target_name"])
    primary = _resolve_primary_target(params["target_name"], files)
    erase = params["erase"]

    def load(target: str) -> tuple[LoadedConfig, Effective, list[Scenario]]:
        loaded, eff, _source, _engines = _resolve_config_and_engines(
            params["config"],
            target,
            offline=params["config_offline"],
            require_pinned=params["require_pinned_config"],
            headed=params["headed"],
            browser=params["browser"],
            browsers=params["browsers"],
            kind=params["kind"],
        )
        scenarios, *_rest = _load_scenarios(
            eff, files, target, config_dir=loaded.path.parent, maestro=flow_run
        )
        selected = _filter_scenarios(scenarios, params["tag"], params["exclude"], erase)
        return loaded, eff, selected

    loaded, eff, scenarios = load(primary)
    if not explicit and scenarios and not _uses_target(scenarios, primary):
        primary = scenarios[0].target_names[0]
        loaded, eff, scenarios = load(primary)
    # A scenario this worker cannot run fails without a device, so it adds no demand (BE-0450).
    failures = _worker_capability_failures(loaded, scenarios, eff, params["backend"], worker)
    scenarios = [s for i, s in enumerate(scenarios) if i not in failures]
    if not scenarios:
        return {"pools": [], "workers": 1}
    if not _uses_target(scenarios, primary):
        primary = scenarios[0].target_names[0]
        loaded, eff, _ = load(primary)

    target_effs = {
        name: _with_worker_device(_with_erase_flag(target_eff, erase), worker)
        for name, target_eff in _resolve_target_effs(loaded, scenarios, primary, eff).items()
    }
    used = list(dict.fromkeys(n for s in scenarios for n in (s.target_names or [primary])))
    actuators = {
        name: select_actuator(
            _worker_backends(_backends(params["backend"], target_effs[name].backend), worker)
        )
        for name in used
    }
    demand = pool_demand(scenarios, actuators)
    # A scenario that declares no target holds one device of the primary's pool.
    if any(not s.target_names for s in scenarios):
        demand.setdefault(actuators[primary], 1)

    pools: dict[str, dict[str, Any]] = {}
    for actuator, count in demand.items():
        platform = platform_of(actuator)
        if platform is None or platform not in (worker.platforms or ()):
            continue
        pool_effs = [target_effs[n] for n in used if actuators[n] == actuator]
        models = list(dict.fromkeys(m for e in pool_effs for m in declared_models(e)))
        # A target that names no model takes any borrowed device, unless another condition of its
        # own (a family, an OS range) may rule the named ones out: the broker then chooses one more
        # for each such device a scenario holds at once.
        unnamed = {
            n
            for n in used
            if actuators[n] == actuator
            and not declared_models(target_effs[n])
            and set(target_effs[n].conditions) - {"kind"}
        }
        extra = max(
            (sum(g[0] in unnamed for g in s.device_groups or [[primary]]) for s in scenarios),
            default=0,
        )
        pools[platform] = {
            "platform": platform,
            "count": count,
            "models": models,
            "unnamed": extra if models else 0,
        }
    return {"pools": list(pools.values()), "workers": max(1, params["workers"])}


class _LoadedRun(NamedTuple):
    """The config and filtered scenarios as one primary target resolves them."""

    loaded: LoadedConfig
    eff: Effective
    config_source: dict[str, str] | None
    engines: list[str]
    scenarios: list[Scenario]
    description: str | None
    source_name: str
    files: list[Path]
    plan_sources: dict[str, ScenarioPlanSource]


def run_body(  # noqa: PLR0915  # a flat sequence of setup steps, each already its own helper
    # --- Target & scenario selection ---
    target_name: str = typer.Option(
        "",
        "--target",
        help="the target to run against; required unless every --scenario file declares its own "
        "`targets:` (BE-0428), in which case --scenario is required in its place and the file's "
        "own names are resolved from the config",
    ),
    scenario: Annotated[
        list[str] | None,
        typer.Option(
            "--scenario",
            help=(
                "run only these *.yaml (repeat --scenario to run several in one process, sharing "
                "one warm runner); overrides the target's configured scenarios dir"
            ),
        ),
    ] = None,
    rerun_failed: str = typer.Option(
        "",
        "--rerun-failed",
        help="rerun the scenarios, data rows, and matrix cells that did not pass in an earlier run "
        "(a run id under --runs-dir, or an evidence-store URI such as s3://bucket/runs/<runId>), as "
        "a new run whose manifest records rerunOf. A cancelled cell and a not-applicable one count "
        "as not passing; a cell the current suite cannot match is listed as not found and fails the "
        "run. The earlier run is only read",
    ),
    maestro: Annotated[
        Path | None,
        typer.Option(
            "--maestro",
            help="run a Maestro flow file, translated deterministically into a scenario "
            "(BE-0567). Needs --target. A command with no faithful translation stops the run "
            "before any device starts",
        ),
    ] = None,
    maestro_dump: bool = typer.Option(
        False,
        "--maestro-dump",
        help="print the scenario --maestro translates to, as YAML, and exit without running",
    ),
    maestro_timeout: Annotated[
        float | None,
        typer.Option(
            "--maestro-timeout",
            help="seconds each translated auto-wait lasts (default: 7, Maestro's documented wait)",
        ),
    ] = None,
    maestro_while_max: Annotated[
        int | None,
        typer.Option(
            "--maestro-while-max",
            help="iteration bound for a translated `repeat` with `while`; such a loop is still "
            "refused until the bounded `while` step (BE-0566) exists",
        ),
    ] = None,
    backend: str = typer.Option(
        "",
        help="a check against the target's platform: the platform, its actuator name, or fake; "
        "one value, not a list",
    ),
    worker_config: WorkerConfigOption = None,
    tag: str = typer.Option(
        "", "--tag", help="comma list; run only scenarios with any of these tags"
    ),
    exclude: str = typer.Option(
        "", "--exclude", help="comma list; skip scenarios with any of these tags"
    ),
    # --- Backend & device selection ---
    udid: UdidOption = "booted",
    workers: int = typer.Option(1),
    erase: bool | None = typer.Option(
        None,
        "--erase/--no-erase",
        help="--erase makes every scenario's subject.reinstall `erase`; --no-erase lowers an `erase` to "
        "`clean` and leaves `overwrite` alone (default: the scenario's, then the target's, then "
        "`clean`)",
    ),
    ios_tipkit_handling: bool | None = typer.Option(
        None,
        "--ios-tipkit-handling/--no-ios-tipkit-handling",
        help="dismiss a blocking iOS TipKit tip, or keep it; sets every scenario's `tipKit` "
        "interrupts entry, over the scenario's own and the target's (default: off)",
    ),
    # --- Alerts, capture & logging ---
    system_alert_handling: bool | None = typer.Option(
        None,
        "--system-alert-handling/--no-system-alert-handling",
        help="turn the system-alert guard on or off for every scenario; on, it answers the "
        "`systemAlert` interrupts entries of the scenario and the target (default: on; the guard is "
        "fully deterministic and makes no model call)",
    ),
    alert_poll_interval: float | None = typer.Option(
        None,
        "--alert-poll-interval",
        help="seconds between the native system-alert presence queries (a scenario's own "
        "`systemAlert` entry wins; this wins over the target's)",
    ),
    log_predicate: str = typer.Option(
        "",
        "--log-predicate",
        help="NSPredicate replacing the default iOS deviceLog filter, which leaves out XCTest's "
        "accessibility-query trace; TRUEPREDICATE applies no filter, and --log-level still applies",
    ),
    log_subsystem: str = typer.Option(
        "", "--log-subsystem", help="os_log subsystem for appTrace (defaults to the app's bundleId)"
    ),
    # The enum is what makes typer offer and enforce the three choices; ruff's B008 only exempts an
    # option whose annotation it knows to be immutable, which an enum is to typer but not to ruff.
    log_level: DeviceLogLevel = typer.Option(  # noqa: B008  # typer reads options from defaults
        DeviceLogLevel.INFO, "--log-level", help="`log stream --level` for the iOS deviceLog"
    ),
    network: bool | None = typer.Option(
        None,
        "--network/--no-network",
        help="collect the app's network exchanges (for `request` assertions); iOS needs BajutsuKit "
        "in the app, web (Playwright) observes natively. Default: the target's "
        "`evidence.collectNetwork`, then on",
    ),
    progress: bool = typer.Option(
        False,
        "--progress/--no-progress",
        help="stream per-scenario/step progress to stderr as the run advances (used by the web UI)",
    ),
    score: bool = typer.Option(
        False,
        "--score/--no-score",
        help="print the app's entry-screen convention score (doctor's Ready/Partial/Blocked grade) "
        "to stderr, computed from this run's own first launch — so CI reads the tell without a "
        "separate `doctor` that cold-spawns a second runner. Diagnostic only; never affects pass/fail",
    ),
    trace_driver: bool = typer.Option(
        False,
        "--trace-driver",
        help="write <sid>/driver_trace.json per scenario, recording every Python<->driver call — "
        "the driver method invoked, its host-device round trips, and (on Android) which fell back "
        "to a subprocess — plus the evidence writes and the iOS runner's own phase timings, "
        "attributed to the step it happened during. Diagnostic only; never "
        "affects pass/fail",
    ),
    step: bool = typer.Option(
        False,
        "--step",
        help="debug one scenario: stop before each step at a prompt (next / continue / quit, plus "
        "`repl` commands such as tree and tap). A command that acts on the app makes the run fail "
        "whatever its assertions say. Needs a terminal, one scenario, and one engine",
    ),
    break_at: Annotated[
        list[str] | None,
        typer.Option(
            "--break",
            help="stop at this step — its `name`, or its index as a failure reason shows it "
            "(`step 3 (tap): …`) — and run freely until then. Repeatable; implies the prompt",
        ),
    ] = None,
    break_on_fail: bool = typer.Option(
        False,
        "--break-on-fail",
        help="stop at the prompt when a step fails, while its screen is still up; implies the prompt",
    ),
    touch_markers: bool = typer.Option(
        False,
        "--touch-markers/--no-touch-markers",
        help="draw a marker at each touch the app receives, so the recorded video and each step's "
        "screenshot show where the gesture landed. Needs an app that links BajutsuKit; the marker "
        "is a layer, never an accessibility element, so no selector can see it. No assertion reads "
        "the markers. A scenario carrying a `visual` assertion hides them for that one capture over "
        "the in-app control channel, which the app must be built to carry; where that channel is "
        "unavailable (no network collection, or a run or scenario on a non-xcuitest actuator) this "
        "flag draws no markers for that scenario at all. Not verdict-neutral where the channel is "
        "armed: a command the app never acknowledges fails that scenario",
    ),
    # --- Baseline / schema / golden directory overrides ---
    baselines: str = typer.Option(
        "",
        "--baselines",
        help="directory of baseline images for `visual` assertions; overrides the target's "
        "paths.baselines (default: paths.baselines, then baselines/ beside the scenario)",
    ),
    schemas: str = typer.Option(
        "",
        "--schemas",
        help="directory of JSON Schema files for `responseSchema` assertions; overrides the "
        "target's paths.schemas (default: paths.schemas, then schemas/ beside the scenario)",
    ),
    goldens: str = typer.Option(
        "",
        "--goldens",
        help="directory of golden JSON files for `golden` assertions (BE-0006); overrides the "
        "target's paths.goldens (default: paths.goldens, then goldens/ beside the scenario)",
    ),
    # --- Browser & engine selection ---
    headed: bool | None = typer.Option(
        None,
        "--headed/--no-headed",
        help="web backend: show the browser (headed, slow-motion) instead of headless; overrides "
        "the target's driver.headless (default: headless)",
    ),
    browser: str = typer.Option(
        "",
        "--browser",
        help=f"web backend: browser to drive — {' / '.join(BROWSER_KINDS)}; "
        "overrides the target's runsOn.browser.kind (default: chromium)",
    ),
    browsers: str = typer.Option(
        "",
        "--browsers",
        help=f"web backend: run the cross-browser matrix — a comma list of engines "
        f"({','.join(BROWSER_KINDS)}) that overrides the target's runsOn.browser.kind; each "
        "scenario runs once per engine and the run is green only if every engine passes "
        "(all-must-pass). A single engine equals --browser",
    ),
    kind: str = typer.Option(
        "",
        "--kind",
        help="iOS and Android: run only these of the target's runsOn.<platform>.kind — simulator / "
        "device on iOS, emulator / device on Android, or a comma list; one run per named kind. A "
        "target whose kind is any takes one kind. A kind the target does not declare exits 2 "
        "(default: every listed kind)",
    ),
    rebuild: bool = typer.Option(
        False,
        "--rebuild",
        help="run subject.build for every target the run drives, before the run, even when its "
        "built app (subject.path) already exists, so a source change is never tested against a "
        "stale build; each target builds once. Exits 2 when the primary target declares no "
        "subject.build (default: build only a missing app)",
    ),
    # --- Reporting & output ---
    zip_run: bool = typer.Option(
        False,
        "--zip",
        help="after the run, also write runs/<id>.zip — one portable artifact (report + evidence) "
        "for CI upload or sharing; runs after the verdict, so it can't affect pass/fail",
    ),
    runs_dir: str = typer.Option(
        DEFAULT_RUNS_DIR,
        "--runs-dir",
        help="directory to write the run tree into (default: ./runs). Lets a caller run from one "
        "working directory but persist the run elsewhere — e.g. serve running an uploaded bundle "
        "from its extracted dir while keeping the run in serve's store (BE-0073)",
    ),
    evidence_store: str = typer.Option(
        "",
        "--evidence-store",
        envvar="BAJUTSU_EVIDENCE_STORE",
        help="after the run, upload the run tree to object storage at this URI "
        "(s3://bucket/prefix or gs://bucket/prefix); the upload path picks the cloud lifecycle "
        "policy. Runs after the verdict, so an upload failure can't affect pass/fail (BE-0110). "
        "Needs the s3 or gcs extra",
    ),
    config_origin: ConfigSourceOption = "operator",
    scenario_source: str = typer.Option(
        "",
        "--scenario-source",
        hidden=True,
        help="where the scenario files came from when not the config's own source: a label the "
        "worker sets, which judges the scenario's own hook commands (BE-0501)",
    ),
    # --- Config sourcing ---
    config: ConfigOption = DEFAULT_CONFIG,
    label: str = typer.Option(
        "",
        "--label",
        callback=_check_label,
        help="tag this run's history entry with a short free-text label, so runs of two configs "
        "stay readable apart (BE-0404). Opaque to the tool — never parsed or matched against "
        "config; defaults to the config's own name",
    ),
    config_offline: bool = typer.Option(
        False,
        "--config-offline",
        help="for a Git --config: use the cache, never touch the network (needs a pinned @<sha>)",
    ),
    require_pinned_config: bool = typer.Option(
        False,
        "--require-pinned-config",
        help="for a Git --config: fail unless it pins a commit SHA (a branch/tag can move — for a gate)",
    ),
) -> None:
    """Run a scenario deterministically.

    Pass/fail is machine-only, and `run` reaches no model: the alert guard (on unless
    `--no-system-alert-handling`) only clears an OS prompt that blocked a step, answering the
    scenario's and the target's `systemAlert` interrupts entries.
    """
    # Taken out of the environment before anything is spawned, so no command or nested run sees it.
    assigned_run_id = os.environ.pop(ASSIGNED_RUN_ID_ENV, None)
    # Resolve the run's inputs from the flags — each step is an independently testable helper — then
    # assemble the plan and hand it to dispatch/finish. `run` itself stays a thin sequence.
    #
    # `--target` may be omitted for a run driven entirely by self-declaring scenarios (BE-0428), so
    # the primary target is resolved first, from the flag or from the `--scenario` files themselves;
    # everything below — the config load, the pool, the evidence dirs — is unchanged once it has one.
    rerun_run, target_name, browsers = _prepare_rerun(
        rerun_failed,
        Path(runs_dir),
        target_name=target_name,
        scenario=scenario or [],
        browser=browser,
        browsers=browsers,
    )
    explicit_target = bool(target_name)
    flow_run, scenario, target_name = _maestro_or_dump(
        maestro_run_or_exit(
            maestro,
            dump=maestro_dump,
            timeout=maestro_timeout,
            while_max=maestro_while_max,
            target_name=target_name,
            scenario=scenario or [],
        ),
        scenario,
        dump=maestro_dump,
        config=config,
        target_name=target_name,
        offline=config_offline,
        require_pinned=require_pinned_config,
    )
    worker = _load_device_worker_or_exit(worker_config)
    _reject_url_udid(udid)

    def load_under(primary: str) -> _LoadedRun:
        # The config and the filtered scenarios as *primary* resolves them: its setup runs at load
        # and its run defaults feed the filter, so a changed primary reloads both.
        loaded, eff, config_source, engines = _resolve_config_and_engines(
            config,
            primary,
            offline=config_offline,
            require_pinned=require_pinned_config,
            headed=headed,
            browser=browser,
            browsers=browsers,
            kind=kind,
        )
        scenarios, description, source_name, files, plan_sources = _load_scenarios(
            eff, scenario or [], primary, config_dir=loaded.path.parent, maestro=flow_run
        )
        # Before the self-declaring check below, so a file the collected cells never named cannot
        # refuse the rerun.
        scenarios = rerun_run.select(scenarios)
        scenarios = _filter_scenarios(
            scenarios,
            tag,
            exclude,
            erase,
            ios_tipkit_handling,
            eff.run_defaults.ios_tip_kit_handling,
            check=lambda selected: _check_preconditions_or_exit(
                loaded, selected, primary, eff, erase=erase
            ),
            check_all=lambda everything, selected: _reject_unmet_hook_conditions(
                loaded, everything, primary, selected=selected
            ),
            # A rerun asked for cells it may not find: that is a run to record, not a usage error.
            allow_empty=bool(rerun_run.not_found),
        )
        return _LoadedRun(
            loaded,
            eff,
            config_source,
            engines,
            scenarios,
            description,
            source_name,
            files,
            plan_sources,
        )

    (
        loaded,
        eff,
        config_source,
        engines,
        scenarios,
        description,
        source_name,
        files,
        plan_sources,
    ) = load_under(target_name)
    rerun_run.stop_if_nothing_selected(
        scenarios,
        eff,
        runs_dir=Path(runs_dir),
        source_name=source_name,
        description=description,
        plan_sources=plan_sources,
        config_source=config_source,
        label=label,
        assigned_run_id=assigned_run_id,
    )
    if not explicit_target and scenarios and not _uses_target(scenarios, target_name):
        # The primary inferred from the first file's first target belongs to a scenario `--tag` /
        # `--exclude` just selected away, so no scenario left drives it: re-infer it from the first
        # one left, the same rule over the scenarios this run attempts. Kept, it would be resolved
        # and acquired anyway, and `--backend` checked against a platform the run never drives.
        target_name = scenarios[0].target_names[0]
        (
            loaded,
            eff,
            config_source,
            engines,
            scenarios,
            description,
            source_name,
            files,
            plan_sources,
        ) = load_under(target_name)
    step_cancel = _LateCancel()
    step_gate = _build_step_gate(
        step=step,
        break_at=break_at or [],
        break_on_fail=break_on_fail,
        scenarios=scenarios,
        engines=engines,
        workers=workers,
        cancelled=step_cancel,
    )
    # After filtering, so `--tag`/`--exclude` selecting away a self-declaring scenario in a suite
    # leaves the rest of the suite resolving exactly as it did before that file was added (BE-0428)
    # — these checks speak about the scenarios this run will actually attempt.
    if not scenario:
        _reject_self_declaring_in_dir(scenarios, target_name)
    _check_target_membership(scenarios, target_name, explicit=explicit_target)
    _reject_legacy_without_target(scenarios, target_name, explicit=explicit_target)
    # The run keeps every scenario so each failed one is still reported, in declaration order; the
    # checks and device acquisition below see only the runnable ones (BE-0450).
    all_scenarios = scenarios
    worker_failures = _worker_capability_failures(loaded, scenarios, eff, backend, worker)
    if worker_failures and len(worker_failures) == len(scenarios):
        for i, reason in sorted(worker_failures.items()):
            typer.echo(f"{scenarios[i].name}: {reason}")
        raise typer.Exit(2)
    scenarios = [s for i, s in enumerate(scenarios) if i not in worker_failures]
    if worker_failures and not _uses_target(scenarios, target_name):
        # The primary was inferred from (or named for) scenarios that just failed, and no runnable
        # one uses it: acquiring it would exit 2 on the very target the worker already ruled out,
        # taking the runnable rest down with it. Every remaining scenario declares its own targets
        # here, so the first one's first name is the primary they share with the inferred path.
        target_name = scenarios[0].target_names[0]
        # Reload under the new primary: the first load applied the old primary's setup and the
        # filter baked in its run defaults. Every scenario here declares its own targets, which
        # alone decide the worker check, so the recomputed failures are the same set.
        (
            loaded,
            eff,
            config_source,
            engines,
            scenarios,
            description,
            source_name,
            files,
            plan_sources,
        ) = load_under(target_name)
        all_scenarios = scenarios
        worker_failures = _worker_capability_failures(loaded, scenarios, eff, backend, worker)
        scenarios = [s for i, s in enumerate(scenarios) if i not in worker_failures]
    # An `appium` environment hands its grid to the targets of its platform (BE-0452), before any
    # check below reads which route a target's device takes.
    target_effs = {
        name: _with_worker_device(_with_erase_flag(target_eff, erase), worker)
        for name, target_eff in _resolve_target_effs(
            loaded, scenarios, target_name, eff, headed=headed, browser=browser
        ).items()
    }
    eff = target_effs.get(target_name, eff)
    _reject_two_grid_targets(scenarios, target_effs, target_name)
    # Every declared target's own `secrets` names, not only the primary's — a `${secrets.X}` a step
    # routed elsewhere uses may be declared only on that target's own config (BE-0428).
    secret_bindings, secret_values, unbound_secrets = _scoped_secrets(
        target_effs.values(), config_origin, worker
    )
    # Before any build: the worker's command policy decides whether the config's builds, server, and
    # runner build run here (BE-0492).
    gate = _install_command_gate_or_exit(
        config_origin,
        worker,
        config_dir=loaded.root or eff.base_dir,
        secret_values=secret_values,
        scenario_source=scenario_source,
        # A hooks component under the scenarios' own suite root came with the scenario files
        # (BE-0512). One elsewhere under the config directory is judged by the stricter of the two
        # sources.
        client_roots=[_ref_root(eff, scenario or [], files)],
    )
    # A hook command the policy refuses — or one it sandboxes with no `hooks.sandbox` block to run
    # it in — fails the run here, before any build or device reservation, rather than after every
    # target's device is held (BE-0492, BE-0491). Every declared entry is checked, whether or not
    # its `on` will match the verdict.
    effs = {**target_effs, target_name: eff}
    if (refusal := run_hook_refusal(scenarios, effs, target_name, gate)) is not None:
        _fail_before_scenarios(
            _UnstartedRun(
                eff=eff,
                scenarios=all_scenarios,
                runs_dir=Path(runs_dir),
                run_id=_take_run_id(runs_dir, assigned_run_id),
                secret_values=secret_values,
                source_name=source_name,
                description=description,
                plan_sources=plan_sources,
                config_source=config_source,
                label=label,
                gate=gate,
                unbound_secrets=unbound_secrets,
                target_effs=effs,
                # No matrix was planned before the refusal, so nothing can be called unformed:
                # `self.not_found` is all this run knows.
                rerun=rerun_run.record([], None),
            ),
            refusal,
        )
    _reject_bad_run_setup(
        target_effs,
        effs,
        scenarios,
        all_scenarios,
        engines,
        target_name,
        flags=_RunFlags(headed=headed, browser=browser, browsers=browsers, kind=kind),
    )
    # Built only now, once `--tag` / `--exclude` and the worker check have settled the primary: an
    # inferred primary of a scenario selected away is never built (an iOS app on a Linux lane).
    rebuilt: set[str] = set()
    _build_targets_or_exit(
        {**target_effs, target_name: eff},
        target_name,
        checkout_root=loaded.root,
        rebuild=rebuild,
        built=rebuilt,
        worker=worker,
    )
    _reject_bad_device_groups(
        scenarios,
        target_effs,
        checkout_root=loaded.root,
        rebuild=rebuild,
        built=rebuilt,
        worker=worker,
    )
    # Where this target's devices come from is a seam (BE-0236): the provider `acquire` returns the
    # udid spec the lanes resolve against (the `--udid` flag verbatim for the default local provider,
    # a reserved serial / endpoint for a device cloud) plus what it already did to the device
    # (`provision`). Acquired before the `try` so its release runs even on a setup-time error below;
    # off the run/CI verdict path — no LLM, no assertion input. Once per declared target, since the
    # provider — like the actuator and the device lanes it feeds — is per-target config (BE-0428).
    #
    # Web has no simctl udid: `--workers N` is N near-free BrowserContext lanes (BE-0054); for
    # idb, `--udid` is a concrete comma list capped to the pool size. (The "booted" default is
    # unused on web.) How a device handle resolves is the platform's, behind the Environment seam
    # (BE-0256): Android via adb, the iOS family via simctl — no `actuator == "adb"` branch here.
    fake = [b.strip() for b in backend.split(",") if b.strip()] == ["fake"]
    engine_flag = bool(browser or engines)
    if not fake:
        _reject_unmatchable_conditions(
            scenarios, target_effs, target_name, engines, engine_flag=engine_flag
        )
    _reject_unshareable_groups(scenarios, target_effs, backend, engines, udid, worker)
    setups = _acquire_targets(target_effs, backend, engines, udid, workers, worker)
    primary = setups[target_name]
    actuator, backends = primary.actuator, primary.backends
    udids = primary.udids
    lease = primary.device
    try:
        # Every target's device is already reserved by here, so a rejection past this point must
        # still release them — including this one, which can exit 2 on a pool too small for the
        # scenario's own target count (BE-0428).
        _reject_incompatible_actuator_sharing(setups)
        _reject_preinstalled_group_builds(scenarios, setups)
        # Decided per target from its resolved actuator, so a target the fake driver runs reads no
        # device whichever way it came to the fake actuator.
        matrix = _plan_device_runs(
            all_scenarios,
            setups,
            target_name,
            engine_flag=engine_flag,
            skip=worker_failures,
            step_gate=step_gate,
            allow=rerun_run.allow(),
        )
        workers = _single_worker_for_webcam(
            scenarios, eff, _resolve_multi_target_workers(scenarios, setups, primary.workers)
        )
        alert_guard_for = _alert_guard_factory(
            eff,
            enabled=resolve_system_alert_handling_flag(system_alert_handling),
            flag_poll_interval=alert_poll_interval,
        )
        # Network collection resolves `--network/--no-network` over the target's
        # `evidence.collectNetwork`, then on (BE-0177); the resolved bool baked into mocks and the plan
        # drives collection and `request` waits.
        network = _resolve_network(network, eff.run_defaults.network)
        _apply_mocks(scenarios, network)
        # `backends`, never the run-level `actuator` resolved above: the predicate has to ask the
        # same selector the run loop resolves each scenario's actuator with (`_channel_available_for`).
        _apply_touch_markers(
            scenarios,
            touch_markers,
            channel_available=_channel_available_for(backends, network),
            target_launch_env=eff.launch_env,
        )
        _arm_mock_swaps(
            scenarios,
            channel_available=_channel_available_for(backends, network),
            target_launch_env=eff.launch_env,
        )
        baselines_dir, schemas_dir, gc = _resolve_evidence_dirs(
            baselines, schemas, goldens, eff, files[0]
        )
        # The run id is settled before the hook session, which stamps it into every command's
        # `BAJUTSU_RUN_ID` and names the raw area the commands write their output and logs to.
        # One match counter per run (BE-0539), handed to every site that builds a redactor.
        run_id, pattern_counter = _take_run_id(runs_dir, assigned_run_id), PatternCounter()
        hook_session, conditions = _hook_session_or_exit(
            {**target_effs, target_name: eff},
            run_id=run_id,
            runs_dir=Path(runs_dir),
            gate=gate,
            worker=worker,
            secret_values=secret_values,
            pattern_counter=pattern_counter,
            base_dir=loaded.root or eff.base_dir,
            scenario_targets=sandbox_targets(scenarios, target_name),
            component_targets=component_targets(scenarios, target_name),
            # The whole selection, a scenario the worker's capability check failed included: what a
            # run-level `when` sees depends on the files and the flags, never on the worker.
            tags=run_tags(all_scenarios, target_name),
            masked_names=context_hook_names([*target_effs.values(), eff], all_scenarios),
            conditions=_run_conditions_or_exit(
                {**target_effs, target_name: eff},
                setups,
                all_scenarios,
                target_name,
                network=network,
                skip=worker_failures,
            ),
        )
        rerun_run.warn_changed_definitions(
            eff,
            all_scenarios,
            {**target_effs, target_name: eff},
            skip=worker_failures,
            conditions=conditions,
        )
        # Answer a `SIGTERM` by asking the run to stop at its next safe boundary instead of dying
        # where it stands, leaving no manifest, no report, and no history row (BE-0370). The window
        # covers `_finish` too: the `FAIL <manifest>` line it prints is what `serve` reads this run's
        # id from, so a hard kill between the report and that line would still lose the run.
        with graceful_sigterm() as cancelled:
            _bind_cancel(step_cancel, hook_session, cancelled)
            plan = _RunPlan(
                eff=eff,
                config_source=config_source,
                target_name=target_name,
                targets=setups,
                scenarios=all_scenarios,
                description=description,
                source_name=source_name,
                plan_sources=plan_sources,
                engines=engines,
                actuator=actuator,
                backends=backends,
                udids=udids,
                udid_spec=lease.udid_spec,
                workers=workers,
                provision=lease.provision,
                alert_guard_for=alert_guard_for,
                baselines_dir=baselines_dir,
                schemas_dir=schemas_dir,
                golden_context=gc,
                secret_bindings=secret_bindings,
                secret_values=secret_values,
                run_id=run_id,
                runs_dir=Path(runs_dir),
                network=network,
                log_predicate=log_predicate,
                log_subsystem=log_subsystem,
                log_level=log_level.value,
                progress=progress,
                zip_run=zip_run,
                label=label,
                evidence_store=evidence_store,
                command_gate=gate,
                unbound_secrets=unbound_secrets,
                hooks=hook_session,
                conditions=conditions,
                score=score,
                trace_driver=trace_driver,
                step_gate=step_gate,
                # `erase` is the pre-`_filter_scenarios` CLI flag: None (unset) and explicit `--erase` both
                # mean "no operator opt-out", only `--no-erase` (False) does.
                force_erase_on_retry=erase is not False,
                cancelled=cancelled,
                worker_failures=worker_failures,
                matrix=matrix,
                pattern_counter=pattern_counter,
                rerun=rerun_run.record(all_scenarios, matrix),
                engine_scenarios=rerun_run.engine_scenarios(all_scenarios, engines),
            )
            # No usage ledger and no token accounting here: since BE-0402 removed the alert guard's
            # vision fallback, nothing in `run` can reach a model, so there is nothing to attribute.
            results, manifest, not_applicable = _dispatch(plan)
            if step_gate is not None:
                for unreached in step_gate.unreached_breaks():
                    typer.echo(f"breakpoint never reached: {unreached}", err=True)
            _finish(plan, results, manifest, not_applicable)
    finally:
        # Hand every target's device back to its provider (a no-op for the local one), even on
        # failure so a reserved cloud device is never leaked (BE-0236).
        _release_devices(setups)


def run(ctx: typer.Context, **params: Any) -> None:
    """The public `bajutsu run`: execute the run body as a one-shot job (BE-0449).

    Takes exactly the body's flags (`_share_signature`), and passes on every one the caller gave on
    the command line to the internal run module, which the one-shot worker path spawns with this
    process's standard streams. A default, or a value read from an environment variable, is left for
    the internal run to resolve the same way from the environment it inherits. The PASS or FAIL
    line, the progress on standard error, and an interactive `--step` prompt therefore behave as
    they did in one process. The body keeps every check of its own, the refusal of a device-cloud
    `--worker-config` among them, so each stays in one place. A SIGINT, SIGTERM, or SIGHUP cancels
    the run as a served cancel does; the exit code is the run's, or 128 plus the signal number.
    On Windows the body runs in this process instead, with no wrapper.
    """
    if os.name == "nt":
        # The wrapper's process-group relay, Ctrl-Z handling, and liveness pipe are POSIX-only, so
        # on Windows (where the web backend runs) the body runs in this process, as before BE-0449.
        run_body(**params)
        return
    from bajutsu.serve._cli_flags import option_args
    from bajutsu.serve.server.one_shot import local_run_spec, run_spec_once

    given = {name: value for name, value in params.items() if _from_command_line(ctx, name)}
    spec = local_run_spec(option_args("run", given))
    raise typer.Exit(
        run_spec_once(spec, worker_config=None, apply_worker_config=False, keep_caller_path=True)
    )


def _from_command_line(ctx: typer.Context, name: str) -> bool:
    """Whether the caller typed option *name*, rather than leaving its default or environment value.

    Compared by name: Typer vendors its own Click, whose `ParameterSource` enum is not public API,
    while `Context.get_parameter_source` is.
    """
    source = ctx.get_parameter_source(name)
    return source is not None and source.name == "COMMANDLINE"


def _share_signature(wrapper: Callable[..., None], body: Callable[..., None]) -> None:
    """Give *wrapper* the signature of *body*, led by a `typer.Context`, so both share one flag set.

    Typer reads a command's options from its signature and their types from its annotations, so
    copying both makes the wrapper's flag surface the body's by definition. The context lets the
    wrapper ask which options the caller typed.
    """
    body_sig = inspect.signature(body, eval_str=True)
    hints = typing.get_type_hints(body, include_extras=True)
    hints.pop("return", None)
    ctx_param = inspect.Parameter(
        "ctx", inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=typer.Context
    )
    # `inspect.signature` reads `__signature__` from the instance dict; a `Callable` has no such
    # declared attribute, so it is set through `__dict__`.
    wrapper.__dict__["__signature__"] = body_sig.replace(
        parameters=[ctx_param, *body_sig.parameters.values()]
    )
    wrapper.__annotations__ = {"ctx": typer.Context, **hints, "return": None}


_share_signature(run, run_body)


def register(app: typer.Typer) -> None:
    """Register this command on the Typer app."""
    # The body's docstring is the command's help, so `bajutsu run --help` reads as it always has.
    app.command(help=inspect.getdoc(run_body))(run)
