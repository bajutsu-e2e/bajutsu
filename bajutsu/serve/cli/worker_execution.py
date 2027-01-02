"""Executing one job, leased or from a ``--once`` spec file, through the unchanged ``run_job``."""

from __future__ import annotations

import functools
import json
import logging
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.error import URLError

import typer

from bajutsu.common.backend_cli import simctl
from bajutsu.common.capability.worker_capability import (
    LEASED,
    LOCAL,
)
from bajutsu.common.cloud.devicefarm import RunInterrupted
from bajutsu.common.runner.device_provider.lease_command import LeaseDeclinedError
from bajutsu.serve import InMemoryLogBus
from bajutsu.serve.cli import worker_http
from bajutsu.serve.cli.worker_devices import JobDevices
from bajutsu.serve.cli.worker_heartbeat import _beat_and_stream, _heartbeat
from bajutsu.serve.cli.worker_http import _UPLOAD_HTTP_TIMEOUT
from bajutsu.serve.cli.worker_lease import _DECLINED
from bajutsu.serve.cli.worker_log import (
    DEFAULT_LOG_FLUSH_INTERVAL,
    _finish_job_log,
    _LogStreamer,
    _post_relay,
    _TeeLogBus,
)
from bajutsu.serve.cli.worker_relay import ArtifactStreamer, ChainRelay, HandoffRelay
from bajutsu.serve.cli.worker_workspace import _GroupDir, _TransientFetch, _workspace_or_failure
from bajutsu.serve.server.db import cancelled_job_result
from bajutsu.serve.server.one_shot import environment_refusal
from bajutsu.serve.server.worker_job import CancelRelay as _CancelRelay
from bajutsu.serve.server.worker_job import (
    WorkerIO,
    execute_job_spec,
    resolve_run_intent,
)
from bajutsu.serve.state import Job

_logger = logging.getLogger("bajutsu.worker")


# How long `_LeaseCheckpoint` waits between attempts to store a run's ARN, doubling up to the cap:
# the run is already holding a device, so the first retries come quickly (BE-0448).
_CHECKPOINT_RETRY_INITIAL = 1.0

_CHECKPOINT_RETRY_MAX = 30.0

# How long `_LeaseCheckpoint` keeps retrying before it gives the run up: three of the server's
# default lease timeouts (120 seconds, `DEFAULT_LEASE_TIMEOUT_SECONDS`). Past that, the lease has
# lapsed anyway, and an unrecorded run that keeps polling would only hold a device nobody can resume.
_CHECKPOINT_DEADLINE = 360.0


def _run_once(path: Path, worker_file: Path | None, environment: str = LOCAL) -> int:
    """Execute the one job spec in *path* without a server; the exit code for the caller (BE-0449).

    A spec that cannot run without a server is refused before anything runs, with exit 2 like any
    other usage error. Under a device-cloud
    *environment* the spec must be that provider's batch, submitted with no ARN stored (BE-0448).
    """
    from bajutsu.serve.server import one_shot

    try:
        spec = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        raise typer.BadParameter(f"cannot read the job spec: {e}", param_hint="--once") from None
    spec = resolve_run_intent(spec, environment)
    if (reason := one_shot.refusal(spec, Path.cwd(), environment=environment)) is not None:
        raise typer.BadParameter(reason, param_hint="--once")
    try:
        return one_shot.run_spec_once(spec, worker_config=worker_file, environment=environment)
    except (
        ValueError
    ) as e:  # a spec the run could still not take, e.g. a run argv with no flag slot
        raise typer.BadParameter(str(e), param_hint="--once") from None


def _run_with_heartbeat(
    spec: dict[str, Any],
    *,
    job_id: str,
    work: Path,
    bundle_urls: Any,
    bus: InMemoryLogBus,
    url: str,
    worker_id: str,
    auth_token: str | None,
    heartbeat_interval: float,
    io: WorkerIO | None = None,
    override_urls: dict[str, str] | None = None,
    worker_config: Path | None = None,
    streamer: _LogStreamer | None = None,
    log_flush_interval: float = DEFAULT_LOG_FLUSH_INTERVAL,
    secret_env: dict[str, str] | None = None,
    cancel: _CancelRelay | None = None,
    environment: str = LOCAL,
    batch_run_arn: Any = None,
    app_url: Any = None,
    lost: threading.Event | None = None,
    claim_check: Callable[[], str | None] | None = None,
    group: _GroupDir | None = None,
    bundle_workspace: Callable[[Path, dict[str, Any], Any], Path] | None = None,
) -> tuple[dict[str, Any] | None, bool, Path]:
    """Run the job on a background thread while heart-beating its lease from this one.

    The bundle fetch (`_workspace_or_failure`) runs on this same thread, ahead of `execute_job_spec`,
    so the heartbeat covers it too. It is the single largest transfer in the whole job — an app
    binary, up to the 1 GiB on-the-wire upload cap — and it used to run *before* this function
    was even called, with nothing renewing the lease while it downloaded; a fetch slower than the
    lease timeout tripped a reclaim this worker never noticed, and ran the job anyway alongside
    whichever worker won the re-lease. Object I/O (baseline download, run-tree/scenario upload) runs
    here too through *io*, for the same reason.

    Returns ``(result, abandoned, job_work)``. *abandoned* is True when the control plane reclaimed
    the lease mid-run (HTTP 409): another worker now owns the job, and *result* should be dropped.
    A `None` *result* means the bundle fetch failed transiently (already logged): nothing to post,
    and the lease is left to lapse rather than reported as a failed job (directive 2 — a network
    blip must not surface as a red run for a scenario that never executed). *job_work* is *work*
    itself for a job that ships no bundle, or meaningless alongside a `None` result.

    A reclaim seen while the fetch is still running must stop the run from ever starting, not merely
    get dropped once it finishes: without *lost*, the run thread would walk straight from a finished
    fetch into `execute_job_spec` — installing the app and driving the device beside whichever worker
    won the re-lease — and only discard the result afterward. The fetch is the one point past which
    nothing has touched the device yet, so returning early there costs nothing.

    With a *streamer*, a flusher thread posts the job's log lines every *log_flush_interval*
    seconds, and one last flush runs after the job, before this returns, so every line is on the
    server ahead of the result. A 409 on the log route abandons the job like a 409 on the heartbeat.

    *secret_env* is the org's stored secrets from the lease (BE-0449); it reaches the job's child
    environment alone and is never logged. *cancel* is the relay a stop signal cancels the job
    through, as the heartbeat's cancel does; a fresh one when the caller has none. A job that does
    not belong to this worker's *environment* (BE-0448) fails before anything is fetched.

    A cloud-batch job stores its run's ARN through the server (`_LeaseCheckpoint`), resumes the run
    *batch_run_arn* names when the lease carries one, and has its application fetched from *app_url*
    when the job names a stored one (BE-0448). The same *lost* flag that keeps a run from starting
    tells its poll to leave the run to the worker that holds the job now. A slot worker passes its
    own *lost*, which its shutdown sets to let the lease lapse; a fresh one when the caller has none.

    *claim_check* re-checks the job's route tokens against this worker's environment now (BE-0467);
    a job it refuses fails before anything is fetched or any device leased.

    With a *group*, the job's files are staged in the group's directory, which the provider packages,
    while the run lands in the job's own workspace (BE-0484).
    """
    spec = resolve_run_intent(spec, environment)
    holder: dict[str, Any] = {"work": work}
    lost = lost if lost is not None else threading.Event()
    cancel = cancel if cancel is not None else _CancelRelay()
    # The live relays of `record` and `crawl` (BE-0449 unit 8). Both are bound to the job once it
    # exists and stay idle for every other kind.
    relay_post = functools.partial(_post_relay, url, worker_id, job_id, auth_token)
    handoff = HandoffRelay(relay_post, cancel=cancel)
    artifacts = ArtifactStreamer(relay_post)
    chain = ChainRelay(relay_post)
    if isinstance(bus, _TeeLogBus):
        bus.on_request = handoff.offer
        bus.on_chain = chain.offer

    def on_job(job: Job) -> None:
        cancel.bind(job)
        handoff.bind(job)
        artifacts.bind(job, holder["work"])

    checkpoint = (
        _LeaseCheckpoint(
            url=url,
            auth_token=auth_token,
            worker_id=worker_id,
            job_id=job_id,
            stored=batch_run_arn if isinstance(batch_run_arn, str) and batch_run_arn else None,
            lost=lost,
            cancelled=lambda: cancel.requested,
        )
        if spec.get("batch") is not None
        else None
    )

    def _run() -> None:
        reason = environment_refusal(spec, environment)
        if reason is None and claim_check is not None:
            reason = claim_check()
        if reason is not None:
            holder["result"] = {"ok": False, "error": reason}
            return
        try:
            job_work, failure = _workspace_or_failure(
                work,
                spec,
                bundle_urls,
                override_urls,
                app_url=app_url,
                group=group,
                bundle_workspace=bundle_workspace,
            )
        except _TransientFetch as e:
            _logger.warning(
                "bundle fetch failed for job %s; leaving the lease to lapse: %s", job_id, e
            )
            holder["transient"] = True
            return
        holder["work"] = job_work
        if failure is not None:
            holder["result"] = failure
            return
        if lost.is_set():  # the lease is already gone — never start the run
            return
        if cancel.requested:  # cancelled during the fetch — nothing has touched the device yet
            holder["result"] = cancelled_job_result(job_id)
            return
        # Borrowed on this heart-beaten thread and after the fetch, so the claim stays renewed
        # while a broker is slow and no device sits idle through a download (BE-0511).
        devices = (
            JobDevices(
                worker_file=worker_config,
                cwd=job_work,
                stop=lambda: lost.is_set() or cancel.requested,
                log=functools.partial(bus.publish, job_id),
            )
            if environment == LEASED
            else None
        )
        execute = functools.partial(
            execute_job_spec,
            spec,
            popen=subprocess.Popen,
            simctl=simctl.real_run,
            cwd=job_work,
            bus=bus,
            io=io,
            worker_config=worker_config,
            on_job=on_job,
            secret_env=secret_env,
            batch_checkpoint=checkpoint,
            lease_lost=lost,
            batch_dir=group.path if group is not None else None,
            before_upload=functools.partial(_finish_job_log, job_work, bus, devices),
        )
        holder["result"] = _job_result(
            execute,
            devices,
            job_id=job_id,
            environment=environment,
            cancel=cancel,
            log=functools.partial(bus.publish, job_id),
        )

    runner = threading.Thread(target=_run, daemon=True)
    runner.start()
    artifacts.start(log_flush_interval)
    chain.start(log_flush_interval)
    try:
        abandoned = _beat_and_stream(
            runner,
            beat=lambda: _heartbeat(
                url, worker_id, job_id, auth_token, heartbeat_interval, cancel, lost
            ),
            interval=heartbeat_interval,
            lost=lost,
            streamer=streamer,
            log_flush_interval=log_flush_interval,
        )
    finally:
        handoff.stop()
        # The last snapshot goes out ahead of the result, which closes the job's event stream.
        artifacts.stop(final=not lost.is_set())
        # Before the result, so serve holds every hash the run reported when it compares them.
        chain.stop(final=not lost.is_set())

    if holder.get("transient"):
        return None, abandoned, holder["work"]
    result = holder.get("result", {"ok": False, "error": "worker produced no result"})
    return result, abandoned, holder["work"]


def _job_result(
    execute: Callable[..., Job],
    devices: JobDevices | None,
    *,
    job_id: str,
    environment: str,
    cancel: _CancelRelay,
    log: Callable[[str], None],
) -> dict[str, Any]:
    """Run the job and say how it ended, holding a `leased` worker's *devices* only while it runs."""
    try:
        job = execute(prepare=devices.prepare if devices is not None else None)
        result = job.view()
        result.pop("lines", None)
        # A job `prepare` stopped never started: a cancel records it cancelled, and a lost lease
        # drops the result.
        if devices is not None and job.exit_code is None and cancel.requested:
            result = cancelled_job_result(job_id)
    except LeaseDeclinedError as e:
        # Into the job's live log, so a waiting job says what it waits for; never into a verdict.
        log(f"waiting for a device: {e}")
        return {_DECLINED: str(e), "environment": environment}
    except Exception as e:  # a worker keeps running past one job's failure
        _logger.exception("job %s failed", job_id)
        return {"ok": False, "error": str(e)}
    else:
        return result
    finally:
        if devices is not None:
            devices.release()


class _CheckpointLostError(RuntimeError):
    """The server answered 409 (or the heartbeat saw it): this worker no longer holds the lease."""


class _CheckpointRefusedError(RuntimeError):
    """The server refused the ARN with a 4xx other than 409: a server or configuration error."""


class _CheckpointTimeoutError(RuntimeError):
    """The server could not be reached to store the ARN before `_CHECKPOINT_DEADLINE` ran out."""


class _LeaseCheckpoint:
    """A leased cloud-batch job's `BatchCheckpoint`, kept by the server (BE-0448).

    `load` answers the ARN the lease carried, so a re-leased job resumes the run an earlier attempt
    scheduled. `save` posts the new ARN to the lease-owner-checked route and retries until the
    server stores it, refuses it, or the retry deadline runs out; the worker never holds a database
    connection for it. Every way `save` gives up raises, and the provider then stops the run: a run
    whose ARN the server does not hold cannot be resumed by anyone, so it must not keep a device.
    """

    def __init__(
        self,
        *,
        url: str,
        auth_token: str | None,
        worker_id: str,
        job_id: str,
        stored: str | None,
        lost: threading.Event,
        cancelled: Callable[[], bool] = lambda: False,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        deadline: float = _CHECKPOINT_DEADLINE,
    ) -> None:
        self._url = url
        self._auth_token = auth_token
        self._worker_id = worker_id
        self._job_id = job_id
        self._stored = stored
        self._lost = lost
        self._cancelled = cancelled
        self._sleep = sleep
        self._clock = clock
        self._deadline = deadline

    def load(self) -> str | None:
        """The run ARN the lease carried, or the one this attempt stored."""
        return self._stored

    def save(self, run_arn: str) -> None:
        """Store *run_arn* on the server, retrying a transport failure or a server error.

        Raises:
            RunInterrupted: The job was cancelled while the save was retrying.
            _CheckpointLostError: The lease is gone, by the route's 409 or by the heartbeat's.
            _CheckpointRefusedError: The route answered another 4xx, which no retry changes.
            _CheckpointTimeoutError: The deadline ran out before the server answered.
        """
        give_up_at = self._clock() + self._deadline
        delay = _CHECKPOINT_RETRY_INITIAL
        while True:
            # Checked on every attempt, so a cancel never waits out the backoff.
            if self._cancelled():
                raise RunInterrupted("stop", run_arn)
            # A lost lease still asks once more: the route answers 200 for an ARN it already holds,
            # so a save whose answer was lost before a reclaim must not stop a run the next
            # holder's lease already carries (`worker_batch_run`). The 409 or the check below the
            # refusals then ends it without waiting out the backoff.
            code, body = self._post(run_arn)
            if code == 200:
                self._stored = run_arn
                return
            if code == 409:
                raise _CheckpointLostError(
                    f"lease on job {self._job_id} lost before run {run_arn} was stored"
                )
            if code is not None and 400 <= code < 500:
                # Not a lease question: the route is missing, the token is refused, or the request
                # is malformed. Durability cannot be had, so the run stops and the job fails loudly.
                _logger.error(
                    "server refused to store run %s for job %s (HTTP %s): a server or "
                    "configuration error, not a lost lease: %.200s",
                    run_arn,
                    self._job_id,
                    code,
                    body,
                )
                raise _CheckpointRefusedError(
                    f"server or configuration error storing run {run_arn} for job "
                    f"{self._job_id}: HTTP {code}: {body!s:.200}"
                )
            if self._lost.is_set():
                raise _CheckpointLostError(
                    f"lease on job {self._job_id} lost before run {run_arn} was stored"
                )
            if self._clock() + delay > give_up_at:
                raise _CheckpointTimeoutError(
                    f"could not store run {run_arn} for job {self._job_id} within "
                    f"{self._deadline:.0f}s (last: {code if code is not None else body})"
                )
            _logger.warning(
                "storing run %s for job %s failed (%s); retrying in %.0fs",
                run_arn,
                self._job_id,
                code if code is not None else body,
                delay,
            )
            self._sleep(delay)
            delay = min(delay * 2, _CHECKPOINT_RETRY_MAX)

    def _post(self, run_arn: str) -> tuple[int | None, Any]:
        """One attempt at the route: its status and body, or None and the transport error."""
        try:
            return worker_http.post_json(
                f"{self._url}/api/worker/batch-run",
                {"worker_id": self._worker_id, "job_id": self._job_id, "run_arn": run_arn},
                token=self._auth_token,
                timeout=_UPLOAD_HTTP_TIMEOUT,
            )
        except (URLError, OSError) as e:
            return None, str(e)
