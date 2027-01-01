"""Run every scenario through a device pool and write the run's report artifacts."""

from __future__ import annotations

import contextlib
import logging
import threading
import time
from collections import Counter
from collections.abc import Callable, Collection, Generator, Iterable, Mapping, Sequence
from concurrent.futures import FIRST_EXCEPTION, CancelledError, ThreadPoolExecutor, wait
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from bajutsu.common.doctor import Score

from bajutsu.common.assertions import (
    AssertionResult,
    EvalContext,
    GoldenContext,
    SchemaContext,
    VisualContext,
    VisualEvidence,
)
from bajutsu.common.backends import (
    RunCapabilities,
    capabilities_for_run_report,
    device_replacement_supported,
    erase_precondition_supported,
)
from bajutsu.common.cancellation import (
    CANCELLED_FAILURE,
    CancelSource,
    RunCancelled,
    cancelled_teardown_seconds,
    grace_seconds,
    not_cancelled,
)
from bajutsu.common.capability import capability_preflight
from bajutsu.common.capability.capability_preflight import steps_for_target
from bajutsu.common.capability.command_policy import COMMAND_EXECUTIONS_KEY
from bajutsu.common.capability.route_tokens import HOOKS_KEY
from bajutsu.common.capability.secret_scope import UNBOUND_SECRETS_KEY
from bajutsu.common.capability.settings_support import check_settings
from bajutsu.common.capability.version_floors import (
    Axis,
    FloorMiss,
    device_floor_problems,
)
from bajutsu.common.config import (
    Effective,
    HookPhases,
    resolve_preconditions,
    web_engine,
    xcuitest_scroll_velocity,
    xcuitest_tap_synthesis,
    xcuitest_targets_real_device,
)
from bajutsu.common.config.effective import WebConfig
from bajutsu.common.devices import errors as device_errors
from bajutsu.common.devices import os as device_os
from bajutsu.common.devices.toolchain import ToolchainFacts, current_toolchain_facts
from bajutsu.common.devices.version import Version
from bajutsu.common.drivers import base, tracing
from bajutsu.common.drivers.base import BackendCrashError
from bajutsu.common.evidence import Artifact
from bajutsu.common.evidence.network import NetworkExchange, _no_transitions
from bajutsu.common.evidence.patterns import PatternCounter
from bajutsu.common.evidence.redaction import Redactor
from bajutsu.common.evidence.sink import RunArtifactWriter, prepare_run_dir
from bajutsu.common.evidence.stream_events import SavedStream
from bajutsu.common.orchestrator import (
    AlertGuardConfig,
    Clock,
    MailboxReader,
    MaskingProgress,
    MemberStatus,
    ProgressFn,
    RunResult,
    SkippedCapture,
    TargetDeviceInfo,
    TargetRoster,
    TargetRuntime,
    app_text,
    push_interruption_policy,
    run_scenario,
    sanitize_source_stem,
    scenario_slug,
)
from bajutsu.common.orchestrator.evidence_rules import requested_intervals
from bajutsu.common.orchestrator.step_exchanges import StepExchangeRecorder, recording
from bajutsu.common.orchestrator.types import (
    DerivedSecrets,
    IgnoredSetting,
    InjectedContext,
    StepGate,
    StepOutcome,
    _no_network,
    mask_derived_text,
)
from bajutsu.common.platform_lifecycle.protocols import ReadinessResult
from bajutsu.common.report import (
    RerunRecord,
    ScenarioPlanSource,
    git_revision,
    run_provenance,
    scenario_render_inputs,
    scenario_result_dict,
    scenario_source_meta,
    write_report,
)
from bajutsu.common.run_identity.executor import local_executor
from bajutsu.common.run_identity.stamp import RunIdentity
from bajutsu.common.run_identity.step_chain import (
    ChainReporter,
    ScenarioChainEmitter,
    reporter_from_env,
    scenario_key,
)
from bajutsu.common.runner.conditions import (
    ConditionContext,
    SkippedBlock,
    condition_context,
    decide_cleanup,
    decide_setup,
)
from bajutsu.common.runner.hook_commands import (
    HookContext,
    HookOutputs,
    HookPhaseResult,
    HookRecord,
    WorkerIndex,
    hook_record_dicts,
    missing_hook_key,
    run_phase,
)
from bajutsu.common.runner.hook_scratch import ScratchView
from bajutsu.common.runner.hook_session import HookSession
from bajutsu.common.runner.mailbox import build_mailbox_reader
from bajutsu.common.runner.recovery import (
    CrashRecoveryBudget,
    RunCrashRecoveryBudget,
    _default_crash_recovery_budget,
    _default_crash_retries,
    _default_run_crash_recovery_budget,
)
from bajutsu.common.runner.sandbox import SandboxError, SandboxRuntime
from bajutsu.common.runner.scenario_hooks import driven_targets, nested, own_phases
from bajutsu.common.runner.types import AlertGuardFor, Lease, LeaseFn, TargetPool
from bajutsu.common.runner.web_context_tokens import (
    context_tokens,
    hook_header_values,
    injected_header_names,
    request_header_records,
    resolve_context_tokens,
    resolve_state_path,
    target_context,
)
from bajutsu.common.scenario import (
    CleanupRule,
    Interrupt,
    Redact,
    RedactPattern,
    Scenario,
    Step,
    UncoveredSystemAlertLocale,
    _check_stream_names,
    _check_target_requirements,
    _expand_target_groups,
    _scenarios_declaring_targets,
    dump_scenario_file,
    redact_totp_secrets,
)
from bajutsu.common.scenario.fixture_refs import fixture_digests
from bajutsu.common.scenario.interp import find_tokens
from bajutsu.common.scenario.models.hook_command import SCENARIO_LEVEL
from bajutsu.common.scenario.models.web_context import holds_hook_token

# Re-exported from `recovery` (BE-0334): the crash-retry count/budget bookkeeping now lives there so
# the on-device conformance harness drives the same recovery and the two cannot drift. Kept importable
# here for callers (and tests) that read the defaults through the pipeline's public surface.
__all__ = [
    "_default_crash_recovery_budget",
    "_default_crash_retries",
    "_default_run_crash_recovery_budget",
]

_logger = logging.getLogger(__name__)

# How often the main thread wakes, while scenarios run on a pool, to run a pending signal handler.
_SIGNAL_POLL_SECONDS = 0.2

# Subdirectory of a scenario's own evidence directory holding the backend's crash evidence — its
# captured output, and the host crash report for a process that faulted (BE-0421). Named once here
# because the failed scenario's failure string points at it as well as writing into it.
_CRASH_DIAGNOSTICS_DIR = "crash-diagnostics"

# The sibling directory holding the *app under test's* own crash report — the `.ips` macOS wrote for
# a faulting Simulator process, Android's `logcat` crash block and tombstone (BE-0424). Separate from
# the directory above because the two name different faults: the backend's test infrastructure there,
# a likely defect in the app a team is testing here.
_APP_CRASH_DIR = "app-crash"


# BE-0520: what a result that did not pass says about a lease whose video never confirmed it started.
# It states the observation and no cause: the same warning also appears under passing scenarios.
STALLED_VIDEO_NOTE = (
    "the video recording never confirmed it started; the device may not have been painting"
)


# BE-0586: the log twin of the note above, for a stream that wrote nothing before its start gave up.
_MISSED_LOG_NOTE = (
    "the {kind} log stream wrote nothing when it started; its log may miss the opening lines"
)


def _stall_notes(lz: Lease) -> list[str]:
    notes = [STALLED_VIDEO_NOTE] if lz.video_start_stalled() else []
    notes += [_MISSED_LOG_NOTE.format(kind=kind) for kind in lz.missed_log_starts()]
    return notes


def _with_stall_notes(result: RunResult, lz: Lease) -> RunResult:
    # Only a result that did not pass: under a passing one the note would explain nothing.
    if not result.ok:
        result.device_notes += _stall_notes(lz)
    return result


def _launch_unconfirmed(readiness: ReadinessResult | None) -> bool:
    """Whether this lease's readiness gate left the app's own arrival unproven (BE-0424).

    `count` is the gate's weakest rung — a bare `len(elements) >= 2`, which a slow cold boot's
    SpringBoard icons satisfy before the app itself foregrounds — so a `ready` answer there is no
    evidence the app rendered. It is also the *ordinary* rung rather than a rare one: `launch_driver`
    passes no `id_namespaces`, so every target declaring no `startWhen` lands on it at every launch.

    This is the first consumer to decide behavior from a `ReadinessResult` rather than word a
    diagnostic message, which is why `ReadinessResult`'s own docstring now names the use. It stays
    off the verdict path (prime directive 1): it only suppresses a diagnostic probe, and the probe
    itself never decides pass/fail either.
    """
    return readiness is None or not readiness.ready or readiness.signal == "count"


def evidence_sid(i: int, s: Scenario) -> str:
    """The `NN-slug` evidence-dir id for scenario `s` at run-order index `i` (BE-0417).

    The slug is `s`'s own source file's stem, sanitized for safe use in an unescaped HTML
    attribute / URL path segment, or `scenario_slug(s.name)` for a scenario with no known source
    file (e.g. one built directly, outside the file loaders).
    """
    slug = (
        sanitize_source_stem(s.source_stem) if s.source_stem is not None else scenario_slug(s.name)
    )
    return f"{i:02d}-{slug}"


def _resolve_now(clock: Clock | None) -> Callable[[], float]:
    """The monotonic-seconds callable a run's clock resolves to, real time when `clock` is None.

    The one place this resolution lives, so every `_ScenarioRunner._now` call across the run reads
    the same clock — `RunCrashRecoveryBudget` needs no clock of its own; each `run_one` call times its
    own retry loop locally (via `_now`) and only ever reports a finished elapsed span to it.
    """
    return clock.now if clock is not None else time.monotonic


def _write_network(
    timed: list[tuple[NetworkExchange, float]],
    writer: RunArtifactWriter,
    sid: str,
    *,
    wall_offset_s: float,
    provider: str = "collector",
) -> Artifact | None:
    """Write a scenario's observed exchanges to <sid>/network.json (redacted).

    Each exchange gets an absolute wall-clock `startedAt` (epoch seconds), on the same footing as a
    step's `started_at` (BE-0348): the collector stamps a monotonic receive time, which
    `wall_offset_s` (`RunResult.wall_offset_s`) converts through the scenario's own anchor pair, and
    the receive time is ≈ completion, so the start is `wall(received) - duration`. A report subtracts
    `RunResult.video_anchor_s` at render time to place the exchange on the recording's timeline.
    `wall_offset_s` is keyword-only: it and `RunResult.video_anchor_s` are both floats of similar
    magnitude a caller could otherwise pass in the wrong slot with no type error.

    Goes through the sink's exchange entry point so BE-0130's default header masking runs inside the
    boundary rather than being left to this caller (BE-0331).
    """
    if not timed:
        return None
    data: list[dict[str, Any]] = []
    for ex, received in timed:
        d = ex.model_dump(by_alias=True, exclude_none=True)
        d["startedAt"] = round(received + wall_offset_s - (ex.duration_ms or 0.0) / 1000.0, 3)
        data.append(d)
    name = f"{sid}/network.json"
    writer.write_exchanges(name, data)
    return Artifact(name, "network", provider)


def _write_stream_events(
    saved: Mapping[str, SavedStream], writer: RunArtifactWriter | None, sid: str
) -> Artifact | None:
    """Write a scenario's `saveEvents` lists to <sid>/events.json, next to `network.json` (BE-0540).

    Written through the sink, which masks each event before it reaches disk; the lists the
    assertions read stay unmasked in memory.
    """
    if writer is None or not saved:
        return None
    name = f"{sid}/events.json"
    writer.write_stream_events(name, {k: v.to_json() for k, v in saved.items()})
    return Artifact(name, "events", "step")


def _record_stream_events(
    result: RunResult,
    saved: Mapping[str, SavedStream],
    writer: RunArtifactWriter | None,
    sid: str,
    scenario_name: str,
) -> None:
    """Write stream events, warning and recording a skipped capture when the write fails."""
    try:
        events_art = _write_stream_events(saved, writer, sid)
    except (OSError, TypeError) as exc:
        _logger.warning("scenario %s: writing stream events failed (%s)", scenario_name, exc)
        result.skipped_captures.append(
            SkippedCapture(kind="events", reason=f"writing events.json failed: {exc}")
        )
        return
    if events_art is not None:
        result.artifacts.append(events_art)


def _started_monotonic(entry: tuple[NetworkExchange, float]) -> float:
    """When an exchange began, on the monotonic clock its receive time is stamped in."""
    ex, received = entry
    return received - (ex.duration_ms or 0.0) / 1000.0


def _device_version(lease: Lease, eff: Effective) -> tuple[Axis | None, Version | None]:
    """The version axis of the lease's device and what it reads there, each None when unknown.

    An iOS device's runtime label is `iOS 18.6`; an Android one is `Android 14`, which names a
    release, not the API level the floors count in, so Android reads the level its driver read.
    """
    if eff.platform == "ios":
        parsed = device_os.parse(lease.device_runtime)
        if parsed is None or parsed.platform != "ios":
            return None, None
        return Axis.IOS, Version(parsed.major, parsed.minor)
    if eff.platform == "android":
        level = getattr(lease.driver, "api_level", None)
        return Axis.ANDROID_API, Version(level) if isinstance(level, int) else None
    return None, None


def _hook_failure(phase: HookPhaseResult) -> str:
    """A failed hook phase as a scenario's `failure`, led by the cancel spelling when one stopped it."""
    failed = [r for r in phase.records if r.failure is not None]
    if failed and all(r.cancelled for r in failed):
        return f"{CANCELLED_FAILURE}: {phase.reason}"
    return phase.reason


@dataclass(frozen=True)
class _ScenarioRunner:
    """One run's shared context, applied to each scenario in turn (BE-0172).

    Promoted from the ``run_one`` closure that lived inside ``run_all``: the values every scenario
    needs — the resolved config, the lease factory, the per-run redactor / mailbox / capability set,
    and the output knobs — are explicit read-only fields instead of captured free variables. This
    makes ``run_one`` legible and unit-testable in isolation, and makes explicit exactly which state
    each worker touches: the runner is frozen (no attribute rebinding) and holds no per-scenario
    mutable state — each ``run_one`` keeps its scenario state local — so it is shared across
    ``ThreadPoolExecutor`` workers as-is, precisely as the closure's captured state was.
    """

    eff: Effective
    lease: LeaseFn
    redactor: Redactor
    mailbox: MailboxReader | None
    caps: frozenset[str] | None
    total: int
    # What the toolchain narrowing removed from `caps` and why (BE-0583), so a reason can name the
    # floor and the version found. Empty when nothing was narrowed.
    dropped: Mapping[str, FloorMiss] = field(default_factory=dict)
    # Reads the Mac's Xcode when a run's capability set is judged against it; None reads nothing, so
    # the set stays as the route advertises it.
    host_toolchain: Callable[[], ToolchainFacts | None] | None = None
    # A target's narrowed capabilities cannot change mid-run, and resolving them hashes the runner's
    # source tree, so each (actuator, target, device spec) is resolved once.
    _capabilities_memo: dict[tuple[str, int, str], RunCapabilities] = field(
        default_factory=dict, repr=False, compare=False
    )
    # Every target any scenario in this run declares, brought up by the caller (BE-0428). Read-only
    # and whole-run: two scenarios can declare different subsets, so which of these entries a given
    # scenario touches is decided per scenario in `_run_one_impl`, never stored back here. Empty on
    # a single-target run, where the primary `eff` / `lease` above are the only ones.
    targets: Mapping[str, TargetPool] = field(default_factory=dict)
    clock: Clock | None = None
    alert_guard: AlertGuardConfig | None = None
    alert_guard_for: AlertGuardFor | None = None
    run_dir: Path | None = None
    bindings: Mapping[str, str] | None = None
    progress: ProgressFn | None = None
    baselines_dir: Path | None = None
    schemas_dir: Path | None = None
    actuator: str | None = None
    golden_context: GoldenContext | None = None
    # The run's resolved udid spec (the provider's `udid_spec`): a WebDriver URL routes the run to the
    # live XCUITest environment, so the preflight below narrows to that transport's set — keyed on the
    # same signal `environment_for` routes on (BE-0238). "booted" (the default) is never a URL.
    udid_spec: str = "booted"
    # Per-scenario actuator resolver (BE-0240): when set, each scenario's actuator (and thus its
    # capability set for the preflight below) is resolved from the scenario itself, rather than one
    # fixed `actuator` for the whole run. The pool's `lease()` resolves the *same* pure function, so
    # the actuator preflighted here is the one the lease builds. None keeps the fixed-`actuator` path
    # (the cross-browser matrix, tests driving a lease directly).
    resolve_actuator: Callable[[Scenario], str] | None = None
    # Scenarios the worker capability check (BE-0450) already failed, keyed by their index in the
    # run: each is reported with its reason and never leased, so no device is acquired for it.
    worker_failures: Mapping[int, str] = field(default_factory=dict)
    # The run's hook phases (BE-0491). `beforeScenario` runs ahead of this scenario's device lease
    # and app launch, so the app reads seeded data at startup; `afterScenario` runs once its verdict
    # exists. None when no target declares a hook command.
    hooks: HookSession | None = None
    # The evidence subdirectory this pass writes under (`<engine>/` in a cross-browser matrix), so
    # one pass's hook logs never overwrite another's. Empty for a single-engine run.
    evidence_prefix: str = ""
    # Where each finished step's chain hash goes while the run executes (BE-0581 unit 3): a supervising
    # worker (`REPORT_ENV`) or a CI job that names its serve and machine session
    # (`BAJUTSU_CHAIN_SERVER`, `BAJUTSU_CHAIN_COOKIE`) asks for it through the environment, and serve
    # keeps what it receives as a second holder of the hashes. None for every ordinary run, which prints nothing extra.
    chain_reporter: ChainReporter | None = field(default_factory=reporter_from_env)
    # Which worker each thread is, for `BAJUTSU_WORKER`: assigned on a thread's first scenario and
    # kept for the run, since the pool carries no worker number of its own.
    worker_index: WorkerIndex = field(default_factory=WorkerIndex)
    # Emit the app's entry-screen convention score once per run (the first scenario's freshly launched
    # driver), folding `doctor`'s Ready/Partial/Blocked tell into the run so CI needs no separate
    # `doctor` invocation that would cold-spawn a second XCUITest runner. Purely diagnostic and off the
    # verdict path (prime directive 1): it never changes a scenario's result or the run's exit code.
    # None (the default) keeps every existing run silent.
    on_score: Callable[[Score], None] | None = None
    # How many times to re-run a scenario whose backend crashed mid-run (base.BackendCrashError)
    # before failing it — the dead lease is discarded and a fresh one leased (a cold respawn) each
    # retry. A crash is backend infrastructure, not a verdict (prime directive 1); bounding the
    # retries keeps a genuinely crash-inducing scenario failing loudly (BE-0049). 0 disables it.
    # The retry replays the *whole* scenario on a respawned (not erased) app, so it is safe only for
    # scenarios idempotent up to the crash point — one with a persistent side effect before the
    # crash (e.g. a server-side write) can fail, or pass against the wrong state, on replay.
    crash_retries: int = 1
    # A wall-clock ceiling (seconds) on the total time this scenario may spend respawning after a
    # backend crash — see `_default_crash_recovery_budget`. None (the default) is unbounded: the
    # count-based `crash_retries` is then the only cap, unchanged. Set, it stops recovery once the
    # budget is spent so a never-recovering runner can't burn crash_retries x the cold-startup ceiling.
    crash_recovery_budget: float | None = None
    # One `RunCrashRecoveryBudget` shared across every scenario in the run (constructed once in
    # `run_all`, ahead of every `run_one`), so a device that keeps degrading fails the run once its
    # cumulative recovery time is spent, rather than each new scenario silently re-spending its own
    # `crash_recovery_budget` against the same device. Its own `.budget` field (not a second field
    # here) is what the failure message below reads, so there is one source of truth for the
    # configured seconds rather than two fields a direct construction could desync. The default is an
    # unbounded budget on the real clock — the "no run-level cap" case every existing caller (and the
    # `_ScenarioRunner` test that builds one directly) keeps unchanged; `run_all` overrides it with
    # one built on the run's own clock whenever a caller opts in (see
    # `_default_run_crash_recovery_budget`).
    run_crash_budget: RunCrashRecoveryBudget = field(
        default_factory=lambda: RunCrashRecoveryBudget(None)
    )
    # Whether a crash-triggered retry (attempt > 1) may force `preconditions.subject.reinstall: erase`.
    # True (the default) matches every existing caller. `bajutsu run`'s `--no-erase` is the one signal
    # this forced retry must still honor, and no scenario's own value carries it: `_filter_scenarios`
    # moves only a scenario that erases, so a scenario that never erased looks the same with the flag
    # or without it. This flag carries the CLI signal (`erase is not False`) instead, so `--no-erase`
    # still means what it says even on a crash-triggered retry.
    force_erase_on_retry: bool = True
    # Whether this run has been asked to stop (BE-0370). Read once per scenario below, before the
    # first lease is attempted, and handed down to `run_scenario` so the step loop and its condition
    # waits notice a cancel at their own safe boundaries.
    cancelled: CancelSource = not_cancelled
    # `bajutsu run --trace-driver` (BE-0415): opens a `tracing` context per scenario and writes
    # `<sid>/driver_trace.json`. Diagnostic only, off by default, never on the verdict path.
    trace_driver: bool = False
    # `bajutsu run --step`: the pause hook handed to the step
    # loop. A single scenario on a single device only — `run` rejects the flag beside anything wider.
    step_gate: StepGate | None = None
    # The redactor `<sid>/result.json` is written with: the same one `manifest.json` gets (secret
    # values only), so the file's entry matches the manifest's. The run's `redactor` would also
    # apply the config's `redact.fields` to keys, masking the entry's own schema keys (BE-0331).
    result_redactor: Redactor = field(default_factory=lambda: Redactor(None))
    # Latches once `_maybe_emit_score` has fired, so a backend-crash retry of scenario 0 (which
    # re-enters `_run_on_lease` on a respawned app — BE-0049) does not re-score and emit a second
    # grade: the score is a once-per-run tell, not a per-attempt one. A mutable field on a frozen
    # dataclass (its state is toggled, never rebound); an Event so the latch is also safe under the
    # `workers>1` thread pool.
    _scored: threading.Event = field(default_factory=threading.Event)

    def _maybe_emit_score(self, i: int, driver: base.Driver) -> None:
        """Score the just-launched app's entry screen once, on the first scenario (best-effort).

        Runs only for the first scenario and only when an `on_score` sink is set, and latches after
        the first attempt, so at most one score is emitted per run (per engine in a matrix) — a
        backend-crash retry of scenario 0 re-launches the app but does not re-score. A `query()` fault
        here is diagnostic noise, never a run failure — it is logged and swallowed so the deterministic
        verdict is untouched.
        """
        if i != 0 or self.on_score is None or self._scored.is_set():
            return
        # Latch before emitting: a crash retry must not re-score even if the sink or `query()` below
        # faults (the fault is swallowed) — at-most-once is the contract, not one-success-guaranteed.
        self._scored.set()
        # Lazy import: `doctor` pulls in the platform lifecycle, which imports `namespace_of` back from
        # it — a module-level import here would risk a cycle, and the default (no `on_score`) path must
        # not pay for loading it at all.
        from bajutsu.common.doctor import score

        try:
            self.on_score(
                score(
                    driver.query(),
                    self.eff.id_namespaces,
                    ok_coverage=self.eff.doctor_thresholds.ok_coverage,
                    fail_coverage=self.eff.doctor_thresholds.fail_coverage,
                )
            )
        except Exception as exc:  # noqa: BLE001  # diagnostic only — the run's verdict must not depend on it
            _logger.debug("entry-screen convention score failed: %s", exc, exc_info=True)

    def _routed(self, s: Scenario) -> list[str]:
        """The declared targets this runner can actually bring up, or none (BE-0428).

        A scenario declaring one target, run by a caller that passed no `targets` map, stays on the
        single-target path and is still correct there: every step either omits `target` or names
        that one target, so the run's own `eff` and `lease` are the right ones. `run_all` refuses
        the two-or-more case outright rather than letting it reach here.
        """
        return list(s.target_names) if s.target_names and self.targets else []

    def _preflight_targets(self, s: Scenario) -> str | None:
        """Why one declared target cannot run the steps routed to it, or None (BE-0428).

        BE-0082's fail-fast preflight, applied once per declared target rather than once per
        scenario: the scenario is narrowed to the steps that name each target, and judged against
        that target's own backend capabilities. A `web:` block on a web target and a `handleSystemAlert`
        on an iOS target are each supported by exactly one of them, which a single shared set could
        not express.
        """
        grouped = {name for g in s.device_groups if len(g) >= 2 for name in g}
        for name in self._routed(s):
            pool = self.targets[name]
            report = self._run_capabilities(pool.actuator, pool.eff, pool.udid_spec)
            caps = report.capabilities
            if name in grouped and base.Capability.DEVICE_GROUP not in caps:
                # Refused before any device is leased: sharing a device needs the backend to start a
                # second app beside the first (BE-0447).
                return (
                    f"unsupported on backend '{pool.actuator}' (target '{name}'): a device group "
                    "(this backend cannot share a device between two apps yet)"
                )
            routed_steps = steps_for_target(s, name)
            reasons = capability_preflight.unsupported(routed_steps, caps, report.dropped)
            reasons += capability_preflight.declared_version_reasons(routed_steps, pool.eff)
            if reasons:
                return f"unsupported on backend '{pool.actuator}' (target '{name}'): {'; '.join(reasons)}"
            if problems := _settings_problems(pool.actuator, pool.eff, s, pool.udid_spec):
                return f"unsupported on backend '{pool.actuator}' (target '{name}'): {problems}"
            if problems := _step_value_problems(pool.actuator, steps_for_target(s, name), pool.eff):
                return f"unsupported on backend '{pool.actuator}' (target '{name}'): {problems}"
        return self._group_erase_problem(s) or self._group_runner_problem(s)

    def _run_capabilities(self, actuator: str, eff: Effective, udid_spec: str) -> RunCapabilities:
        """One target's capability set for this run, narrowed by the Xcode the Mac and runner have."""
        key = (actuator, id(eff), udid_spec)
        if (hit := self._capabilities_memo.get(key)) is None:
            hit = capabilities_for_run_report(actuator, eff, udid_spec, host=self.host_toolchain)
            self._capabilities_memo[key] = hit
        return hit

    def _device_floor_problem_of(
        self, lz: Lease, others: Mapping[str, Lease], s: Scenario
    ) -> str | None:
        """The first scenario-level floor problem across the primary lease and every other target's."""
        routed = self._routed(s)
        held = [(routed[0] if routed else None, lz), *others.items()]
        for name, lease in held:
            pool = self.targets[name] if name is not None and name in self.targets else None
            eff = pool.eff if pool is not None else self.eff
            if (problem := self._device_floor_problem(lease, s, eff, name)) is not None:
                return problem
        return None

    def _device_floor_problem(
        self, lease: Lease, s: Scenario, eff: Effective, routed_name: str | None
    ) -> str | None:
        """Why the device the pool handed out is too old for the scenario, or None (BE-0583).

        The version comes from what the lease already knows: an iOS runtime label, or an Android
        driver that read its API level. A device whose version is unknown passes, and the step's own
        run-time check stays as the backstop.
        """
        axis, found = _device_version(lease, eff)
        if axis is None or found is None:
            return None
        steps = steps_for_target(s, routed_name) if routed_name else s
        problems = device_floor_problems(
            capability_preflight.requirements(steps),
            axis,
            found,
            real_device=xcuitest_targets_real_device(eff),
        )
        return "; ".join(problems) or None

    def _group_erase_problem(self, s: Scenario) -> str | None:
        """A Simulator group member that erases while the member preparing the device does not.

        Each target merges its own `subject.reinstall` (BE-0473), so two targets on one Simulator can
        disagree. The device is wiped once, by the group's last starting member (`_lease_targets`),
        so a member asking for `erase` on an anchor that does not erase is refused here, before any
        lease. Android has no device-wide wipe, so its members never conflict.
        """
        later = set(s.later_targets)
        for group in s.device_groups:
            starting = [n for n in group if n not in later and n in self.targets]
            if len(group) < 2 or not starting:
                continue
            anchor = starting[-1]

            def erases(name: str) -> bool:
                eff = self.targets[name].eff
                return eff.platform == "ios" and resolve_preconditions(eff, s.preconditions).erase

            if erases(anchor):
                continue
            if conflict := next((n for n in group if n in self.targets and erases(n)), None):
                return (
                    f"target '{conflict}' sets subject.reinstall: erase, but it shares a Simulator with "
                    f"'{anchor}', which prepares the device without erasing it; give every target "
                    "in the device group the same reinstall"
                )
        return None

    def _group_runner_problem(self, s: Scenario) -> str | None:
        """A device group whose iOS members disagree on a setting their one runner reads at launch.

        The group shares the lease's one runner, which reads `driver.runner.tapSynthesis` and
        `scrollVelocity` from its launch environment once, so a member could not get its own;
        refusing before any lease beats silently running it under another member's value. Under
        `inApp` the runner itself sends a tap on another member's app through XCUITest, by its
        routing rule (BE-0409).
        """
        for group in s.device_groups:
            modes = {
                name: mode
                for name in group
                if name in self.targets
                and (mode := xcuitest_tap_synthesis(self.targets[name].eff)) is not None
            }
            if len(group) >= 2 and len(set(modes.values())) > 1:
                listed = ", ".join(f"'{n}' is {m}" for n, m in modes.items())
                return (
                    "targets in one device group share a runner, so they must agree on "
                    f"driver.runner.tapSynthesis ({listed})"
                )
            # `modes` names exactly the iOS members, so an unset speed here is a real None.
            speeds = {name: xcuitest_scroll_velocity(self.targets[name].eff) for name in modes}
            if len(group) >= 2 and len(set(speeds.values())) > 1:
                listed = ", ".join(
                    f"'{n}' is {'unset' if v is None else f'{v:g}'}" for n, v in speeds.items()
                )
                return (
                    "targets in one device group share a runner, so they must agree on "
                    f"driver.runner.scrollVelocity ({listed})"
                )
        return None

    def _ignored_settings(self, s: Scenario, actuator: str | None) -> list[IgnoredSetting]:
        """Every setting *s* puts in effect that a target's route cannot apply and it ignores (BE-0467).

        Judged by the same `check_settings` the preflight ran, so the report names exactly what each
        launch dropped. Each declared target is judged on its own route; a single-target run on the
        run's own *actuator* and config.
        """
        judged: list[tuple[str, str | None, Effective, str]] = []
        for name in self._routed(s):
            pool = self.targets[name]
            judged.append((name, pool.actuator, pool.eff, pool.udid_spec))
        if not judged:
            judged.append((self.eff.target, actuator, self.eff, self.udid_spec))
        ignored: list[IgnoredSetting] = []
        for name, target_actuator, eff, udid_spec in judged:
            pre = resolve_preconditions(eff, s.preconditions)
            check = check_settings(target_actuator, eff, pre, s.permissions, udid_spec)
            ignored += [
                IgnoredSetting(target=name, key=key, reason=reason)
                for key, reason in check.ignored.items()
            ]
        return ignored

    def _injected_contexts(self, s: Scenario) -> list[InjectedContext]:
        """The cookie names and storage state each web target of *s* started with (BE-0529).

        Names only, read before token substitution, so nothing here can carry a value.
        """
        routed = self._routed(s)
        effs = (
            [(name, self.targets[name].eff) for name in routed]
            if routed
            else [(self.eff.target, self.eff)]
        )
        injected: list[InjectedContext] = []
        for name, eff in effs:
            context = resolve_preconditions(eff, s.preconditions).web_context
            if context is None or context.is_empty():
                continue
            injected.append(
                InjectedContext(
                    target=name,
                    cookies=[c.name for c in context.cookies],
                    storage_state=context.storage_state is not None,
                )
            )
        return injected

    def _lease_targets(
        self,
        s: Scenario,
        launch_scenario: Scenario,
        bindings: Mapping[str, str] | None = None,
        scratch: ScratchView | None = None,
    ) -> dict[str, Lease]:
        """One live lease per target *s* declares, brought up before its first step runs.

        Pools are acquired in one fixed order — the pool's own actuator, then the target name —
        by every worker alike. That is the standard lock-ordering discipline: with every worker
        approaching every pool in the same order, no two can each hold the other's next pool, which
        is the circular wait every deadlock here would need. A pool later in the sequence that never
        frees a device leaves this worker blocked on that one queue holding the pools before it, and
        anything already held is released if the acquisition fails rather than held indefinitely.

        The same `launch_scenario` — the crash-retry loop's possibly erase-forced copy — goes to
        every target, since `preconditions` and `permissions` are scenario-level. Each target's share
        is judged by its own route's settings table (BE-0467): a value its route cannot apply fails
        the preflight unless that target declares it under `runsOn.ignoredSettings`.

        A device group takes one lease, for its last starting member, which prepares the device once;
        the group's other starting members then join it in reverse declared order, so the group's
        first starting member is the one in front when the first step runs (BE-0447). A later member
        joins nobody here: it comes up at its first `foreground`. Each anchor goes into `held` ahead
        of the members that joined it, so `_release_all`'s reverse walk stops every member's app
        before the anchor hands the device back.
        """
        later = set(s.later_targets)
        groups = [[n for n in g if n not in later] for g in s.device_groups]
        held: dict[str, Lease] = {}
        try:
            for group in sorted(groups, key=lambda g: (self.targets[g[0]].actuator, g[0])):
                anchor, *joining = reversed(group)
                pool = self.targets[anchor]
                eff, launch = resolve_context_tokens(pool.eff, launch_scenario, bindings, scratch)
                lease = pool.lease(eff, launch)
                held[anchor] = lease
                for name in joining:
                    member_eff, member_launch = resolve_context_tokens(
                        self.targets[name].eff, launch_scenario, bindings, scratch
                    )
                    held[name] = _join(lease, name, member_eff, member_launch)
        except BaseException:
            _release_all(held)
            raise
        return held

    def _artifacts(self, derived: Sequence[str] = ()) -> RunArtifactWriter | None:
        """The run's artifact sink, or None when this run keeps no run directory at all.

        *derived* names the secret values one scenario's `eval` steps produced (BE-0472); a writer
        for that scenario's evidence masks them too, without widening the shared run redactor.
        """
        if self.run_dir is None:
            return None
        return RunArtifactWriter(self.run_dir, self.redactor.with_values(derived))

    def _masked_fault(self, fault: BaseException | None, derived: DerivedSecrets) -> str:
        """An infrastructure fault's text, masked: it can quote what the backend was sent."""
        # Result-bound, so no `redact.fields` rules: one would cut the message off at a key (BE-0331).
        redactor = self.result_redactor.with_values(derived.values)
        return redactor.redact_text(redactor.redact_quoted(str(fault)))

    def _error_log_writer(
        self, sid: str, derived: DerivedSecrets
    ) -> Callable[[str], object] | None:
        """Writes `<sid>/internal_error.log`, or None when this run keeps no run directory."""
        if self.run_dir is None:
            return None

        def write(text: str) -> None:
            # Built per write, so a value derived since the scenario started is masked too.
            writer = self._artifacts(derived.values)
            assert writer is not None
            writer.write_text(f"{sid}/internal_error.log", text)

        return write

    def _now(self) -> float:
        """Monotonic seconds from the injected clock, or the real clock when none is wired.

        Used to meter the crash-recovery wall-clock budget; the injected clock is the seam that lets a
        test drive that budget deterministically (no real respawn delay).
        """
        return _resolve_now(self.clock)()

    def run_one(self, i: int, s: Scenario) -> RunResult:
        """Run one scenario on a freshly leased device and return its result.

        Args:
            i: The scenario's zero-based index, used for its ordered `NN-slug` evidence dir.
            s: The scenario to run.
        """
        sid = evidence_sid(i, s)
        # What this scenario's `eval` steps derive from a secret (BE-0472). Created here, once per
        # scenario rather than per attempt, so a crash retry and every writer after a raise still
        # mask what an earlier attempt derived; never stored on the shared runner.
        derived = DerivedSecrets()
        if self.trace_driver:
            return self._run_one_traced(i, s, sid, derived)
        return self._run_one_recorded(i, s, sid, derived)

    def _scenario_phases(self, s: Scenario) -> dict[str, HookPhases]:
        """The hook phases of every target this scenario drives, in declared order (BE-0491).

        A scenario with `preconditions.inheritSetup: false` drives none: the two scenario lists form
        a pair, and an `afterScenario` script typically tears down what a `beforeScenario` script
        created, so running it alone would act on outputs that were never written. The target's
        `cleanup` still runs, as it does today. The scenario's own entries are not shared, so they
        sit innermost either way (BE-0501).
        """
        if self.hooks is None:
            return {}
        names = driven_targets(s, self.eff.target) if s.preconditions.inherit_setup else []
        return nested(
            {name: phase for name in names if (phase := self.hooks.phases.get(name)) is not None},
            own_phases(s),
        )

    def _hook_context(self, s: Scenario, sid: str, **extra: object) -> Callable[[str], HookContext]:
        """Builds one target's hook context for this scenario."""
        hooks = self.hooks
        assert hooks is not None
        index = int(sid.split("-", 1)[0]) if sid.split("-", 1)[0].isdigit() else None
        driven = driven_targets(s, self.eff.target)
        first = driven[0]
        # A scenario's own entry judges every target the scenario drives; a target's, its owner.
        every = hooks.conditions.judged(driven)
        return lambda key: hooks.context(
            first if key == SCENARIO_LEVEL else key,
            **({"judged_targets": every} if key == SCENARIO_LEVEL else {}),
            # A scenario's own command reads the component outputs of every target it drives, which
            # the load already checked hold no name twice (BE-0512).
            targets=tuple(driven),
            level=key if key == SCENARIO_LEVEL else None,
            scenario=s.name,
            scenario_file=str(s.source_path) if s.source_path is not None else None,
            worker=self.worker_index.current(),
            scenario_index=index,
            scenario_id=sid,
            log_prefix=self.evidence_prefix,
            # A scenario-level `when` reads this scenario alone, never the run's set (BE-0497).
            scenario_tags=(tuple(s.tags),),
            **extra,
        )

    def _never_runs(self, i: int, s: Scenario, sid: str) -> RunResult | None:
        """This scenario's result when it never runs at all, or None when it does.

        Two cases, checked before anything is prepared for it — the hook phases included, since a
        scenario that never runs must not seed data and then tear it down (BE-0491). The worker
        check comes first: that scenario would never have run, so its reason is the truer one.

        A cancel that landed before the scenario started (BE-0370) fails it rather than dropping
        it, so `run_all` still returns exactly one result per scenario in declaration order and
        nothing downstream needs to know cancellation happened at all — an operator who cancels
        early in a long suite sees every scenario that never ran counted as a failure too, the
        accepted consequence of treating a cancelled run as failed at all.
        """
        if (worker_failure := self.worker_failures.get(i)) is not None:
            if self.progress is not None:
                self.progress(
                    f"✘ scenario {i + 1}/{self.total}: {s.name} (unsupported on this worker)"
                )
            return RunResult(
                scenario=s.name, ok=False, steps=[], backend="", sid=sid, failure=worker_failure
            )
        if self.cancelled():
            return self._cancelled_result(i, s, sid)
        return None

    def _cancelled_result(
        self, i: int, s: Scenario, sid: str, actuator: str | None = None
    ) -> RunResult:
        """The result of a scenario a cancel stopped before any of its steps ran.

        *actuator* is the scenario's own resolved actuator; `_never_runs` runs before that
        resolution, so it falls back to the runner-level one.
        """
        if self.progress is not None:
            self.progress(f"✘ scenario {i + 1}/{self.total}: {s.name} (cancelled)")
        return RunResult(
            scenario=s.name,
            ok=False,
            steps=[],
            backend=actuator or self.actuator or "",
            sid=sid,
            failure=CANCELLED_FAILURE,
        )

    def _teardown_deadline(self) -> float | None:
        """When a cancelled run's hook teardown must finish by, or None when nothing cancelled it.

        The same slice of the grace window a scenario's own `cleanup` phase is bounded by, so a
        `SIGTERM` is not held off for one more `timeout` per entry (default 300s each).
        """
        if not self.cancelled():
            return None
        return float(time.monotonic() + cancelled_teardown_seconds(grace_seconds()))

    def _hook_sandboxes(self, s: Scenario) -> dict[str, SandboxRuntime]:
        """Each level's container; the scenario's own entries use its first target's (BE-0501)."""
        assert self.hooks is not None
        boxes = dict(self.hooks.sandboxes)
        if (box := boxes.get(driven_targets(s, self.eff.target)[0])) is not None:
            boxes[SCENARIO_LEVEL] = box
        return boxes

    def _hook_cwd_bases(self, s: Scenario) -> dict[str, Path]:
        """Where the scenario's own entries resolve `cwd`: its file's directory (BE-0501)."""
        return {SCENARIO_LEVEL: s.source_path.parent} if s.source_path is not None else {}

    @contextlib.contextmanager
    def _scenario_scratch(self) -> Generator[Path | None]:
        """This scenario's own scratch directory, from `beforeScenario` to after `afterScenario`."""
        if self.hooks is None or self.hooks.scratch is None:
            yield None
            return
        with self.hooks.scratch.scenario(sandboxed=bool(self.hooks.sandboxes)) as path:
            yield path

    def _scratch_view(self, scratch_dir: Path | None) -> ScratchView | None:
        """The directories this scenario's token-built `storageState` may sit in (BE-0529)."""
        if self.hooks is None or (area := self.hooks.scratch) is None:
            return None
        roots = (area.run_dir, *((scratch_dir,) if scratch_dir is not None else ()))
        return ScratchView(roots, area.root if self.hooks.sandboxes else None)

    def _hook_value_problem(
        self, s: Scenario, outputs: HookOutputs, scratch: ScratchView | None
    ) -> str | None:
        """Why a value the hook commands were to provide is unusable, or None, before any lease.

        The context block is read per target and merged, so a token the scenario overrode needs no
        value and a `hooks` component name is looked up under its own target (BE-0512, BE-0529).
        """
        effs = [self.targets[name].eff for name in self._routed(s)] or [self.eff]
        referenced = find_tokens(
            s.model_dump(by_alias=True, exclude={"preconditions": {"subject": {"context"}}})
        )
        for eff in effs:
            referenced |= context_tokens(eff, s.preconditions)
        if (why := missing_hook_key(referenced, outputs)) is not None:
            return why
        for eff in effs:
            block = target_context(eff, s.preconditions)
            state = block.storage_state if block is not None else None
            if state is None or not holds_hook_token(state):
                continue
            try:
                resolve_state_path(
                    state,
                    self._bindings_with_hooks(outputs) or {},
                    base_dir=eff.base_dir,
                    scratch=scratch,
                )
            except ValueError as e:
                return str(e)
        return None

    def _before_scenario(
        self, s: Scenario, sid: str, scratch_dir: Path | None = None
    ) -> HookPhaseResult | None:
        """Run every declared target's `beforeScenario`, or None when there is nothing to run.

        Runs ahead of the device lease and the app launch, so the app reads seeded data at startup.
        """
        phases = self._scenario_phases(s)
        if not phases or self.hooks is None:
            return None
        return run_phase(
            self.hooks.runner,
            "beforeScenario",
            phases,
            self._hook_context(s, sid, scratch_dir=scratch_dir),
            inherited=self.hooks.outputs,
            sandboxes=self._hook_sandboxes(s),
            cwd_bases=self._hook_cwd_bases(s),
        )

    def _after_scenario(
        self,
        s: Scenario,
        sid: str,
        result: RunResult,
        before: HookPhaseResult | None,
        scratch_dir: Path | None = None,
    ) -> None:
        """Run `afterScenario` for the verdict this scenario reached, and fold in its failures.

        The rule a scenario's own `cleanup` follows: a teardown failure becomes the verdict on a
        passing scenario, and is appended behind an existing failure. Every declared target is
        visited, in reverse declared order, and a rule still runs after an earlier one failed. A
        target-level `beforeScenario` failure skips the scenario's own list, whose preparation never
        began (BE-0501).
        """
        phases = self._scenario_phases(s)
        if before is not None and not before.ok and SCENARIO_LEVEL not in before.reached:
            phases.pop(SCENARIO_LEVEL, None)
        if not phases or self.hooks is None:
            return
        verdict = "success" if result.ok else "failure"
        after = run_phase(
            self.hooks.runner,
            "afterScenario",
            phases,
            self._hook_context(s, sid, verdict=verdict, scratch_dir=scratch_dir),
            # What this scenario's own `beforeScenario` wrote, not just the run-level outputs: a
            # teardown script reads the very value its `beforeScenario` counterpart created, which
            # is the shape the item's own example has (delete the user that was just created).
            inherited=before.outputs if before is not None else self.hooks.outputs,
            sandboxes=self._hook_sandboxes(s),
            cwd_bases=self._hook_cwd_bases(s),
            deadline=self._teardown_deadline(),
        )
        self.hooks.records += after.records
        if after.ok:
            return
        result.failure = (
            f"{result.failure}; {after.reason}" if result.failure else _hook_failure(after)
        )
        result.ok = False

    def _finish_hooks(
        self,
        s: Scenario,
        sid: str,
        result: RunResult,
        before: HookPhaseResult | None,
        scratch_dir: Path | None,
        derived: DerivedSecrets,
    ) -> None:
        """`_after_scenario` for a scenario with a verdict, which a teardown fault must not discard."""
        try:
            self._after_scenario(s, sid, result, before, scratch_dir)
        except Exception as teardown:  # noqa: BLE001  # it joins the verdict instead
            reason = f"afterScenario raised: {self._masked_fault(teardown, derived)}"
            result.failure = f"{result.failure}; {reason}" if result.failure else reason
            result.ok = False

    def _record_raised(
        self,
        s: Scenario,
        sid: str,
        exc: BaseException,
        before: HookPhaseResult | None,
        scratch_dir: Path | None,
        derived: DerivedSecrets,
    ) -> None:
        """Keep why a scenario raised, and what its teardown then did, in its `result.json`.

        The two scenario lists are a pair, so a `beforeScenario` that already seeded must be undone
        even when the scenario never reached a verdict of its own (BE-0491). Writing the result is
        what lets the aborted run's report name this reason. Nothing here may replace *exc*.
        """
        fault = f"{type(exc).__name__}: {self._masked_fault(exc, derived)}".removesuffix(": ")
        result = RunResult(
            scenario=s.name,
            ok=False,
            steps=[],
            backend=self.actuator or "",
            sid=sid,
            failure=f"the scenario raised before it produced a verdict: {fault}",
        )
        try:
            self._after_scenario(s, sid, result, before, scratch_dir)
        except Exception as teardown:  # noqa: BLE001  # it joins the reason instead
            why = self._masked_fault(teardown, derived)
            result.failure = f"{result.failure}; afterScenario raised: {why}"
            _logger.warning(
                "scenario %s: afterScenario also raised: %s",
                s.name,
                self.redactor.mask_printed(why),
            )
        mask_derived_text(result, Redactor(None).with_values(derived.values))
        self._write_result(s, sid, result)

    def _run_one_recorded(
        self, i: int, s: Scenario, sid: str, derived: DerivedSecrets
    ) -> RunResult:
        """`_run_one_impl`, then its verdict persisted to `<sid>/result.json` straight away.

        The scenario's own hook phases wrap it (BE-0491): `beforeScenario` first, whose failure
        skips the launch and the steps, and `afterScenario` once the verdict exists — before the
        verdict is written, so `result.json` carries what a failed teardown did to it.
        """
        # Ahead of any hook: a scenario the worker cannot run, or one a cancel already landed on,
        # never runs — so it must not seed data and tear it down either.
        if (skip := self._never_runs(i, s, sid)) is not None:
            return skip
        if self.hooks is None and own_phases(s) is not None:
            # Running the steps without the preparation they were written against would judge a
            # state the scenario never described, so it fails rather than skipping its commands.
            result = RunResult(
                scenario=s.name,
                ok=False,
                steps=[],
                backend=self.actuator or "",
                sid=sid,
                failure="the scenario declares `hooks`, but this run was started without a hook "
                "session to run them (BE-0501)",
            )
            self._write_result(s, sid, result)
            return result
        with contextlib.ExitStack() as stack:
            try:
                scratch_dir = stack.enter_context(self._scenario_scratch())
            except (OSError, SandboxError) as exc:
                # Preparation for this scenario alone, so it fails this one; raising would discard
                # every other scenario's verdict. Only the entry is guarded, never the steps.
                result = RunResult(
                    scenario=s.name,
                    ok=False,
                    steps=[],
                    backend=self.actuator or "",
                    sid=sid,
                    failure=f"the scenario's scratch directory could not be prepared: {exc}",
                )
                self._write_result(s, sid, result)
                return result
            return self._run_one_hooked(i, s, sid, derived, scratch_dir)

    def _run_one_hooked(
        self,
        i: int,
        s: Scenario,
        sid: str,
        derived: DerivedSecrets,
        scratch_dir: Path | None,
    ) -> RunResult:
        """The scenario wrapped in its own hook phases, inside its scratch directory's lifetime."""
        before = self._before_scenario(s, sid, scratch_dir)
        if before is not None:
            assert self.hooks is not None  # `_before_scenario` returns None without a session
            self.hooks.records += before.records
        outputs = (before.outputs if before is not None else None) or (
            self.hooks.outputs if self.hooks is not None else None
        )
        if outputs is not None:
            # A `mask: true` hook value is a secret of this scenario's evidence too: registering it
            # here masks it in every artifact the scenario writes from now on, and in the finished
            # result, not only in the hook's own log (BE-0472's seam). Ahead of the early returns,
            # whose teardown fault can quote it.
            derived.register(outputs.secret_values())
        if before is not None and not before.ok:
            result = RunResult(
                scenario=s.name,
                ok=False,
                steps=[],
                backend=self.actuator or "",
                sid=sid,
                failure=_hook_failure(before),
            )
            self._finish_hooks(s, sid, result, before, scratch_dir, derived)
            self._write_result(s, sid, result)
            return result
        scratch = self._scratch_view(scratch_dir)
        if (
            outputs is not None
            and (why := self._hook_value_problem(s, outputs, scratch)) is not None
        ):
            # Checked once the commands have run, since the command decides which keys it writes.
            # The load-time check already proved the hook *name* is one this scenario can read.
            result = RunResult(
                scenario=s.name,
                ok=False,
                steps=[],
                backend=self.actuator or "",
                sid=sid,
                failure=why,
            )
            self._finish_hooks(s, sid, result, before, scratch_dir, derived)
            self._write_result(s, sid, result)
            return result
        if outputs is not None:
            # A header value that reads a hook's output is a secret too, whether or not the entry set
            # `mask` (BE-0565): the page's own view never shows it, and no artifact should either.
            derived.register(
                hook_header_values(
                    [t.eff for t in self.targets.values()] if self.targets else [self.eff],
                    [s],
                    self._bindings_with_hooks(outputs) or {},
                )
            )
        try:
            result = self._run_one_impl(i, s, sid, derived, outputs, scratch)
        except BaseException as exc:
            # A `DeviceError` is re-raised on purpose deeper in, and a crash can escape too.
            self._record_raised(s, sid, exc, before, scratch_dir, derived)
            raise
        self._finish_hooks(s, sid, result, before, scratch_dir, derived)
        # Every consumer from here on — result.json, the manifest and reports, CI annotations, a
        # webhook — reads these fields, so masking them once here covers each (BE-0472).
        mask_derived_text(result, Redactor(None).with_values(derived.values))
        self._write_result(s, sid, result)
        return result

    def _write_result(self, s: Scenario, sid: str, result: RunResult) -> None:
        """Persist the finished scenario's verdict to `<sid>/result.json` before the next one starts.

        `manifest.json` is written only once the run ends, so this is what survives a run killed
        midway. Each worker writes its own `<sid>`, so parallel workers never share a file.
        """
        if self.run_dir is None:
            return
        try:
            RunArtifactWriter(self.run_dir, self.result_redactor).write_json(
                f"{sid}/result.json", scenario_result_dict(result)
            )
        except (OSError, TypeError) as exc:
            # A partial-progress record, not the verdict: `manifest.json` still carries the result,
            # so a failed write is warned about rather than allowed to end the run. `TypeError`
            # covers a `RunResult` field JSON cannot encode (the BE-0424 `bytes` case) — that still
            # fails loudly when `manifest.json` is written, but must not abort the suite here.
            _logger.warning("scenario %s: writing result.json failed (%s)", s.name, exc)

    def _run_one_traced(self, i: int, s: Scenario, sid: str, derived: DerivedSecrets) -> RunResult:
        """`_run_one_impl` under an open driver trace, flushed to `<sid>/driver_trace.json`."""
        # BE-0415: opened *before* `_run_one_impl` leases a device, so the driver it constructs
        # (`self.lease(...)` -> `launch_driver` -> `backends.make_driver`) sees a trace already open
        # at construction time — see `tracing`'s module docstring and `XcuitestDriver`/`AdbDriver`'s
        # own construction-time checks. Flushed once per scenario, across every crash-recovery
        # retry, in a `finally` so a scenario that raises past `_run_one_impl` still leaves its
        # partial trace on disk — exactly the crash case this feature exists to help diagnose.
        # The verdict is persisted inside the `try`, ahead of the trace flush, so a process killed
        # while serializing the (diagnostic) trace still leaves the finished scenario's result.
        with tracing.open_trace() as trace_ctx:
            try:
                result = self._run_one_recorded(i, s, sid, derived)
            finally:
                # Masks what the scenario derived from a secret, even when it raised (BE-0472).
                writer = self._artifacts(derived.values)
                if writer is not None:
                    try:
                        writer.write_json(
                            f"{sid}/driver_trace.json",
                            tracing.trace_document(s.name, trace_ctx),
                        )
                    except OSError as exc:
                        # Diagnostic only, like `--zip` / `--evidence-store`: a failed trace write
                        # is warned about, never allowed to end the run or displace the scenario's
                        # own in-flight exception.
                        _logger.warning(
                            "scenario %s: writing driver_trace.json failed (%s)", s.name, exc
                        )
        return result

    # Genuinely long: the per-scenario run on the deterministic run path. Splitting it carries real
    # behavioral risk, so it waits for a refactor of its own rather than riding a lint ceiling
    # (BE-0386).
    def _run_one_impl(  # noqa: C901, PLR0912, PLR0915
        self,
        i: int,
        s: Scenario,
        sid: str,
        derived: DerivedSecrets,
        hook_outputs: HookOutputs | None = None,
        scratch: ScratchView | None = None,
    ) -> RunResult:
        """`run_one`'s actual body.

        Runs once per crash-recovery attempt, inside — or, when `--trace-driver` is off, without —
        the open trace `run_one` wraps it in.

        *hook_outputs* is what `beforeRun` and this scenario's own `beforeScenario` entries wrote
        (BE-0491); its values reach the steps as `${hooks.<name>.<key>}`.
        """
        if (skip := self._never_runs(i, s, sid)) is not None:
            return skip
        if self.progress is not None:
            self.progress(f"▶ scenario {i + 1}/{self.total}: {s.name}")
        # Resolve this scenario's actuator and capability set. With a per-scenario resolver (BE-0240)
        # the cheapest actuator the scenario can run on is chosen here; with none, the run's fixed
        # `actuator`/`caps` are used (today's path). Either way the preflight fails a scenario the
        # actuator can't run *before* any device is leased (BE-0082 fail-fast).
        actuator = self.actuator
        caps = self.caps
        dropped = self.dropped
        if routed := self._routed(s):
            # Each declared target is preflighted against its own backend's capability set, over
            # only the steps routed to it (BE-0428). Sharing one set would reject a construct the
            # second target supports, or admit one it does not.
            if (unsupported := self._preflight_targets(s)) is not None:
                if self.progress is not None:
                    self.progress(
                        f"✘ scenario {i + 1}/{self.total}: {s.name} "
                        f"({app_text(self.progress, unsupported)})"
                    )
                return RunResult(
                    scenario=s.name,
                    ok=False,
                    steps=[],
                    backend=self.targets[routed[0]].actuator,
                    sid=sid,
                    failure=unsupported,
                )
            actuator = self.targets[routed[0]].actuator
            caps = None  # already checked per target, against each one's own set
        elif self.resolve_actuator is not None:
            try:
                actuator = self.resolve_actuator(s)
            except RuntimeError as exc:
                # No iOS actuator is even available (e.g. no xcodebuild and idb absent): a clean
                # per-scenario failure, not a crash that aborts the whole run.
                if self.progress is not None:
                    self.progress(
                        f"✘ scenario {i + 1}/{self.total}: {s.name} "
                        f"({app_text(self.progress, str(exc))})"
                    )
                return RunResult(
                    scenario=s.name, ok=False, steps=[], backend="", sid=sid, failure=str(exc)
                )
            report = self._run_capabilities(actuator, self.eff, self.udid_spec)
            caps, dropped = report.capabilities, report.dropped
        reasons = capability_preflight.unsupported(s, caps, dropped) if caps is not None else []
        if not routed:
            reasons += capability_preflight.declared_version_reasons(s, self.eff)
        # The settings check (BE-0467) needs only the route, so it runs even where no capability set
        # was resolved; the routed path above already ran it per target.
        if not routed and (problems := _settings_problems(actuator, self.eff, s, self.udid_spec)):
            reasons.append(problems)
        if not routed and (problems := _step_value_problems(actuator, s, self.eff)):
            reasons.append(problems)
        if reasons:
            if self.progress is not None:
                self.progress(
                    f"✘ scenario {i + 1}/{self.total}: {s.name} (unsupported on {actuator})"
                )
            return RunResult(
                scenario=s.name,
                ok=False,
                steps=[],
                backend=actuator or "",
                sid=sid,
                failure=f"unsupported on backend '{actuator}': {'; '.join(reasons)}",
            )
        # Once an earlier scenario has established that recovery is not going to work on this host,
        # every later scenario must fail this fast — checked here, before the first lease of this
        # scenario is even attempted, not only inside the crash-retry loop's own `except` below.
        # Without this, a device that has already demonstrated it cannot recover still gets one full
        # cold-spawn attempt per remaining scenario (each paying up to a full readiness ceiling plus
        # its own device-recovery ladder) before the job's own CI `timeout-minutes` cancels it — the
        # same undiagnosable-cancellation outcome the run-level budget exists to turn into a loud,
        # fast failure, just moved one scenario later.
        #
        # Deliberately the latch, not the weaker `exhausted()`: the accumulated total bills recovery
        # time whether the scenario that spent it ultimately passed or failed, so a single
        # slow-but-successful recovery (a device replacement that takes a while and then works) can
        # cross the budget on its own — that says the device took a while, not that it is broken.
        # Latching on bare `exhausted()` would fail every remaining scenario on a device that had
        # just proven it *can* recover. The latch is only set once a scenario's own loop has actually
        # ended in failure for a reason that says otherwise (both set below, at those exact
        # failures), which is the real evidence — a cheap threadsafe read either way, so this costs
        # nothing on the common, unbounded-budget path.
        #
        # Read as a cause rather than a bool because the two causes are not interchangeable to an
        # operator, and because a run latched by a timeout may have no budget at all: formatting an
        # unset one here raised a `TypeError` out of `run_one` and discarded the run's verdicts
        # (BE-0374).
        if (given_up_cause := self.run_crash_budget.given_up_cause()) is not None:
            if self.progress is not None:
                self.progress(
                    f"✘ scenario {i + 1}/{self.total}: {s.name} "
                    f"(crash recovery abandoned: {given_up_cause})"
                )
            never_leased_failure = f"backend crash recovery skipped: {given_up_cause}, so this scenario was never leased"
            return RunResult(
                scenario=s.name,
                ok=False,
                steps=[],
                backend=actuator or "",
                sid=sid,
                failure=never_leased_failure,
                # No device was ever leased, so no recording was ever attempted — disclose why the
                # report's video player is empty instead of leaving it looking like a plain miss
                # (BE-0020's channel, reused here rather than left to a bare "no recording"). Only
                # when the scenario actually asked for video (BE-0028's opt-in): `SkippedCapture` means
                # "requested but unavailable", so a scenario with no capturePolicy/`capture` naming
                # video must stay silent here the same way `requested_intervals` itself does.
                skipped_captures=(
                    [SkippedCapture(kind="video", reason=never_leased_failure)]
                    if "video" in requested_intervals(s, self.eff.capture)
                    else []
                ),
            )
        # Backend-crash recovery: a mid-scenario runner/host crash (base.BackendCrashError) is
        # backend infrastructure, not a verdict — discard the dead lease, lease a fresh device (a
        # cold respawn), and re-run the whole scenario from the start, bounded by `crash_retries`.
        # A scenario that crashes every attempt exhausts the budget and fails loudly (BE-0049).
        try:
            handler = (
                self.alert_guard_for(s) if self.alert_guard_for is not None else self.alert_guard
            )
        except UncoveredSystemAlertLocale as exc:
            # A `systemAlert` interrupts entry names a prompt this scenario's locale has no known
            # labels for — the same fail-loudly-before-any-device-work choice `handleSystemAlert`'s
            # own `prompt`/`choice` resolution makes, surfaced here as a clean per-scenario failure
            # rather than an uncaught exception that would abort the whole run.
            if self.progress is not None:
                self.progress(
                    f"✘ scenario {i + 1}/{self.total}: {s.name} "
                    f"({app_text(self.progress, str(exc))})"
                )
            return RunResult(
                scenario=s.name,
                ok=False,
                steps=[],
                backend=actuator or "",
                sid=sid,
                failure=str(exc),
            )
        last_crash: BackendCrashError | None = None
        # The newest crash whose own `partial_artifacts` is non-empty — kept apart from `last_crash`
        # because the *last* crash is not necessarily the one that recorded anything: a later attempt
        # can crash during lease bring-up, before `run_scenario` (and its interval finalize) is even
        # entered, leaving that attempt's own `partial_artifacts` at its `None` default while an
        # earlier attempt's recording still sits on disk.
        partial_artifacts: list[Any] = []
        # The lease the most recent mid-run crash ran on (BE-0421). Kept separately from `lz`, which is
        # reset to None per attempt: a loop that ends on a lease-time crash, or on a forced-erase
        # prep that timed out, leaves `lz` empty while the environment behind an *earlier* attempt
        # still holds the crash evidence this scenario failed for.
        crashed_lz: Lease | None = None
        # The count + wall-clock retry decision; Unit 2 of BE-0334 wires the conformance harness onto
        # the same helper so the two recovery paths cannot drift. The wall-clock deadline it holds is set at the
        # *first* crash (so the first respawn is never blocked — a genuine one-off is still ridden
        # out) and caps the total time a never-recovering runner can spend paying a fresh cold-startup
        # ceiling per respawn. An unset budget keeps the count as the only cap.
        budget = CrashRecoveryBudget(self.crash_retries, self.crash_recovery_budget, self._now)
        budget_spent = False
        run_budget_spent = False
        # Whether a cancel request is what stopped this scenario's crash recovery (BE-0370), reported
        # in the failure below so the report says why recovery ended rather than blaming a budget.
        cancelled_recovery = False
        # The device-preparation timeout that stopped this scenario's crash recovery, if one did
        # (BE-0374). Kept rather than just flagged: it names the command and the deadline it
        # exceeded, which is what tells an operator reading the report that the host was wedged
        # rather than that a scenario failed for unexplained reasons.
        device_timeout: device_errors.DeviceTimeout | None = None
        # Local to this call, never shared: `run_crash_budget` bills only the seconds *this*
        # scenario's own loop actually spends recovering (started at its first crash, in the
        # `finally` below), not wall-clock elapsed since some earlier scenario's crash — see
        # `RunCrashRecoveryBudget`'s own docstring for why a shared start-of-episode timestamp would
        # be unsafe under `workers > 1`.
        recovery_started: float | None = None
        # Whether this scenario may still escalate a crash retry above the forced erase to a
        # replacement device (BE-0354). An erase resets the device's data, so it recovers the app-data
        # corruption class; it was measured not to clear a Simulator whose capture services have
        # wedged, and the erased device came back wedged. Two signals select the rung: an erase that
        # was already tried and crashed again, and a video-start confirmation that stalled — the
        # earliest symptom of exactly that degradation. Only the Simulator XCUITest route on an
        # unpinned run with an `appPath` can serve it, so everywhere else this stays False and the
        # erase rung is unchanged. At most one replacement per scenario, so a device that keeps
        # crashing cannot mint a `bajutsu-recovered-*` device per attempt.
        #
        # The two opt-outs the erase rung honors are folded in here rather than left to the
        # escalation condition below, because a replacement resets strictly *more* than an erase
        # does — a blank device carries no app data at all. Reading them only where `forced_erase` is
        # computed would leave the stall signal free to swap the device out from under a scenario
        # whose merged `reinstall` is `overwrite` to keep its data — its own, or its target's
        # `subject.reinstall` default (BE-0452) — or from under an operator who asked for `--no-erase`,
        # which is the opposite of what either opt-out means. A `forced_erase` attempt already
        # implies both, so folding them in loses nothing on that path.
        can_replace = (
            self.force_erase_on_retry
            and resolve_preconditions(self.eff, s.preconditions).reinstall != "overwrite"
            and device_replacement_supported(actuator, self.eff, self.udid_spec)
        )
        replaced = False
        try:
            for attempt in range(1, budget.total_attempts + 1):
                if self.trace_driver:
                    # Stamped *before* this attempt leases (and constructs) a driver — a cold
                    # respawn's own readiness round trips happen inside `self.lease(...)` below, so
                    # stamping any later would misattribute them to the previous attempt. `run_one`
                    # always opens a trace before calling here whenever `self.trace_driver` is True.
                    trace_ctx = tracing.current_trace()
                    assert trace_ctx is not None
                    trace_ctx.attempt = attempt
                # Reset per attempt: the crash handler reads it to reach the lease's own signals, and
                # a lease-time crash must not be judged on the previous attempt's lease.
                lz: Lease | None = None
                # Every other declared target's lease (BE-0428), keyed by name, empty on a
                # single-target run. Reset per attempt alongside `lz` for the same reason: a retry
                # relaunches the whole set, so the previous attempt's drivers are already gone.
                others: dict[str, Lease] = {}
                # A retry forces the device recovery `reinstall: erase` would give: respawning onto the
                # device that just wedged reproduces the crash. Skipped on a merged `reinstall:
                # overwrite`, from the scenario or its target's default (the app data must survive),
                # on `not self.force_erase_on_retry` (the operator's `--no-erase`), and wherever
                # forcing `erase` would itself raise (`erase_precondition_supported`, which would
                # abort the whole run). A merged `clean` is NOT a skip signal: it keeps no data.
                # An escalated attempt keeps this forced erase; the environment serving a replacement
                # drops it. Every one of these choices is argued in BE-0353.
                retry_scenario = s
                if (
                    attempt > 1
                    and self.force_erase_on_retry
                    and resolve_preconditions(self.eff, s.preconditions).reinstall != "overwrite"
                    and erase_precondition_supported(actuator, self.eff, self.udid_spec)
                    # The forced erase reaches every routed target too, so each one's route must
                    # erase; a real-device secondary would otherwise refuse it and end the run.
                    and all(
                        erase_precondition_supported(p.actuator, p.eff, p.udid_spec)
                        for p in (self.targets[n] for n in self._routed(s))
                    )
                ):
                    pre = s.preconditions
                    retry_scenario = s.model_copy(
                        update={
                            "preconditions": pre.model_copy(
                                update={
                                    "subject": pre.subject.model_copy(update={"reinstall": "erase"})
                                }
                            )
                        }
                    )
                forced_erase = retry_scenario is not s
                # Lease *inside* the try so a crash during bring-up — the launch/readiness gate, not only a
                # scenario step — is caught by the same recovery. `self.lease` runs launch_driver, whose
                # `await_ready` surfaces a BackendCrashError when the resident runner answers /health at
                # cold spawn and then crashes on the first readiness query, before any step runs; without
                # this, that crash escaped the loop and failed the whole run. `_run_on_lease` releases the
                # lease in its own `finally` (on a mid-step crash too, so the dead lease is never leaked); a
                # lease-time crash leaves no lease to release (the pool tears down its own failed lease), and
                # the retry leases afresh — a cold respawn, since the pool drops the dead warm runner.
                try:
                    try:
                        lz, others = self._lease_set(s, retry_scenario, hook_outputs, scratch)
                    except device_errors.DeviceError as exc:
                        # A failed forced-erase prep (`simctl.DeviceError`/`adb.DeviceError`, e.g. the
                        # device rejected `erase`/`shutdown`/`boot`) is not a `BackendCrashError`, so it
                        # would otherwise escape this loop's own `except` below and abort the whole run
                        # past `run_all` — losing every already-passed scenario's verdict, worse than
                        # the bare in-place respawn this forced retry replaces. Degrade to that bare
                        # respawn instead, exactly like today whenever erase isn't forced; that lease's
                        # own faults (a `BackendCrashError`, or another `DeviceError`) are handled the
                        # same way a bare respawn's already are — the latter still propagates and ends
                        # the run, since nothing about *that* path changed. An escalated attempt
                        # degrades through the same branch and for the same reason: creating a device
                        # can fail on a host with no runtimes left, and losing every passed scenario's
                        # verdict over that is worse than retrying onto the device this run has. The
                        # degradation is logged because the fault is otherwise dropped here.
                        #
                        # A *timeout* on this forced-erase lease is the one fault that reasoning does
                        # not cover — see BE-0374's Motivation for the argument (a refusal is evidence
                        # about one operation; a timeout is evidence the service behind every
                        # operation stopped answering) and its Alternatives considered for why this
                        # stays scoped to the forced-erase lease alone. Fail this one scenario instead
                        # of degrading, keeping every verdict already earned.
                        if isinstance(exc, device_errors.DeviceTimeout) and forced_erase:
                            device_timeout = exc
                            _logger.warning(
                                "scenario %s: forced-erase prep timed out (%s); "
                                "failing the scenario and latching the run",
                                s.name,
                                self.redactor.mask_printed(self._masked_fault(exc, derived)),
                            )
                            # Leaves the retry loop, so the `finally` below still bills this
                            # scenario's own recovery time and the failure block still reports it.
                            break
                        # A refused precondition is the scenario's own starting state, which no
                        # respawn can change.
                        if not forced_erase or isinstance(exc, device_errors.PreconditionError):
                            raise
                        _logger.warning(
                            "scenario %s: forced-erase prep failed (%s); "
                            "degrading to a bare respawn",
                            s.name,
                            self.redactor.mask_printed(self._masked_fault(exc, derived)),
                        )
                        lz, others = self._lease_set(s, s, hook_outputs, scratch)
                    if self.trace_driver:
                        # BE-0415: wraps the `Lease` this attempt just returned, not anything inside
                        # `pool.py` — `device_pool`'s warm-driver cache stores the raw driver
                        # separately from the `Lease` object, so wrapping there would leak a wrapped
                        # driver into that cache and double-wrap it on the next lease. Mutating this
                        # already-returned `Lease.driver` never touches that cache. (The context's
                        # `attempt` number is stamped at the top of this loop, before the lease that
                        # just returned `lz` — not here — so a cold respawn's own readiness round
                        # trips are attributed to the attempt that actually made them.)
                        lz.driver = tracing.traced(lz.driver)
                        # Every other declared target's lease too (BE-0428): a two-target scenario's
                        # trace would otherwise contain only the primary's half of the round trips,
                        # with nothing saying the other half was never instrumented.
                        for extra in others.values():
                            extra.driver = tracing.traced(extra.driver)
                    if attempt > 1:
                        _logger.info(
                            "scenario %s: backend respawned and recovered on attempt %d/%d",
                            s.name,
                            attempt,
                            budget.total_attempts,
                        )
                        if self.progress is not None:
                            self.progress(
                                f"✔ scenario {i + 1}/{self.total}: {s.name} — backend respawned "
                                f"and recovered (attempt {attempt}/{budget.total_attempts})"
                            )
                    if recovery_started is not None:
                        # Recovery ended when the lease came back; what follows is the scenario's own
                        # work, not recovery. A mid-step crash below re-arms the clock.
                        self.run_crash_budget.add_recovery_time(self._now() - recovery_started)
                        recovery_started = None
                    return _with_stall_notes(
                        self._run_on_lease(
                            lz, others, handler, i, s, sid, derived, actuator, hook_outputs
                        ),
                        lz,
                    )
                except device_errors.PreconditionError as exc:
                    reason = self.redactor.with_values(derived.values).redact_text(str(exc))
                    if self.progress is not None:
                        self.progress(
                            f"✘ scenario {i + 1}/{self.total}: {s.name} "
                            f"({app_text(self.progress, reason)})"
                        )
                    return RunResult(
                        scenario=s.name,
                        ok=False,
                        steps=[],
                        backend=actuator or "",
                        sid=sid,
                        failure=reason,
                        derived_secrets=list(derived.values),
                        injected_contexts=self._injected_contexts(s),
                    )
                except RunCancelled:
                    # A cancel stopped this attempt's bring-up (a runner build). Without a result
                    # here it would end the run with no manifest (BE-0370).
                    if last_crash is not None:
                        cancelled_recovery = True
                        break
                    return self._cancelled_result(i, s, sid, actuator)
                except BackendCrashError as crash:
                    # Nothing is released here: `_lease_set` already rolls back its own partial
                    # bring-up, and `_run_on_lease` owns the whole set's release in its `finally`
                    # once entered. Releasing again would run `pool.py`'s non-idempotent
                    # `release()` — which ends in `free.put(udid)` — twice per extra target on
                    # every mid-step crash, handing one device to two workers (BE-0428).
                    last_crash = crash
                    if crash.partial_artifacts:
                        partial_artifacts = crash.partial_artifacts
                    if lz is not None:
                        crashed_lz = lz
                    if recovery_started is None:
                        recovery_started = self._now()
                    run_exhausted = self.run_crash_budget.exhausted()
                    decision = budget.on_crash(attempt)
                    # The count would allow another respawn but the scenario's own wall-clock budget,
                    # or the run-level one shared with every scenario, is spent: distinct end states
                    # from "attempts exhausted", surfaced in the failure below. `run_budget_spent` is
                    # true only when the run-level budget is *why* recovery stopped — if the count or
                    # the scenario's own budget already said no more retries, that stays the reported
                    # cause rather than a run-level exhaustion that happened to coincide with it.
                    budget_spent = decision.budget_spent
                    run_budget_spent = run_exhausted and decision.will_retry
                    will_retry = decision.will_retry and not run_exhausted
                    if will_retry and self.cancelled():
                        # A retry leases afresh — on XCUITest a cold respawn, and a forced erase on top
                        # — and that bring-up can outlive the grace window the canceller is waiting
                        # out, which would let the run be killed before `_assemble_report` wrote a
                        # manifest: exactly the silent gap BE-0370 removes, reintroduced on the crash
                        # path. So a cancelled run stops recovering and fails this scenario now,
                        # keeping every verdict it has already reached.
                        will_retry, cancelled_recovery = False, True
                    if will_retry and can_replace and not replaced and lz is not None:
                        # The two signals that say the device itself is degraded past what an erase
                        # clears. A crash whose attempt already ran on an erased device has spent that
                        # remedy; a stalled video start says the capture pipeline was not producing
                        # before the scenario even began, which is the degradation class the erase was
                        # observed not to clear, so it escalates from the first crash. The request is
                        # made on the crashed lease because the environment behind it is the one the
                        # pool keeps for this device — the next lease's bring-up is what serves it. A
                        # lease-time crash leaves no lease to ask, so it keeps the erase rung.
                        # Unlike every rung below it, this remedy is bound to one *device* and lands
                        # on a later lease, which is sound only because `can_replace` implies an
                        # unpinned run: that is a pool of one device served by one worker, so the next
                        # lease is necessarily this same device (see `device_replacement_supported`).
                        # `replaced` is set on the request rather than on an observed swap, so a
                        # request the pool dropped (an evicted warm environment) spends the
                        # allowance — deliberately conservative, since the allowance exists to bound
                        # how many devices a scenario can mint, and the attempt still gets the erase.
                        stalled = lz.video_start_stalled()
                        if forced_erase or stalled:
                            lz.request_device_replacement()
                            replaced = True
                            _logger.warning(
                                "scenario %s: %s; escalating the retry to a replacement device",
                                s.name,
                                "the video recording never confirmed it started"
                                if stalled
                                else "a forced-erase retry crashed again",
                            )
                    _logger.warning(
                        "scenario %s: backend crashed mid-run (attempt %d/%d)%s: %s",
                        s.name,
                        attempt,
                        budget.total_attempts,
                        ", respawning and retrying" if will_retry else "",
                        self.redactor.mask_printed(self._masked_fault(crash, derived)),
                    )
                    if self.progress is not None and will_retry:
                        self.progress(
                            f"⟳ scenario {i + 1}/{self.total}: {s.name} — backend crashed mid-run, "
                            f"respawning and retrying (attempt {attempt}/{budget.total_attempts})"
                        )
                    if not will_retry:
                        # Either cap reached — stop before leasing again. Breaking (vs. letting the range
                        # run out) is what lets a budget cut recovery short with retries still on the clock.
                        break
        finally:
            # Bill this scenario's own recovery time once its loop is done (pass or fail) — a no-op
            # lock acquisition avoided entirely for the common case where the backend never crashed.
            if recovery_started is not None:
                self.run_crash_budget.add_recovery_time(self._now() - recovery_started)
        # Recovery is over and the scenario never passed: the crash is not a one-off, so surface it as
        # an honest failure — distinguishing "ran out of attempts" from either budget running out, and
        # a host that stopped answering from a backend that crashed.
        crash_text = self._masked_fault(last_crash, derived)
        if self.progress is not None:
            reason = (
                "device preparation timed out"
                if device_timeout is not None
                else "backend crashed mid-run"
            )
            self.progress(f"✘ scenario {i + 1}/{self.total}: {s.name} ({reason})")
        if device_timeout is not None:
            # Tested before the budget branches because it is the decisive cause: the retry loop
            # stopped on the timeout itself, not on a cap being reached, so no cap is what this
            # scenario failed for. The latch is set unconditionally, unlike the budget path just
            # below, which qualifies it on the budget having been the binding constraint: a budget is
            # a measurement a slow-but-successful recovery can also trip, whereas a device command
            # that never returned is a direct observation that the service stopped answering. A
            # wedged host belongs to the host, not to the scenario that happened to meet it, so
            # establishing it once here is what keeps every later scenario from spending its own
            # deadline rediscovering it.
            self.run_crash_budget.mark_given_up(
                "an earlier scenario's device preparation timed out"
            )
            failure = (
                "the device preparation for a backend-crash retry timed out, so this scenario was "
                f"failed rather than retried onto a wedged host ({attempt} attempt(s) into this "
                f"scenario; recovering from: {crash_text}): "
                f"{self._masked_fault(device_timeout, derived)}"
            )
        elif cancelled_recovery:
            # Led by the exact `CANCELLED_FAILURE` spelling, so a consumer that groups cancelled
            # scenarios still recognizes this one, and followed by the crash that was being recovered
            # from, which is evidence no other exit path can supply.
            failure = (
                f"{CANCELLED_FAILURE}: the backend crashed mid-run and the run was cancelled before "
                f"it could recover ({attempt} attempt(s) into this scenario): {crash_text}"
            )
        elif run_budget_spent:
            # This scenario failed *because* the run-level budget was the binding constraint — the
            # real evidence (unlike bare `exhausted()`) that the device is not recovering, so every
            # later scenario's own pre-lease check above now fails fast instead of each paying its
            # own first attempt against the same device. `run_budget_spent` implies `exhausted()`
            # answered True, which it can only do on a budget that is set, so `:g` has a number here.
            self.run_crash_budget.mark_given_up(
                "an earlier scenario exhausted the run-level crash-recovery budget of "
                f"{self.run_crash_budget.budget:g}s"
            )
            failure = (
                "backend crashed mid-run and the run-level crash-recovery budget of "
                f"{self.run_crash_budget.budget:g}s is exhausted ({attempt} attempt(s) into this "
                f"scenario; the budget is shared across every scenario in this run): {crash_text}"
            )
        elif budget_spent:
            failure = (
                f"backend crashed mid-run and did not recover within the "
                f"{self.crash_recovery_budget:g}s crash-recovery budget "
                f"(spent respawning across {attempt} attempt(s)): {crash_text}"
            )
        else:
            failure = (
                f"backend crashed mid-run and did not recover across "
                f"{budget.total_attempts} attempts: {crash_text}"
            )
        # Every branch above (the `if`/`elif` chain and this trailing `else`) is reached only after a
        # crash: every path that leaves the loop without returning (a `break`, or running out of
        # attempts) has had `except BackendCrashError` set `last_crash` — which the type-checker
        # cannot see from here.
        assert last_crash is not None
        if crashed_lz is not None:
            failure += self._write_crash_artifacts(crashed_lz, s, sid, derived.values)
        # `partial_artifacts` names the newest attempt that actually finalized a recording before
        # crashing (not necessarily the last attempt — a later one can crash during lease bring-up,
        # before `run_scenario`'s own finalize ever runs). Only the video is attached: it is what the
        # report's always-visible media area surfaces, whereas a missing `deviceLog`/`appTrace`
        # simply omits its own tab and has no confusing empty state to fix. A recovered
        # `deviceLog`/`appTrace` is dropped here rather than attached — out of scope.
        recovered = next((a for a in partial_artifacts if a.kind == "video"), None)
        # `SkippedCapture` means "requested but unavailable" (BE-0020) — gate it on the scenario
        # having actually asked for video (BE-0028's opt-in) the same way `requested_intervals`
        # itself does, so an ordinary crashed scenario that never enabled video stays silent here
        # instead of claiming a recording went missing that was never going to exist.
        wanted = requested_intervals(s, self.eff.capture)
        wanted_video = "video" in wanted
        return RunResult(
            scenario=s.name,
            ok=False,
            steps=[],
            backend=actuator or "",
            sid=sid,
            failure=failure,
            artifacts=[recovered] if recovered is not None else [],
            derived_secrets=list(derived.values),
            # Disclose the gap only when video was requested and no recording survived the crash —
            # otherwise either the video attached above already answers "where is the recording", or
            # this scenario was never going to have one, and a skip entry would falsely claim it was.
            skipped_captures=(
                [SkippedCapture(kind="video", reason=failure)]
                if wanted_video and recovered is None
                else []
            )
            # The webcam clip of a crashed attempt carries no anchor to seek it by, so it is not
            # attached; the gap is disclosed instead.
            + ([SkippedCapture(kind="webcam", reason=failure)] if "webcam" in wanted else []),
            # Every path here follows at least one crash, and that attempt's launch had already
            # dropped them: `enforce_settings` runs before any launch work (BE-0467).
            ignored_settings=self._ignored_settings(s, actuator),
            injected_contexts=self._injected_contexts(s),
            # A crash during lease bring-up leaves no lease to ask, so `crashed_lz` is the last one
            # that did answer.
            device_notes=_stall_notes(crashed_lz) if crashed_lz is not None else [],
        )

    def _write_crash_artifacts(
        self, lz: Lease, s: Scenario, sid: str, derived: Sequence[str] = ()
    ) -> str:
        """Copy the crashed backend's own evidence into this scenario's directory (BE-0421).

        Called once, where the retry loop has already given up: a scenario that recovered passes, and a
        passing scenario needs no crash report. Returns the trailer to append to the failure string, so
        a contributor reading why the scenario failed is pointed at the evidence instead of having to
        already know it exists — empty when there was nothing to copy.

        Every write goes through `RunArtifactWriter.write_text` rather than `write_bytes`, so content
        this pipeline did not author still crosses the free-text scrub (BE-0331). A failed write is
        logged and nothing more: a diagnostic artifact must never turn an already-decided failure into
        a different, unrelated one.
        """
        writer = self._artifacts(derived)
        if writer is None:
            return ""
        directory: Path | None = None
        for name, content in lz.crash_artifacts():
            try:
                # The directory comes from the write itself rather than being composed a second time,
                # so the failure string names the file that actually landed.
                written = writer.write_text(
                    f"{sid}/{_CRASH_DIAGNOSTICS_DIR}/{name}", content.decode(errors="replace")
                )
            except OSError as exc:
                _logger.warning(
                    "scenario %s: writing the crash artifact %s failed (%s)", s.name, name, exc
                )
            else:
                directory = written.parent
        if directory is None:
            return ""
        return f"; the backend's own crash evidence is in {directory}"

    def _write_app_crash_artifacts(
        self, lz: Lease, outcome: StepOutcome, s: Scenario, sid: str, derived: Sequence[str] = ()
    ) -> str:
        """Copy the crashed *app's* own platform report into this scenario's directory (BE-0424).

        The app-side sibling of `_write_crash_artifacts` above, with one difference its sibling does
        not need: the evidence is already on `outcome`, captured synchronously the moment the driver
        confirmed the crash, so nothing is re-swept here — only the Android tombstone layer is pulled,
        now, because the `adb root` it needs would have killed the resident server had it fired while
        the scenario was still actuating. That call stays unconditional rather than branching on the
        backend: a `Lease` carries no backend identity, and every other environment declares the
        method a no-op, so the per-backend knowledge stays out of the deterministic core.

        Returns the trailer to append to the failure string, empty when nothing landed. Writes go
        through `write_text`, not `write_bytes`: a crash report is text a crashing app can echo a
        secret into, so it still crosses the free-text scrub (BE-0331).
        """
        writer = self._artifacts(derived)
        if writer is None:
            return ""
        try:
            tombstone = lz.app_crash_tombstone()
        except Exception as exc:  # noqa: BLE001  # a lost tombstone is less evidence, not a different verdict
            # Logged, never raised, and never allowed to cost the layer already on the outcome: a lost
            # tombstone is strictly less evidence, not a different verdict.
            _logger.warning("scenario %s: pulling the app's tombstone failed (%s)", s.name, exc)
            tombstone = []
        directory: Path | None = None
        for name, content in (*outcome.app_crash_artifacts, *tombstone):
            try:
                written = writer.write_text(
                    f"{sid}/{_APP_CRASH_DIR}/{name}", content.decode(errors="replace")
                )
            except OSError as exc:
                _logger.warning(
                    "scenario %s: writing the app-crash artifact %s failed (%s)", s.name, name, exc
                )
            else:
                directory = written.parent
        if directory is None:
            return ""
        return f"; the app's own crash report is in {directory}"

    def _lease_set(
        self,
        s: Scenario,
        launch_scenario: Scenario,
        hook_outputs: HookOutputs | None = None,
        scratch: ScratchView | None = None,
    ) -> tuple[Lease, dict[str, Lease]]:
        """The scenario's primary lease and, for a self-declaring scenario, every other one.

        A scenario declaring no targets leases exactly as it did before BE-0428. One that declares
        them leases every declared target up front — never lazily on first reference, since a step
        naming a target expects it already live — and the first declared name is the primary, whose
        driver the report attributes the run to and whose lease the crash-recovery loop judges.
        """
        routed = self._routed(s)
        # A web context block holds tokens that name a secret or a hook output (BE-0529); they are
        # substituted into the lease's own copies, so the recorded scenario keeps the token. One rule
        # serves the single-target and the multi-target path.
        bindings = self._bindings_with_hooks(hook_outputs)
        if not routed:
            eff, launch = resolve_context_tokens(self.eff, launch_scenario, bindings, scratch)
            return self.lease(eff, launch), {}
        held = self._lease_targets(s, launch_scenario, bindings, scratch)
        primary = held.pop(routed[0])
        return primary, held

    def _eval_context_for(
        self, eff: Effective, driver: base.Driver, writer: RunArtifactWriter | None, prefix: str
    ) -> EvalContext:
        """The evaluation context one target's own assertions read (BE-0428).

        Each directory follows that target's own config where it declares one and falls back to the
        run's otherwise, so a `visual` or `golden` assertion on a second declared target compares
        against that target's own baselines and goldens rather than the primary's. `prefix` keeps
        two targets' `visual-actual` captures in separate files under the same scenario's evidence.

        This is also where the proposal's one open question lands: a golden frame is sanity-checked
        against *this* target's screen bounds, since an iOS target and a web target report different
        geometries and judging one by the other's would reject a correctly framed golden.
        """
        baselines = _dir_or(eff.evidence_dirs.baselines, self.baselines_dir)
        vc: VisualContext | None = None
        if baselines is not None and writer is not None:
            vc = VisualContext(
                screenshot_path=writer.reserve(f"{prefix}/visual-actual.png"),
                baselines_dir=baselines,
                writer=writer,
                prefix=prefix,
                default_compare=eff.visual_compare,
            )
        schemas = _dir_or(eff.evidence_dirs.schemas, self.schemas_dir)
        goldens = _dir_or(
            eff.evidence_dirs.goldens,
            self.golden_context.goldens_dir if self.golden_context is not None else None,
        )
        return EvalContext(
            visual=vc,
            schema=SchemaContext(schemas_dir=schemas) if schemas is not None else None,
            golden=_golden_with_screen(GoldenContext(goldens_dir=goldens), driver)
            if goldens is not None
            else None,
        )

    def _target_runtimes(
        self,
        s: Scenario,
        lz: Lease,
        others: Mapping[str, Lease],
        handler: AlertGuardConfig | None,
        writer: RunArtifactWriter | None,
        sid: str,
        primary_ctx: EvalContext,
    ) -> dict[str, TargetRuntime] | None:
        """One `TargetRuntime` per target *s* declares, or None when it declares none.

        Built here, per scenario, for the same reason the driver map is: two scenarios in one run
        can declare different targets, so none of this can live on the shared runner. Every field is
        resolved from the target's own lease and its own `Effective` — the alert guard is the one
        exception, being a property of the scenario rather than of any target. `primary_ctx` is the
        exact `EvalContext` `run_scenario` was itself given for the primary; see `_runtime_for`.
        """
        routed = self._routed(s)
        if not routed:
            return None
        leases = {routed[0]: lz, **others}
        # A later device-group member has no lease yet; its runtime is built when it comes up at its
        # first `foreground` (BE-0447).
        return {
            name: self._runtime_for(
                name,
                leases[name],
                s,
                handler,
                writer,
                sid,
                primary_ctx,
                primary_target=routed[0],
            )
            for name in routed
            if name in leases
        }

    def _roster_for(
        self,
        s: Scenario,
        lz: Lease,
        others: dict[str, Lease],
        handler: AlertGuardConfig | None,
        writer: RunArtifactWriter | None,
        sid: str,
        primary_ctx: EvalContext,
        primary_target: str,
    ) -> TargetRoster | None:
        """The run's `TargetRoster`, or None for a scenario declaring no targets (BE-0447).

        A later member's activation joins it to the lease holding its group's device and files the
        new lease in *others*, so the scenario's ordinary teardown stops its app before that device
        goes back to the pool.
        """
        if not primary_target:
            return None
        later = s.later_targets

        def activate(name: str) -> TargetRuntime:
            group = next(g for g in s.device_groups if name in g)
            held = {primary_target: lz, **others}
            anchor = next((held[m] for m in group if m in held and held[m].join is not None), None)
            # Launch only: the member's `installApp` step already installed its build.
            member = _join(anchor, name, self.targets[name].eff, s, install=False)
            others[name] = member
            # No interruption policy push here, unlike every lease brought up before the first step:
            # the member shares its device's monitor, which already holds this scenario's policy,
            # and a push mid-run would clear what that monitor handled since the last drain.
            if self.trace_driver:
                member.driver = tracing.traced(member.driver)
            return self._runtime_for(
                name, member, s, handler, writer, sid, primary_ctx, primary_target=primary_target
            )

        def install(device: str, member: str, keep_data: bool) -> list[str]:
            group = next(g for g in s.device_groups if device in g)
            held = {primary_target: lz, **others}
            lease = next((held[m] for m in group if m in held and held[m].install), None)
            if lease is None or lease.install is None:
                raise RuntimeError(
                    f"no lease on {device!r}'s device can install a build mid-scenario"
                )
            member_eff = self.targets[member].eff
            lease.install(member_eff, keep_data)
            identifier = member_eff.app_identifier
            if identifier is None:
                # No identifier names no app to replace, so the install retires nothing.
                return []
            return [
                m for m in group if m != member and self.targets[m].eff.app_identifier == identifier
            ]

        return TargetRoster(
            primary=primary_target,
            entries=s.screens,
            status=dict.fromkeys(later, MemberStatus.NOT_INSTALLED),
            activate=activate if later else None,
            install=install if later else None,
        )

    def _runtime_for(
        self,
        name: str,
        lz: Lease,
        s: Scenario,
        handler: AlertGuardConfig | None,
        writer: RunArtifactWriter | None,
        sid: str,
        primary_ctx: EvalContext,
        *,
        primary_target: str,
    ) -> TargetRuntime:
        """One declared target's runtime, bound to its own lease and its own resolved config.

        The primary's own `ctx` is *`primary_ctx`* verbatim, never rebuilt through
        `_eval_context_for`: `self.baselines_dir` / `self.schemas_dir` / `self.golden_context` (what
        that function falls back to) already resolved flag > the primary's own config > the
        scenario-relative default, once, in the CLI. Passing the primary's config through
        `_eval_context_for` too would apply that same "target's config first" rule a second time —
        letting a bare config value the flag already overrode win back — and would give the primary
        a second, differently-resolved context depending on whether a step or an `expect` entry
        reads it. Every *other* declared target has no such pre-resolved value to reuse, so it goes
        through `_eval_context_for`'s own target-config-first path, matching what
        `docs/reference/scenario/multi-target.md` documents for a non-primary target.
        """
        pool = self.targets[name]
        collector = lz.collector
        return TargetRuntime(
            driver=lz.driver,
            sink=lz.sink,
            alert_guard=handler,
            network=collector.snapshot if collector is not None else _no_network,
            relaunch=lz.relaunch,
            control=lz.control,
            # A second target's evidence goes under its own name, so two targets' `visual-actual`
            # captures in one scenario never overwrite each other.
            ctx=primary_ctx
            if name == primary_target
            else self._eval_context_for(pool.eff, lz.driver, writer, f"{sid}/{name}"),
            mailbox=build_mailbox_reader(pool.eff.mailbox, self.bindings or {}),
            webview_bridge=lz.webview_bridge,
            transitions=(
                collector.transitions_snapshot_timed if collector is not None else _no_transitions
            ),
            # The target config's own entries only: the scenario's own are resolved per step by the
            # run's `TargetRoster`, since an entry omitting `target` follows the current primary,
            # which a `setPrimaryTarget` step can move mid-run (BE-0447).
            interrupts=list(pool.eff.run_defaults.interrupts),
            render_settle=pool.eff.render_settle,
            cycle_settle=pool.eff.cycle_settle,
            reuse_before_screenshot=pool.eff.reuse_before_screenshot,
            locale=s.preconditions.resolved_locale(pool.eff.locale, pool.eff.platform),
            capture=list(pool.eff.capture),
            channel=collector,
            caps=self._run_capabilities(pool.actuator, pool.eff, pool.udid_spec).capabilities,
        )

    def _chain_emitter(self, sid: str) -> ScenarioChainEmitter | None:
        """The emitter that reports this scenario run's step hashes, when the environment asked for them.

        One per attempt: it opens with a restart marker, so a crash retry replaces what the last
        attempt reported. The key is the one the manifest files the chain under. Records are viewed
        through the redactor the manifest itself is written with (`result_redactor`), not the
        evidence writer's wider one, so a runtime hash and the manifest's hash see the same text.
        """
        if self.chain_reporter is None or self.run_dir is None:
            return None
        writer = RunArtifactWriter(self.run_dir, self.result_redactor)
        return ScenarioChainEmitter(
            scenario_key({"evidence_prefix": self.evidence_prefix, "sid": sid}),
            writer.run_dir,
            lambda item: writer.chain_view("manifest.json", item),
            self.chain_reporter.bind(writer.run_dir.name),
        )

    def _attach_app_crash(self, lz: Lease, result: RunResult, s: Scenario, sid: str) -> None:
        """Write the confirmed app crash's evidence and point the scenario's failure at it (BE-0424)."""
        crashed = next(
            (
                o
                for o in (*result.before_outcomes, *result.steps, *result.after_outcomes)
                if o.app_crashed
            ),
            None,
        )
        if crashed is not None:
            trailer = self._write_app_crash_artifacts(lz, crashed, s, sid, result.derived_secrets)
            # `result.ok` is already fixed by `run_scenario` (`ok=failure is None`) before this
            # scan ever runs, so an empty trailer here cannot flip it — but `result.failure` would
            # still silently become `""` instead of staying `None`, a stale non-`None`-yet-empty
            # value nothing downstream expects. An `app_crashed` outcome always carries a failure
            # by construction (the confirming driver call only runs on a step that already
            # failed), so `result.failure` is never actually `None` here — guarded anyway, since
            # nothing enforces that invariant at this call site.
            if trailer:
                result.failure = (result.failure or "") + trailer

    def _bindings_with_hooks(self, hook_outputs: HookOutputs | None) -> Mapping[str, str] | None:
        """The run's secret bindings with this scenario's `hooks.<name>.<key>` values laid on top.

        A hook value is substituted at action time, exactly as a `${secrets.*}` is, so a step reads
        it through the same primitive rather than through a second mechanism. A run whose targets
        declare no hook command passes the bindings through untouched.
        """
        if hook_outputs is None or not hook_outputs.values:
            return self.bindings
        return {**(self.bindings or {}), **hook_outputs.bindings()}

    def _run_on_lease(
        self,
        lz: Lease,
        others: dict[str, Lease],
        handler: AlertGuardConfig | None,
        i: int,
        s: Scenario,
        sid: str,
        derived: DerivedSecrets,
        actuator: str | None,
        hook_outputs: HookOutputs | None = None,
    ) -> RunResult:
        """Run one scenario on an already-leased device and return its result.

        Raises `base.BackendCrashError` straight through when the backend crashes mid-scenario: the
        lease is dead, so `run_one` discards it and re-runs the scenario on a fresh one. Every other
        outcome — pass, assertion failure, unsupported action — comes back as a `RunResult`.
        """
        try:
            if (problem := self._device_floor_problem_of(lz, others, s)) is not None:
                return RunResult(
                    scenario=s.name,
                    ok=False,
                    steps=[],
                    backend=actuator or "",
                    sid=sid,
                    failure=f"unsupported on backend '{actuator}': {problem}",
                )
            # Hand the backend this scenario's own answer for a prompt that interrupts one of its
            # interactions, before any of them run. The resident runner outlives a scenario, so this
            # is set per scenario rather than per lease — including to *empty* when the scenario
            # disables the guard, so it never inherits the previous scenario's policy. The
            # scenario-start mark also makes it forget every showing the previous scenario answered
            # (BE-0461), so a relaunched app's prompt is answered afresh.
            push_interruption_policy(lz.driver, handler, scenario_start=True)
            for extra in others.values():
                push_interruption_policy(extra.driver, handler, scenario_start=True)
            # Score the entry screen before the scenario mutates it — the app is freshly launched here,
            # exactly what a standalone `doctor` probe would see, but on the lease this run already holds.
            self._maybe_emit_score(i, lz.driver)
            if lz.collector is not None:
                lz.collector.clear()
            for extra in others.values():
                if extra.collector is not None:
                    extra.collector.clear()
            writer = self._artifacts(derived.values)
            # Built before the run, and read by `expect`'s visual / golden captures during it, so it
            # learns each value the scenario's `eval` steps derive from a secret as it is derived
            # (BE-0472). This attempt's writer serves this scenario alone.
            if writer is not None:
                derived.listeners.append(writer.add_secret_values)
            # The primary's own evidence nests under its own name once a second target is declared,
            # matching every other declared target's own `f"{sid}/{name}"` convention rather than
            # leaving the primary's evidence bare at `sid`. `others` is empty for a zero/one-
            # declared-target scenario, so this stays a no-op there.
            primary_target = next(iter(self._routed(s)), "")
            # Two or more declared names, not "a second lease exists": a device group whose later
            # member has not come up yet still names its evidence per target (BE-0447).
            multi = len(self._routed(s)) >= 2
            primary_prefix = f"{sid}/{primary_target}" if multi else sid
            # Build visual context for scenario-level visual assertions (expect).
            vc: VisualContext | None = None
            if self.baselines_dir is not None and writer is not None:
                vc = VisualContext(
                    # The driver writes this screenshot itself, so the sink reserves its path and
                    # `capture_actual` records the bytes as uninspected (BE-0331).
                    screenshot_path=writer.reserve(f"{primary_prefix}/visual-actual.png"),
                    baselines_dir=self.baselines_dir,
                    writer=writer,
                    prefix=primary_prefix,
                    default_compare=self.eff.visual_compare,
                )
            sc = (
                SchemaContext(schemas_dir=self.schemas_dir)
                if self.schemas_dir is not None
                else None
            )
            # Best-effort device screen bounds for golden frame sanity (BE-0006):
            # a query() failure here must not block non-golden scenarios.
            gc_with_screen = (
                None
                if self.golden_context is None
                else _golden_with_screen(self.golden_context, lz.driver)
            )
            # Built once and reused for the primary's own `TargetRuntime.ctx` below — never
            # rebuilt through `_eval_context_for` for the primary specifically. `self.baselines_dir`
            # / `self.schemas_dir` / `self.golden_context` already resolved flag > the primary's own
            # config > the scenario-relative default, once, in the CLI (`_resolve_evidence_dirs`);
            # re-checking the primary's bare config in front of them (as `_dir_or` does for every
            # *other* declared target) would let a config value the flag already overrode win back,
            # and would also give the primary two different contexts depending on whether a step or
            # an `expect` entry reads it (BE-0428 review finding).
            primary_ctx = EvalContext(visual=vc, schema=sc, golden=gc_with_screen)
            # The `http` steps' own exchanges (BE-0524), kept per attempt like the collector's
            # and merged into this scenario's `network.json` below.
            step_exchanges = StepExchangeRecorder()
            with recording(step_exchanges):
                result = run_scenario(
                    lz.driver,
                    s,
                    self.clock,
                    sink=lz.sink,
                    alert_guard=handler,
                    scenario_id=sid,
                    network=(lz.collector.snapshot if lz.collector is not None else _no_network),
                    relaunch=lz.relaunch,
                    bindings=self._bindings_with_hooks(hook_outputs),
                    control=lz.control,
                    progress=self.progress,
                    ctx=primary_ctx,
                    mailbox=self.mailbox,
                    webview_bridge=lz.webview_bridge,
                    transitions=(
                        lz.collector.transitions_snapshot_timed
                        if lz.collector is not None
                        else _no_transitions
                    ),
                    # Config-level interrupts first, then the scenario's own (BE-0314): an app-wide
                    # interstitial handler composes with a per-scenario addition, the config-then-scenario
                    # order a `systemAlert` entry's layering already follows. The scenario's own are
                    # narrowed to the entries the primary watches (BE-0438).
                    interrupts=(
                        # A self-declaring scenario's own entries reach the step loop through its
                        # roster instead, resolved against the primary in force at each step (BE-0447).
                        list(self.eff.run_defaults.interrupts)
                        if primary_target
                        else [
                            *self.eff.run_defaults.interrupts,
                            *_scenario_interrupts_for(s, primary_target, primary_target),
                        ]
                    ),
                    # The locale this scenario runs under — the same value the lease pinned the
                    # Simulator's system language to, so a `handleSystemAlert` naming a prompt and a
                    # choice resolves to the label SpringBoard is actually rendering (BE-0320).
                    locale=s.preconditions.resolved_locale(self.eff.locale, self.eff.platform),
                    render_settle=self.eff.render_settle,
                    cycle_settle=self.eff.cycle_settle,
                    reuse_before_screenshot=self.eff.reuse_before_screenshot,
                    # The config's baseline capture guarantee (`defaults.capture`), applied on top of
                    # every step alongside capturePolicy rules and inline `capture:` tokens.
                    capture=self.eff.capture,
                    # A cancel request reaches the step loop and its condition waits (BE-0370), so this
                    # scenario stops at its next safe boundary and comes back as an ordinary failure.
                    cancelled=self.cancelled,
                    step_gate=self.step_gate,
                    # The collector itself, not one of its callables: the control channel (BE-0365) is
                    # the one direction that runs *into* the app, so it has no snapshot to hand over.
                    # A collector that carries no channel is caught at the command, not skipped here.
                    channel=lz.collector,
                    # The target's own `subject.launch.env`, merged underneath the scenario's own the same way
                    # the launch itself merges them, so a target-level touch-marker pin is seen here
                    # exactly as the app that launched sees it, not read as if the scenario pinned
                    # nothing (BE-0365 unit 3).
                    target_launch_env=self.eff.launch_env,
                    # One runtime per declared target (BE-0428), the primary's included so the step
                    # loop resolves every `step.target` through one map rather than special-casing it.
                    target_runtimes=self._target_runtimes(
                        s, lz, others, handler, writer, sid, primary_ctx
                    ),
                    primary_target=primary_target,
                    # Called from inside the step loop, not here, so the sweep runs at the moment the
                    # crash is confirmed — strictly before a teardown step in this scenario's own `cleanup`
                    # phase can re-stamp the launch marker it matches against (BE-0424).
                    capture_app_crash=lz.app_crash_artifacts,
                    app_launch_unconfirmed=_launch_unconfirmed(lz.readiness),
                    roster=self._roster_for(
                        s, lz, others, handler, writer, sid, primary_ctx, primary_target
                    ),
                    derived_secrets=derived,
                    # The host stopped answering, which is not this scenario's doing: later ones fail
                    # at once instead of each spending a deadline on it (BE-0374).
                    on_device_timeout=lambda: self.run_crash_budget.mark_given_up(
                        "a device command timed out during an earlier scenario"
                    ),
                    chain=self._chain_emitter(sid),
                    redactor=self.redactor,
                    write_error_log=self._error_log_writer(sid, derived),
                )
            result.sid = sid  # the evidence-dir slug, so the matrix links to the real dir (BE-0076)
            if multi:
                # A multi-target run has no single device to attribute the scenario to, so the
                # singular fields stay empty and each declared target gets its own row instead
                # (BE-0428). `backend` is left as the run set it for the same reason it is here at
                # all — `run_one`'s early-return paths already fill it before any lease exists.
                result.backend = ""
                result.target_devices = {
                    name: TargetDeviceInfo(
                        backend=self.targets[name].actuator,
                        # A web target's own fixed rendering engine — never a matrix axis, which
                        # `_reject_cross_browser_matrix_with_targets` (run/cli.py) already refuses
                        # to combine with a declared `targets:` — so this is always exactly one
                        # engine per target, unlike `RunResult.engine`'s single-target matrix tag.
                        # Empty for a non-web target, the same "not applicable" convention as
                        # `RunResult.engine` itself, rather than `web_engine`'s own "chromium"
                        # default meant for a caller that needs *some* browser regardless of
                        # platform.
                        engine=(
                            web_engine(self.targets[name].eff)
                            if self.targets[name].eff.platform == "web"
                            else ""
                        ),
                        device=target_lz.udid,
                        device_name=target_lz.device_name,
                        device_runtime=target_lz.device_runtime,
                    )
                    for name, target_lz in _device_leases(s, {s.target_names[0]: lz, **others})
                }
            else:
                result.device = lz.udid  # attribute the scenario to the device that ran it
                result.device_name = lz.device_name  # for the report's Environment tab
                result.device_runtime = lz.device_runtime
            # Every declared target's own evidence gaps and network capture, not only the
            # primary's — an extra target's lease is exactly as capable of skipping a capture kind
            # or carrying `request`-asserted traffic as the primary's (BE-0428).
            _record_target_evidence(
                result,
                {primary_target: lz, **others},
                writer,
                sid,
                multi=multi,
                step_exchanges=step_exchanges.snapshot_timed(),
            )
            _record_stream_events(result, step_exchanges.streams.snapshot(), writer, sid, s.name)
            # Only a scenario that reached a lease went without them; one the preflight refused
            # ignored nothing.
            result.ignored_settings = self._ignored_settings(s, actuator)
            result.injected_contexts = self._injected_contexts(s)
            # Still holding the lease this scenario ran on, before the `finally` below releases it —
            # and genuinely after `run_scenario`, so the tombstone layer's `adb root` can no longer
            # break a channel a later step needs. A plain post-return check, not a new `except`
            # branch: the scenario's own retry behavior is already settled by the time it runs, since
            # an app crash is classified in-band and never escapes as an exception (BE-0424).
            self._attach_app_crash(lz, result, s, sid)
            if self.progress is not None:
                mark = "✔" if result.ok else "✘"
                self.progress(
                    f"{mark} scenario {i + 1}/{self.total}: {s.name} ({result.duration_s:.1f}s)"
                )
            return result
        finally:
            # The extra targets first, best-effort, so one failing release cannot strand the
            # others' devices; the primary's own release then propagates exactly as it always has.
            # The one exception is a primary that joined a device another lease holds (BE-0447):
            # its app must stop before that lease hands the device back, so it goes first.
            if lz.join is None and any(o.join is not None for o in others.values()):
                try:
                    lz.release()
                finally:
                    _release_all(others)
            else:
                _release_all(others)
                lz.release()


def _dir_or(configured: str | None, fallback: Path | None) -> Path | None:
    """A target's own configured evidence directory, else the run-level one (BE-0428)."""
    return Path(configured) if configured else fallback


def _golden_with_screen(gc: GoldenContext, driver: base.Driver) -> GoldenContext:
    """*gc* with this driver's own screen bounds filled in for golden frame sanity (BE-0006).

    Best-effort: a `query()` fault here is diagnostic, and `_eval_golden` falls back on its own, so
    it must not block a scenario that asserts no goldens at all.
    """
    if gc.screen is not None:
        return gc
    try:
        from bajutsu.common.drivers.elements import screen_size_from_elements

        sw, sh = screen_size_from_elements(driver.query())
    except Exception as exc:  # noqa: BLE001  # best-effort; _eval_golden falls back
        _logger.debug("screen-bounds probe for golden framing failed: %s", exc, exc_info=True)
        return gc
    return GoldenContext(goldens_dir=gc.goldens_dir, screen=(0.0, 0.0, sw, sh))


def _settings_problems(actuator: str | None, eff: Effective, s: Scenario, udid_spec: str) -> str:
    """Why *eff*'s route cannot apply the settings *s* puts in effect, or "" (BE-0467).

    Judged before any device work, beside BE-0082's step check: a setting the route cannot apply
    fails the scenario unless the target declares it under `runsOn.ignoredSettings`.
    """
    check = check_settings(
        actuator, eff, resolve_preconditions(eff, s.preconditions), s.permissions, udid_spec
    )
    return "; ".join(check.problems())


def _step_value_problems(actuator: str | None, s: Scenario, eff: Effective | None) -> str:
    """Why a step cannot be applied on *actuator*'s platform or *eff*'s target, or "" (BE-0478).

    The capability check admits a step by kind; this one reads its values and the target's config.
    The Android demo mode narrows a status bar's values, and would otherwise accept a value it then
    ignores. A mobile WebKit target cannot scroll.
    """
    web = eff.platform_config if eff is not None else None
    if actuator == "playwright" and isinstance(web, WebConfig):
        from bajutsu.common.drivers.playwright import PlaywrightDriver
        from bajutsu.common.drivers.playwright.playwright_driver import SCROLL_UNSUPPORTED

        if PlaywrightDriver.can_scroll(web.browser, web.device_mode):
            return ""
        return "; ".join(
            f"{path}: {SCROLL_UNSUPPORTED}"
            for path in capability_preflight.scroll_step_locations(s)
        )
    if actuator != "adb":
        return ""
    return "; ".join(capability_preflight.android_status_bar_problems(s))


def _scenario_interrupts_for(s: Scenario, name: str, primary_target: str) -> list[Interrupt]:
    """*s*'s own `interrupts` entries the runner for target *name* watches (BE-0438).

    An entry omitting `target` watches the primary. An empty *primary_target* is the single-target
    path, where `_routed` came back empty: validation already holds every entry there to omitting
    `target` or naming the one target that exists, so nothing is filtered — comparing against ""
    would instead drop an entry naming that target and silence it.
    """
    if not primary_target:
        return s.screens
    return [e for e in s.screens if (e.target or primary_target) == name]


def _device_leases(s: Scenario, held: Mapping[str, Lease]) -> list[tuple[str, Lease]]:
    """Every declared target paired with the lease of the device it ran on, in declared order.

    A later device-group member that never came up holds no lease of its own, but it is still a
    declared target with a row of its own (BE-0428); it reports the device its group shares
    (BE-0447).
    """
    rows: list[tuple[str, Lease]] = []
    for name in s.target_names:
        lease = held.get(name)
        if lease is None:
            group = next(g for g in s.device_groups if name in g)
            lease = next(held[m] for m in group if m in held)
        rows.append((name, lease))
    return rows


def _record_target_evidence(
    result: RunResult,
    leases: Mapping[str, Lease],
    writer: RunArtifactWriter | None,
    sid: str,
    *,
    multi: bool,
    step_exchanges: Sequence[tuple[NetworkExchange, float]] = (),
) -> None:
    """Fold every declared target's capture gaps and network traffic into *result* (BE-0428).

    Once a second target is declared, every name — the primary included — nests its
    `network.json` under its own `<sid>/<name>/`; a zero/one-target scenario keeps it at bare `sid`.
    A device group's members share one collector (one device, one receiver — BE-0447), so its
    traffic is written once, under the first member that reaches it, rather than credited to every
    member; telling one member's requests from another's is left to the backends that can (BE-0447
    units 5 and 6). That artifact is marked `shared`, since its directory names only that member.
    """
    written: set[int] = set()
    holders = Counter(id(lz.collector) for lz in leases.values() if lz.collector is not None)
    # The `http` steps' exchanges are bound to no target, so they go with the first — the primary —
    # and are written whether or not the run captures the app's traffic (BE-0524).
    pending = list(step_exchanges)
    for name, target_lz in leases.items():
        result.skipped_captures += target_lz.skipped_captures
        collector = target_lz.collector
        if writer is None:
            continue
        timed: list[tuple[NetworkExchange, float]] = []
        if collector is not None and id(collector) not in written:
            written.add(id(collector))
            timed = collector.snapshot_timed()
        if not timed and not pending:
            continue
        provider = target_lz.collector_provider if timed else "step"
        timed, pending = sorted([*timed, *pending], key=_started_monotonic), []
        try:
            art = _write_network(
                timed,
                writer,
                f"{sid}/{name}" if multi else sid,
                wall_offset_s=result.wall_offset_s,
                provider=provider,
            )
        except (OSError, TypeError) as exc:
            _logger.warning(
                "scenario %s: writing network.json for target %s failed (%s)", sid, name, exc
            )
            result.skipped_captures.append(
                SkippedCapture(kind="network", reason=f"writing network.json failed: {exc}")
            )
            continue
        # The guard above leaves at least one entry, and `_write_network` skips only an empty list.
        assert art is not None
        if collector is not None and holders[id(collector)] > 1:
            art = replace(art, shared=True)
        result.artifacts.append(art)


def _join(
    anchor: Lease | None, name: str, eff: Effective, scenario: Scenario, *, install: bool = True
) -> Lease:
    """*name*'s lease on the device *anchor* holds for its device group (BE-0447)."""
    if anchor is None or anchor.join is None:
        raise RuntimeError(
            f"target {name!r} shares a device with its group, but that device's lease cannot host "
            "a second app"
        )
    return anchor.join(eff, scenario, install)


def _release_all(leases: Mapping[str, Lease]) -> None:
    """Release every lease, so one failing release cannot strand the devices behind the others.

    Each failure is warned about rather than raised: a teardown fault must not replace the
    scenario's own result or the launch failure that brought us here (the same rule
    `guarded_teardown` applies inside the pool), and a device left un-returned is loud on stderr.
    """
    for name, lz in reversed(list(leases.items())):
        try:
            lz.release()
        except Exception as exc:  # noqa: BLE001  # one failing release must not strand the leases behind it
            _logger.warning("releasing target %s's lease failed: %s", name, exc, exc_info=True)


class RedactPatternConflict(ValueError):
    """Two targets of one run declare one `redact.patterns` name with different rules (BE-0539)."""


def union_redact_patterns(effs: Iterable[Effective]) -> list[RedactPattern]:
    """Every declared target's `redact.patterns`, one rule per name (BE-0539).

    The run-level artifacts are written under every target's rules at once, so one name must mean
    one rule across them.

    Raises:
        RedactPatternConflict: two targets give one name a different `regex` or `replace`; the
            message names both targets.
    """
    seen: dict[str, tuple[str, RedactPattern]] = {}
    for eff in effs:
        for pattern in eff.redact.patterns:
            first_target, first = seen.setdefault(pattern.name, (eff.target, pattern))
            if first != pattern:
                raise RedactPatternConflict(
                    f"evidence.redact.patterns: targets {first_target!r} and {eff.target!r} declare "
                    f"rule {pattern.name!r} with a different `regex` or `replace`"
                )
    return [pattern for _, pattern in seen.values()]


def _union_redact(effs: Iterable[Effective]) -> Redact:
    """The union of every declared target's own `redact` config (BE-0428).

    Each list unions rather than intersects, since scrubbing a value from one target's evidence
    that another target's config never named as secret is strictly safer than the reverse. An
    `unmask_*` opt-out applies only when every one of the targets agrees to release it — one
    target still asking for that protection keeps it on for the whole run, the same asymmetry the
    list union already gives. `patterns` unions by name and refuses a conflicting definition
    (`union_redact_patterns`).
    """
    effs = list(effs)
    labels: dict[str, None] = {}
    headers: dict[str, None] = {}
    fields: dict[str, None] = {}
    unmask_headers: dict[str, None] = {}
    unmask_secure_fields = True
    unmask_credential_names = True
    seen = False
    for eff in effs:
        seen = True
        r = eff.redact
        labels.update(dict.fromkeys(r.labels))
        headers.update(dict.fromkeys(r.headers))
        fields.update(dict.fromkeys(r.fields))
        unmask_headers.update(dict.fromkeys(r.unmask_headers))
        unmask_secure_fields = unmask_secure_fields and r.unmask_secure_fields
        unmask_credential_names = unmask_credential_names and r.unmask_credential_names
    if not seen:
        return Redact()
    return Redact(
        labels=list(labels),
        headers=list(headers),
        fields=list(fields),
        patterns=union_redact_patterns(effs),
        unmaskHeaders=list(unmask_headers),
        unmaskSecureFields=unmask_secure_fields,
        unmaskCredentialNames=unmask_credential_names,
    )


def _effs_of(targets: Mapping[str, TargetPool] | None) -> dict[str, Effective]:
    """Each declared target's resolved config, dropped out of its `TargetPool` (BE-0428)."""
    return {name: t.eff for name, t in (targets or {}).items()}


def _hooks_for(
    s: Scenario,
    eff: Effective,
    target_effs: Mapping[str, Effective] | None,
    context: ConditionContext | None = None,
    skipped: list[SkippedBlock] | None = None,
) -> tuple[list[Step], list[CleanupRule]]:
    """This scenario's folded-in config hooks: `(setup, cleanup)`, already target-stamped.

    A scenario with no `targets` of its own reads the run's single `eff`, exactly as before
    BE-0428. A self-declaring one reads each declared target's own `hooks.setup`/`cleanup`
    instead, since a hook is config on the target it acts on: `setup` folds every target's hooks in
    declared order ahead of the scenario's own steps, and `cleanup` mirrors it in reverse, behind
    them. Each folded step is stamped with its own target's name — for a `cleanup` entry, every step
    inside the rule rather than the rule itself, which carries no target of its own — so a hook is
    exactly as unambiguous about which target it acts on as an author-written step already has to be.

    A target's conditional blocks and conditional cleanup rules are decided here, against that
    target as their owner (BE-0513), before folding loses which target wrote them; what they drop
    is appended to *skipped*.

    A scenario with `preconditions.inheritSetup: false` folds in no target's setup (BE-0452); the
    targets' cleanup still runs, since cleanup runs on every path out of a scenario. A rule a
    `hooks` component added beside its own preparation is the exception: it tears down what that
    skipped preparation would have made (BE-0512).
    """
    inherit = s.preconditions.inherit_setup
    owners = s.target_names or [eff.target]
    context = context or condition_context({**(target_effs or {}), eff.target: eff})
    skipped = skipped if skipped is not None else []
    setup: list[Step] = []
    cleanup: list[CleanupRule] = []
    for name in owners:
        target_eff = (target_effs or {}).get(name, eff) if s.targets else eff
        where = f"targets.{name}.hooks"
        if inherit:
            decided = decide_setup(
                target_eff.run_defaults.setup,
                [name],
                s.tags,
                context,
                where=f"{where}.setup",
                skipped=skipped,
                stamp=_stamped,
            )
            setup += [_stamped(h, name) for h in decided] if s.targets else decided
        rules = decide_cleanup(
            target_eff.run_defaults.cleanup,
            [name],
            s.tags,
            context,
            where=f"{where}.cleanup",
            skipped=skipped,
            inherit_setup=inherit,
        )
        cleanup += (
            [
                rule.model_copy(update={"steps": [_stamped(h, name) for h in rule.steps]})
                for rule in rules
            ]
            if s.targets
            else rules
        )
    return setup, cleanup


def _stamped(step: Step, target: str) -> Step:
    """A deep copy of *step* with *target* filled into every blank `target`, nested ones included.

    A config-level hook may name a target itself — the validator then checks it like any other
    step's — so stamping only fills the far commoner blank rather than overwriting an author's
    explicit choice with the target whose config happened to carry the hook. The fill reaches every
    `if` / `forEach` step too, which would otherwise resolve to each scenario's own primary rather
    than the hook's target; a `web` / `app` body is left alone, since its steps must omit `target`.
    The copy keeps two scenarios folding the same hook from sharing (and re-resolving) one object.
    """
    copy = step.model_copy(deep=True)
    _fill_target(copy, target)
    return copy


def _fill_target(step: Step, target: str) -> None:
    # Mutates a private deep copy in place; `_Model` validates neither assignment nor freezes.
    if step.target is None:
        step.target = target
    nested: list[Step] = []
    if step.if_ is not None:
        nested += step.if_.then + (step.if_.else_ or [])
    if step.for_each is not None:
        nested += step.for_each.steps
    if step.while_ is not None:
        nested += step.while_.steps
    for child in nested:
        _fill_target(child, target)


def run_conditions(
    eff: Effective,
    targets: Mapping[str, TargetPool] | None,
    actuator: str | None,
    udid_spec: str,
    hooks: HookSession | None,
) -> ConditionContext:
    """The facts this run decides a `when` from (BE-0513): the hook session's, else the pools'.

    The session's were fixed before the first hook, from the same actuator and device spec each
    pool carries, so a setup block and a hook command never decide one condition two ways.
    """
    if hooks is not None:
        return hooks.conditions
    if targets:
        return condition_context(
            _effs_of(targets),
            actuators={name: t.actuator for name, t in targets.items()},
            udids={name: t.udid_spec for name, t in targets.items()},
        )
    return condition_context(
        {eff.target: eff},
        actuators={eff.target: actuator} if actuator is not None else None,
        udids={eff.target: udid_spec},
    )


def with_lifecycle_phases(
    eff: Effective,
    scenarios: list[Scenario],
    target_effs: Mapping[str, Effective] | None = None,
    *,
    skip: Collection[int] = (),
    conditions: ConditionContext | None = None,
) -> list[Scenario]:
    """Fold the target config's `hooks.setup` / `hooks.cleanup` into each scenario's own (BE-0392).

    The two merge in opposite orders. `setup` is config-then-scenario, like `interrupts`: the
    app-wide prelude seeds the state this scenario's own setup then builds on. `cleanup` is
    scenario-then-config, so this scenario releases the record it created before the app-wide
    teardown closes around it — the last-acquired-first-released order a fixture-based teardown pair
    gives.

    Applied to the scenario itself rather than passed beside it, so the scenario the runner executes
    and the scenario whose setup / cleanup blocks the report renders are one object. Handing the
    merged lists to the runner separately would leave the report pairing an app-wide step's outcome
    with the scenario's own step definition, and drop an app-wide `cleanup` rule's outcomes entirely.

    Args:
        eff: The run's primary target config — the only one a scenario declaring no `targets` reads.
        scenarios: The scenarios to fold into; returned unchanged when nothing folds in.
        target_effs: Every declared target's own config, keyed by name (BE-0428). A self-declaring
            scenario folds each of these in instead of `eff`; None keeps the single-target path.
        skip: Indices of scenarios that never run — the ones the worker capability check failed
            (BE-0450). Their targets were never resolved, so folding would read the primary's hooks
            under another target's name; they keep their own phases only.
        conditions: The facts a conditional setup block or cleanup rule is decided from (BE-0513),
            the run's own; None builds them from the targets' own config and this process's
            environment, which is what a run with no `--backend` or `--udid` override decides.
            Every block and rule is decided here, so no step after this one sees a block.
    """
    context = conditions or condition_context({**(target_effs or {}), eff.target: eff})
    skipped: list[list[SkippedBlock]] = [[] for _ in scenarios]
    hooks = [
        ([], []) if i in skip else _hooks_for(s, eff, target_effs, context, skipped[i])
        for i, s in enumerate(scenarios)
    ]
    conditional = any(step.when is not None for s in scenarios for step in s.setup) or any(
        rule.when is not None for s in scenarios for rule in s.cleanup
    )
    folds = any(setup or cleanup for setup, cleanup in hooks)
    if not conditional and not folds and not any(skipped):
        return scenarios  # nothing app-wide to fold in; keep the caller's own objects
    folded = []
    for i, (s, (setup, cleanup)) in enumerate(zip(scenarios, hooks, strict=True)):
        driven = driven_targets(s, eff.target)
        own_setup = decide_setup(
            s.setup, driven, s.tags, context, where="setup", skipped=skipped[i]
        )
        own_cleanup = decide_cleanup(
            s.cleanup, driven, s.tags, context, where="cleanup", skipped=skipped[i]
        )
        one = s.model_copy(
            update={"setup": [*setup, *own_setup], "cleanup": [*own_cleanup, *cleanup]}
        )
        one.record_skipped_blocks([b.to_dict() for b in skipped[i]])
        folded.append(one)
    # `model_copy(update=...)` never re-runs a `model_validator` — so a config-level `setup`/`cleanup`
    # hook would otherwise splice in steps the load-time pass never saw, each free to omit the
    # `target` its scenario requires (BE-0428), or a target group it never expanded (BE-0437; see
    # `scenario/models/scenario/_targets.py`), or a second `saveEvents` of one name (BE-0540).
    for s in folded:
        _expand_target_groups(s)
        _check_target_requirements(s)
        _check_stream_names(s)
    return folded


def _run_parallel(
    runner: _ScenarioRunner, scenarios: list[Scenario], workers: int
) -> list[RunResult]:
    """Run scenarios on a pool and stop starting new ones after the first exception."""
    with ThreadPoolExecutor(max_workers=workers) as pool:
        # `Executor.map` would let free workers keep starting queued scenarios until the iterator
        # reaches the failed index; the exception aborts the run with no manifest, so that work
        # (and its hooks) is pure waste. The flag stops a worker that frees up before the cancel
        # below lands; the cancel drops what is still queued.
        failed = threading.Event()

        def _guarded(i: int, s: Scenario) -> RunResult:
            if failed.is_set():  # pragma: no cover - races the cancel below; either path is correct
                raise CancelledError
            try:
                return runner.run_one(i, s)
            except BaseException:
                failed.set()
                raise

        futures = [pool.submit(_guarded, i, s) for i, s in enumerate(scenarios)]
        # A `SIGTERM` the kernel hands to a worker does not wake a blocked main thread, and only
        # the main thread runs the handler, so wait in slices.
        pending = set(futures)
        while pending:
            done, pending = wait(pending, timeout=_SIGNAL_POLL_SECONDS, return_when=FIRST_EXCEPTION)
            if any(f.exception() is not None for f in done):
                break
        for f in futures:
            f.cancel()
        # A scenario already running cannot be cancelled, so drain it in slices too: `exception()`
        # below would otherwise block on it with a pending handler unrun.
        draining = {f for f in futures if not f.done()}
        while draining:
            _, draining = wait(draining, timeout=_SIGNAL_POLL_SECONDS)
        # Surface the real fault, not the `CancelledError` of a scenario that sits earlier in order.
        for f in futures:
            exc = None if f.cancelled() else f.exception()
            if exc is not None and not isinstance(exc, CancelledError):
                raise exc
        return [f.result() for f in futures]


def run_all(
    eff: Effective,
    scenarios: list[Scenario],
    lease: LeaseFn,
    targets: Mapping[str, TargetPool] | None = None,
    clock: Clock | None = None,
    alert_guard: AlertGuardConfig | None = None,
    alert_guard_for: AlertGuardFor | None = None,
    run_dir: Path | None = None,
    workers: int = 1,
    bindings: Mapping[str, str] | None = None,
    secret_values: list[str] | None = None,
    progress: ProgressFn | None = None,
    baselines_dir: Path | None = None,
    schemas_dir: Path | None = None,
    actuator: str | None = None,
    resolve_actuator: Callable[[Scenario], str] | None = None,
    worker_failures: Mapping[int, str] | None = None,
    golden_context: GoldenContext | None = None,
    lease_udid_spec: str = "booted",
    on_score: Callable[[Score], None] | None = None,
    crash_retries: int | None = None,
    crash_recovery_budget: float | None = None,
    run_crash_recovery_budget: float | None = None,
    force_erase_on_retry: bool = True,
    cancelled: CancelSource = not_cancelled,
    trace_driver: bool = False,
    step_gate: StepGate | None = None,
    hooks: HookSession | None = None,
    conditions: ConditionContext | None = None,
    evidence_prefix: str = "",
    pattern_counter: PatternCounter | None = None,
    patterns: Sequence[RedactPattern] | None = None,
    host_toolchain: Callable[[], ToolchainFacts | None] | None = None,
) -> list[RunResult]:
    """Run every scenario, each on a freshly leased device, and return one result per scenario.

    `lease(eff, scenario)` blocks until a device is free, launches the app, and returns a `Lease`
    bundling the live driver with that device's evidence sink / relaunch / control / network
    collector; `lease.release()` afterwards terminates the app and returns the device to the pool.
    A lease's collector, when present, has its exchanges cleared per scenario, exposed to `request`
    assertions, and written to `<sid>/network.json` (redacted with `secret_values`).

    Args:
        eff: The resolved target config (drives redaction, backend, launch).
        scenarios: The scenarios to run; results come back in this declaration order.
        lease: Leases a device and launches the app for one scenario (a single-device run is a pool
            of one).
        targets: Every target a scenario in this run declares, already resolved and pooled by the
            caller, keyed by name (BE-0428) — the primary's own entry included. Empty keeps the
            single-target path, where `eff` and `lease` alone are read, and refuses any scenario
            declaring two or more targets, since nothing could launch the second one.
        clock: Injectable time source for condition waits, so tests need no real sleeps. None uses
            the real clock.
        alert_guard: A single alert-guard handler, used by tests.
        alert_guard_for: Picks each scenario's alert-guard handler (honoring its `systemAlert` interrupts entries);
            takes precedence over `alert_guard`.
        run_dir: Where per-scenario artifacts (network.json, visual diffs) are written. None skips
            writing them.
        workers: Concurrent scenarios; >1 hands each worker its own device + per-device resources,
            so the loop keeps no shared mutable state.
        bindings: `secrets.<name>` → value substitutions applied to step inputs.
        secret_values: The raw secret values to redact from evidence.
        progress: Receives one-line progress messages (the web UI streams these). None is silent.
        baselines_dir: Baseline images for `visual` assertions. None disables visual comparison.
        schemas_dir: Directory the `responseSchema` assertions' schema files resolve against. None
            disables them.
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
        hooks: The run's hook session (BE-0491). Each scenario then runs its target's
            `beforeScenario` / `afterScenario` entries and reads `${hooks.<name>.<key>}`. None
            leaves the run without hook phases.
        conditions: The facts each conditional setup block and cleanup rule is decided from
            (BE-0513), the ones the caller fixed before the first hook. None reads the hook
            session's, else builds them from each pool's actuator and device spec.
        evidence_prefix: The evidence subdirectory this pass writes under (`<engine>` in a
            cross-browser matrix), so one pass's hook logs never overwrite another's.
        golden_context: Goldens directory for `golden` assertions (BE-0006). None disables them.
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
        pattern_counter: The run's `redact.patterns` match counter (BE-0539).
        host_toolchain: Reads the Mac's Xcode and Simulator SDK, for the preflight that refuses a
            capability the Xcode is too old for (BE-0583). None reads the real tools, once per process;
            a test that wants no narrowing passes `lambda: None`.
        patterns: The `redact.patterns` rules to apply instead of the union of `targets`' own,
            for a run that never started and so pooled no target.
        step_gate: `bajutsu run --step`: the pause hook the step loop calls at each step boundary.
            It may raise `RunCancelled` to end the run and never chooses a verdict. None (the
            default) never pauses.

    Returns:
        One result per scenario, in the same order as `scenarios`.
    """
    if step_gate is not None and (len(scenarios) != 1 or workers > 1):
        # The gate is one operator's prompt and carries per-run state (stepping, breakpoints hit, the
        # first manual action), so a second scenario would inherit it and a worker pool would race it.
        raise ValueError("step_gate needs exactly one scenario and one worker")
    # `actuator` (one fixed actuator) and `resolve_actuator` (per-scenario, BE-0240) are two ways to
    # answer the same question; passing both is a caller bug. Fail loudly rather than silently letting
    # the resolver win and discarding the fixed actuator/caps (prime directive 2).
    if actuator is not None and resolve_actuator is not None:
        raise ValueError("pass either actuator or resolve_actuator to run_all, not both")
    # A scenario declaring two or more `targets` needs one launched driver per declared name to
    # route its steps (BE-0428), which only a caller that resolved and pooled them can supply. A
    # caller that passes no `targets` map — `audit`, or a test driving one
    # lease directly — is not one of those, so refuse rather than lease one device and run every step
    # against it regardless of which target each step names.
    if not targets and (affected := _scenarios_declaring_targets(scenarios)):
        raise ValueError(
            "multi-target scenario execution (targets:) needs a per-target lease from the caller; "
            f"affected scenario(s): {', '.join(affected)}"
        )
    # The target config's own lifecycle phases, folded in once here (BE-0392). `run_and_report` and
    # `run_matrix_and_report` apply the same helper to what they hand the report, so the run and the
    # report read one effective scenario rather than two lists that could drift.
    target_effs = _effs_of(targets)
    scenarios = with_lifecycle_phases(
        eff,
        scenarios,
        target_effs,
        skip=worker_failures or {},
        conditions=conditions or run_conditions(eff, targets, actuator, lease_udid_spec, hooks),
    )
    # `redact` unions every declared target's own config (BE-0428): a value one target's config
    # marks secret is scrubbed everywhere, not only from that one target's own capture. Widening the
    # redaction set is the safer error, unlike a field with only one right answer (`caps`, `mailbox`).
    # A `mask: true` hook's values are masked everywhere this run writes, not only in the hook's
    # own log: the run-level ones are known before the first scenario, so they join the run's
    # redaction set here (a scenario's own join its `DerivedSecrets`, per scenario).
    masked_by_hooks = hooks.outputs.secret_values() if hooks is not None else []
    redact = _union_redact(target_effs.values() if target_effs else [eff])
    # A scenario's own `redact` joins the run-level set too: its values can surface in run-wide
    # artifacts (the report, the manifest), not only in that scenario's sink.
    for scenario_redact in (sc.redact for sc in scenarios):
        redact = redact.extended_by(scenario_redact)
    # An injected header's name is masked wherever it appears, the app's own traffic included.
    injected = injected_header_names(target_effs.values() if target_effs else [eff], scenarios)
    if injected:
        redact = redact.model_copy(
            update={"headers": list(dict.fromkeys([*redact.headers, *injected]))}
        )
    if patterns is not None:
        redact = redact.model_copy(update={"patterns": list(patterns)})
    redactor = Redactor(
        redact, values=[*(secret_values or []), *masked_by_hooks], counter=pattern_counter
    )
    if progress is not None and redactor.has_patterns:
        progress = MaskingProgress(progress, redactor.mask_printed)
    # One mailbox reader for the whole run (it's per-target, not per-device): the `email` step polls
    # it, with ${secrets.*} in its settings resolved from the same secret bindings (BE-0046).
    mailbox = build_mailbox_reader(eff.mailbox, bindings or {})
    # Preflight: a backend's capability set is (near-)static, so a scenario that needs a capability
    # the actuator lacks (e.g. simctl device control on a real iOS device — BE-0238) is failed
    # here — before any device is leased — instead of mid-run after partial device work
    # (BE-0082). `capabilities_for_run` applies the run's one config-driven narrowing (real-device
    # XCUITest). Skipped when no actuator is passed (tests that drive a lease directly), so the
    # gesture handler's own check still backstops it.
    host = host_toolchain if host_toolchain is not None else current_toolchain_facts
    report = (
        capabilities_for_run_report(actuator, eff, lease_udid_spec, host=host)
        if actuator is not None
        else None
    )
    caps = report.capabilities if report is not None else None

    # None means "read the lane's `BAJUTSU_RUN_CRASH_RECOVERY_BUDGET` (else unbounded)"; an explicit
    # value (a test, or a caller that pins it) wins. Resolved once, ahead of the `_ScenarioRunner` that
    # shares one `RunCrashRecoveryBudget` built on it across every scenario in the run.
    resolved_run_crash_recovery_budget = (
        run_crash_recovery_budget
        if run_crash_recovery_budget is not None
        else _default_run_crash_recovery_budget()
    )

    runner = _ScenarioRunner(
        eff=eff,
        lease=lease,
        redactor=redactor,
        mailbox=mailbox,
        caps=caps,
        dropped=report.dropped if report is not None else {},
        host_toolchain=host,
        total=len(scenarios),
        targets=dict(targets or {}),
        clock=clock,
        alert_guard=alert_guard,
        alert_guard_for=alert_guard_for,
        run_dir=run_dir,
        bindings=bindings,
        progress=progress,
        baselines_dir=baselines_dir,
        schemas_dir=schemas_dir,
        actuator=actuator,
        resolve_actuator=resolve_actuator,
        worker_failures=dict(worker_failures or {}),
        golden_context=golden_context,
        udid_spec=lease_udid_spec,
        on_score=on_score,
        # None means "read the lane's `BAJUTSU_CRASH_RETRIES` (else the default)"; an explicit int
        # (a test, or a caller that pins it) still wins.
        crash_retries=crash_retries if crash_retries is not None else _default_crash_retries(),
        # Same None-reads-the-env shape: unset falls to `BAJUTSU_CRASH_RECOVERY_BUDGET` (else None,
        # unbounded); an explicit value (a test, or a caller that pins it) wins.
        crash_recovery_budget=(
            crash_recovery_budget
            if crash_recovery_budget is not None
            else _default_crash_recovery_budget()
        ),
        run_crash_budget=RunCrashRecoveryBudget(resolved_run_crash_recovery_budget),
        force_erase_on_retry=force_erase_on_retry,
        cancelled=cancelled,
        trace_driver=trace_driver,
        step_gate=step_gate,
        result_redactor=Redactor(
            # The rules alone: the union's `fields` / `labels` would mask the entry's own keys.
            Redact(patterns=redact.patterns),
            values=secret_values,
            counter=pattern_counter,
        ),
        hooks=hooks,
        evidence_prefix=evidence_prefix,
    )
    if workers > 1:
        # >1 hands each worker its own device + per-device resources; the runner is frozen and
        # holds no per-scenario mutable state, so sharing it across workers adds none.
        return _run_parallel(runner, scenarios, workers)
    return [runner.run_one(i, s) for i, s in enumerate(scenarios)]


def run_and_report(
    eff: Effective,
    scenarios: list[Scenario],
    lease: LeaseFn,
    runs_dir: Path,
    run_id: str,
    targets: Mapping[str, TargetPool] | None = None,
    clock: Clock | None = None,
    alert_guard: AlertGuardConfig | None = None,
    alert_guard_for: AlertGuardFor | None = None,
    workers: int = 1,
    bindings: Mapping[str, str] | None = None,
    secret_values: list[str] | None = None,
    source_name: str | None = None,
    description: str | None = None,
    plan_sources: Mapping[str, ScenarioPlanSource] | None = None,
    progress: ProgressFn | None = None,
    baselines_dir: Path | None = None,
    schemas_dir: Path | None = None,
    actuator: str | None = None,
    resolve_actuator: Callable[[Scenario], str] | None = None,
    worker_failures: Mapping[int, str] | None = None,
    config_source: dict[str, str] | None = None,
    identity: RunIdentity | None = None,
    command_executions: list[dict[str, Any]] | None = None,
    unbound_secrets: list[dict[str, str]] | None = None,
    label: str | None = None,
    golden_context: GoldenContext | None = None,
    lease_udid_spec: str = "booted",
    on_score: Callable[[Score], None] | None = None,
    force_erase_on_retry: bool = True,
    cancelled: CancelSource = not_cancelled,
    trace_driver: bool = False,
    step_gate: StepGate | None = None,
    hooks: HookSession | None = None,
    conditions: ConditionContext | None = None,
    pattern_counter: PatternCounter | None = None,
    patterns: Sequence[RedactPattern] | None = None,
    rerun: RerunRecord | None = None,
) -> tuple[list[RunResult], Path]:
    """Run the scenarios, then write the run's artifacts under `runs_dir/run_id`.

    Wraps `run_all` and persists the report: `manifest.json`, JUnit XML, and the executed
    `scenario.yaml` (so a run is re-runnable / reviewable).

    Beyond `run_all`'s arguments (`targets`, `force_erase_on_retry`,
    `cancelled`, and `trace_driver` pass
    straight through — see their docstrings there), `runs_dir` + `run_id` locate this run's artifact directory
    (`runs_dir/run_id`),
    `source_name` / `description` are recorded in the report, `plan_sources` (keyed by declared
    scenario name — `run/cli.py`'s `_load_scenarios`) feeds the report's verbatim YAML / per-step
    line numbers, and `config_source` — the Git source the config came from (BE-0063), or None for
    a local config — is stamped into the manifest's provenance so a branch-based run states the
    exact commit it executed. `identity` adds which app builds and sources the run exercised
    (BE-0506).

    Returns:
        The per-scenario results and the path to the written `manifest.json`.
    """
    run_dir = runs_dir / run_id
    counter = pattern_counter or PatternCounter()
    results = run_all(
        eff,
        scenarios,
        lease,
        targets=targets,
        clock=clock,
        alert_guard=alert_guard,
        alert_guard_for=alert_guard_for,
        run_dir=run_dir,
        workers=workers,
        bindings=bindings,
        secret_values=secret_values,
        progress=progress,
        baselines_dir=baselines_dir,
        schemas_dir=schemas_dir,
        actuator=actuator,
        resolve_actuator=resolve_actuator,
        worker_failures=worker_failures,
        golden_context=golden_context,
        lease_udid_spec=lease_udid_spec,
        on_score=on_score,
        force_erase_on_retry=force_erase_on_retry,
        cancelled=cancelled,
        trace_driver=trace_driver,
        step_gate=step_gate,
        hooks=hooks,
        conditions=conditions,
        pattern_counter=counter,
        patterns=patterns,
    )
    # The run's teardown, before the report is assembled, so the report shows the `afterRun` block
    # it recorded rather than a teardown that happened after it was written (BE-0491). The command's
    # own `finally` backstops the paths that never reach here, and the phase is idempotent.
    if hooks is not None:
        hooks.after_run(
            "success" if all(r.ok for r in results) else "failure",
            deadline=(
                time.monotonic() + cancelled_teardown_seconds(grace_seconds())
                if cancelled()
                else None
            ),
        )
    manifest = _assemble_report(
        # The same fold `run_all` already applied, over the same per-target config, so the report
        # pairs each outcome with the step definition that actually produced it — a config-level
        # hook folded from one target's own `setup`/`cleanup` here and the primary's there would
        # otherwise mislabel or drop outcomes for every other declared target (BE-0428).
        with_lifecycle_phases(
            eff,
            scenarios,
            _effs_of(targets),
            skip=worker_failures or {},
            conditions=conditions or run_conditions(eff, targets, actuator, lease_udid_spec, hooks),
        ),
        results,
        run_dir,
        run_id,
        description=description,
        source_name=source_name,
        plan_sources=plan_sources,
        secret_values=secret_values,
        config_source=config_source,
        identity=identity,
        command_executions=command_executions,
        unbound_secrets=unbound_secrets,
        target=eff.target,
        label=label,
        request_headers=request_header_records(_effs_of(targets).values() or [eff], scenarios),
        hook_records=hooks.records if hooks is not None else (),
        patterns=(
            patterns
            if patterns is not None
            else union_redact_patterns(_effs_of(targets).values() or [eff])
        ),
        pattern_counter=counter,
        rerun=rerun,
    )
    return results, manifest


def run_matrix_and_report(
    eff: Effective,
    scenarios: list[Scenario],
    engines: list[str],
    run_pass: Callable[[str, Path], list[RunResult]],
    runs_dir: Path,
    run_id: str,
    *,
    source_name: str | None = None,
    description: str | None = None,
    plan_sources: Mapping[str, ScenarioPlanSource] | None = None,
    secret_values: list[str] | None = None,
    config_source: dict[str, str] | None = None,
    identity: RunIdentity | None = None,
    command_executions: list[dict[str, Any]] | None = None,
    unbound_secrets: list[dict[str, str]] | None = None,
    label: str | None = None,
    cancelled: CancelSource = not_cancelled,
    worker_failures: Mapping[int, str] | None = None,
    hooks: HookSession | None = None,
    conditions: ConditionContext | None = None,
    pattern_counter: PatternCounter | None = None,
    engine_scenarios: Mapping[str, Sequence[int]] | None = None,
    rerun: RerunRecord | None = None,
) -> tuple[list[RunResult], Path]:
    """Run the scenarios once per engine, then assemble ONE report at `runs_dir/run_id` (BE-0076).

    The cross-browser fan-out: a loop over `engines`, each a full pass. `run_pass(engine, run_dir)`
    runs the selected scenarios for one engine against its own pool, writing that engine's evidence
    under `run_dir` (the caller hands it `runs_dir/run_id/<engine>`, prefixing the existing `NN-slug`
    layout so two engines never collide); its results are tagged with `engine` here. The passes'
    tagged results are concatenated into one flat list and written as a single manifest / JUnit /
    report — the manifest's `matrix` block aggregates the per-engine verdicts, and `ok` is
    all-must-pass across every engine x scenario (pure aggregation, no LLM).

    `cancelled` (BE-0370) is read between passes: each one first builds a whole `device_pool`, so a
    cancel during the first engine would otherwise still pay every remaining engine's bring-up and
    teardown before the run could finish, overrunning the grace period. Every scenario of an engine
    that never ran is failed as cancelled rather than left out, so the matrix still names every
    requested engine and `ok` aggregates a cancelled run to False — dropping those engines instead
    would let a first pass that happened to be green aggregate to a `PASS` for a run that never
    finished.

    `engine_scenarios` names, per engine, the indexes into *scenarios* its pass runs, for a rerun
    whose cells did not fail on every engine (BE-0531). None keeps every scenario on every engine.
    The caller's `run_pass` runs the matching subset, and the report pairs each result with its
    own scenario through `plan_order`, as the `runsOn` matrix does.

    Returns:
        The concatenated per-engine results and the path to the written `manifest.json`.
    """
    run_dir = runs_dir / run_id
    every = list(range(len(scenarios)))
    plan_order: list[int] = []
    # Owner-only up front (BE-0131): each engine pass writes under run_dir/<engine>, and the sink
    # that creates *that* directory would materialize this one above it at the ambient umask.
    prepare_run_dir(runs_dir, run_id)
    results: list[RunResult] = []
    for index, engine in enumerate(engines):
        if cancelled():
            # The scenarios of every engine left are failed as cancelled, not dropped. An engine
            # missing from `results` takes its scenarios' verdicts with it, and the manifest's
            # all-must-pass `ok` then aggregates only the engines that did run — so a cancel landing
            # after a green first pass would record a `PASS` for a run that never finished, the
            # silent-gap failure this item removes, inverted. Synthesizing them keeps the aggregation
            # pure and the matrix complete: a cell that says `cancelled` states plainly that the axis
            # was requested and never executed.
            _logger.info(
                "run cancelled: failing the remaining engine pass(es) %s as cancelled",
                ", ".join(engines[index:]),
            )
            for skipped in engines[index:]:
                chosen = every if engine_scenarios is None else engine_scenarios[skipped]
                results.extend(_cancelled_pass(scenarios, skipped, worker_failures, chosen))
                plan_order.extend(chosen)
            break
        passed = run_pass(engine, run_dir / engine)
        plan_order.extend(every if engine_scenarios is None else engine_scenarios[engine])
        for r in passed:
            r.engine = engine  # tag each verdict with its rendering engine for the matrix
            _reroot_evidence(r, engine)  # its evidence lives under <engine>/ in the one report
        results.extend(passed)
    # One teardown for the whole matrix, after the last pass and before the report: the run-level
    # pair wraps every pass once, so a server one `beforeRun` brought up served them all (BE-0491).
    if hooks is not None:
        hooks.after_run(
            "success" if all(r.ok for r in results) else "failure",
            deadline=(
                time.monotonic() + cancelled_teardown_seconds(grace_seconds())
                if cancelled()
                else None
            ),
        )
    manifest = _assemble_report(
        with_lifecycle_phases(
            eff,
            scenarios,
            skip=worker_failures or {},
            conditions=conditions or (hooks.conditions if hooks is not None else None),
        ),
        results,
        run_dir,
        run_id,
        description=description,
        source_name=source_name,
        plan_sources=plan_sources,
        secret_values=secret_values,
        config_source=config_source,
        identity=identity,
        command_executions=command_executions,
        unbound_secrets=unbound_secrets,
        target=eff.target,
        label=label,
        request_headers=request_header_records([eff], scenarios),
        hook_records=hooks.records if hooks is not None else (),
        patterns=eff.redact.patterns,
        pattern_counter=pattern_counter,
        plan_order=None if engine_scenarios is None else plan_order,
        rerun=rerun,
    )
    return results, manifest


def report_run_matrix(
    eff: Effective,
    scenarios: list[Scenario],
    results: list[RunResult],
    plan_order: Sequence[int],
    runs_dir: Path,
    run_id: str,
    *,
    target_effs: Mapping[str, Effective] | None = None,
    not_applicable: list[dict[str, str]] | None = None,
    source_name: str | None = None,
    description: str | None = None,
    plan_sources: Mapping[str, ScenarioPlanSource] | None = None,
    secret_values: list[str] | None = None,
    config_source: dict[str, str] | None = None,
    identity: RunIdentity | None = None,
    command_executions: list[dict[str, Any]] | None = None,
    unbound_secrets: list[dict[str, str]] | None = None,
    label: str | None = None,
    worker_failures: Mapping[int, str] | None = None,
    hooks: HookSession | None = None,
    conditions: ConditionContext | None = None,
    cancelled: CancelSource = not_cancelled,
    pattern_counter: PatternCounter | None = None,
    rerun: RerunRecord | None = None,
    aborted: str | None = None,
) -> Path:
    """Write ONE report for the runs `runsOn` conditions formed across *scenarios* (BE-0452).

    The caller has already run each run against its own eligible devices and tagged every result
    with its coordinates; this only assembles the report. *plan_order* names the scenario each result
    ran, since a scenario contributes one result per run. *not_applicable* records the runs no
    available device fell in an open range for, which the manifest lists apart from the results.
    *aborted* is the reason a run stopped early; an aborted run of any shape is reported here.

    Returns:
        The path to the written `manifest.json`.
    """
    run_dir = runs_dir / run_id
    prepare_run_dir(runs_dir, run_id)
    # The run's teardown before the report, as `run_and_report` does it, so the report shows the
    # `afterRun` block it recorded (BE-0491); the phase is idempotent, so the command's own
    # `finally` can still backstop it.
    if hooks is not None:
        hooks.after_run(
            "success" if all(r.ok for r in results) else "failure",
            deadline=(
                time.monotonic() + cancelled_teardown_seconds(grace_seconds())
                if cancelled()
                else None
            ),
        )
    return _assemble_report(
        with_lifecycle_phases(
            eff,
            scenarios,
            dict(target_effs or {}),
            skip=worker_failures or {},
            conditions=conditions or (hooks.conditions if hooks is not None else None),
        ),
        results,
        run_dir,
        run_id,
        description=description,
        source_name=source_name,
        plan_sources=plan_sources,
        secret_values=secret_values,
        config_source=config_source,
        identity=identity,
        command_executions=command_executions,
        unbound_secrets=unbound_secrets,
        target=eff.target,
        label=label,
        request_headers=request_header_records([eff, *(target_effs or {}).values()], scenarios),
        plan_order=plan_order,
        not_applicable=not_applicable,
        hook_records=hooks.records if hooks is not None else (),
        patterns=union_redact_patterns([eff, *(target_effs or {}).values()]),
        pattern_counter=pattern_counter,
        rerun=rerun,
        aborted=aborted,
    )


def reroot_evidence(r: RunResult, prefix: str) -> None:
    """Prefix *r*'s run-dir-relative evidence paths with `<prefix>/`, as a matrix pass writes them.

    A run formed by `runsOn` conditions writes its evidence under its own subdirectory of the run
    dir, as an engine pass of `--browsers` does (BE-0076, BE-0452).
    """
    _reroot_evidence(r, prefix)


def _cancelled_pass(
    scenarios: list[Scenario],
    engine: str,
    worker_failures: Mapping[int, str] | None = None,
    indexes: Sequence[int] | None = None,
) -> list[RunResult]:
    """One cancelled result per scenario for an engine pass a cancel stopped from ever starting.

    The same shape `_ScenarioRunner.run_one` gives a scenario the cancel reached before its first
    lease (BE-0370), so the report needs no notion of an engine that was skipped: it sees one verdict
    per requested engine x scenario, as it does for a run that finished. A scenario the worker
    capability check already failed (BE-0450) keeps that reason: it would never have run anyway.
    *indexes* picks the scenarios an engine's pass would have run (BE-0531); its sid numbers them
    by position in that pass, as the pass itself would have.
    """
    chosen = range(len(scenarios)) if indexes is None else indexes
    return [
        RunResult(
            scenario=scenarios[i].name,
            ok=False,
            steps=[],
            backend="",
            engine=engine,
            sid=evidence_sid(position, scenarios[i]),
            failure=(worker_failures or {}).get(i, CANCELLED_FAILURE),
        )
        for position, i in enumerate(chosen)
    ]


def _reroot_evidence(r: RunResult, engine: str) -> None:
    """Prefix a matrix result's run-dir-relative evidence paths with `<engine>/` (BE-0076).

    Each engine pass writes its evidence under `run_dir/<engine>/<sid>/`, but the artifact and
    visual-image paths are recorded relative to that pass's own `run_dir` (`<sid>/…`). The matrix
    assembles ONE report at the top `run_dir`, so every such path is re-rooted under the engine
    subtree here — otherwise the report's video / network / log / diff links resolve to the wrong
    directory. A no-op for paths already absent (None).
    """

    def artifact(a: Artifact) -> Artifact:
        return replace(a, name=f"{engine}/{a.name}")

    def visual(v: VisualEvidence | None) -> VisualEvidence | None:
        if v is None:
            return None
        return replace(
            v,
            actual=f"{engine}/{v.actual}",
            baseline=f"{engine}/{v.baseline}" if v.baseline else v.baseline,
            diff=f"{engine}/{v.diff}" if v.diff else v.diff,
        )

    def assertion(a: AssertionResult) -> AssertionResult:
        return replace(a, visual=visual(a.visual))

    r.evidence_prefix = engine
    r.artifacts = [artifact(a) for a in r.artifacts]
    r.expect_results = [assertion(a) for a in r.expect_results]
    # `setup` and `cleanup` steps write under the same dir as the scenario's own.
    for step in (*r.before_outcomes, *r.steps, *r.after_outcomes):
        step.artifacts = [artifact(a) for a in step.artifacts]
        step.assertion_results = [assertion(a) for a in step.assertion_results]


def _assemble_report(
    scenarios: list[Scenario],
    results: list[RunResult],
    run_dir: Path,
    run_id: str,
    *,
    source_name: str | None = None,
    description: str | None = None,
    plan_sources: Mapping[str, ScenarioPlanSource] | None = None,
    secret_values: list[str] | None = None,
    config_source: dict[str, str] | None = None,
    identity: RunIdentity | None = None,
    command_executions: list[dict[str, Any]] | None = None,
    unbound_secrets: list[dict[str, str]] | None = None,
    target: str | None = None,
    label: str | None = None,
    plan_order: Sequence[int] | None = None,
    not_applicable: list[dict[str, str]] | None = None,
    hook_records: Sequence[HookRecord] = (),
    patterns: Sequence[RedactPattern] = (),
    pattern_counter: PatternCounter | None = None,
    request_headers: list[dict[str, object]] | None = None,
    rerun: RerunRecord | None = None,
    aborted: str | None = None,
) -> Path:
    """Write the run's report artifacts under `run_dir` from its (possibly engine-tagged) results.

    The shared report-writing tail of `run_and_report` and `run_matrix_and_report`: the executed
    `scenario.yaml`, the provenance stamps, and `manifest.json` / `junit.xml` / `report.html`.

    Every one of them goes through a sink carrying the run's bound secret values, so a literal that
    reached a run-level artifact (an assertion's expected/actual text in the manifest or the HTML) is
    masked on the way in rather than rewritten afterwards (BE-0331). The scenario definitions already
    hold tokens, not values, so this only ever catches result text. `plan_sources` feeds the report's
    YAML tab from each scenario's own on-disk text instead of a re-dump — the sink's own
    scrub (above) still runs over it like every other artifact, on top of the structural TOTP-secret
    masking `scenario_sources` already applied when it read the file.

    `plan_order` names, for each result, the index of the scenario it ran, when a scenario's runs
    make more than one result (BE-0452); the report's per-result plan inputs follow it. None keeps
    the positional pairing the single-engine and `--browsers` paths use. `not_applicable` holds the
    records of runs no available device fell in an open range for.
    """
    # Snapshot for evidence with literal `totp.secret` seeds masked (BE-0152) — a `${secrets.*}`
    # reference is kept and its resolved value is masked by the sink below.
    snapshot = [redact_totp_secrets(s) for s in scenarios]
    # The merged Result tab renders each scenario as a structured view (definitions) with a toggle
    # to the raw YAML (sources). The same helper feeds the offline re-render, so the two match
    # whenever `plan_sources` is unavailable there too (an older run, or one BE-cli didn't produce).
    definitions, sources = scenario_render_inputs(snapshot, plan_sources)
    # What the run's condition decision dropped (BE-0513): the folded scenario no longer holds a
    # skipped block, so the report would otherwise show nothing where the author wrote one.
    for definition, s in zip(definitions, scenarios, strict=True):
        if s.skipped_blocks:
            definition["skippedBlocks"] = [dict(b) for b in s.skipped_blocks]
    source_files, step_lines = scenario_source_meta(snapshot, plan_sources)
    if plan_order is not None:
        definitions = [definitions[i] for i in plan_order]
        sources = [sources[i] for i in plan_order]
        source_files = [source_files[i] for i in plan_order]
        step_lines = [step_lines[i] for i in plan_order]
    writer = RunArtifactWriter(
        run_dir,
        Redactor(Redact(patterns=list(patterns)), values=secret_values, counter=pattern_counter),
    )
    # Keep the executed scenario alongside its results (re-runnable / reviewable). No
    # `redact.patterns`: it records the author's own input, and must replay what ran (BE-0539).
    scenario_yaml = dump_scenario_file(snapshot, description)
    writer.write_text("scenario.yaml", scenario_yaml, patterns=False)
    # Stamp the run's identity (scenario fingerprint + tool/git version) so accumulated runs can be
    # grouped to tell true flakiness from an edited scenario (BE-0049); pure metadata, never a verdict.
    provenance = run_provenance(
        scenario_yaml,
        git_revision=git_revision(),
        config_source=config_source,
        identity=identity,
        # The originals, not `snapshot`: its round-trip through the model drops the resolved paths.
        fixtures=fixture_digests(scenarios),
        # A CLI run claims itself; a serving host overwrites it with the principal it authenticated.
        executor=local_executor(),
    )
    # Every command the config declared that the run met, with its source, the worker's mode, the
    # decision, and a hash (BE-0492), so "what did this run execute, and what did the policy refuse?"
    # stays answerable. Copied, since the gate keeps the list it may still append to.
    if command_executions:
        provenance[COMMAND_EXECUTIONS_KEY] = [dict(entry) for entry in command_executions]
    # The declared secret names the worker's policy left unbound, with the config source (names only,
    # never values), so a reader of the stored run can tell "refused" from "never declared".
    if unbound_secrets:
        provenance[UNBOUND_SECRETS_KEY] = [dict(entry) for entry in unbound_secrets]
    # What each hook phase did, with the run-dir-relative path of its masked log (BE-0491), so the
    # report renders the phases as their own blocks and an offline re-render can too.
    if hook_records:
        provenance[HOOKS_KEY] = hook_record_dicts(hook_records)
    return write_report(
        run_dir,
        run_id,
        results,
        definitions,
        sources,
        source_name=source_name,
        description=description,
        provenance=provenance,
        writer=writer,
        target=target,
        label=label,
        source_files=source_files,
        step_lines=step_lines,
        not_applicable=not_applicable,
        request_headers=request_headers,
        rerun=rerun,
        aborted=aborted,
    )
