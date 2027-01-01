"""One job the control plane is running or has run."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, get_args

from bajutsu.common.capability.command_policy import CommandExecution
from bajutsu.common.config.schema import DEFAULT_BUILD_TIMEOUT_SECONDS
from bajutsu.run import INTERNAL_MODULE as INTERNAL_RUN_MODULE
from bajutsu.serve.logbus import LogBus

from ._shared import _DEFAULT_ORG

if TYPE_CHECKING:
    from bajutsu.common.capability.worker_capability import WorkerCapability
    from bajutsu.serve.batch_provider import BatchCheckpoint, BatchRequest
    from bajutsu.serve.upload_artifacts import ArtifactOverrides


# What a job does: the subcommand a worker runs, which the queue matches against a worker's
# capabilities and the server reads to tell a job's handling apart (BE-0449).
JobKind = Literal["run", "run-set", "record", "crawl", "triage"]
JOB_KINDS: frozenset[JobKind] = frozenset(get_args(JobKind))


def cmd_kind(cmd: list[str]) -> JobKind | None:
    """The `bajutsu` subcommand *cmd* spawns, when it is one of the job kinds.

    The internal run module (`-m bajutsu.run.internal`, BE-0449) is a `run`, as is the
    `-m bajutsu run` a spec queued before it still names.
    """
    for i in range(len(cmd) - 1):
        if cmd[i] != "-m":
            continue
        if cmd[i + 1] == INTERNAL_RUN_MODULE:
            return "run"
        if cmd[i + 1] == "bajutsu" and i + 2 < len(cmd):
            sub = cmd[i + 2]
            return next((k for k in JOB_KINDS if k == sub), None)
    return None


@dataclass(frozen=True)
class RunIntent:
    """What a `run-set` job runs, leaving where to the worker that leases it (BE-0484).

    Paths are relative to the job's workspace and the application is a logical reference, as in a
    cloud-batch request. *config_source* is where the config came from (BE-0492), which the
    worker's `commandExecution` policy reads; empty means the operator's own config.
    """

    scenario: str
    target: str
    config: str
    platform: str
    app_path: str
    config_source: str = ""


@dataclass
class Job:
    # `id` is assigned by `ServeState.register`/`submit` (from the job sequence); a caller
    # builds a Job without one. The worker rebuilds a Job with the control-plane id passed in.
    id: str = ""
    cmd: list[str] = field(default_factory=list)
    udids: list[str] = field(default_factory=list)  # devices to boot before the run
    app_path: str | None = None  # built .app the run needs; built on demand if missing
    build: str | None = None  # shell command that builds app_path (None = no on-demand build)
    # Seconds `build` may take before it is killed (`subject.buildTimeout`).
    build_timeout: float = DEFAULT_BUILD_TIMEOUT_SECONDS
    # Build even when app_path exists (`rebuild` on POST /api/run), so a source change is never run
    # against a stale binary. serve builds, never the spawned run, so the build happens once.
    rebuild: bool = False
    # The platform whose app `build` makes, so a worker can tell whether it may make it; None for a
    # job with no build.
    build_platform: str | None = None
    # Worker-side only: whether this worker's `worker.yaml` `build` lists `build_platform`. A job
    # whose app is missing on a worker that cannot build it fails with the reason instead of
    # running a build the machine has no toolchain for.
    can_build: bool = True
    # Where the job's config came from (BE-0492): `uploaded`, `remote`, or `operator`. Set at
    # dispatch from the binding and carried in the job spec, so the worker that runs the job applies
    # its own `commandExecution` policy to the config's commands.
    config_source: str = "operator"
    # Where the job's scenario files came from when that is not the config's own source (BE-0501):
    # a `scenariosArtifact` and a stored scenario are written by a client, not by whoever bound the
    # config. Empty means the config's source.
    scenario_source: str = ""
    # Worker-side only: the `commandExecution` modes of the worker that runs the job, read from its
    # `worker.yaml`. The shipped defaults apply until the worker sets them, so a job built any other
    # way still refuses an untrusted source's build rather than running it.
    command_execution: CommandExecution = field(default_factory=CommandExecution)
    # Worker-side only: the `commandExecutions` records of commands the worker ran for the job before
    # spawning it (its `subject.build`), merged into the run's manifest afterwards (BE-0492).
    command_records: list[dict[str, Any]] = field(default_factory=list)
    # queued (held at the caps, holding no slot: BE-0170) | running | done
    status: str = "running"
    # Whether this job has given up its concurrency-cap slot. Separate from `status` because a job
    # that ran on a remote worker keeps `status == "running"` on the control plane by design
    # (BE-0015 W2) — its terminal state lives in the jobs table, and `job_view` falls back to the
    # bus for it — so without a second signal the cap counts a finished job until serve restarts.
    # Set by `JobRegistry._release_finished` from the jobs table; a job that ends on this process's
    # own `Job` (a worker's, or one failed at dispatch) answers through `status` instead.
    released: bool = False
    exit_code: int | None = None
    run_id: str | None = None  # the runs/<id> a `run` job produced, parsed from its output
    out_path: str | None = None  # the scenario a `record` job authored (so the UI can load it)
    cancelled: bool = False  # a /cancel request stopped this job (vs. a real pass/fail)
    actor: str | None = None  # the GitHub login that started it, for per-user quota (BE-0015 7c-3)
    # Who the run is attributed to (BE-0576), resolved from the authenticated caller at enqueue and
    # carried in the job spec. Serve writes it over the manifest's own claim, so a worker cannot name
    # another executor. None when serve authenticated nobody.
    executor: dict[str, str] | None = None
    # The org the run belongs to (BE-0015 multi-tenancy). Travels in the job spec so a remote worker
    # reads/writes this org's object-store prefix. The single `default` org for local / single-tenant.
    org: str = _DEFAULT_ORG
    proc: Any = None  # the live subprocess (build or run), so a cancel can terminate it
    # Whether the process this job spawns answers a cancel cooperatively (BE-0370): a `run` job's
    # `bajutsu run` finishes the scenario it is on, fails the rest, and writes its manifest before
    # exiting. Declared by the dispatcher (it alone knows what it is starting) and carried in the job
    # spec, so a worker registers its spawn the same way. False for `record` / `crawl` / triage,
    # which have no verdict to preserve and keep today's immediate group-wide kill.
    graceful_cancel: bool = False
    # Live state beside `proc`: whether the *currently registered* subprocess is that cooperative run.
    # A `run` job's own on-demand build phase registers here too, and it keeps today's kill, so the
    # declaration above is not enough on its own — the cancel path needs to know which phase is live.
    # Written and cleared with `proc` at every site that touches it, so `proc is None` always implies
    # False here rather than a stale value the reader has to reason is harmless.
    proc_graceful: bool = False
    # Whether the spawn keeps the caller's own `PATH` instead of putting this interpreter's bin dir
    # first (BE-0449). Only the public `bajutsu run` sets it: that run lives in the caller's shell, as
    # it always has. A leased job and `worker --once` leave it False, so both resolve `idb` alike.
    keep_caller_path: bool = False
    # A hard kill asked for while no subprocess was registered (BE-0449): a second Ctrl-C that lands
    # before the spawn. Latched here so registration ends the spawn at once instead of sending the
    # SIGTERM a child may ignore.
    kill_requested: bool = False
    # A child is being spawned and `proc` does not hold it yet, which job control has to wait for.
    spawning: bool = False
    lines: list[str] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)
    bus: LogBus | None = None  # live-log channel; set from state.logbus at creation (BE-0015)
    # Files a remote worker must write into its workspace before running (workspace-relative path ->
    # content): the scenario + config a server-backend run materializes. Empty for local (the files
    # are already on disk). Travels in the job spec; never carries a client-controlled path (BE-0015).
    materials: dict[str, str] = field(default_factory=dict)
    # For a server-backend `record`: (app, ref) the worker persists the authored scenario to after
    # the run (it wrote it to `out_path` in its workspace). None for local / non-record jobs.
    record_save: tuple[str, str] | None = None
    # For a server-backend `run`: download the visual baselines into the workspace before running
    # (the cmd points `--baselines` at a workspace dir). False for local (the real dir is used).
    materialize_baselines: bool = False
    # The working directory the spawned run/build gets, captured when the job is accepted so a rebind
    # between registration and spawn cannot repoint an already-accepted run (BE-0393 unit 2). A
    # dispatcher that resolved a session's binding stamps it in `_register_and_dispatch`;
    # `ServeState._freeze_binding` fills in the deployment's for a caller that resolved none. None
    # only on a worker-rebuilt job, which resolves its own workspace at spawn.
    cwd: Path | None = None
    # Provenance to record into the produced run's manifest.json after it finishes (the bound bundle's
    # filename + zip sha256 + size). None for a normal run. Set for a run off an uploaded bundle (BE-0073).
    provenance: dict[str, str] | None = None
    # The uploaded bundle this job runs off (`Upload.worker_ref`): its identity, and — for a composed
    # triple (BE-0268) — the per-leg shas to fetch. Travels in the job spec so a remote worker, which
    # has no project on disk, rebuilds the tree its config's relative `appPath` resolves against.
    # None for a local-file or Git-sourced config, whose tree the worker resolves for itself.
    bundle: dict[str, Any] | None = None
    # The standalone artifacts this one job resolves against instead of its bound tree (BE-0431).
    # Independent of `bundle`, which stays whatever the binding resolved to. None for a job naming
    # no override, which keeps every path exactly as before.
    overrides: ArtifactOverrides | None = None
    # Per-run key prefix for evidence upload, under the server's --evidence-store base (BE-0110). CI
    # sets it via the /api/run body to pick the cloud lifecycle policy; travels in the job spec so the
    # worker relays it back when requesting presigned PUT URLs. Empty = key directly under the base.
    evidence_prefix: str = ""
    # A `record` job that paused for a human is in an explicit, resumable "awaiting human" state
    # (BE-0179): set when the spawned record emits a handoff request, cleared when the response is
    # written back to its stdin. Surfaced to the UI so the paused job is visible, not a silent block.
    awaiting_human: bool = False
    # Capability tokens the worker running this job must advertise (BE-0166): its platform axis
    # (`platform:ios` / `platform:web`) plus the target's operator-declared `requires` (`ios18`,
    # `ipad`). Travels in the job spec so the hosted router leases it only to a capable worker; empty
    # for a local run (one worker, no routing).
    capabilities: list[str] = field(default_factory=list)
    # The run-history partition this run belongs to, resolved once when the run is enqueued
    # (BE-0404 unit 2): the label derived from the bound config, or the operator's `--label`.
    # Travels in the job spec so a remote worker's `_persist_run` stamps `runs.label` without
    # consulting any registry — a run keeps the label it was enqueued under even if `serve` is
    # rebound before it finishes. None when no config is bound to derive one from.
    label: str | None = None
    # The requesting org's resolved AI provider env (BE-0229): provider/model/effort/language, merged
    # onto the spawn's inherited env by `_spawn_env` so the job uses *this* org's selection without
    # the serve process ever mutating its shared `os.environ` — the tenant-isolation guarantee.
    # Resolved at enqueue on the control plane (from the org's settings) and carried in the job spec,
    # so a remote worker needs no settings of its own. Empty when no provider is selected (the
    # zero-config path, BE-0101, then falls back to the job's inherited env unchanged).
    env_overlay: dict[str, str] = field(default_factory=dict)
    # The requesting org's stored secrets as environment variables (BE-0449): the worker fills it
    # from the secrets its lease relayed, and `_spawn_env` merges it onto the child env. Never part of the job spec the queue stores, and
    # kept out of `repr` so a logged `Job` cannot print a value.
    secret_env: dict[str, str] = field(default_factory=dict, repr=False)
    # What the run's device tools need to reach devices a `leased` worker borrowed (BE-0511).
    lease_env: dict[str, str] = field(default_factory=dict, repr=False)
    # Whether a worker supervises this run and relays the step hashes it prints to the control plane
    # (BE-0581). `_spawn_env` then asks the child to print them, and `_take_line` lets them through.
    report_chain: bool = False
    # Worker-side only: the run id the server assigned to this lease attempt, which the spawned
    # `run` takes instead of minting its own. None for a job the server assigns none.
    assigned_run_id: str | None = None
    # The `run-set` group this job belongs to and what a worker may share between its jobs (BE-0484);
    # both None for a job any other route registers. The jobs table stores them, not the spec; a slot
    # worker reads them from the lease, and its batch provider shares uploads under them.
    group_id: str | None = None
    compat_key: str | None = None
    # A cloud-batch run request (BE-0336): when set, this job runs one scenario on a batch device
    # cloud (its `provider` names the concrete backend) instead of spawning `cmd` locally. `run_job`
    # branches on it; None is the ordinary local/worker run. The verdict still comes from the run's
    # own manifest, so the batch path stays off the `run`/CI verdict path.
    batch: BatchRequest | None = None
    # A `run-set` job's run intent (BE-0484): the worker that leases it turns it into a `cmd` or a
    # `batch` of its own, so the job names no provider. None for every other job.
    intent: RunIntent | None = None
    # The sha256 of the application a cloud-batch job's `appPath` names, stored as a binary artifact
    # for a job whose files travel as materials with no uploaded bundle (BE-0448): the lease signs a
    # GET for it, and the worker places it at that `appPath` in the job's workspace. None when the
    # bundle, or the config's own directory, already holds the binary.
    batch_app: str | None = None
    # Worker-side only, never serialized. Where a leased cloud-batch job stores its scheduled run's
    # ARN, over the server's lease-owner-checked route (BE-0448); None runs without one (`--once`).
    batch_checkpoint: BatchCheckpoint | None = None
    # Worker-side only: set once the job's lease is lost, so a cloud-batch poll leaves its run to the
    # worker that holds the job now instead of waiting it out (BE-0448).
    lease_lost: threading.Event | None = None
    # Worker-side only: the directory a cloud-batch job packages when its group's jobs stage their
    # files together (BE-0484); None packages the job's own directory.
    batch_dir: Path | None = None
    # Worker-side only: the device-cloud worker's `worker.yaml`, which a cloud-batch job's scenario
    # must fit before anything is submitted (BE-0450's check, run on the worker by BE-0448). None
    # submits unchecked, as a worker started without `--worker-config` runs no cloud job anyway.
    worker_capability: WorkerCapability | None = None
    # Why a job failed before producing a verdict of its own (a cloud-batch submission that failed),
    # posted as the result's `error` so the jobs row names the cause rather than "unknown".
    error: str | None = None

    @property
    def kind(self) -> JobKind | None:
        """What this job does: ``run-set`` for a cloud-batch request or a run intent, else the
        subcommand its command line spawns, or None for a command that is none of the job kinds.

        Derived rather than stored (BE-0449): every dispatcher already fixes the kind in `cmd`, `intent`, or
        `batch`, so a stored field would be a second copy each dispatcher, the job spec, and the
        worker's rebuilt `Job` would all have to keep in step.
        """
        if self.batch is not None or self.intent is not None:
            return "run-set"
        return cmd_kind(self.cmd)

    def view(self, *, include_lines: bool = True) -> dict[str, Any]:
        """The job's state for the UI. `include_lines=False` omits the log buffer — used for the
        terminal-status payload stored on the LogBus, where the lines already live in the log
        stream and would needlessly duplicate the whole log (BE-0015 W2)."""
        with self.lock:
            v: dict[str, Any] = {
                "id": self.id,
                "status": self.status,
                "exitCode": self.exit_code,
                "runId": self.run_id,
                "outPath": self.out_path,
                "cancelled": self.cancelled,
                "ok": (self.exit_code == 0 and not self.cancelled)
                if self.status == "done"
                else None,
                "awaitingHuman": self.awaiting_human,
            }
            if self.error is not None:
                v["error"] = self.error
            if include_lines:
                v["lines"] = list(self.lines)
            return v
