"""The resolved shape of a run, shared by the `bajutsu run` setup and dispatch modules."""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING



from bajutsu.common.assertions import GoldenContext
from bajutsu.common.cancellation import (
    CancelSource,
)
from bajutsu.common.capability.command_gate import CommandGate
from bajutsu.common.config import (
    Effective,
)
from bajutsu.common.evidence.patterns import PatternCounter
from bajutsu.common.orchestrator.types import StepGate
from bajutsu.common.platform_lifecycle import ProvisionProfile
from bajutsu.common.report import ScenarioPlanSource
from bajutsu.common.report.manifest import (
    RerunRecord,
)
from bajutsu.common.run_identity.stamp import RunIdentity
from bajutsu.common.runner.conditions import ConditionContext
from bajutsu.common.runner.device_provider import (
    DeviceLease,
)
from bajutsu.common.runner.hook_session import HookSession
from bajutsu.common.runner.types import AlertGuardFor
from bajutsu.common.scenario import (
    Scenario,
)
from bajutsu.run.device_matrix import (
    DeviceMatrix,
)

_logger = logging.getLogger("bajutsu.run.cli")


@dataclass(frozen=True)
class _RunFlags:
    """The web and kind flags `_reject_bad_run_setup` checks against every target."""

    headed: bool | None
    browser: str
    browsers: str
    kind: str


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
