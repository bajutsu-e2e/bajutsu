"""Dispatch a planned run onto its device pools, and report how it ended."""

from __future__ import annotations

import logging
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn, cast

if TYPE_CHECKING:
    from bajutsu.common.doctor import Score


import typer

from bajutsu.cli._shared import (
    _log_subsystem_default,
    _resolve_browser,
    close_pools,
)
from bajutsu.common.backends import (
    ensure_web_runtime,
    select_actuator_for_scenario,
)
from bajutsu.common.cancellation import (
    CANCELLED_FAILURE,
    cancelled_teardown_seconds,
    grace_seconds,
)
from bajutsu.common.capability.command_gate import CommandGate
from bajutsu.common.capability.command_policy import OPERATOR
from bajutsu.common.config import (
    Effective,
)
from bajutsu.common.devices import errors as device_errors
from bajutsu.common.evidence.patterns import PatternCounter, PatternMasker
from bajutsu.common.orchestrator import (
    RunResult,
)
from bajutsu.common.platform_lifecycle import ProvisionProfile
from bajutsu.common.report import ScenarioPlanSource
from bajutsu.common.report.manifest import (
    RerunRecord,
)
from bajutsu.common.run_identity.stamp import read_run_identity
from bajutsu.common.runner import (
    EvidenceDirs,
    ReportMeta,
    RunOptions,
    device_pool,
    prepare_run_dir,
    report_run_matrix,
    reroot_evidence,
    run_all,
    run_and_report,
    run_matrix_and_report,
)
from bajutsu.common.runner.hook_session import HookSession
from bajutsu.common.runner.types import LeaseFn, TargetPool
from bajutsu.common.scenario import (
    RedactPattern,
    Scenario,
)
from bajutsu.run import abort
from bajutsu.run.device_matrix import (
    Cell,
    DeviceMatrix,
    apply_kind,
    not_applicable_record,
    participants_of,
)
from bajutsu.run.plan import _RunPlan

# The command's own logger name, so a filter on it still sees what moved out of `cli.py`.
_logger = logging.getLogger("bajutsu.run.cli")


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


def _report_meta(plan: _RunPlan) -> ReportMeta:
    """What every report of *plan* records about the run's origin."""
    return ReportMeta(
        source_name=plan.source_name,
        description=plan.description,
        plan_sources=plan.plan_sources,
        config_source=plan.config_source,
        identity=plan.identity,
        command_executions=plan.command_gate.records,
        unbound_secrets=plan.unbound_secrets,
        label=plan.label or None,
        rerun=plan.rerun,
    )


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
            secret_values=plan.secret_values,
            pattern_counter=plan.pattern_counter,
            meta=_report_meta(plan),
            worker_failures=plan.worker_failures,
            hooks=plan.hooks,
            conditions=plan.conditions,
            cancelled=plan.cancelled,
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
        options=RunOptions(
            secret_values=run.secret_values,
            hooks=run.hooks,
            worker_failures=dict.fromkeys(range(len(run.scenarios)), message),
            pattern_counter=run.pattern_counter,
            patterns=patterns,
        ),
        meta=ReportMeta(
            source_name=run.source_name,
            description=run.description,
            plan_sources=run.plan_sources,
            config_source=run.config_source,
            command_executions=run.gate.records if run.gate is not None else None,
            unbound_secrets=run.unbound_secrets,
            label=run.label or None,
            rerun=run.rerun,
        ),
    )
    typer.echo(PatternMasker(patterns).mask(message))
    typer.echo(f"FAIL  {manifest}")
    raise typer.Exit(exit_code)


def _open_pool(
    plan: _RunPlan,
    eff: Effective,
    udids: list[str],
    backends: list[str],
    run_dir: Path,
    provision: ProvisionProfile,
) -> tuple[LeaseFn, Callable[[], None]]:
    """A device pool carrying *plan*'s capture settings, over *udids* driven as *eff* says."""
    return device_pool(
        udids,
        backends,
        eff,
        run_dir,
        network=plan.network,
        log_predicate=plan.log_predicate or None,
        log_subsystem=plan.log_subsystem or _log_subsystem_default(eff),
        log_level=plan.log_level,
        secret_values=plan.secret_values,
        provision=provision,
        identity=plan.identity,
        pattern_counter=plan.pattern_counter,
    )


def _run_options(plan: _RunPlan, progress_fn: Callable[[str], None] | None) -> RunOptions:
    """The options every dispatch path shares; each `replace`s in what its own shape adds."""
    return RunOptions(
        alert_guard_for=plan.alert_guard_for,
        workers=plan.workers,
        bindings=plan.secret_bindings,
        secret_values=plan.secret_values,
        pattern_counter=plan.pattern_counter,
        progress=progress_fn,
        worker_failures=plan.worker_failures,
        # `--score`: fold doctor's entry-screen grade into this run's own first lease, so CI reads
        # the Ready/Partial/Blocked tell without a separate `doctor` that cold-spawns a second
        # XCUITest runner. Off by default, so an ordinary run is unchanged.
        on_score=_print_score if plan.score else None,
        trace_driver=plan.trace_driver,
        force_erase_on_retry=plan.force_erase_on_retry,
        cancelled=plan.cancelled,
        hooks=plan.hooks,
        conditions=plan.conditions,
    )


def _evidence_dirs(plan: _RunPlan, run_dir: Path | None = None) -> EvidenceDirs:
    """*plan*'s reference directories, writing evidence under *run_dir*."""
    return EvidenceDirs(
        run_dir=run_dir,
        baselines_dir=plan.baselines_dir,
        schemas_dir=plan.schemas_dir,
        golden_context=plan.golden_context,
    )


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
            pools[setup.actuator] = _open_pool(
                plan,
                setup.eff,
                setup.udids,
                setup.backends,
                plan.runs_dir / plan.run_id,
                setup.device.provision,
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
            options=replace(
                _run_options(plan, progress_fn),
                targets={
                    name: TargetPool(
                        eff=setup.eff,
                        lease=pools[setup.actuator][0],
                        actuator=setup.actuator,
                        udid_spec=setup.device.udid_spec,
                    )
                    for name, setup in plan.targets.items()
                },
                # Per-scenario actuator selection (BE-0240): the pipeline preflights, and the pool
                # leases, the cheapest actuator each scenario can run on — a single
                # `[xcuitest]`/`[web]` pin still collapses to that one actuator; a multi-actuator
                # platform escalates only the scenarios that need it (iOS is single-actuator since
                # BE-0290, so `[ios]` collapses too).
                resolve_actuator=lambda s: select_actuator_for_scenario(plan.backends, s),
                lease_udid_spec=plan.udid_spec,
                step_gate=plan.step_gate,
            ),
            dirs=_evidence_dirs(plan),
            meta=_report_meta(plan),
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
        lease, shutdown = _open_pool(
            plan, eff_e, plan.udids, plan.backends, engine_run_dir, plan.provision
        )
        scenarios, failures = _engine_slice(plan, engine)
        try:
            return run_all(
                eff_e,
                scenarios,
                lease,
                # Each engine pass runs the scenarios again, so each runs their own
                # `beforeScenario` / `afterScenario`; the run-level pair wraps every pass once. The
                # engine names the pass's own evidence subdirectory, so one pass's hook logs never
                # overwrite another's — the same split its other evidence already gets. Each pass
                # also scores its own entry screen once (`--score`).
                replace(
                    _run_options(plan, progress_fn),
                    actuator=plan.actuator,
                    worker_failures=failures,
                    evidence_prefix=engine,
                ),
                _evidence_dirs(plan, engine_run_dir),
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
        secret_values=plan.secret_values,
        pattern_counter=plan.pattern_counter,
        meta=_report_meta(plan),
        cancelled=plan.cancelled,
        worker_failures=plan.worker_failures,
        hooks=plan.hooks,
        conditions=plan.conditions,
        engine_scenarios=plan.engine_scenarios,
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
        secret_values=plan.secret_values,
        pattern_counter=plan.pattern_counter,
        meta=_report_meta(plan),
        worker_failures=plan.worker_failures,
        hooks=plan.hooks,
        conditions=plan.conditions,
        cancelled=plan.cancelled,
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
            pools[keys[name]] = _open_pool(
                plan,
                effs[name],
                list(keys[name][1]),
                setup.backends,
                run_dir,
                setup.device.provision,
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
            replace(
                _run_options(plan, progress_fn),
                targets={
                    name: TargetPool(
                        eff=effs[name],
                        lease=pools[keys[name]][0],
                        actuator=plan.targets[name].actuator,
                        udid_spec=plan.targets[name].device.udid_spec,
                    )
                    for name in names
                },
                workers=workers,
                # `_dispatch_runs` reports the worker-failed scenarios itself, and the run-wide
                # indexes do not match a cell's own numbering.
                worker_failures=None,
                resolve_actuator=lambda s: select_actuator_for_scenario(plan.backends, s),
                lease_udid_spec=plan.udid_spec,
                on_score=_print_score if plan.score and first else None,
                step_gate=plan.step_gate,
                # Keeps one cell's hook logs and attached files from overwriting another's (BE-0546).
                evidence_prefix=prefix,
            ),
            _evidence_dirs(plan, run_dir),
        )
    finally:
        # The engine stays in the label: two web pools can differ only by it, and a shared label
        # would drop one pool's shutdown.
        close_pools({f"{k[0]} {','.join(k[1])} {k[2]}".rstrip(): v for k, v in pools.items()})
