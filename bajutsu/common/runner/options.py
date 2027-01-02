"""The bundles the run pipeline's entry points take in place of long argument lists."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bajutsu.common.assertions import GoldenContext
from bajutsu.common.cancellation import CancelSource, not_cancelled
from bajutsu.common.devices.toolchain import ToolchainFacts
from bajutsu.common.evidence.patterns import PatternCounter
from bajutsu.common.orchestrator import AlertGuardConfig, Clock, ProgressFn
from bajutsu.common.orchestrator.types import StepGate
from bajutsu.common.report import RerunRecord, ScenarioPlanSource
from bajutsu.common.run_identity.stamp import RunIdentity
from bajutsu.common.runner.conditions import ConditionContext
from bajutsu.common.runner.hook_session import HookSession
from bajutsu.common.runner.types import AlertGuardFor, TargetPool
from bajutsu.common.scenario import RedactPattern, Scenario

if TYPE_CHECKING:
    from bajutsu.common.doctor import Score


@dataclass(frozen=True)
class EvidenceDirs:
    """Where a run reads its references and writes its evidence.

    Attributes:
        run_dir: Where per-scenario artifacts (network.json, visual diffs) are written. None skips
            writing them.
        baselines_dir: Baseline images for `visual` assertions. None disables visual comparison.
        schemas_dir: Directory the `responseSchema` assertions' schema files resolve against. None
            disables them.
        golden_context: Goldens directory for `golden` assertions (BE-0006). None disables them.
    """

    run_dir: Path | None = None
    baselines_dir: Path | None = None
    schemas_dir: Path | None = None
    golden_context: GoldenContext | None = None


@dataclass(frozen=True)
class RunOptions:
    """How `run_all` runs the scenarios, beyond what it runs them on.

    Attributes:
        targets: Every target a scenario in this run declares, already resolved and pooled by the
            caller, keyed by name (BE-0428) — the primary's own entry included. Empty keeps the
            single-target path, where `eff` and `lease` alone are read, and refuses any scenario
            declaring two or more targets, since nothing could launch the second one.
        clock: Injectable time source for condition waits, so tests need no real sleeps. None uses
            the real clock.
        alert_guard: A single alert-guard handler, used by tests.
        alert_guard_for: Picks each scenario's alert-guard handler (honoring its `systemAlert` interrupts entries);
            takes precedence over `alert_guard`.
        workers: Concurrent scenarios; >1 hands each worker its own device + per-device resources,
            so the loop keeps no shared mutable state.
        bindings: `secrets.<name>` → value substitutions applied to step inputs.
        secret_values: The raw secret values to redact from evidence.
        progress: Receives one-line progress messages (the web UI streams these). None is silent.
        actuator: The single selected actuator (e.g. `xcuitest` / `playwright`); when given, each scenario
            is preflighted against its static capability set and failed up front if it needs a
            capability the actuator lacks (BE-0082). None skips the fixed preflight (a lease driven
            directly in tests, or when `resolve_actuator` chooses per scenario instead).
        resolve_actuator: Per-scenario actuator resolver (BE-0240); when given, each scenario's
            actuator — and thus the capability set it is preflighted against — is resolved from the
            scenario's own steps (cheapest sufficient), instead of the one fixed `actuator`. Mutually
            exclusive with `actuator` (passing both raises): the CLI's single-engine path and `audit`
            pass this, the cross-browser matrix passes `actuator`.
        worker_failures: Scenarios the worker capability check (BE-0450) already failed, keyed by
            index into *scenarios*, each with its prefixed reason; they are reported, never leased.
        lease_udid_spec: The run's resolved udid spec (the provider's `udid_spec`). A WebDriver URL
            routes the run to the live XCUITest environment, so the preflight narrows to that
            transport's set (BE-0238) — the same `is_webdriver_endpoint` signal `environment_for`
            routes on. "booted" (the default) is never a URL, so the local path is unchanged.
        on_score: Sink for the app's entry-screen convention score, emitted once from the first
            scenario's freshly launched driver (the `run --score` inline of `doctor`'s grade). None
            (the default) scores nothing; diagnostic only, never on the verdict path.
        crash_retries: How many times to re-run a scenario whose backend crashed mid-run
            (`base.BackendCrashError`) on a fresh device before failing it. A crash is backend
            infrastructure, not a verdict; the default (None) reads `BAJUTSU_CRASH_RETRIES` — 1 when
            unset — so a loaded CI lane can raise the budget without a code change, while a scenario
            that crashes every attempt still fails loudly once it is spent (BE-0049). 0 disables the
            recovery. The replay re-runs the whole scenario on a respawned (not erased) app, so it is
            safe only for scenarios idempotent up to the crash point.
        crash_recovery_budget: A wall-clock ceiling (seconds) on the total time one scenario may spend
            respawning after a crash, on top of `crash_retries` (the count). None reads
            `BAJUTSU_CRASH_RECOVERY_BUDGET` — unset is unbounded (count is the only cap, unchanged).
            It stops recovery once spent so a never-recovering runner can't burn crash_retries x the
            cold-startup ceiling and blow a job's timeout; the first respawn is never blocked, so a
            genuine one-off is still ridden out.
        run_crash_recovery_budget: A wall-clock ceiling (seconds) on the total time crash recovery may
            spend across this one `run_all` call, not just one scenario. Note the scoping: the
            cross-browser matrix (`run_matrix_and_report`) runs `run_all` once per engine, so each
            engine pass gets its own full budget rather than sharing one. None reads
            `BAJUTSU_RUN_CRASH_RECOVERY_BUDGET` — unset is unbounded, unchanged from before this
            parameter existed. `crash_recovery_budget` resets for every new scenario, so a device that
            keeps degrading pays it again and again; this bounds the cumulative spend instead, so the
            run fails loudly once it is exhausted rather than each scenario silently re-spending its
            own budget until an external timeout cancels the job. The first respawn anywhere in the
            run is never blocked, the same never-block-the-first-respawn rule
            `crash_recovery_budget` already follows per scenario.
        force_erase_on_retry: Whether a crash-triggered retry (attempt > 1) may force
            `preconditions.subject.reinstall: erase`, the same recovery a scenario already gets by
            declaring it (see `_ScenarioRunner.run_one`). True (the default) preserves every
            existing caller's behavior. `bajutsu run --no-erase` passes False here, carrying the
            operator's explicit opt-out past `_filter_scenarios` — a scenario that never erased
            reads the same with `--no-erase` or without it, so its `preconditions.subject.reinstall`
            alone cannot distinguish "the operator asked to keep the device" from "nobody said
            anything" by the time a retry decides whether to force it.
        cancelled: Reports whether this run has been asked to stop (BE-0370). A scenario the request
            reaches — at a step boundary, inside a condition wait's poll, or before it was leased at
            all — comes back as `RunResult(ok=False, failure="cancelled")`, so the caller still
            receives one result per scenario and writes an ordinary failed run's report. The default
            never cancels, leaving every existing caller unchanged.
        trace_driver: `bajutsu run --trace-driver` (BE-0415): write one `<sid>/driver_trace.json`
            per scenario, recording every Python<->driver call — the driver method invoked, its
            host-device round trips, and (on Android) which fell back to a subprocess — attributed
            to the step it happened during. False (the default) writes nothing; diagnostic only,
            never on the verdict path.
        step_gate: `bajutsu run --step`: the pause hook the step loop calls at each step boundary.
            It may raise `RunCancelled` to end the run and never chooses a verdict. None (the
            default) never pauses.
        hooks: The run's hook session (BE-0491). Each scenario then runs its target's
            `beforeScenario` / `afterScenario` entries and reads `${hooks.<name>.<key>}`. None
            leaves the run without hook phases.
        conditions: The facts each conditional setup block and cleanup rule is decided from
            (BE-0513), the ones the caller fixed before the first hook. None reads the hook
            session's, else builds them from each pool's actuator and device spec.
        evidence_prefix: The evidence subdirectory this pass writes under (`<engine>` in a
            cross-browser matrix), so one pass's hook logs never overwrite another's.
        pattern_counter: The run's `redact.patterns` match counter (BE-0539).
        patterns: The `redact.patterns` rules to apply instead of the union of `targets`' own,
            for a run that never started and so pooled no target.
        host_toolchain: Reads the Mac's Xcode and Simulator SDK, for the preflight that refuses a
            capability the Xcode is too old for (BE-0583). None reads the real tools, once per process;
            a test that wants no narrowing passes `lambda: None`.
    """

    targets: Mapping[str, TargetPool] | None = None
    clock: Clock | None = None
    alert_guard: AlertGuardConfig | None = None
    alert_guard_for: AlertGuardFor | None = None
    workers: int = 1
    bindings: Mapping[str, str] | None = None
    secret_values: list[str] | None = None
    progress: ProgressFn | None = None
    actuator: str | None = None
    resolve_actuator: Callable[[Scenario], str] | None = None
    worker_failures: Mapping[int, str] | None = None
    lease_udid_spec: str = "booted"
    on_score: Callable[[Score], None] | None = None
    crash_retries: int | None = None
    crash_recovery_budget: float | None = None
    run_crash_recovery_budget: float | None = None
    force_erase_on_retry: bool = True
    cancelled: CancelSource = not_cancelled
    trace_driver: bool = False
    step_gate: StepGate | None = None
    hooks: HookSession | None = None
    conditions: ConditionContext | None = None
    evidence_prefix: str = ""
    pattern_counter: PatternCounter | None = None
    patterns: Sequence[RedactPattern] | None = None
    host_toolchain: Callable[[], ToolchainFacts | None] | None = None


@dataclass(frozen=True)
class ReportMeta:
    """What a report records about where its run came from. None of it reaches a verdict.

    Attributes:
        source_name: Recorded in the report.
        description: Recorded in the report.
        plan_sources: Keyed by declared scenario name (`run/cli.py`'s `_load_scenarios`); feeds the
            report's verbatim YAML / per-step line numbers.
        config_source: The Git source the config came from (BE-0063), or None for a local config,
            stamped into the manifest's provenance so a branch-based run states the exact commit it
            executed.
        identity: Which app builds and sources the run exercised (BE-0506).
        command_executions: Every governed command the run met (BE-0492).
        unbound_secrets: The declared secret names the worker's policy left unbound.
        label: The run-history partition (BE-0404 unit 2).
        rerun: The run this one reran and the cells it could not find (BE-0531).
    """

    source_name: str | None = None
    description: str | None = None
    plan_sources: Mapping[str, ScenarioPlanSource] | None = None
    config_source: dict[str, str] | None = None
    identity: RunIdentity | None = None
    command_executions: list[dict[str, Any]] | None = None
    unbound_secrets: list[dict[str, str]] | None = None
    label: str | None = None
    rerun: RerunRecord | None = None


NO_META = ReportMeta()
NO_DIRS = EvidenceDirs()
NO_OPTIONS = RunOptions()
