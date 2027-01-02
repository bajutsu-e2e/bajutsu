"""Job execution engine: spawning, cancellation, device boot, and app build.

The serve state container (`ServeState`, `Job`, and the value types) lives in `serve/state.py`
(BE-0206); this module holds only the run/cancel lifecycle that mutates a `Job`. The dependency is
one-directional: the functions here read `ServeState` and mutate `Job`, while nothing in the state
half calls back into execution.
"""

from __future__ import annotations

import contextlib
import functools
import json
import logging
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable, Generator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bajutsu.common.agents.ai_config import PROVIDER_MANAGED_ENV
from bajutsu.common.agents.ai_redaction import ai_redactor
from bajutsu.common.backend_cli import simctl as _simctl
from bajutsu.common.cancellation import GRACE_ENV, grace_seconds
from bajutsu.common.capability.command_gate import CommandGate
from bajutsu.common.capability.command_policy import (
    COMMAND_EXECUTIONS_KEY,
    CONFIG_SOURCES,
    SUBJECT_BUILD_FIELD,
    CommandPolicy,
    ConfigSource,
)
from bajutsu.common.capability.secret_scope import JOB_SECRET_NAMES_ENV, job_secret_names_value
from bajutsu.common.devices import os as device_os
from bajutsu.common.devices.runs import coordinates_from_manifest
from bajutsu.common.evidence.redaction import Redactor
from bajutsu.common.evidence.sink import RunArtifactWriter
from bajutsu.common.handoff import REQUEST_LINE_PREFIX as _HANDOFF_REQUEST_PREFIX
from bajutsu.common.report.library import library_summary
from bajutsu.common.report.manifest import (
    history_summary,
    manifest_cancelled,
    stamped_app_versions,
)
from bajutsu.common.run_identity.attestation import attest_in_place
from bajutsu.common.run_identity.executor import (
    ATTESTATION_KEY,
    EXECUTOR_KEY,
    ORIGINAL_EXECUTOR_KEY,
    UPLOADER_KEY,
    Executor,
)
from bajutsu.common.run_identity.step_chain import CHAIN_LINE_PREFIX, REPORT_ENV
from bajutsu.common.run_meta.files import DEFAULT_RUNS_DIR, RunArtifactReader
from bajutsu.run import ASSIGNED_RUN_ID_ENV, PARENT_FD_ENV
from bajutsu.serve.helpers import unsafe_env_name, valid_run_id, warn_unsafe_env_name
from bajutsu.serve.logbus import ARTIFACT_LINE_PREFIX
from bajutsu.serve.orgs import DEFAULT_ORG
from bajutsu.serve.state import Job, ServeState

if TYPE_CHECKING:
    from bajutsu.common.capability.worker_capability import WorkerCapability
    from bajutsu.common.cloud.devicefarm import Interrupt, RunInterrupted
    from bajutsu.common.config import Effective
    from bajutsu.serve.batch_provider import BatchRequest
    from bajutsu.serve.server.db import Repository

logger = logging.getLogger(__name__)

# The run command prints "PASS/FAIL  runs/<id>/manifest.json"; pull <id> from it.
_RUN_ID_RE = re.compile(r"runs/([0-9A-Za-z._-]+)/manifest\.json")


def _spawn_env(job: Job) -> dict[str, str]:
    """The child env for a spawned run/record: the venv bin dir (where the ``idb`` client lives) on
    PATH, plus *job*'s per-org AI provider overlay (BE-0229).

    Inherits the serve process's environment, so an ``ANTHROPIC_API_KEY`` set from the Web UI (which
    the local secret store writes into ``os.environ``, BE-0136) is carried through to the job. On top
    of that, the job's `env_overlay` carries the requesting org's provider/model/effort/language, so
    the spawn uses *that* org's selection without the serve process ever mutating its shared
    ``os.environ`` — the tenant-isolation guarantee. When the overlay names a provider it is
    authoritative, so the Bajutsu-managed provider vars are cleared from the inherited env first and
    then replaced, rather than letting a stale launch-env value leak through; an empty overlay (no
    selection) leaves the inherited env untouched, preserving the zero-config path (BE-0101).

    A store that keeps secrets out of ``os.environ`` (the database store of a local start, BE-0449)
    reaches the child through the job's `secret_env` instead, which the worker fills from its lease.
    The names of those variables go along in `JOB_SECRET_NAMES_ENV`: the inherited environment
    also holds the server's or worker's own settings, so a run whose config came from another
    source reads only the listed names (`secret_scope`).

    A job with `keep_caller_path` (the public `bajutsu run`, BE-0449) skips the bin dir: that run
    lives in the caller's own shell environment, as it always has, so a `launchServer` command or a
    device tool resolves on the caller's `PATH` exactly as before the wrapper existed."""
    e = dict(os.environ)
    # The org's stored secrets go on before the provider overlay, so the overlay stays authoritative
    # for the provider variables it manages (BE-0449).
    e.update(job.secret_env)
    if job.env_overlay:
        for var in PROVIDER_MANAGED_ENV:
            e.pop(var, None)
        e.update(job.env_overlay)
    # Last, so a borrowed device stays reachable whatever the process inherited (BE-0511).
    e.update(job.lease_env)
    # The variables this job's own secrets sit under, which is all a config from a source the
    # worker does not trust with its environment may name (`secret_scope`). Always set, so a value
    # this process inherited never widens a job's scope.
    e[JOB_SECRET_NAMES_ENV] = job_secret_names_value(job.secret_env)
    if job.report_chain:
        e[REPORT_ENV] = "1"
    # Only this job's own assignment: an inherited one belongs to some other run.
    e.pop(ASSIGNED_RUN_ID_ENV, None)
    if job.assigned_run_id:
        e[ASSIGNED_RUN_ID_ENV] = job.assigned_run_id
    if not job.keep_caller_path:
        bindir = str(Path(sys.executable).parent)
        e["PATH"] = bindir + os.pathsep + e.get("PATH", "")
    if job.graceful_cancel:
        # Tell the spawned run how long it has to close itself out, so the deadline its own SIGTERM
        # handler enforces is bound to *this* grace window (BE-0370). An independently chosen constant
        # could be the shorter of the two and kill the run before `_assemble_report` wrote a manifest,
        # reproducing the silent gap for every ordinary cancel — `serve`'s longer window could never
        # rescue a run that already killed itself.
        e[GRACE_ENV] = f"{grace_seconds():g}"
    return e


def job_secret_env(state: ServeState, org: str) -> dict[str, str]:
    """The environment variables *org*'s stored secrets give a job (BE-0449).

    Each secret lands under the variable a spawned job reads it from (`env_var_for_secret`): the
    AI key under the bound config's ``ai.keyEnv``, the Claude Code token under its CLI variable, a
    scenario secret under its own name, so ``${secrets.X}`` resolves. The Git credential is left
    out: the server's own config fetch is its only reader, and a job never fetches.

    One of the two callers of `SecretStore.values_for_job`, both here, on the job-execution path
    and never on a response path an HTTP reader sees (BE-0136). A worker's lease reads it
    (`lease_secret_env`), and `ai_input_redactor` masks with it.
    """
    from bajutsu.serve.operations.config import GIT_CONFIG_TOKEN_SECRET

    values = state.for_org(org).secrets.values_for_job()
    env = {
        state.env_var_for_secret(name): value
        for name, value in values.items()
        if name != GIT_CONFIG_TOKEN_SECRET
    }
    # The names were screened when each secret was set; a row written before a name joined the
    # deny list still must not reach a job's environment.
    for var in env:
        if unsafe_env_name(var):
            warn_unsafe_env_name(var, f"a stored secret of org {org!r}")
    return {var: value for var, value in env.items() if not unsafe_env_name(var)}


def lease_secret_env(state: ServeState, org: str) -> dict[str, str]:
    """The environment a leased job of *org* gets from that org's stored secrets (BE-0449).

    The lease response carries it to the worker that just leased the job, which lays it over the
    job's child environment. It is read at lease time and never stored: the job spec in the queue
    holds none of it, so the database row and every other response stay free of the values. A
    store failure propagates, so the lease can fail the job rather than run it without them.
    """
    return job_secret_env(state, org)


def ai_input_redactor(state: ServeState, org: str, eff: Effective) -> Redactor:
    """The redactor for an agent that runs in the server process (BE-0047), for *org*'s target.

    A stored secret may not be in this process's environment (BE-0449), so the org's secrets are
    overlaid the way a spawned `record` job receives them. The caller gets a redactor and never the
    values, which keeps the plaintext read in this module. A store failure propagates, so the
    request fails rather than reach the model unmasked.
    """
    return ai_redactor(eff, {**os.environ, **job_secret_env(state, org)})


def stored_git_credential(state: ServeState, org: str) -> str | None:
    """*org*'s stored Git credential for the server's own private-repository fetch, or None.

    The other caller of `SecretStore.values_for_job` (BE-0449). A store that keeps secrets out of
    the process environment (the database of a local start) otherwise leaves the credential a user
    set in the UI unread by the fetch, which reads only the environment. The value goes to the Git
    transport alone and never into a response. A store that fails reads as no stored credential, so
    the fetch still tries the environment and the configured GitHub App.
    """
    from bajutsu.serve.operations.config import GIT_CONFIG_TOKEN_SECRET

    try:
        values = state.for_org(org).secrets.values_for_job()
    # Any failure of the store, whatever its backend raises, must leave the fetch on its other
    # credentials rather than fail the bind outright.
    except Exception:  # noqa: BLE001  # any store backend failure leaves the fetch on its other credentials
        logger.warning("could not read the stored Git credential of org %s", org, exc_info=True)
        return None
    return values.get(GIT_CONFIG_TOKEN_SECRET) or None


def _log(job: Job, line: str) -> None:
    with job.lock:
        job.lines.append(line)
    if job.bus is not None:  # publish outside job.lock; the bus has its own lock
        job.bus.publish(job.id, line)


def _terminate(proc: Any) -> None:
    """Best-effort stop of a live subprocess AND its children; ignore an already-exited / fake proc.

    A record job spawns its own children (the authoring agent shells out to `claude -p`), so
    terminating only the top process orphans them. The job is launched in its own session
    (`start_new_session`), so signal the whole process group; fall back to terminating just the
    process (a fake proc in tests, or a platform without process groups)."""
    with contextlib.suppress(OSError, ProcessLookupError, AttributeError):
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        return
    with contextlib.suppress(OSError, ProcessLookupError, AttributeError):
        proc.terminate()


def _pgid_of(proc: Any) -> int | None:
    """The process group of a live spawned job, or None when it can't be read (a proc double).

    Read while the leader is still alive: once it has exited and been reaped its pid — which is also
    its pgid, since every job is spawned with `start_new_session` — can be reused, so the post-exit
    sweep below must never re-derive the group it is about to signal.
    """
    try:
        return os.getpgid(proc.pid)
    except (OSError, AttributeError):
        return None


def _sweep_group(pgid: int | None) -> None:
    """Reap whatever is left of a cooperatively-cancelled run's process group (BE-0370).

    The leader has exited — cleanly, or via the grace-period escalation — so its own end-of-scenario
    teardown has already had its chance to stop the backend driver it was actuating through. A driver
    child that outlived it would otherwise be left orphaned on the serve host, which is why the
    leader-only signal is still followed by the group-wide sweep it replaced. Best-effort: an already
    empty group is the normal case.
    """
    if pgid is None:
        return
    with contextlib.suppress(OSError, ProcessLookupError):
        os.killpg(pgid, signal.SIGTERM)


def _still_running(proc: Any) -> bool:
    """Whether *proc* has yet to exit; True for a proc double that cannot answer (never assume gone)."""
    poll = getattr(proc, "poll", None)
    return poll is None or poll() is None


def _kill(proc: Any) -> None:
    """SIGKILL a process and its group; never raises, and ignores an already-exited / fake proc.

    The unconditional end of the cancel escalation below. `_terminate`'s SIGTERM is what a driver
    child answers; only SIGKILL is what nothing can absorb.
    """
    with contextlib.suppress(OSError, ProcessLookupError, AttributeError):
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        return
    with contextlib.suppress(OSError, ProcessLookupError, AttributeError):
        proc.kill()


# How long the escalation gives a job's process group to unwind on the group-wide SIGTERM before it
# resorts to SIGKILL — the same window, for the same reason, that the XCUITest runner's own teardown
# gives its group (`_terminate_process_group` in `platform_lifecycle/environments/xcuitest.py`): a
# child of `xcodebuild` can ignore a SIGTERM and keep holding the device.
_ESCALATION_UNWIND_SECONDS = 5.0


def _escalate(proc: Any) -> None:
    """End a cooperatively-cancelled run that outlived its grace window, and say so (BE-0370).

    A group-wide SIGTERM alone can no longer be relied on to end the leader: a cancelled `bajutsu
    run` has a SIGTERM handler installed and absorbs a second signal rather than dying on it, so that
    an operator who clicks Cancel twice does not lose the manifest — and a run whose main thread is
    wedged past executing Python never runs that handler at all, which leaves it answering neither
    signal. So the escalation ends on SIGKILL, the one signal nothing can absorb, and the grace window
    stays the whole of the delay this item adds to a cancel.

    The group-wide SIGTERM still comes first, and the group still gets a brief window to unwind on it:
    the leader never reached its own end-of-scenario teardown, so the backend driver children it would
    have stopped are still live, and a driver killed outright can leave a Simulator wedged for the
    next run.
    """
    if not _still_running(proc):
        return
    logger.warning(
        "a cancelled run did not finish within its %gs grace window; ending it",
        grace_seconds(),
    )
    _terminate(proc)
    with contextlib.suppress(subprocess.TimeoutExpired, OSError, ValueError):
        proc.wait(timeout=_ESCALATION_UNWIND_SECONDS)
    if not _still_running(proc):
        return
    logger.warning(
        "the cancelled run's process group ignored SIGTERM for %gs; sending SIGKILL",
        _ESCALATION_UNWIND_SECONDS,
    )
    _kill(proc)
    # `kill` only queues the signal, so the exit has to be waited for like the SIGTERM above it —
    # concluding anything from an immediate `poll()` would report a fault on every escalation that
    # worked. A process that really does outlive SIGKILL is stuck in the kernel (an uninterruptible
    # wait on a wedged device), which leaves `_run_job` blocked in `proc.wait()` and the job "running"
    # with no way for the Web UI to end it. Nothing here can fix that, so what was observed is stated
    # rather than the conclusion drawn: without this line the only trace is a job that never finishes.
    with contextlib.suppress(subprocess.TimeoutExpired, OSError, ValueError):
        proc.wait(timeout=_ESCALATION_UNWIND_SECONDS)
    if _still_running(proc):
        logger.warning(
            "the cancelled run has not exited %gs after SIGKILL; if its job never finishes, its "
            "process is stuck in the kernel and serve cannot end it",
            _ESCALATION_UNWIND_SECONDS,
        )


def _request_graceful_stop(proc: Any) -> None:
    """Ask a `run` job's process to close the run out itself, escalating past a grace window (BE-0370).

    Signals the leading process alone, not its group: for a `run` job the group also holds the backend
    driver the in-flight scenario is actuating through — a Playwright-launched browser, an
    `xcodebuild test` process — so a group-wide kill would tear that driver out from under the scenario
    and crash it before the next safe boundary, exactly the abrupt failure this path removes. The
    driver keeps running until the runner, noticing the request at its next boundary, tears it down
    through its own ordinary end-of-scenario teardown.

    The bound runs on its own timer rather than here, because `POST /api/jobs/{job_id}/cancel` calls
    `cancel_job` synchronously and the window has to exceed the longest single driver call (tens of
    seconds): holding the response open for it would leave the Cancel button unacknowledged long
    enough that an operator clicks it again. Past the deadline `_escalate` ends the run
    unconditionally, so a cancel is delayed by at most one grace period.
    """
    try:
        proc.send_signal(signal.SIGTERM)
    except (OSError, AttributeError, ValueError):
        # The leader could not be reached at all (already gone, or a proc double with no signal
        # channel), so there is nobody to answer the grace window: fall back to today's kill rather
        # than wait one out.
        _terminate(proc)
        return
    timer = threading.Timer(grace_seconds(), _escalate, args=(proc,))
    timer.daemon = True  # a serve shutdown must not block on a window nobody is waiting for
    timer.start()


@contextlib.contextmanager
def _spawn_announced(job: Job) -> Generator[None]:
    """Mark *job*'s child as on its way while `popen` runs; `_register_proc` takes the mark off.

    A Ctrl-Z landing between the two would otherwise stop the caller and leave the child running.
    """
    with job.lock:
        job.spawning = True
    try:
        yield
    except BaseException:
        with job.lock:
            job.spawning = False
        raise


def _register_proc(job: Job, proc: Any, *, graceful: bool = False) -> bool:
    """Attach *proc* as the job's live subprocess so a cancel request can reach it.  If a cancel
    already arrived, stop *proc* at once and return False so the caller stops before streaming; a
    latched `kill_requested` makes that stop a SIGKILL rather than a SIGTERM.

    `graceful` records that *proc* answers a cancel cooperatively (BE-0370), so `cancel_job` can tell
    a `run` job's spawned run from its own build phase, which keeps today's kill.
    """
    with job.lock:
        # A latched hard kill stands on its own: the cancel that normally precedes it runs on another
        # helper thread and may not have landed yet.
        hard = job.kill_requested
        kill = job.cancelled or hard
        # Registered even when it is about to be stopped, so a hard kill asked for while the caller
        # waits for it to exit still reaches it.
        job.proc = proc
        job.proc_graceful = graceful and not kill
        job.spawning = False
    if kill:
        if hard:
            _kill(proc)
        else:
            _terminate(proc)
    return not kill


def close_cancelled(state: ServeState, job_ids: list[str]) -> None:
    """End the live view of jobs the server cancelled while queued.

    No worker will ever post a result for them, so the server writes the terminal view itself, or
    each job would read as running forever. Its own `Job`, when this process holds one, is marked
    cancelled too.
    """
    from bajutsu.serve.server.db import cancelled_job_result

    for job_id in job_ids:
        if (job := state.jobs.get(job_id)) is not None:
            cancel_job(job)
        state.logbus.close(job_id, json.dumps(cancelled_job_result(job_id)))


def cancel_job(job: Job) -> bool:
    """Request cancellation of a running job: flag it and stop its current subprocess (the
    streamed output then ends and run_job marks the job done).  Returns False if already
    finished.

    A `run` job's spawned run is asked to stop cooperatively so it still writes its manifest, report,
    and history row (BE-0370); every other live subprocess — a `record` / `crawl` / triage spawn, and
    a `run` job's own build phase — is terminated outright, as it is today.
    """
    with job.lock:
        if job.status == "done":
            return False
        job.cancelled = True
        proc = job.proc
        graceful = job.proc_graceful
        noted = not job.lines or job.lines[-1] != "cancelled"
        if noted:
            job.lines.append("cancelled")
    if noted and job.bus is not None:
        job.bus.publish(job.id, "cancelled")
    if proc is not None:
        if graceful:
            _request_graceful_stop(proc)
        else:
            _terminate(proc)
    return True


def send_response(job: Job, line: str) -> bool:
    """Write a human-handoff response line to the job's stdin, resuming a paused `record` (BE-0179).

    Clears the awaiting-human state and returns False if the job has no live stdin (already
    finished, or not a handoff-capable spawn) so the caller can report the resume never landed.
    """
    with job.lock:
        proc = job.proc
        job.awaiting_human = False
    stdin = getattr(proc, "stdin", None)
    if stdin is None:
        return False
    try:
        stdin.write(line if line.endswith("\n") else line + "\n")
        stdin.flush()
    except (OSError, ValueError):
        return False
    return True


def _boot_devices(state: ServeState, job: Job) -> bool:
    """Boot the job's devices in parallel (each ``bootstatus -b`` boots its device and waits
    until ready) so multiple cold simulators come up at the same time, then the run drives
    them concurrently.  Returns False and marks the job failed if any device won't boot."""
    if not job.udids:
        return True
    for udid in job.udids:
        _log(job, f"booting {udid}…")
    errors: dict[str, str] = {}
    errlock = threading.Lock()

    def boot(udid: str) -> None:
        try:
            state.simctl(_simctl.bootstatus_cmd(udid), None)
            _log(job, f"booted {udid}")
        except (OSError, subprocess.CalledProcessError, _simctl.DeviceError) as e:
            # `DeviceError` covers the `DeviceTimeout` a wedged host now raises (BE-0363). It is
            # caught here rather than left to escape: this runs on a thread, so an uncaught
            # exception would leave `errors` empty and report the boot as having succeeded — the
            # cause-free failure BE-0363 exists to remove, moved to the `serve` job path.
            with errlock:
                errors[udid] = str(e)

    threads = [threading.Thread(target=boot, args=(u,), daemon=True) for u in job.udids]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if errors:
        for udid, msg in errors.items():
            _log(job, f"boot failed: {udid}: {msg}")
        with job.lock:
            job.exit_code = 1
            job.status = "done"
        return False
    return True


def _job_source(job: Job) -> ConfigSource:
    """*job*'s config source; an unknown label reads as `uploaded`, so it never gains trust."""
    source = job.config_source
    return source if source in CONFIG_SOURCES else "uploaded"


# How long a child's output may stay open once its process has exited, before the job kills the
# child's group and, failing that, stops reading.
_DRAIN_SECONDS = 5.0


def _kill_session(proc: Any) -> None:
    """SIGKILL a spawned job's whole process group, even after its leader has exited.

    The child leads its own session, so its group id is its pid; asking the kernel instead fails on
    macOS once the leader has exited, while a child in the group may still be running.
    """
    pid = getattr(proc, "pid", None)
    if pid is not None:
        # `AttributeError`: native Windows has no `killpg`.
        with contextlib.suppress(OSError, AttributeError):
            os.killpg(pid, signal.SIGKILL)
            return
    _kill(proc)


@contextlib.contextmanager
def _build_deadline(proc: Any, timeout: float, expired: threading.Event) -> Generator[None]:
    """Kill *proc*'s whole group and set *expired* if the block outlasts *timeout* seconds."""

    def _expire() -> None:
        expired.set()
        _kill_session(proc)

    timer = threading.Timer(min(timeout, threading.TIMEOUT_MAX), _expire)
    timer.daemon = True
    timer.start()
    try:
        yield
    finally:
        timer.cancel()


class _PipedOutput:
    """A child's piped output, handed line by line to *take* on a thread of its own.

    Neither the exit code nor a deadline may wait for end of file: a process the child left behind
    holds the pipe open for as long as it lives, and one that left the group (`setsid`) survives
    the group kill too.

    A reader still inside *take* after both drain windows is abandoned, so the job can end while a
    blocked `bus.publish` waits. The line in hand is already recorded (`_take_line` sets the
    transcript and run id before it publishes), but it may miss the closed live stream, and lines
    still queued behind it are dropped, a run id among them.
    """

    def __init__(
        self, job: Job, proc: Any, take: Callable[[str], None], *, subject: str = "job"
    ) -> None:
        self._job = job
        self._proc = proc
        self._take = take
        self._subject = subject
        self._error: Exception | None = None
        self._abandoned = threading.Event()
        self._thread = threading.Thread(target=self._read, daemon=True)
        self._thread.start()

    def _read(self) -> None:
        try:
            for raw in self._proc.stdout or []:
                if self._abandoned.is_set():
                    return
                self._take(raw.rstrip("\n"))
        except (OSError, UnicodeDecodeError) as e:
            _log(
                self._job,
                f"reading the {self._subject}'s output failed ({e}) — stopping the process",
            )
            _terminate(self._proc)
        except Exception as e:  # noqa: BLE001  # raised again by `finish`, on the job's thread
            self._error = e
            _terminate(self._proc)

    def finish(self) -> None:
        """Wait briefly for the rest of the output, then stop whatever still holds it open.

        Raises:
            Exception: Whatever *take* raised while a line was handed to it.
        """
        self._thread.join(_DRAIN_SECONDS)
        if self._thread.is_alive():
            _kill_session(self._proc)
            self._thread.join(_DRAIN_SECONDS)
        if self._thread.is_alive():
            self._abandoned.set()
            _log(
                self._job,
                f"stopped reading the {self._subject}'s output: a process it left holds it open",
            )
        if self._error is not None:
            raise self._error


def _build_app(state: ServeState, job: Job) -> bool:
    """Build the app's binary when it is missing, or always when ``job.rebuild`` asks.  Returns
    True if the run may proceed: nothing to build (no ``build`` command, or — without
    ``rebuild`` — no ``app_path`` or a binary that already exists), or the build command
    succeeded.  Returns False (marking the job failed) only when a needed build fails — so the
    run isn't spawned against a missing or stale binary."""
    if not job.build or not (job.app_path or job.rebuild):
        return True
    # `job.cwd` is frozen at registration (BE-0393 unit 2), so this is the accepted job's own
    # directory. The fallback is the worker path, where the job was rebuilt from a spec and resolves
    # against the worker's own deployment binding.
    cwd = job.cwd or state.binding.cwd
    if not job.rebuild and job.app_path and (cwd / job.app_path).exists():
        return True
    if not job.can_build:
        # The worker.yaml of this machine omits the platform: refuse here, before a build that
        # would fail without the toolchain, and name the declaration that decided it.
        _log(
            job,
            f"this worker cannot build {job.build_platform} apps (worker.yaml `build`) "
            "— skipping the run",
        )
        with job.lock:
            job.exit_code = 2
            job.status = "done"
        return False
    policy = CommandPolicy(source=_job_source(job), execution=job.command_execution)
    if policy.action("build") != "host":
        # This worker's command policy does not run the config's build for its source (BE-0492):
        # name the mode rather than start the run against a missing or stale binary.
        _log(job, f"{policy.refusal(SUBJECT_BUILD_FIELD, job.build)} — skipping the run")
        with job.lock:
            job.exit_code = 2
            job.status = "done"
        return False
    if job.rebuild:
        _log(job, f"rebuilding the app: {job.build}")
    else:
        _log(job, f"app binary missing ({job.app_path}) — building: {job.build}")
    expired = threading.Event()
    try:
        with _spawn_announced(job):
            proc = state.popen(
                shlex.split(job.build),
                cwd=str(cwd),
                env=_spawn_env(job),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                start_new_session=True,  # own process group, so a cancel can stop its children too
            )
        output = None
        with _build_deadline(proc, job.build_timeout, expired):
            if _register_proc(job, proc):
                output = _PipedOutput(job, proc, functools.partial(_log, job), subject="build")
            proc.wait()
        if output is None:  # cancelled before the build could be registered
            with job.lock:
                job.exit_code, job.status, job.proc = proc.returncode or 1, "done", None
                job.proc_graceful = False
            return False
        _finish_build_output(job, output, proc, policy, cwd)
        code = proc.returncode
    except OSError as e:
        _log(job, f"build failed: {e}")
        code = 1
    # `expired` covers the wait for the build itself, not for output left open after it exited. A
    # build that exited 0 just as the deadline passed still succeeded.
    if code != 0 and expired.is_set():
        _log(
            job,
            f"build did not finish within {job.build_timeout:g}s and was stopped "
            "(raise subject.buildTimeout if it needs longer) — skipping the run",
        )
        with job.lock:
            job.exit_code = 2
            job.status = "done"
        return False
    if code != 0:
        _log(job, f"build failed (exit {code}) — skipping the run")
        with job.lock:
            job.exit_code = code
            job.status = "done"
        return False
    _log(job, "build ok")
    _record_build(job, policy, cwd, job.build)
    return True


def _finish_build_output(
    job: Job, output: _PipedOutput, proc: Any, policy: CommandPolicy, cwd: Path
) -> None:
    """Drain the build's output; if that raises, end *job* and keep the build's record first."""
    try:
        output.finish()
    except Exception:
        # No run is spawned after this, so nothing later would end the job.
        with job.lock:
            job.exit_code = proc.returncode or 1
            job.status, job.proc, job.proc_graceful = "done", None, False
        if proc.returncode == 0 and job.build:
            _record_build(job, policy, cwd, job.build)
        raise


def _record_build(job: Job, policy: CommandPolicy, cwd: Path, command: str) -> None:
    """Keep the record of a build that exited 0 on *job*."""
    # The spawned run then finds the binary in place and builds nothing, so the build's record
    # travels with the job and joins the run's own in its manifest (BE-0492).
    gate = CommandGate(policy=policy, config_dir=cwd)
    gate.record(SUBJECT_BUILD_FIELD, command, exit_code=0, cwd=cwd)
    job.command_records.extend(gate.records)


def run_job(
    state: ServeState, job: Job, *, inherit_stdio: bool = False, one_shot: bool = False
) -> None:
    """Boot the job's devices (if any), build the app if its binary is missing, then run
    ``job.cmd``, capturing combined output line-by-line and the produced run id. The job's live
    log channel is closed on every exit path, so an ``/events`` subscriber's stream always ends.

    Args:
        state: The serve or worker state the job runs under.
        job: The job to run; its status, exit code, and run id are set in place.
        inherit_stdio: Run ``job.cmd`` on this process's own standard input, output, and error,
            instead of the piped, merged capture a served or leased job uses. The one-shot worker
            and the public `bajutsu run` set it (BE-0449), so the PASS or FAIL line reaches the
            caller's standard output and an interactive `--step` prompt reads the caller's
            terminal. The run id then comes from the run tree the child wrote, since no output is
            read here.
        one_shot: The job comes from the caller's own command line, not a server's lease, so a
            cloud-batch job may upload an `appPath` from anywhere on this host (BE-0448). Kept
            apart from *inherit_stdio*, which governs where output goes and nothing else.
    """
    try:
        _run_job(state, job, inherit_stdio=inherit_stdio, one_shot=one_shot)
    finally:
        _finish_job(state, job)


def _finish_job(state: ServeState, job: Job) -> None:
    """The tail every finished job goes through, however it ended."""
    _record_provenance(state, job)
    _note_cancelled_run(state, job)
    _persist_run(state, job)
    if job.bus is not None:  # the job finished — end the live stream
        # Record the terminal status on the bus so a control-plane replica reading a
        # worker-run job sees the real exit/run id (its own Job stays "running") (BE-0015 W2).
        # Exclude the log buffer — the lines already live in the bus's own stream (or, on the
        # server backend, in the worker's uploaded console.log), so duplicating them into the
        # done payload would needlessly bloat it.
        job.bus.close(job.id, json.dumps(job.view(include_lines=False)))


def fail_unrun_job(state: ServeState, job: Job, reason: str) -> None:
    """End *job*, which nothing will run, with *reason* in its console and a failing exit code.

    The tail every finished job takes still runs, so the job's live stream closes and its
    concurrency slot is released rather than left waiting on a run that never starts.
    """
    _log(job, reason)
    with job.lock:
        job.exit_code = 1
        job.status = "done"
    _finish_job(state, job)


def _record_provenance(state: ServeState, job: Job) -> None:
    """Record an uploaded bundle's provenance into its run's manifest.json (BE-0073). The run
    subprocess owns the manifest; serve, which alone knows the upload's filename + zip sha256, adds
    a `provenance` block afterward so "what did this run execute?" is answerable. The
    record of a build the worker ran before the run joins it too (BE-0492). A no-op for a run with
    neither, or one that produced no run id (a build/boot failure). Best-effort: a failure here is logged, never raised — it must not strand job
    finalization (this runs in run_job's `finally`)."""
    if (job.provenance is None and not job.command_records and job.executor is None) or (
        job.run_id is None or not valid_run_id(job.run_id)
    ):
        return
    # The run wrote into the --runs-dir we passed (serve's store under base_cwd, since the run's cwd
    # is the bundle root); the run id is a single safe segment (checked above), so this can't escape
    # that tree. Resolve to match the absolute --runs-dir the subprocess was given.
    run_dir = (state.base_cwd / state.runs_dir / job.run_id).resolve()
    try:
        # serve holds none of the run's bound secret values — the run happened in a subprocess, or on
        # a remote worker — so the redactor is inert and only the sink's pattern backstop, which
        # needs no configuration, reaches this text (BE-0331). The sink also writes atomically, which
        # this rewrite already needed: the report viewer / list_runs may read the manifest
        # concurrently, and a plain write truncates first.
        reader = RunArtifactReader(run_dir)
        data = json.loads(reader.read_text("manifest.json"))
        # Merge, don't overwrite: the run subprocess already wrote a `provenance` block (scenario
        # fingerprint, and the `commandExecutions` it met). serve adds the upload identity it alone
        # knows, and the worker's own build ran before the run, so its record goes first.
        existing = data.get("provenance")
        existing = existing if isinstance(existing, dict) else {}
        merged = {**existing, **(job.provenance or {})}
        if job.command_records:
            ran = existing.get(COMMAND_EXECUTIONS_KEY)
            merged[COMMAND_EXECUTIONS_KEY] = [
                *job.command_records,
                *(ran if isinstance(ran, list) else []),
            ]
        if job.executor is not None:
            # Over the run's own claim, never beside it: the subprocess stamps itself `local`, and
            # only serve knows who it authenticated (BE-0576). The other two blocks are serve's own
            # records, so a claim to them is dropped rather than stored next to that executor.
            merged[EXECUTOR_KEY] = dict(job.executor)
            merged.pop(ORIGINAL_EXECUTOR_KEY, None)
            merged.pop(UPLOADER_KEY, None)
        # This merge changes bytes an attestation signs (BE-0581), so the run's own block no longer
        # holds. A serve that holds an executor key signs again below; any other drops it, because a
        # stale block would be stored only to fail every import.
        merged.pop(ATTESTATION_KEY, None)
        data["provenance"] = merged
        RunArtifactWriter(run_dir, Redactor(None)).write_json("manifest.json", data)
        attest_in_place(run_dir)
    except (OSError, ValueError):
        logger.warning("failed to record bundle provenance into %s", run_dir, exc_info=True)


def _note_cancelled_run(state: ServeState, job: Job) -> None:
    """Mark *job* cancelled when its run's manifest says so, though no cancel came through serve.

    A `run` can be signalled without serve relaying it; the live view would then read as failed
    while the history list reads the same run as cancelled (`manifest_cancelled`).
    """
    if job.cancelled or job.exit_code == 0 or job.run_id is None or not valid_run_id(job.run_id):
        return
    run_dir = (state.base_cwd / state.runs_dir / job.run_id).resolve()
    try:
        data = json.loads(RunArtifactReader(run_dir).read_text("manifest.json"))
    except (OSError, ValueError):
        return
    if isinstance(data, dict) and manifest_cancelled(data):
        with job.lock:
            job.cancelled = True


def _persist_run(state: ServeState, job: Job) -> None:
    """Record the run this job produced into the system of record (see `persist_run`).

    A no-op for a job that produced no run id (record/crawl, or a build/boot failure)."""
    if job.run_id is None:
        return
    persist_run(
        state,
        run_id=job.run_id,
        org=job.org,
        actor=job.actor,
        label=job.label,
        ok=job.exit_code == 0 and not job.cancelled,
        executor=job.executor,
    )


def persist_run(
    state: ServeState,
    *,
    run_id: str,
    org: str,
    actor: str | None,
    label: str | None,
    ok: bool,
    executor: dict[str, str] | None = None,
) -> None:
    """Record a finished `run` into the system of record so the history list survives independently
    of the artifact store and is org-scoped (BE-0015), stamped with the run-history label the job
    was enqueued under (BE-0404 unit 2). A no-op for a deployment with no repository (local /
    stdlib serve keeps no history table). With one, the run is recorded under the job's org (the
    single `default` org for a token/CI run or an unknown user) so it shows in that org's history.

    Called from two places, because either side of a hosted deployment may be the one holding a
    database: `run_job`'s `finally` for a run that executed in this process, and `worker_result` for
    one a remote worker ran — a worker holds no database credentials in the documented deployment,
    so the control plane is the only side that can record it. A worker that *does* have
    `BAJUTSU_DATABASE_URL` writes the same row from the same job spec, and `record_run` is a
    full-row upsert, so the second write is idempotent rather than a duplicate — the control plane's
    lands last (the worker records inside `run_job`, before it posts the result), reading the
    manifest from the org's object prefix rather than the worker's local disk.

    Persistence must never break job finalization: on the local path this runs inside `run_job`'s
    `finally`, just before the live-log stream is closed, so any error (a missing org/user row, an
    FK violation on Postgres, a flaky DB) is caught and logged rather than stranding the stream."""
    if state.repository is None:
        return  # local / stdlib serve: no system of record to write into
    # Lazy import, as in `record_run_row`: a repository exists, so SQLAlchemy is already loaded.
    from bajutsu.serve.server.db import RunOrgConflictError

    try:
        # Read + parse the manifest once and feed both the summary and the provenance stamp: a hosted
        # `open_bytes` can be an object-storage round trip, so a second read per run would double the
        # cost `_run_summary` was written to avoid.
        manifest = read_run_manifest(state, run_id, org)
        record_run_row(
            state.repository,
            run_id=run_id,
            org=org,
            actor=actor,
            label=label,
            ok=ok,
            manifest=manifest,
            executor=executor,
        )
        adopt_store_hold(state, run_id, org)
    except RunOrgConflictError:
        # The id is taken by another org's run, so this run has no history row. Its own log line,
        # at error level: an operator has to see it, and a retry cannot fix it.
        logger.exception(
            "not recording run %s for org %s: its id is held by another org", run_id, org
        )
    except Exception:  # noqa: BLE001  # persistence must never break job finalization
        logger.warning("failed to persist run %s to the system of record", run_id, exc_info=True)


def record_run_row(
    repo: Repository,
    *,
    run_id: str,
    org: str,
    actor: str | None,
    label: str | None,
    ok: bool,
    manifest: dict[str, Any] | None,
    created_at: datetime | None = None,
    if_absent: bool = False,
    status: str = "done",
    uploaded_via_key: str | None = None,
    executor: dict[str, str] | None = None,
    manifest_vetted: bool = False,
) -> bool:
    """Write one run row from its parsed manifest, returning whether a row was written.

    `persist_run`'s body, shared with `index_run_trees` and the run import (BE-0510), so a run
    recorded at completion, indexed from disk, or imported carries the same row. Unlike
    `persist_run` it lets every error through.

    Args:
        if_absent: Insert only, never overwriting a row.
        status: The row's status; an import reserves its id with ``importing``.
        uploaded_via_key: The API key an import arrived with, recorded whoever it acted for.
        executor: The executor serve resolved from the caller (BE-0576). It wins over the
            manifest's own claim, which a run subprocess or a worker wrote.
        manifest_vetted: Whether serve already checked the manifest's executor blocks, as the run
            import does. Otherwise the manifest is a claim: its trust reads as `declared`, and a
            worker's `originalExecutor` and `uploader` are ignored when serve resolved an executor.
    """
    # Lazy import: only a server backend has a repository, where SQLAlchemy is already loaded, so
    # the default serve path never pulls server.db in (the import guard stays green).
    from bajutsu.serve.server.db import RunRecord

    # The run's org was decided at job creation (and travels to a worker in the spec). Attribute
    # `created_by` only to a user that actually exists, so the foreign key can't fail (a token / CI
    # run has no actor; an OAuth run's user was upserted at login).
    repo.ensure_org(org, slug=org, name=org)
    created_by = actor if actor and repo.user_org(actor) is not None else None
    scenario_hash, tool_version, git_revision = _run_provenance(manifest)
    # The enqueue-time label wins: it is the only source for a cloud-batch run, whose manifest comes
    # back from the device cloud without one. The manifest is the fallback for a job built outside
    # the enqueue path.
    label = label or _run_str(manifest, "label")
    target = _run_str(manifest, "target")
    # Serve's own resolution wins over the manifest's claim, and the summary the list reads must agree
    # with the columns the `executor=` filter reads.
    executor_block = executor or _manifest_executor(manifest, EXECUTOR_KEY, vetted=manifest_vetted)
    original_block = (
        None
        if executor and not manifest_vetted
        else _manifest_executor(manifest, ORIGINAL_EXECUTOR_KEY, vetted=manifest_vetted)
    )
    record = RunRecord(
        id=run_id,
        org_id=org,
        status=status,
        created_by=created_by,
        ok=ok,
        created_at=created_at,
        # The summary carries the same two values as the columns beside it: the DB-backed
        # history list reads the summary, so a disagreement would hide a run from the very label
        # filter its column says it belongs to (BE-0404 unit 4).
        summary=_summary_with_executor(
            _run_summary(
                run_id, manifest, ok=ok, label=label, target=target, vetted=manifest_vetted
            ),
            executor_block,
            original_block,
            keep_uploader=manifest_vetted,
        ),
        scenario_hash=scenario_hash,
        tool_version=tool_version,
        git_revision=git_revision,
        app_versions=stamped_app_versions(manifest) if manifest is not None else {},
        device_runtime=_run_device_runtime(manifest),
        run_coordinates=coordinates_from_manifest(manifest) if manifest is not None else None,
        rerun_of=_run_str(manifest, "rerunOf"),
        label=label,
        target=target,
        uploaded_via_key=uploaded_via_key,
        executor=executor_block,
        original_executor=original_block,
    )
    if if_absent:
        return repo.record_run_if_absent(record)
    repo.record_run(record)
    return True


def adopt_store_hold(state: ServeState, run_id: str, org: str) -> None:
    """Move a run's store ``.hold`` onto its new row, so the hold keeps one home (BE-0594).

    A hold goes to the store while a run has no row, and the DB-backed history reads only the row's
    columns, so a row written later would list the run as unheld. A hold already on the row wins and
    the store's copy goes. A no-op without a repository or a row.
    """
    repo = state.repository
    if repo is None:
        return
    store = state.for_org(org).artifacts
    hold = store.run_hold(run_id)
    if hold is None:
        return
    if repo.run_hold(run_id, org_id=org) is None and not repo.hold_run(
        run_id, org_id=org, hold=hold
    ):
        return  # no row of this org's after all: the store stays the hold's home
    store.release_run(run_id)


def index_run_trees(state: ServeState, org: str = DEFAULT_ORG) -> int:
    """Record every run tree under ``state.runs_dir`` that the run history does not hold yet, under
    *org*, and return how many were recorded (BE-0449).

    Once a repository exists the history is read from the database, so a run that ``bajutsu run``
    wrote from the command line, or one that was already under ``runs/``, would otherwise vanish
    from the UI. Each tree is read through *org*'s artifact store, which a local start mounts on the
    runs tree, so the row is built exactly as `persist_run` builds it at completion.

    Idempotent, and never in a completing job's way: a row is only ever inserted, so a run id
    already recorded keeps its row, and a run an in-process job is still producing is left to that
    job. A queued job's run id is unknown until its worker reports it, so a worker's run is guarded
    by the insert-only write alone. A tree with no readable ``manifest.json`` is skipped, since it is
    not a finished run, and one unreadable tree never stops the rest. Its ``created_at`` is the
    manifest's modification time, so indexed runs keep their order.

    A no-op unless this is a local start (`ServeState.local_file_store`): elsewhere the runs tree is
    not where the deployment's artifacts live.
    """
    repo = state.repository
    if repo is None or not state.local_file_store or not state.runs_dir.is_dir():
        return 0
    # Lazy, like every server-side import here: only a server backend reaches this line.
    from bajutsu.serve.server.artifacts import TOMBSTONE

    in_flight = {j.run_id for j in list(state.jobs.values()) if j.status != "done" and j.run_id}
    indexed = 0
    for entry in sorted(state.runs_dir.iterdir()):
        run_id = entry.name
        # A symlinked tree could point anywhere; `bajutsu run` never writes one (`make_run_dir`).
        if not valid_run_id(run_id) or entry.is_symlink() or not entry.is_dir():
            continue
        if run_id in in_flight:
            continue
        try:
            # A trashed run stays trashed: its tombstone outlives a lost database row, so the row
            # must not come back from disk (BE-0239).
            if (entry / TOMBSTONE).exists():
                continue
            manifest_path = entry / "manifest.json"
            # A symlinked manifest, even one pointing at another run in the tree, would record one
            # run's verdict under another's id.
            if manifest_path.is_symlink():
                logger.debug("not indexing %s: manifest.json is a symlink", run_id)
                continue
            if repo.get_run(run_id) is not None:
                continue
            manifest = read_run_manifest(state, run_id, org)
            if manifest is None:
                logger.debug("not indexing %s: no readable manifest.json", run_id)
                continue
            recorded = record_run_row(
                repo,
                run_id=run_id,
                org=org,
                actor=None,
                label=None,
                ok=bool(manifest.get("ok")),
                manifest=manifest,
                created_at=datetime.fromtimestamp(manifest_path.lstat().st_mtime, UTC),
                if_absent=True,
            )
            # Also when a racing writer took the insert: whoever wrote the row, it is the hold's home.
            adopt_store_hold(state, run_id, org)
        except Exception:  # noqa: BLE001  # one bad run must not stop the index or the server start
            # One unreadable or unwritable run must not keep the rest out of the history, nor stop
            # the server from starting.
            logger.warning(
                "failed to index run %s into the system of record", run_id, exc_info=True
            )
            continue
        indexed += recorded
    return indexed


def _run_str(manifest: dict[str, Any] | None, key: str) -> str | None:
    """A run's top-level string stamp (`target` / `label`) mirrored onto the DB record (BE-0404), so
    a per-target comparison and a label filter read the axis from the DB instead of re-reading every
    manifest. None for a run whose manifest is unreadable or predates the stamp — it drops out of
    the comparison rather than charting under a wrong target."""
    if manifest is None:
        return None
    value = manifest.get(key)
    return value if isinstance(value, str) and value else None


def read_run_manifest(state: ServeState, run_id: str, org: str) -> dict[str, Any] | None:
    """Parse a run's `manifest.json` once, or None if it's missing, unreadable, or not a JSON object
    (a corrupted/partial write left a bare list/string/`null`). `persist_run` reads it a single time
    and hands the parsed value to both the summary and the provenance stamp, since a hosted
    `open_bytes` can be a real object-storage round trip.

    Read through the *org*'s artifact store, not the bare default: on the control plane recording a
    worker's run, the manifest lives under that org's prefix, where the worker uploaded it. Local
    serve has one tenant, so `for_org` hands back the same store either way."""
    raw = state.for_org(org).artifacts.open_bytes(f"{run_id}/manifest.json")
    if raw is None:
        return None
    try:
        manifest = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return None
    return manifest if isinstance(manifest, dict) else None


def _summary_with_executor(
    summary: dict[str, Any],
    executor: dict[str, str] | None,
    original: dict[str, str] | None,
    *,
    keep_uploader: bool,
) -> dict[str, Any]:
    """*summary* with the executor blocks the row records, replacing whatever the manifest showed.

    `uploader` is the server's own record of an import, so a manifest that no import vetted never
    supplies one."""
    if not keep_uploader:
        summary.pop(UPLOADER_KEY, None)
    for key, block in ((EXECUTOR_KEY, executor), (ORIGINAL_EXECUTOR_KEY, original)):
        if block is not None:
            summary[key] = block
        else:
            summary.pop(key, None)
    return summary


def _manifest_executor(
    manifest: dict[str, Any] | None, key: str, *, vetted: bool
) -> dict[str, str] | None:
    """A well-formed executor block of the manifest's provenance, or None (read as unknown).

    A manifest nothing vetted is only a claim, whoever wrote it: a worker, or a zip someone
    unpacked into the runs tree. Its trust reads as `declared` and its signature fields are dropped.
    """
    prov = manifest.get("provenance") if manifest is not None else None
    parsed = Executor.parse(prov.get(key)) if isinstance(prov, dict) else None
    if parsed is None:
        return None
    return parsed.to_dict() if vetted else replace(parsed.unsigned(), trust="declared").to_dict()


def _run_provenance(manifest: dict[str, Any] | None) -> tuple[str | None, str | None, str | None]:
    """The run's identity stamp — (scenarioHash, toolVersion, gitRevision) — from its `manifest.json`
    provenance block (BE-0049), mirrored onto the DB record so cross-run flakiness groups by scenario
    identity straight from the DB (BE-0220). All None for a pre-provenance run or an unreadable /
    malformed manifest — ungroupable, never blocking (mirrors audit --history's `skipped`)."""
    prov = manifest.get("provenance") if manifest is not None else None
    if not isinstance(prov, dict):
        return None, None, None

    def _str(key: str) -> str | None:
        value = prov.get(key)
        return value if isinstance(value, str) else None

    return _str("scenarioHash"), _str("toolVersion"), _str("gitRevision")


def _run_device_runtime(manifest: dict[str, Any] | None) -> str | None:
    """The OS label this run happened on, mirrored onto the DB record so flakiness groups per OS
    version straight from the DB (BE-0358) — `_run_summary` keeps no runtime, so this is the only
    channel. `""` records a run that named no single OS (no device catalog, or scenarios spanning
    versions); None is reserved for a manifest that couldn't be read at all, which leaves the row
    undetermined and therefore still eligible for the panel's backfill."""
    if manifest is None:
        return None
    run_os = device_os.from_manifest(manifest)
    return run_os.label if run_os is not None else ""


def _run_summary(
    run_id: str,
    manifest: dict[str, Any] | None,
    *,
    ok: bool,
    label: str | None = None,
    target: str | None = None,
    vetted: bool = False,
) -> dict[str, Any]:
    """The run's history-list summary, from just this run's parsed `manifest.json` (not a full
    `list_runs()` scan, which re-reads every run's manifest from object storage). `write_report`
    writes `report.html` alongside the manifest, so a readable manifest means the report exists."""
    if manifest is None:
        return {
            "id": run_id,
            "ok": ok,
            "report": False,
            "scenarios": [],
            "passed": 0,
            "total": 0,
            "label": label or "",
            "target": target or "",
        }
    return {
        "id": run_id,
        "ok": bool(manifest.get("ok")),
        "report": True,
        **history_summary(manifest, vetted=vetted),
        # The failing step, evidence kinds, and thumbnail the evidence library row shows (BE-0554).
        **library_summary(manifest),
        # Mirrored so the DB-backed history list and the local artifact-store one carry the same
        # shape, and the label filter reads one field either way (BE-0404 unit 4).
        "label": label or str(manifest.get("label") or ""),
        "target": target or str(manifest.get("target") or ""),
    }


def _run_job(
    state: ServeState, job: Job, *, inherit_stdio: bool = False, one_shot: bool = False
) -> None:
    if job.batch is not None:
        # A cloud-batch job runs its scenario on a remote reserved device, not a local subprocess
        # (BE-0336). No device to boot, no app to build here — the provider packages and submits.
        _run_batch_job(state, job, one_shot=one_shot)
        _echo_lines(job, inherit_stdio)
        return
    if not (_boot_devices(state, job) and _build_app(state, job)):
        return
    if inherit_stdio:
        _run_inherited(state, job)
        return
    # A stdin pipe is the human-handoff response channel (BE-0179): a paused `record --handoff stream`
    # reads the human's response line here. Only handoff-capable commands get the pipe; every other
    # job gets DEVNULL, so a subprocess that unexpectedly reads stdin sees EOF rather than blocking
    # forever on input that will never arrive.
    stdin = subprocess.PIPE if "--handoff" in job.cmd else subprocess.DEVNULL
    with _spawned(
        state,
        job,
        str(job.cwd or state.binding.cwd),
        stdin=stdin,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    ) as proc:
        _follow_job(job, proc)


@contextlib.contextmanager
def _spawned(state: ServeState, job: Job, cwd: str, **streams: Any) -> Generator[Any]:
    """``job.cmd`` in a session of its own, watching this caller for as long as the block runs.

    A session of its own means a `run` child outlives a caller that dies without a signal it can
    catch (SIGKILL, an out-of-memory kill), still driving the device (BE-0449), which a lease broker
    may by then have lent again (BE-0511). So for a `run` the caller holds the write end of a pipe,
    and the internal run module reads the other end (`PARENT_FD_ENV`): end of file there means the
    caller is gone, and the run cancels itself as on SIGTERM. The other kinds have no such reader,
    so they get no pipe.
    """
    alive_r, alive_w = os.pipe() if job.kind == "run" else (None, None)
    try:
        env = _spawn_env(job)
        extra: dict[str, Any] = {}
        if alive_r is not None:
            env[PARENT_FD_ENV] = str(alive_r)
            extra["pass_fds"] = (alive_r,)
        try:
            with _spawn_announced(job):
                proc = state.popen(
                    job.cmd, cwd=cwd, env=env, start_new_session=True, **streams, **extra
                )
        finally:
            if alive_r is not None:
                os.close(alive_r)
        yield proc
    finally:
        if alive_w is not None:
            os.close(alive_w)


def _follow_job(job: Job, proc: Any) -> None:
    """Relay a piped child's output into *job* until it exits, and record how it ended."""
    if not _register_proc(job, proc, graceful=job.graceful_cancel):
        proc.wait()
        with job.lock:
            job.exit_code, job.status, job.proc = proc.returncode or 1, "done", None
            job.proc_graceful = False
        return
    # Read while the leader is alive, for the post-exit sweep below (see `_pgid_of`).
    pgid = _pgid_of(proc)
    # A triage job reads a run and produces none. A run path in its output must not become its run
    # id, or the job's tail would re-record that run under triage's exit code and, on a worker,
    # write triage's console over the run's own `console.log` (BE-0449).
    produces_run = job.kind != "triage"
    output = _PipedOutput(job, proc, functools.partial(_take_line, job, produces_run=produces_run))
    proc.wait()
    try:
        output.finish()
    finally:
        # Even when `finish` raises: the terminal view closes the live stream, and a later cancel
        # must not signal a reaped pid.
        with job.lock:
            swept = job.cancelled and job.proc_graceful
            job.proc = None
            job.proc_graceful = False
            job.exit_code = proc.returncode
            job.status = "done"
            # A record that paused for a human but ended without a response (a StreamHandoff
            # timeout → cancel, or a killed job) must not report awaiting-human on its terminal
            # view — the process is gone and cannot be resumed (BE-0179).
            job.awaiting_human = False
        if swept:
            _sweep_group(pgid)


def _take_line(job: Job, line: str, *, produces_run: bool) -> None:
    """Record one line a spawned job printed and publish it to the job's live stream."""
    if line.startswith(ARTIFACT_LINE_PREFIX):
        # Only the server publishes an artifact snapshot (BE-0449); a child's line shaped like one
        # would otherwise reach the page as a forged screen map.
        return
    if line.startswith(CHAIN_LINE_PREFIX):
        # A step hash (BE-0581): the supervising worker relays it to the control plane, so it goes
        # to the bus alone, never into the transcript. A run nobody supervises prints none, so a
        # line shaped like one there is dropped.
        if job.kind == "run" and job.report_chain and job.bus is not None:
            job.bus.publish(job.id, line)
        return
    if line.startswith(_HANDOFF_REQUEST_PREFIX):
        # A handoff request (BE-0179): mark the job awaiting-human and relay the line to the bus
        # (where the SSE layer turns it into a `human-request` event). Kept out of `job.lines` so
        # the transcript view isn't polluted by the serialized payload. Only a `record` pauses for
        # a person, so another kind's line shaped like one is dropped (BE-0449).
        if job.kind != "record":
            return
        with job.lock:
            job.awaiting_human = True
        if job.bus is not None:
            job.bus.publish(job.id, line)
        return
    match = _RUN_ID_RE.search(line) if produces_run else None
    with job.lock:
        job.lines.append(line)
        if match:
            job.run_id = match.group(1)
    if job.bus is not None:
        job.bus.publish(job.id, line)


def _run_inherited(state: ServeState, job: Job) -> None:
    """Run ``job.cmd`` on this process's standard streams and wait for it (BE-0449, one-shot).

    The child still gets a session of its own, as a served job does: a Ctrl-C at the terminal then
    reaches only the caller, which turns it into the same cancel a served job receives, rather than
    killing the run and its driver children before the run can write its manifest. A child in
    another session can still read the terminal it inherited, so `--step` keeps its prompt.

    A `run` child also watches this caller (`_spawned`).
    """
    cwd = Path(job.cwd or state.binding.cwd)
    runs = _runs_dir_of(job.cmd, cwd) if job.kind == "run" else None
    before = _run_dir_names(runs)
    with _spawned(state, job, str(cwd)) as proc:
        _wait_inherited(job, proc, runs, before)


# How long one slice of `_wait_in_slices` blocks before the main thread runs Python again.
_INHERITED_WAIT_SLICE_SECONDS = 0.2


def _wait_in_slices(proc: Any) -> None:
    """Wait for *proc* to exit without ever blocking the main thread for longer than one slice.

    The inherited-stdio path runs on the main thread of a one-shot caller (`worker --once`, the
    public `bajutsu run`) whose own signal handlers relay a Ctrl-C or SIGTERM to the child
    (`one_shot.cancel_on_signals`). Python runs a handler only on the main thread, and only once
    that thread executes bytecode again, while the kernel may deliver a process-directed signal to
    any thread — one of the relay's helpers, say. An untimed `wait` sleeps in `waitpid`, which such
    a signal does not interrupt, so the cancel would never be relayed and the caller would wait on
    a child nobody asked to stop.
    """
    while True:
        try:
            proc.wait(timeout=_INHERITED_WAIT_SLICE_SECONDS)
        except subprocess.TimeoutExpired:
            continue
        return


def _wait_inherited(job: Job, proc: Any, runs: Path | None, before: frozenset[str]) -> None:
    """Wait for an inherited-stdio child and record how it ended (see `_run_inherited`)."""
    if not _register_proc(job, proc, graceful=job.graceful_cancel):
        _wait_in_slices(proc)
        with job.lock:
            job.exit_code, job.status, job.proc = proc.returncode or 1, "done", None
            job.proc_graceful = False
        return
    pgid = _pgid_of(proc)
    _wait_in_slices(proc)
    run_id = _new_run_id_in(runs, before)
    with job.lock:
        swept = job.cancelled and job.proc_graceful
        job.proc = None
        job.proc_graceful = False
        job.exit_code = proc.returncode
        job.run_id = run_id
        job.status = "done"
    if swept:
        _sweep_group(pgid)


def _runs_dir_of(cmd: list[str], cwd: Path) -> Path:
    """The runs directory a `run` command line writes into: its last `--runs-dir`, else the default."""
    value = DEFAULT_RUNS_DIR
    for i, arg in enumerate(cmd):
        if arg == "--runs-dir" and i + 1 < len(cmd):
            value = cmd[i + 1]
        elif arg.startswith("--runs-dir="):
            value = arg.removeprefix("--runs-dir=")
    return cwd / value


def _run_dir_names(runs: Path | None) -> frozenset[str]:
    """The run directories already under *runs*, so the one a run adds can be told apart."""
    if runs is None:
        return frozenset()
    try:
        return frozenset(p.name for p in runs.iterdir() if p.is_dir())
    except OSError:
        return frozenset()


def _new_run_id_in(runs: Path | None, before: frozenset[str]) -> str | None:
    """The id of the run tree that appeared under *runs* since *before*, or None when none did.

    Read from the tree and not from the PASS or FAIL line, which goes to the caller's own standard
    output in a one-shot run. A tree counts once it holds its `manifest.json`. Run ids are UTC
    timestamps, so when another process wrote into the same directory meanwhile, the latest wins.
    """
    if runs is None:
        return None
    try:
        added = [
            p.name
            for p in runs.iterdir()
            if p.name not in before and valid_run_id(p.name) and (p / "manifest.json").is_file()
        ]
    except OSError:
        return None
    return max(added, default=None)


def _run_batch_job(state: ServeState, job: Job, *, one_shot: bool = False) -> None:
    """Run a cloud-batch job (BE-0336): submit its one scenario to the named batch provider, land the
    downloaded run under ``runs_dir`` so it is recorded and rendered like a local run, and set the
    job's verdict from the run's own manifest — no local device, no subprocess, off the verdict path.

    Only a worker whose environment registered the provider gets here (BE-0448): the server registers
    none. The job's bundle directory — its group's staging directory (``job.batch_dir``, BE-0484),
    else the directory it names on this machine (``job.cwd``), else the workspace its materials or
    bundle were placed in — is what the request's paths are relative to.
    A job that shipped its files must name a binary inside that workspace; a job that names a
    directory on this machine, or a *one_shot* job, may name any path here.

    The run's ARN goes through ``job.batch_checkpoint``, the leased worker's route to the server, so a
    re-leased job resumes the run it names instead of submitting again; a one-shot job has none. A
    cancel stops the scheduled run and ends the job cancelled; a lost lease (``job.lease_lost``)
    leaves the run to the worker that holds the job now.
    """
    request = job.batch
    if (
        request is None
    ):  # _run_job routes here only when batch is set; the guard keeps intent + mypy honest
        return
    bundle_dir = job.batch_dir or job.cwd or state.binding.cwd
    confined = job.cwd is None and not one_shot
    if confined and (
        reason := _outside_bundle("application", request.app_path, bundle_dir)
        # The config's directory bounds the scenario's component refs (BE-0549).
        or _outside_bundle("config", request.config, bundle_dir)
        # An empty or `.` value passes that check yet leaves `.parent` at the bundle's own parent,
        # so the directory the loader is bounded by is confined too.
        or _outside_bundle(
            "config directory", str((bundle_dir / request.config).parent), bundle_dir
        )
    ):
        _fail_batch(job, reason)
        return
    # A job resuming a stored run is past the check: an earlier attempt submitted it, and failing it
    # here would orphan that run on Device Farm, holding a device nobody polls.
    if (
        job.worker_capability is not None
        and (job.batch_checkpoint is None or job.batch_checkpoint.load() is None)
        and (reason := _batch_capability_reason(request, bundle_dir, job.worker_capability))
    ):
        _fail_batch(job, reason)
        return
    # Lazy import: only a cloud-batch job needs the batch seam (and its provider's optional deps), so
    # the default serve path never pulls it in.
    from bajutsu.common.cloud.devicefarm import RunInterrupted
    from bajutsu.serve import batch_provider

    try:
        provider = batch_provider.resolve(request.provider)
    except ValueError as exc:
        _fail_batch(job, str(exc))
        return
    runs_root = (state.base_cwd / state.runs_dir).resolve()
    with tempfile.TemporaryDirectory() as download_name:
        try:
            verdict = provider.submit(
                request,
                # The bundle directory start_run_set made the config and scenario paths relative to.
                work_dir=bundle_dir,
                dest=Path(download_name),
                checkpoint=job.batch_checkpoint,
                job_id=job.id,
                interrupt=functools.partial(_batch_interrupt, job),
                share=(
                    batch_provider.BatchShare(job.group_id, job.compat_key)
                    if job.group_id and job.compat_key
                    else None
                ),
            )
        except RunInterrupted as exc:
            _end_interrupted_batch(job, exc)
            return
        except Exception as exc:  # noqa: BLE001  # any provider failure is a failed run, never a stranded worker thread
            # A provider or submission failure is a failed run, never a stranded worker thread: catch
            # broadly (like `_persist_run`'s finalization guards) and surface it as a loud FAIL. Log the
            # traceback for operational debugging before failing the job (the surfaced line carries only
            # the message), consistent with the other finally-guarded paths in this module.
            logger.warning("cloud-batch job %s submission failed", job.id, exc_info=True)
            _fail_batch(job, f"cloud-batch run failed: {exc}")
            return
        try:
            run_id = _land_batch_run(Path(download_name), runs_root)
        except OSError as exc:
            # Landing runs outside the submit guard above, but its `mkdir`/`move` can still raise
            # (permission, disk full, cross-device rename). `run_job` has no `except`, so an escape here
            # would strand the worker with the job stuck "running" — fail loud instead.
            logger.warning("cloud-batch job %s failed to land its run", job.id, exc_info=True)
            _fail_batch(job, f"cloud-batch run failed to land: {exc}")
            return
    lines = [
        f"bajutsu verdict: {'PASS' if verdict.ok else 'FAIL'} ({verdict.passed}/{verdict.total})"
    ]
    if verdict.failures:
        lines.append("failed scenarios: " + ", ".join(verdict.failures))
    with job.lock:
        if run_id is not None:
            job.run_id = run_id
        job.lines.extend(lines)
        job.exit_code = 0 if verdict.ok else 1
        job.status = "done"
    if job.bus is not None:
        # Publish every line (not just the verdict), so a bus-streaming client also learns which
        # scenarios failed — otherwise it sees "FAIL" but never the `failed scenarios:` detail.
        for line in lines:
            job.bus.publish(job.id, line)


def _batch_capability_reason(
    request: BatchRequest, bundle_dir: Path, worker: WorkerCapability
) -> str | None:
    """Why *worker* cannot run *request*'s scenario, or None when it can (BE-0450, on BE-0448's worker).

    The same check `bajutsu run` makes against its `--worker-config`, made here before anything is
    uploaded: the run on the device cloud's host knows nothing of this worker's `drivers` or
    `maxTargetsPerJob`. Every target is judged on the `--backend` that host passes for the request's
    platform, since that flag overrides each target's own. A scenario that cannot be read fails
    too, as the host could not run it either.
    """
    from bajutsu.common.backends import current_host_os
    from bajutsu.common.capability import capability_preflight
    from bajutsu.common.cloud.devicefarm import host_backend
    from bajutsu.common.scenario.load_expanded import load_expanded_scenarios

    try:
        scenarios = load_expanded_scenarios(
            bundle_dir / request.scenario,
            root=bundle_dir,
            config_dir=(bundle_dir / request.config).parent,
        )
    except (OSError, ValueError) as exc:
        return f"{capability_preflight.WORKER_CAPABILITY_PREFIX} cannot read the scenario: {exc}"
    backends = [host_backend(request.platform)]
    host = current_host_os()
    reasons = [
        reason
        for scenario in scenarios
        for reason in capability_preflight.worker_capability_unsupported(
            scenario, lambda _target: backends, worker, host
        )
    ]
    return capability_preflight.worker_capability_failure(reasons) if reasons else None


def _batch_interrupt(job: Job) -> Interrupt | None:
    """What a cloud-batch poll should do about *job* now: stop on a cancel, leave on a lost lease."""
    # A lost lease outranks a cancel: the run may already be another worker's to stop or keep.
    if job.lease_lost is not None and job.lease_lost.is_set():
        return "leave"
    with job.lock:
        return "stop" if job.cancelled else None


def _end_interrupted_batch(job: Job, exc: RunInterrupted) -> None:
    """Finish a cloud-batch job whose run was given up: cancelled, or left to another worker."""
    line = f"cloud-batch run {exc}"
    with job.lock:
        job.lines.append(line)
        job.exit_code = 1
        job.status = "done"
    if job.bus is not None:
        job.bus.publish(job.id, line)
    logger.info("cloud-batch job %s %s", job.id, exc)


def _outside_bundle(what: str, path: str, bundle_dir: Path) -> str | None:
    """Why *path* may not be read from a job's shipped workspace, or None when it may.

    The path comes from a spec the server queued, so on a worker it must not reach a file outside
    the workspace the job shipped, by an absolute path, `..`, or a symbolic link (BE-0448): the
    worker would otherwise upload a file of its own host to Device Farm, or read its components.
    """
    given = Path(path)
    resolved = (given if given.is_absolute() else bundle_dir / given).resolve()
    if resolved.is_relative_to(bundle_dir.resolve()):
        return None
    return f"cloud-batch {what} {path!r} is outside this job's bundle ({bundle_dir})"


def _echo_lines(job: Job, inherit_stdio: bool) -> None:
    """Write a one-shot batch's lines to standard output, when it is one (BE-0448).

    It has no console to stream to, so its verdict lines go where a one-shot run prints its PASS or
    FAIL line. A served batch streams them on its bus instead, so nothing is written for it.
    """
    if not inherit_stdio:
        return
    with job.lock:
        lines = list(job.lines)
    sys.stdout.write("".join(f"{line}\n" for line in lines))
    sys.stdout.flush()


def _fail_batch(job: Job, message: str) -> None:
    """Fail a cloud-batch job loudly: surface `message`, set a non-zero exit, and mark it done — a
    provider or submission error is a failed run, never a silent hang (determinism first)."""
    with job.lock:
        job.lines.append(message)
        job.exit_code = 1
        job.status = "done"
        job.error = message
    if job.bus is not None:
        job.bus.publish(job.id, message)
    logger.warning("cloud-batch job %s failed: %s", job.id, message)


def _land_batch_run(download_dir: Path, runs_root: Path) -> str | None:
    """Move the downloaded run directory (the one holding ``manifest.json``) under ``runs_root`` as
    ``<run_id>/``, so serve's local artifact store, provenance stamp, and report viewer find it just as
    they do a local run. Returns the run id only when the run was actually landed, or None when the
    download carried no manifest (a failed cloud run the verdict already reports as a fail), the run id
    is unsafe, or the id already exists under ``runs_root``."""
    # A run lands as `runs/<run_id>/manifest.json`, but Device Farm's Customer Artifacts zip nests it
    # under a `Host_Machine_Files/$DEVICEFARM_LOG_DIR/` prefix rather than at the download root. Glob
    # the whole tree (as `verdict_from_manifest` does), but keep only manifests under a `runs/` dir so
    # a stray manifest elsewhere can't move an arbitrary directory — `valid_run_id` below is the actual
    # guard that the moved directory can't escape runs_root.
    manifests = sorted(
        m for m in download_dir.rglob("manifest.json") if m.parent.parent.name == "runs"
    )
    if not manifests:
        return None
    if len(manifests) > 1:
        # `verdict_from_manifest` aggregates the verdict across *every* manifest, but we land only this
        # one. The two disagree the moment a download carries more than one manifest, so warn loudly
        # rather than drop the extra runs silently (determinism first / fail loud).
        logger.warning(
            "cloud-batch download carried more than one manifest (%d); landing only %r and reporting a "
            "verdict aggregated across all of them",
            len(manifests),
            manifests[0].parent.name,
        )
    run_dir = manifests[0].parent
    # Note: an explicit symlink guard is unnecessary. `Path.rglob` uses `recurse_symlinks=False` by
    # default (Python 3.13), so a symlinked run directory is never descended into and its
    # `manifest.json` never appears in `manifests` — `_land_batch_run` returns None via the
    # `if not manifests` branch above before `run_dir` is ever computed.
    run_id = run_dir.name
    if not valid_run_id(run_id):
        # A remote run id that isn't a single safe path segment must not escape runs_root: leave the
        # run unlanded rather than write astray. The verdict still stands on the job.
        logger.warning("cloud-batch run id %r is not a safe segment; not landing it", run_id)
        return None
    target = runs_root / run_id
    if target.exists():
        # A fresh cloud run id shouldn't collide; if it does, an existing dir under this id belongs to
        # another run, so claiming it would point persistence/rendering at unrelated data. Don't land it
        # (and don't overwrite the existing run) — return None so the run is left unrecorded, loudly.
        logger.warning(
            "cloud-batch run id %r already exists under runs_dir; not landing it", run_id
        )
        return None
    runs_root.mkdir(parents=True, exist_ok=True)
    shutil.move(str(run_dir), str(target))
    return run_id
