"""Serialize a job for the queue, and run it on the worker (BE-0015 / BE-0106).

`run_job` (the boot → build → run → stream body) is unchanged between local and server hosting.
The only difference is *where* it runs: locally on a thread, on the server on a remote worker that
leased the job over HTTP. `job_spec` captures the JSON-serializable fields a worker needs to
reconstruct the job; `execute_job_spec` is the worker entrypoint that rebuilds it and runs it.

The worker holds no cloud credentials (BE-0160): its object I/O — downloading baselines before the
run, uploading the run tree after, persisting a `record` job's authored scenario — is brokered by
the control plane's presigned URLs through the injected `WorkerIO` seam. The `bajutsu worker` HTTP
loop supplies the real (presigned-URL-backed) implementation; the gate injects a fake.
"""

from __future__ import annotations

import logging
import math
import subprocess
import sys
import threading
from contextlib import nullcontext
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, cast

from bajutsu.common.backend_cli import simctl as _simctl
from bajutsu.common.capability.command_policy import (
    CONFIG_SOURCES,
    OPERATOR,
    CommandExecution,
    ConfigSource,
)
from bajutsu.common.capability.route_tokens import WORKER_ENVIRONMENT_KEY
from bajutsu.common.capability.worker_capability import BATCH_PROVIDERS, LEASED
from bajutsu.common.config.schema import DEFAULT_BUILD_TIMEOUT_SECONDS
from bajutsu.common.run_identity.executor import Executor
from bajutsu.common.run_meta.files import DEFAULT_RUNS_DIR
from bajutsu.run import INTERNAL_MODULE as _INTERNAL_RUN_MODULE
from bajutsu.serve import oplog
from bajutsu.serve._cli_flags import Command, value_options
from bajutsu.serve.commands import run_command
from bajutsu.serve.jobs import _kill, _pgid_of, _still_running, cancel_job, run_job
from bajutsu.serve.logbus import InMemoryLogBus, LogBus
from bajutsu.serve.orgs import DEFAULT_ORG as _DEFAULT_ORG
from bajutsu.serve.run_assignment import ASSIGNED_RUN_ID_KEY
from bajutsu.serve.state import Job, ServeState

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from bajutsu.common.capability.worker_capability import WorkerCapability

    # Only the type annotations reference it; the runtime rebuild imports it lazily so serializing a
    # normal job never pulls the batch seam (and its optional deps) into the common worker path.
    from bajutsu.serve.batch_provider import BatchCheckpoint, BatchRequest


class WorkerIO(Protocol):
    """The worker's object I/O, brokered by the control plane's presigned URLs (BE-0160).

    The worker holds no cloud credentials — only an HTTP client — so each method reads/writes object
    storage over plain HTTP against a URL the control plane signed. Injectable so the gate drives a
    fake without a network or a cloud SDK.
    """

    def download_baselines(self, work: Path) -> None:
        """Download the run's visual baselines into ``work/baselines`` before the run."""

    def upload_run(self, work: Path, run_id: str) -> None:
        """Upload ``work/runs/<run_id>/**`` to the control plane's artifact store."""

    def save_scenario(self, work: Path, out_path: str, app: str, ref: str) -> None:
        """Persist a `record` job's authored scenario at *out_path* to storage as ``(app, ref)``."""


class CancelRelay:
    """Hands a cancel to the job a run thread is running (BE-0449).

    The run builds its `Job` inside `execute_job_spec`, so a cancel can arrive before the job exists,
    after, or while it is being bound. The lock orders the two: whichever comes second delivers the
    cancel, and it is delivered once, since a leased worker's heartbeat repeats the flag on every
    beat, a one-shot caller may be signalled twice, and a second graceful stop would restart the
    run's grace window.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._job: Job | None = None
        self._requested = False
        self._kill_requested = False

    @property
    def requested(self) -> bool:
        """Whether a cancel has been asked for, delivered or not."""
        with self._lock:
            return self._requested

    def bind(self, job: Job) -> None:
        """Attach the job a cancel is for, delivering one that was asked for before it existed."""
        with self._lock:
            self._job = job
            pending = self._requested
            hard = self._kill_requested
        if hard:
            with job.lock:
                job.kill_requested = True
        if pending:
            cancel_job(job)

    def request(self) -> None:
        """Cancel the bound job, or the job once it is bound; a repeated request does nothing."""
        with self._lock:
            if self._requested:
                return
            self._requested = True
            job = self._job
        if job is not None:
            cancel_job(job)

    def pgid(self) -> int | None:
        """The process group of the bound job's live child, or None when there is none yet."""
        with self._lock:
            job = self._job
        proc = job.proc if job is not None else None
        return None if proc is None else _pgid_of(proc)

    def spawning(self) -> bool:
        """Whether the bound job has spawned a child it has not registered yet."""
        with self._lock:
            job = self._job
        return job is not None and job.spawning

    def kill(self) -> None:
        """End the bound job's live child and its group at once, past any grace window.

        With no child registered yet the request is latched (`Job.kill_requested`), and the
        registration consumes it by killing the child it would otherwise ask to stop.
        """
        with self._lock:
            job = self._job
            if job is None:
                self._kill_requested = True
                return
        with job.lock:
            proc = job.proc
            # A finished build phase leaves its exited process here until the run is spawned.
            if proc is None or not _still_running(proc):
                job.kill_requested = True
                proc = None
        if proc is not None:
            _kill(proc)


def spec_executor(spec: dict[str, Any]) -> dict[str, str] | None:
    """The executor block a job spec carries, or None when absent or malformed (an older control plane)."""
    parsed = Executor.parse(spec.get("executor"))
    return parsed.to_dict() if parsed is not None else None


def job_spec(job: Job) -> dict[str, Any]:
    """The JSON-serializable description a worker needs to reconstruct and run *job*.

    Only the fields `run_job` reads from the job travel; live objects (the lock, the live Popen,
    the LogBus) are reconstructed worker-side, never serialized."""
    return {
        "job_id": job.id,
        "cmd": list(job.cmd),
        "udids": list(job.udids),
        "app_path": job.app_path,
        # A worker that predates BE-0492 has no command policy and runs whatever `build` holds, so
        # only the operator's own build goes there; any other source's travels under a key that
        # only a worker applying the policy reads (`_spec_build`).
        "build": job.build if job.config_source == OPERATOR else None,
        "governed_build": None if job.config_source == OPERATOR else job.build,
        # A pre-BE-0492 worker builds a run-set job's argv from its intent with no label, and withholds
        # the runner build only on this flag, so it keeps travelling for an untrusted source.
        "withhold_runner_build": job.config_source != OPERATOR,
        "build_timeout": job.build_timeout,
        "rebuild": job.rebuild,
        "build_platform": job.build_platform,
        # Where the config came from (BE-0492), so the worker applies its own command policy.
        "config_source": job.config_source,
        # Where the scenario came from, when not from there (BE-0501). Stamped onto the argv by the
        # worker, so a worker that predates it ignores it; such a worker loads no scenario `hooks`.
        "scenario_source": job.scenario_source,
        "materials": dict(job.materials),
        # record: where in the workspace the authored file lands + (app, ref) to persist it as.
        "out_path": job.out_path,
        "record_save": list(job.record_save) if job.record_save else None,
        # run: download visual baselines into the workspace before running.
        "materialize_baselines": job.materialize_baselines,
        # run: the spawned run answers a cancel cooperatively (BE-0370), so the worker registers its
        # spawn the same way the control plane does and passes the grace window down to it.
        "graceful_cancel": job.graceful_cancel,
        # The uploaded bundle this run needs on disk (`Upload.worker_ref`). The lease signs a GET
        # per stored object it names, and the worker rebuilds the tree and runs from its root — the
        # only way an uploaded `appPath` binary reaches a worker. None for a local/Git config.
        "bundle": dict(job.bundle) if job.bundle is not None else None,
        # The run's org, so the worker reads/writes this org's object-store prefix (BE-0015).
        "org": job.org,
        # Who started the run, so the worker can attribute the recorded run to the user (BE-0015).
        "actor": job.actor,
        # The executor the control plane resolved from the caller (BE-0576); the worker stamps it on
        # the manifest it writes, and the control plane records the row from the spec, not the result.
        "executor": job.executor,
        # Per-run evidence-upload prefix (BE-0110): the worker relays it when requesting presigned
        # PUT URLs, so the run's evidence lands under the lifecycle path CI chose.
        "evidence_prefix": job.evidence_prefix,
        # The run-history label (BE-0404 unit 2), resolved on the control plane at enqueue. The
        # worker's `_persist_run` stamps `runs.label` from this — the worker holds no bound config
        # to derive one of its own.
        "label": job.label,
        # The requesting org's AI provider env overlay (BE-0229), resolved on the control plane from
        # that org's saved selection. The worker merges it onto the spawn env, so the run uses the
        # org's provider/model/effort without the worker holding any provider settings of its own.
        "env_overlay": dict(job.env_overlay),
        # The cloud-batch request (BE-0336 Unit 5), so a batch job dispatched through the DB queue is
        # reconstructed as a batch run on the worker instead of degrading to a local subprocess. Its
        # paths are relative to the job's bundle directory and its app is a logical reference, so
        # the spec names nothing on the server's host (BE-0448). None for a normal job.
        "batch": _batch_spec(job.batch),
        # A `run-set` job's run intent (BE-0484), which `resolve_run_intent` turns into this worker's
        # own `cmd` or `batch` once leased. None for every other job.
        "intent": asdict(job.intent) if job.intent is not None else None,
        # The stored application a batch job's worker places at its `appPath` (BE-0448): the lease
        # signs a GET for this sha, since a job shipping materials has no other copy of the binary.
        "batch_app": job.batch_app,
        # The per-job artifact overrides (BE-0431): the worker places each named artifact into this
        # job's own workspace before running. None for a job naming none.
        "overrides": job.overrides.to_spec() if job.overrides is not None else None,
        # What the run's manifest records it executed (a bound bundle's identity, BE-0073; each
        # override's sha, BE-0431). The run executes here, so this is where `run_job` stamps it.
        "provenance": dict(job.provenance) if job.provenance is not None else None,
        # The config's directory on the server's disk, for a job that names its files by path rather
        # than shipping them (a local start's run, BE-0449): its build and relative `appPath` resolve
        # from there, as they do in the server's own process. None for a job that ships its files.
        "cwd": str(job.cwd) if job.cwd is not None and _names_host_paths(job) else None,
    }


def _names_host_paths(job: Job) -> bool:
    """Whether *job* runs off files on the server's disk, shipping none of its own to the worker."""
    return not job.materials and job.bundle is None and job.overrides is None


def _spec_cwd(spec: dict[str, Any]) -> Path | None:
    """The directory a leased job's build and run start in, when its spec names one.

    Honoured only for a spec that ships no files (`_names_host_paths`), so the workspace a worker
    builds for shipped files is never swapped for another directory. Such a job names its config,
    scenario, and runs directory by their paths on the server's machine, so a worker that lacks
    the directory cannot run it at all.

    Raises:
        ValueError: the spec names an absolute directory this machine does not have.
    """
    raw = spec.get("cwd")
    if not isinstance(raw, str) or not raw:
        return None
    if spec.get("materials") or spec.get("bundle") is not None or spec.get("overrides") is not None:
        return None
    path = Path(raw)
    if not path.is_absolute():
        return None
    if not path.is_dir():
        raise ValueError(
            f"this job runs off files on the server's machine ({raw} is not here); "
            "it needs a worker on the server's machine"
        )
    return path


def _batch_spec(batch: BatchRequest | None) -> dict[str, Any] | None:
    """The JSON form of a cloud-batch request so the worker rebuilds `Job.batch` (BE-0336 Unit 5)."""
    if batch is None:
        return None
    return {
        "provider": batch.provider,
        "scenario": batch.scenario,
        "target": batch.target,
        "config": batch.config,
        "platform": batch.platform,
        "app_path": batch.app_path,
    }


_INTENT_FIELDS = ("scenario", "target", "config", "platform", "app_path")


def intent_problem(spec: dict[str, Any]) -> str | None:
    """Why *spec*'s run intent cannot be resolved, or None when it carries a whole one or none."""
    intent = spec.get("intent")
    if intent is None:
        return None
    if not isinstance(intent, dict):
        return "the spec's `intent` must be an object"
    # A browser installs nothing, so a web intent names no application (BE-0484).
    optional = {"app_path"} if intent.get("platform") == "web" else set()
    if bad := [
        k
        for k in _INTENT_FIELDS
        if not (isinstance(intent.get(k), str) and (intent[k] or k in optional))
    ]:
        return f"the spec's `intent` must name {', '.join(bad)} as non-empty strings"
    return None


def resolve_run_intent(spec: dict[str, Any], environment: str) -> dict[str, Any]:
    """*spec* with its run intent turned into the form a worker in *environment* runs (BE-0484).

    A batch provider's worker submits the intent as its own provider's batch. Any other worker runs
    it as `bajutsu run`, the command a plain run job carries; an `appium` worker's grid reaches that
    run through `--worker-config`, as for a plain run (BE-0452). A spec with no intent is returned
    unchanged, and so is one `intent_problem` refuses, which `environment_refusal` then turns away.
    """
    intent = spec.get("intent")
    if not isinstance(intent, dict) or intent_problem(spec) is not None:
        return spec
    # The intent named no placement, so the run's provenance says where it ran.
    provenance = {**(spec.get("provenance") or {}), WORKER_ENVIRONMENT_KEY: environment}
    spec = {**spec, "provenance": provenance}
    if environment in BATCH_PROVIDERS:
        batch = {"provider": environment, **{k: intent[k] for k in _INTENT_FIELDS}}
        # A cloud-batch job fetched no baselines before the intent either.
        return {**spec, "batch": batch, "materialize_baselines": False}
    cmd = run_command(
        intent["scenario"],
        intent["target"],
        config=intent["config"],
        baselines="baselines" if spec.get("materialize_baselines") else "",
        config_source=str(intent.get("config_source") or ""),
        label=str(spec.get("label") or ""),
    )
    return {**spec, "cmd": cmd, "graceful_cancel": True}


def _batch_from_spec(data: dict[str, Any] | None) -> BatchRequest | None:
    """Rebuild the cloud-batch request from its spec form, or None for a non-batch job (Unit 5)."""
    if not data:
        return None
    from bajutsu.serve.batch_provider import BatchRequest

    return BatchRequest(**data)


def _provenance_from_spec(raw: Any) -> dict[str, str] | None:
    """The spec's provenance block, kept to its all-strings shape, or None when it carries none."""
    if not isinstance(raw, dict):
        return None
    return {str(k): str(v) for k, v in raw.items()} or None


def _materialize(work: Path, materials: dict[str, str]) -> None:
    """Write each ``relpath -> content`` into the workspace before the run. Each path is confined to
    *work* (control-plane-built, but resolved defensively), so the run never writes outside it."""
    base = work.resolve()
    for rel, content in materials.items():
        dest = (work / rel).resolve()
        # Must be a file strictly under the workspace: reject an escaping path and the workspace
        # root itself (rel "" / "." / "scenarios/.."), which would write_text() a directory.
        if base not in dest.parents:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")


def _repository_from_env_or_none() -> Any:
    """The system of record from `BAJUTSU_DATABASE_URL`, or None when the worker has no database
    configured — or no `db` extra installed (a worker may run without it). Lazy + guarded so the
    worker imports cleanly without SQLAlchemy."""
    try:
        from bajutsu.serve.server.db import repository_from_env
    except ImportError:
        return None
    return repository_from_env()


def _spec_argv(spec: dict[str, Any]) -> list[str]:
    """The argv the spec names: empty only for a cloud-batch spec, which spawns nothing (BE-0448).

    Any other spec without a `cmd` still fails loudly here, before a device boots or an app builds.
    """
    if spec.get("batch") is not None:
        return list(spec.get("cmd") or [])
    return list(spec["cmd"])


def _local_interpreter(cmd: list[str]) -> list[str]:
    """Re-point a ``python -m bajutsu …`` argv at *this* process's interpreter.

    The control plane builds the argv with its own ``sys.executable``, an absolute path that means
    nothing on the worker: a container's ``/usr/local/bin/python3.13`` also exists on a Mac worker —
    without bajutsu installed — so the run dies with ``No module named bajutsu`` while the worker
    still reports the job completed. Only the ``-m bajutsu`` form and the internal run module's
    ``-m bajutsu.run.internal`` form (BE-0449) are rewritten; a spec whose argv names some other
    executable keeps it. A ``-m bajutsu run`` that a spec queued before BE-0449 still names becomes
    the internal run module, so the run executes in one process, as it did when it was queued,
    rather than behind the public wrapper and its extra process. Every `cmd` the control plane queues today is built by
    `run_command` / `record_command` / `crawl_command` / `triage_command`, so the guard is purely
    defensive — it does not cover the batch or ``build:`` paths, which carry no argv through `cmd`
    at all (`Job.batch` and `Job.build` are their own fields, spawned elsewhere).
    """
    if cmd[1:4] == ["-m", "bajutsu", "run"]:
        return [sys.executable, "-m", _INTERNAL_RUN_MODULE, *cmd[4:]]
    if cmd[1:2] == ["-m"] and cmd[2:3] in (["bajutsu"], [_INTERNAL_RUN_MODULE]):
        return [sys.executable, *cmd[1:]]
    return cmd


# The commands that read `worker.yaml`: `run` for its capability check and command policy, and
# `record` / `crawl` for the command policy that governs the config's server and builds (BE-0492).
_WORKER_CONFIG_COMMANDS = ("run", "record", "crawl")


# `python -m bajutsu.run.internal`: the words before the options of the argv the spec builders emit.
_INTERNAL_HEAD = 3


def _run_argv_head(cmd: list[str]) -> int | None:
    """How many leading words of *cmd* name a command that reads `worker.yaml`, or None.

    Recognised: ``python -m bajutsu.run.internal``, which the spec builders emit (BE-0449),
    ``python -m bajutsu run``, which a spec queued before that change still names, and
    ``python -m bajutsu record`` / ``crawl``.
    """
    if cmd[1:3] == ["-m", _INTERNAL_RUN_MODULE]:
        return _INTERNAL_HEAD
    if cmd[1:3] == ["-m", "bajutsu"] and cmd[3:4] and cmd[3] in _WORKER_CONFIG_COMMANDS:
        return 4
    return None


def _run_argv_command(cmd: list[str], head: int) -> Command:
    """The command *cmd*'s *head* names."""
    return "run" if head == _INTERNAL_HEAD else cast("Command", cmd[head - 1])


def _without_options(cmd: list[str], head: int, drop: tuple[str, ...]) -> list[str]:
    """The words after *head* without the options in *drop*, each taking a value.

    Another option's value is kept whatever it looks like: a client picks a `--tag` value, and
    dropping one spelled `--config-source=x` would leave `--tag` to swallow the next option and turn
    the client's following value into an option of its own.
    """
    takes_value = value_options(_run_argv_command(cmd, head))
    rest: list[str] = []
    words = iter(cmd[head:])
    for word in words:
        if word in drop:
            next(words, None)
        elif word.partition("=")[0] in drop:
            continue
        else:
            rest.append(word)
            if word in takes_value:
                rest.extend(v for v in (next(words, None),) if v is not None)
    return rest


def _with_worker_config(cmd: list[str], worker_config: Path | None) -> list[str]:
    """Hand a leased ``bajutsu run`` / ``record`` / ``crawl`` the worker's own capability file.

    The worker alone holds `worker.yaml` — the server is not a worker and never sets the flag — so
    the command it spawns must read the same file to apply the same check (BE-0450) and the same
    command policy (BE-0492). Any other command's argv is returned unchanged. A worker started without a file still strips a
    spec-supplied flag from a recognised run argv (`_run_argv_head`), so the run falls back to the
    shipped default rather than the spec's choice.
    """
    head = _run_argv_head(cmd)
    if head is None:
        if "run" not in cmd[:4] and _INTERNAL_RUN_MODULE not in cmd[:3]:
            return cmd
        if worker_config is None:
            return cmd
        # Passing the argv through would run under the shipped default, which offers every driver:
        # a silent widening of what the operator declared, so the job fails instead.
        raise ValueError(f"cannot apply --worker-config to an unrecognised run argv: {cmd[:4]}")
    # A spec that carries its own `--worker-config` must not override the worker's: the file is the
    # worker's declaration, and the last value of a repeated option wins.
    rest = _without_options(cmd, head, ("--worker-config",))
    if worker_config is None:
        return [*cmd[:head], *rest]
    return [*cmd[:head], "--worker-config", str(worker_config.resolve()), *rest]


# The labels a worker stamps itself, dropped from any argv a spec carries.
_SOURCE_FLAGS = ("--config-source", "--scenario-source")


def run_flags(cmd: list[str]) -> list[str] | None:
    """The flags of *cmd* when it is a leased `run` as a worker spawns one, else None."""
    return cmd[_INTERNAL_HEAD:] if _run_argv_head(cmd) == _INTERNAL_HEAD else None


def _without_udid(cmd: list[str]) -> list[str]:
    """*cmd* without a spec-supplied `--udid`, for a worker whose devices a broker lends (BE-0511).

    A device the request named was not borrowed, so the run must not drive it.
    """
    head = _run_argv_head(cmd)
    return cmd if head is None else [*cmd[:head], *_without_options(cmd, head, ("--udid",))]


def _leased_worker(worker_config: Path | None) -> bool:
    """Whether *worker_config* names a `leased` environment (BE-0511)."""
    if worker_config is None:
        return False
    from bajutsu.common.capability.worker_capability import (
        WorkerCapabilityError,
        load_worker_capability,
    )

    try:
        return load_worker_capability(worker_config).environment == LEASED
    except WorkerCapabilityError:
        return False  # the run reads the same file and reports why it cannot


def _with_config_source(
    cmd: list[str], source: ConfigSource, scenario_source: ConfigSource | None = None
) -> list[str]:
    """Stamp the job's config and scenario sources onto a run / record / crawl argv.

    The worker applies its command policy by this label (BE-0492), so it takes the label from the
    spec's own field (`_spec_source`, strict for an unlabelled spec) rather than trusting a
    `--config-source` inside the spec's argv: a spec from a server that predates the label carries
    none there, and the run would otherwise read its config as the operator's.
    """
    head = _run_argv_head(cmd)
    if head is None:
        return cmd
    rest = _without_options(cmd, head, _SOURCE_FLAGS)
    label = [] if source == OPERATOR else ["--config-source", source]
    if scenario_source is not None and _run_argv_command(cmd, head) == "run":
        label += ["--scenario-source", scenario_source]
    return [*cmd[:head], *label, *rest]


def execute_job_spec(
    spec: dict[str, Any],
    *,
    popen: Any = subprocess.Popen,
    simctl: _simctl.RunFn = _simctl.real_run,
    cwd: Path | None = None,
    bus: LogBus | None = None,
    io: WorkerIO | None = None,
    repository: Any = None,
    worker_config: Path | None = None,
    on_job: Callable[[Job], None] | None = None,
    before_upload: Callable[[Job], None] | None = None,
    one_shot: bool = False,
    apply_worker_config: bool = True,
    keep_caller_path: bool = False,
    secret_env: Mapping[str, str] | None = None,
    batch_checkpoint: BatchCheckpoint | None = None,
    lease_lost: threading.Event | None = None,
    batch_dir: Path | None = None,
    prepare: Callable[[Job], bool] | None = None,
) -> Job:
    """Worker entrypoint: rebuild the job from *spec*, run the unchanged `run_job`, then upload its
    run tree through the control plane's presigned URLs.

    Builds a minimal worker-side `ServeState` (its own working dir, real subprocess/simctl) whose
    LogBus is the shared Redis bus, so the streamed log reaches the control plane. Object I/O goes
    through *io* (the `WorkerIO` seam, BE-0160): baselines are downloaded before the run and the run
    tree uploaded after, all over presigned URLs — the worker holds no cloud credentials. With a
    *repository* (the worker's `BAJUTSU_DATABASE_URL`), the finished run is recorded into the system
    of record under its org/actor — the run executes here, not on the control plane, so this is where
    it's recorded (BE-0015). `popen` / `simctl` / `cwd` / `bus` / `io` / `repository` are injectable
    so the run can be driven with a fake subprocess, an in-memory Redis, a fake `WorkerIO`, and an
    in-memory database on the gate. *on_job* receives the rebuilt `Job` before it starts, so the
    worker's heartbeat loop can cancel it when the control plane asks (BE-0449). *before_upload*
    receives the finished `Job` before its outputs are uploaded, so the worker can add files the run
    itself did not write (its ``console.log``) to the uploaded tree. Returns the finished `Job`.

    *one_shot* runs the job for `bajutsu worker --once` and the public `bajutsu run` (BE-0449): the
    child inherits this process's standard streams, and no repository is read from the
    environment, so the run is recorded nowhere but in its own run tree. *apply_worker_config* False
    leaves the argv's own `--worker-config` as the caller typed it, for the public `bajutsu run`,
    whose run reads the file and reports a bad one in the caller's own words. *keep_caller_path*
    spawns the run on the caller's own `PATH`, also for the public `bajutsu run` alone; every other
    job, `worker --once` included, puts this interpreter's bin dir first as a leased job does.
    *secret_env* is the org's stored secrets the lease relayed (BE-0449), laid over the child's
    environment and never written into the spec or the run's argv. *batch_checkpoint* and
    *lease_lost* are a leased cloud-batch job's link to its lease (BE-0448): where its run's ARN is
    stored, and the flag that tells its poll the lease is gone. *batch_dir* is the directory a
    cloud-batch job packages, when it is not *cwd*: its group's staging directory (BE-0484).
    *prepare* runs on the rebuilt job after its files are in place and before it starts, which is
    where a `leased` worker borrows its devices (BE-0511); False means the job must not start, and
    then nothing runs or uploads."""
    # The subprocess runs with cwd=work and writes runs/<id>/ relative to it, so runs_dir must be
    # work/runs — otherwise state.artifacts would be confined to an unrelated process-CWD runs/.
    work = cwd or Path.cwd()
    # Checked first, so a worker on another machine refuses the job before it writes anything.
    job_cwd = _spec_cwd(spec)
    org = str(spec.get("org") or _DEFAULT_ORG)
    # Write the scenario + config the control plane shipped into the workspace, so the run's
    # workspace-relative `--scenario` / `--config` resolve here (the worker has no project on disk).
    _materialize(work, spec.get("materials") or {})
    log_bus = bus if bus is not None else InMemoryLogBus()
    # A public `bajutsu run` keeps the devices its caller typed.
    leased = apply_worker_config and _leased_worker(worker_config)
    # Download the visual baselines into the workspace before the run (the cmd's `--baselines` points
    # at this dir), over the presigned GET URLs the control plane signed — no worker credentials.
    if spec.get("materialize_baselines") and io is not None:
        io.download_baselines(work)
    # A repository (worker BAJUTSU_DATABASE_URL) lets run_job's `_persist_run` record the finished
    # run under its org — the run executes here, so this is the only place it can be recorded.
    # A cloud-batch run's id is minted on the device, so only the control plane, which checks it
    # against other runs, records that run: a row written here first would refuse its own upload.
    batch_leased = spec.get("batch") is not None and not one_shot
    state = ServeState(
        runs_dir=work / DEFAULT_RUNS_DIR,
        cwd=work,
        popen=popen,
        simctl=simctl,
        logbus=log_bus,
        repository=(
            None
            if batch_leased
            else repository
            if repository is not None or one_shot
            else _repository_from_env_or_none()
        ),
    )
    argv = (
        _with_config_source(
            _with_worker_config(_local_interpreter(_spec_argv(spec)), worker_config),
            _spec_source(spec),
            _spec_scenario_source(spec),
        )
        if apply_worker_config
        else _local_interpreter(_spec_argv(spec))
    )
    job = Job(
        id=str(spec["job_id"]),  # keep the control plane's id so logs/results line up
        # A local `bajutsu run` (`apply_worker_config=False`) keeps the flags its caller typed,
        # `--config-source` included; a leased job takes the worker's file and the spec's label.
        cmd=_without_udid(argv) if leased else argv,
        udids=[] if leased else list(spec.get("udids") or []),
        app_path=spec.get("app_path"),
        build=_spec_build(spec),
        build_timeout=_spec_build_timeout(spec),
        rebuild=bool(spec.get("rebuild")),
        build_platform=spec.get("build_platform"),
        can_build=_can_build(spec, worker_config),
        config_source=_spec_source(spec),
        command_execution=_command_execution(spec, worker_config),
        out_path=spec.get("out_path"),  # so the terminal-status payload reports it (record jobs)
        # Whether this job's spawn is a cooperatively-cancellable `run` (BE-0370).
        graceful_cancel=bool(spec.get("graceful_cancel")),
        bus=state.logbus,
        # Carry org + actor so the recorded run is attributed correctly (BE-0015).
        org=org,
        actor=spec.get("actor"),
        executor=spec_executor(spec),
        # Carry the label the control plane resolved at enqueue, so `_persist_run` stamps
        # `runs.label` here where the run actually executes (BE-0404 unit 2).
        label=spec.get("label"),
        # The org's AI provider overlay the control plane resolved at enqueue (BE-0229); `run_job`'s
        # `_spawn_env` merges it onto the child env so the run uses the org's selection.
        env_overlay=dict(spec.get("env_overlay") or {}),
        # The cloud-batch request (BE-0336 Unit 5), so a batch job leased from the DB queue runs on the
        # batch seam here rather than degrading to a local subprocess. None for a normal job.
        batch=_batch_from_spec(spec.get("batch")),
        # Set by a slot worker from the job's lease (BE-0484), so the batch provider shares uploads.
        group_id=spec.get("group_id"),
        compat_key=spec.get("compat_key"),
        provenance=_provenance_from_spec(spec.get("provenance")),
        keep_caller_path=keep_caller_path,
        cwd=job_cwd,
        secret_env=dict(secret_env or {}),
        # A worker that relays the log relays the run's step hashes too. A one-shot run
        # inherits the caller's terminal, where a printed hash would be noise and nobody posts it.
        report_chain=not one_shot,
        assigned_run_id=str(spec.get(ASSIGNED_RUN_ID_KEY) or "") or None,
        batch_checkpoint=batch_checkpoint,
        lease_lost=lease_lost,
        batch_dir=batch_dir,
        worker_capability=_batch_worker_capability(spec, worker_config),
    )
    # Bind the job's ids so every operational record on this worker correlates to it (BE-0055);
    # `run_id` is the run's own id, minted by `run_job`, so it binds only once the run has started.
    if leased and (job.cmd != argv or spec.get("udids")):
        log_bus.publish(
            job.id,
            "ignoring the requested device(s): this worker's devices come from its lease broker",
        )
    if on_job is not None:
        on_job(job)
    with oplog.job_context(job_id=job.id, org=org, actor=spec.get("actor")):
        oplog.log_event(_logger, "worker.job.started", "worker started job")
        if prepare is not None and not prepare(job):
            return job
        run_job(state, job, inherit_stdio=one_shot, one_shot=one_shot)
        # Bind run_id for correlation only: the run resolves `${secrets.X}` inside the `bajutsu run`
        # subprocess, so those values aren't in this process to seed a run-scoped redactor here.
        with oplog.run_context(job.run_id) if job.run_id else nullcontext():
            oplog.log_event(_logger, "worker.job.finished", "worker finished job")
            if before_upload is not None:
                before_upload(job)
            if io is not None:
                _upload_outputs(work, io, job, spec)
    return job


_logger = logging.getLogger("bajutsu.serve.worker")


def _can_build(spec: dict[str, Any], worker_config: Path | None) -> bool:
    """Whether this worker's `worker.yaml` lets it build the app of the job's platform.

    A job with no build, or a worker started without `--worker-config` (the shipped default builds
    every platform), may build as before.
    """
    platform = spec.get("build_platform")
    if not _spec_build(spec) or not platform or worker_config is None:
        return True
    from bajutsu.common.capability.worker_capability import load_worker_capability

    return load_worker_capability(worker_config).can_build(str(platform))


def _spec_build(spec: dict[str, Any]) -> str | None:
    """The job's `subject.build`, wherever the spec carries it (see `job_spec`)."""
    build = spec.get("build") or spec.get("governed_build")
    return str(build) if build else None


def is_build_timeout(value: object) -> bool:
    """Whether a spec's `build_timeout` is a positive finite number, as the config requires."""
    return isinstance(value, int | float) and not isinstance(value, bool) and 0 < value < math.inf


def _spec_build_timeout(spec: dict[str, Any]) -> float:
    """The job's `subject.buildTimeout`; the default for a server that sends none or a bad one.

    Never unbounded: a value this worker cannot read must not leave a hung build holding it.
    """
    value: Any = spec.get("build_timeout")
    return value if is_build_timeout(value) else DEFAULT_BUILD_TIMEOUT_SECONDS


def _spec_source(spec: dict[str, Any]) -> ConfigSource:
    """The job's config source; a spec that names none, or one this worker does not know, is the
    strictest reading rather than the operator's, so an unlabelled config never gains trust."""
    source = spec.get("config_source")
    if source is None:
        # A spec from a server before BE-0492 carries no label, and its jobs were labelled by the
        # removed `withhold_runner_build` flag alone; only that flag's absence meant trusted.
        return "uploaded" if spec.get("withhold_runner_build") else OPERATOR
    return cast("ConfigSource", source) if source in CONFIG_SOURCES else "uploaded"


def _spec_scenario_source(spec: dict[str, Any]) -> ConfigSource | None:
    """The job's scenario source when it differs from the config's, read as strictly as the latter.

    An unknown label reads as `uploaded`, and so does a missing one on a job whose scenario travels
    apart from the config's own tree: a server that predates the label (BE-0501) shipped it without
    saying who wrote it. An empty label is the server's word that the sources are one.
    """
    source = spec.get("scenario_source")
    if source is None:
        overrides = spec.get("overrides")
        shipped = isinstance(overrides, dict) and overrides.get("scenarios")
        return "uploaded" if shipped or spec.get("materials") else None
    if source == "":
        return None
    return cast("ConfigSource", source) if source in CONFIG_SOURCES else "uploaded"


def _command_execution(spec: dict[str, Any], worker_config: Path | None) -> CommandExecution:
    """This worker's `commandExecution` modes, which decide whether a job's build runs (BE-0492).

    The worker's own file decides, not the server: a mode that does not run builds for the job's
    source leaves a missing binary to fail the job, naming the mode (`jobs._build_app`). Read only
    for a job with a build, as `_can_build` is; any other job keeps the shipped defaults, which no
    path consults.
    """
    if not _spec_build(spec) or worker_config is None:
        return CommandExecution()
    from bajutsu.common.capability.worker_capability import load_worker_capability

    return load_worker_capability(worker_config).command_execution


def _batch_worker_capability(
    spec: dict[str, Any], worker_config: Path | None
) -> WorkerCapability | None:
    """The device-cloud `worker.yaml` a cloud-batch job is checked against (BE-0448), or None.

    Only a batch job under a file naming a device cloud is checked: a local file describes this
    host's drivers, which the device cloud's host does not share.
    """
    if spec.get("batch") is None or worker_config is None:
        return None
    from bajutsu.common.capability.worker_capability import load_worker_capability

    worker = load_worker_capability(worker_config)
    return None if worker.is_local else worker


def _upload_outputs(work: Path, io: WorkerIO, job: Job, spec: dict[str, Any]) -> None:
    """Upload the finished job's outputs through the presigned-URL seam; surface (never swallow) an
    upload failure — a report the control plane can't serve is a failure, not a silent skip.

    A `run` produced a run tree: upload it (scoped to this run id — the worker's CWD is shared across
    jobs). A `record` authored a scenario: persist it to per-project storage.
    """
    try:
        if job.run_id:
            io.upload_run(work, job.run_id)
        save = spec.get("record_save")
        # Validate the queue payload's shape before indexing — a malformed spec must not crash here.
        # A `record` that exits non-zero wrote no scenario by design (an unfinished recording), so
        # saving one would replace the job's own reason with a missing-file upload error.
        if (
            isinstance(save, (list, tuple))
            and len(save) == 2
            and job.out_path
            and job.exit_code == 0
        ):
            io.save_scenario(work, job.out_path, str(save[0]), str(save[1]))
    except Exception:
        oplog.log_event(
            _logger, "artifact.upload.failed", "uploading job outputs failed", level=logging.ERROR
        )
        raise
