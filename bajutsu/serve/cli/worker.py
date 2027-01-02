"""`bajutsu worker` — lease queued runs from the control plane and execute them (BE-0106).

The control plane (`bajutsu serve`) inserts a job row per run; this command polls
the `/api/worker/lease` endpoint over HTTP, executes the unchanged `run_job`, uploads the run tree
(including `console.log`), and posts the result back to `/api/worker/result`. No Redis or RQ, and
**no cloud credentials** (BE-0160): every object-store touch — downloading baselines before a run,
uploading the run tree and a `record` job's authored scenario after — goes through presigned URLs
the control plane signs, so the worker needs only an HTTP client.
"""

from __future__ import annotations

import functools
import os
import shutil
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

import typer

from bajutsu.common.capability.worker_capability import (
    LOCAL,
)
from bajutsu.common.native_windows import unsupported_on_windows
from bajutsu.serve.cli.worker_capabilities import (
    _advertised,
    _advertised_capabilities,
    _claim_refusal,
    _command_policy_tokens_or_exit,
    _device_gated_tokens,
    _device_reader,
    _gated_routes,
    _machine_token,
    _register_environment_or_exit,
    _route_reader,
    _worker_file_or_exit,
)
from bajutsu.serve.cli.worker_execution import _run_once, _run_with_heartbeat
from bajutsu.serve.cli.worker_heartbeat import DEFAULT_HEARTBEAT_INTERVAL
from bajutsu.serve.cli.worker_lease import _finish_job, _lease, _lease_secret_env, _override_urls
from bajutsu.serve.cli.worker_log import _LogStreamer, _post_log, _TeeLogBus
from bajutsu.serve.cli.worker_slots import _serve_slots, _SlotShutdown
from bajutsu.serve.cli.worker_upload import PresignedWorkerIO
from bajutsu.serve.cli.worker_workspace import (
    JOB_PGID_FILE,
    _discard_batch_workspace,
    _group_alive,
    _workspace,
)
from bajutsu.serve.server.worker_job import CancelRelay as _CancelRelay


def worker(
    server_url: str = typer.Option(
        "",
        "--server-url",
        help="Control-plane URL (default: $BAJUTSU_SERVER_URL / http://localhost:8765)",
    ),
    token: str = typer.Option("", "--token", help="Operator token for auth"),
    poll_interval: float = typer.Option(
        2.0, "--poll-interval", help="Seconds between lease attempts when idle"
    ),
    heartbeat_interval: float = typer.Option(
        DEFAULT_HEARTBEAT_INTERVAL,
        "--heartbeat-interval",
        help="Seconds between lease heartbeats during a run (keep it under the server lease timeout)",
    ),
    worker_id: str = typer.Option("", "--worker-id", help="Worker identifier"),
    platform: str = typer.Option(
        "",
        "--platform",
        help="Comma-list of platforms this worker can drive (ios / web / android) — the backend "
        "axis it advertises for capability routing (BE-0166). A Mac iOS worker is 'ios' (the "
        "default); the Playwright container is 'web'. A local worker refuses a platform whose "
        "driver its worker.yaml omits or its host cannot run (BE-0450). A worker whose worker.yaml "
        "environment is a device cloud takes none (BE-0448).",
    ),
    capabilities: str = typer.Option(
        "",
        "--capabilities",
        help="Deprecated (BE-0450): extra capability tokens to advertise beyond the platform + "
        "Simulator inventory (comma/space separated, e.g. 'ios18,ipad'); also read from "
        "$BAJUTSU_WORKER_CAPABILITIES. Still honored, with a notice, for this release.",
    ),
    worker_config: Annotated[
        Path | None,
        typer.Option(
            "--worker-config",
            help="The worker capability file (worker.yaml) this worker runs under, used in place "
            "of the shipped default (BE-0450) and handed to every `run` it executes.",
        ),
    ] = None,
    workdir: Annotated[
        Path | None,
        typer.Option(
            "--workdir",
            help="The directory leased jobs run in: their materials, fetched bundles, and run "
            "trees before upload. Default: a fresh temporary directory, removed when the worker "
            "stops, so a worker started in a project never writes into it (BE-0449).",
        ),
    ] = None,
    machine_id: Annotated[
        str,
        typer.Option(
            "--machine-id",
            help="The server machine's identity (its .bajutsu/machine-id), advertised as "
            "machine:<id> so this worker takes the jobs that name files by their paths on that "
            "machine — a local start's run, triage, record, and crawl (BE-0449). Give it only to a "
            "worker that sees those paths. Also read from $BAJUTSU_WORKER_MACHINE_ID.",
        ),
    ] = "",
    server_state_dir: Annotated[
        Path | None,
        typer.Option(
            "--server-state-dir",
            help="The server's state directory (.bajutsu beside its runs directory) to read "
            "--machine-id from, for a worker on the server's own machine; `make serve` passes it.",
        ),
    ] = None,
    once: Annotated[
        Path | None,
        typer.Option(
            "--once",
            help="Execute the one job spec in this JSON file on this machine, with no server, and "
            "exit with the job's exit code (BE-0449). The run tree stays local; a spec that names "
            "an uploaded bundle or artifact overrides is refused, since those arrive by signed URL. "
            "The server options are ignored.",
        ),
    ] = None,
) -> None:
    """Run a worker that leases queued `bajutsu run` jobs from the control plane over HTTP.

    Polls POST /api/worker/lease; on a job, runs execute_job_spec, uploads the run tree, and
    posts the result to POST /api/worker/result. With `--once`, executes one job spec from a file
    instead and exits with its exit code.
    """
    if (why := unsupported_on_windows("`bajutsu worker`")) is not None:
        typer.echo(why, err=True)
        raise typer.Exit(2)
    worker_file, capability = _worker_file_or_exit(worker_config)
    if once is not None:
        _register_environment_or_exit(capability.environment)
        raise typer.Exit(_run_once(once, worker_file, capability.environment))
    # Both drive sleeps/timeouts; a non-positive value would spin the poll or heartbeat loop hot.
    if poll_interval <= 0:
        raise typer.BadParameter("--poll-interval must be positive")
    if heartbeat_interval <= 0:
        raise typer.BadParameter("--heartbeat-interval must be positive")

    url = server_url or os.environ.get("BAJUTSU_SERVER_URL") or "http://localhost:8765"
    auth_token = token or os.environ.get("BAJUTSU_TOKEN") or None
    worker_id = worker_id or f"worker-{os.getpid()}"
    work, temporary = _workspace(workdir)
    # The capability set this worker advertises on every lease (BE-0166), computed once at startup
    # (the Simulator pool is assumed stable per worker); its real devices are re-read per lease.
    caps = _advertised_capabilities(platform, capabilities, capability)
    caps = sorted({*caps, *_command_policy_tokens_or_exit(capability)})
    if machine := _machine_token(machine_id, server_state_dir, capability):
        caps = sorted({*caps, machine})
    from bajutsu.common.backends import current_host_os

    base = _device_reader(caps, capability)
    host = current_host_os()
    devices = _route_reader(base, capability, host)
    # The reader adds these routes back while a device of their kind answers (BE-0518).
    caps = sorted(set(caps) - _device_gated_tokens(_gated_routes(base, capability, host)))
    # After the flags are checked, so a typo'd flag is reported before any AWS client is built.
    _register_environment_or_exit(capability.environment)

    typer.echo(f"bajutsu worker → polling {url}  (Ctrl-C to stop)")
    advertised = _advertised(caps, devices)
    typer.echo(f"  advertising capabilities: {', '.join(advertised) or '(none)'}")
    typer.echo(f"  workspace: {work}")
    from bajutsu.serve.server.one_shot import cancel_on_signals

    # `WorkerCapability` already refuses a local file above one, so only a device cloud gets here.
    if capability.max_job_concurrency > 1:
        typer.echo(f"  job slots: {capability.max_job_concurrency} (maxJobConcurrency)")
        shutdown = _SlotShutdown()
        try:
            with cancel_on_signals(shutdown) as signalled:
                _serve_slots(
                    url=url,
                    auth_token=auth_token,
                    worker_id=worker_id,
                    caps=caps,
                    work=work,
                    poll_interval=poll_interval,
                    heartbeat_interval=heartbeat_interval,
                    worker_file=worker_file,
                    slots=capability.max_job_concurrency,
                    shutdown=shutdown,
                    stopped=lambda: signalled() is not None,
                    environment=capability.environment,
                )
                signum = signalled()
        finally:
            if temporary:
                shutil.rmtree(work, ignore_errors=True)
        if signum is not None:
            typer.echo("  stopped; in-flight leases left to lapse")
            raise typer.Exit(128 + signum)
        return

    current = _CurrentJob(pgid_file=work / JOB_PGID_FILE)
    try:
        # A stop signal cancels the leased job the way the control plane's cancel does: gracefully
        # for a run, whose cancelled result is then posted, so the queue records it cancelled
        # rather than reclaiming the lease and running it again (BE-0449). The loop then ends; a
        # second SIGINT ends the job's group at once, as for `--once`.
        with cancel_on_signals(current) as signalled:
            _serve_leases(
                url=url,
                auth_token=auth_token,
                worker_id=worker_id,
                caps=caps,
                work=work,
                poll_interval=poll_interval,
                heartbeat_interval=heartbeat_interval,
                worker_file=worker_file,
                current=current,
                stopped=lambda: signalled() is not None,
                environment=capability.environment,
                devices=devices,
            )
            signum = signalled()
    finally:
        if temporary:
            shutil.rmtree(work, ignore_errors=True)
    if signum is not None:
        typer.echo("  stopped")
        raise typer.Exit(128 + signum)


def _serve_leases(
    *,
    url: str,
    auth_token: str | None,
    worker_id: str,
    caps: list[str],
    work: Path,
    poll_interval: float,
    heartbeat_interval: float,
    worker_file: Path | None,
    current: _CurrentJob,
    stopped: Callable[[], bool],
    environment: str = LOCAL,
    devices: Callable[[], set[str]] | None = None,
) -> None:
    """Lease and run jobs until *stopped* answers True; the worker's poll loop.

    *devices* reads the real-device tokens added to *caps* before each lease (`_device_reader`).
    """
    while not stopped():
        body = _lease(url, auth_token, worker_id, _advertised(caps, devices), environment)
        if body is None:
            time.sleep(poll_interval)
            continue

        job_id = body["job_id"]
        spec = body["spec"]
        typer.echo(f"  leased job {job_id}")

        # The worker's object I/O is brokered by presigned URLs (BE-0160): the lease already carries
        # signed GET URLs for this run's baselines, and this io asks the control plane for signed PUT
        # URLs when uploading the run tree / authored scenario — so the worker holds no credentials.
        io = PresignedWorkerIO(
            url=url,
            auth_token=auth_token,
            job_id=job_id,
            worker_id=worker_id,
            baseline_urls=body.get("baseline_urls"),
        )
        relay, lost = _CancelRelay(), threading.Event()
        post = functools.partial(
            _post_log, url, worker_id, job_id, auth_token, relay=relay, lost=lost
        )
        streamer = _LogStreamer(post)
        bus = _TeeLogBus(streamer.add)
        current.attach(relay)
        try:
            result, abandoned, job_work = _run_with_heartbeat(
                spec,
                job_id=job_id,
                work=work,
                bundle_urls=body.get("bundle_urls"),
                override_urls=_override_urls(body),
                batch_run_arn=body.get("batch_run_arn"),
                app_url=body.get("app_url"),
                bus=bus,
                url=url,
                worker_id=worker_id,
                auth_token=auth_token,
                heartbeat_interval=heartbeat_interval,
                io=io,
                worker_config=worker_file,
                claim_check=functools.partial(
                    _claim_refusal, body.get("capabilities"), worker_file
                ),
                streamer=streamer,
                secret_env=_lease_secret_env(body),
                cancel=relay,
                lost=lost,
                environment=environment,
            )
        finally:
            current.detach()
        try:
            _finish_job(
                url=url,
                auth_token=auth_token,
                worker_id=worker_id,
                job_id=job_id,
                spec=spec,
                outcome=(result, abandoned, job_work),
            )
        finally:
            _discard_batch_workspace(work, job_work)


class _CurrentJob:
    """The job a stop signal cancels: the one leased now, or the next one the moment it is leased.

    The signal handlers of `cancel_on_signals` call into it from their helper threads, while the
    poll loop attaches and detaches each job's relay, so a lock orders the two.
    """

    def __init__(self, pgid_file: Path | None = None) -> None:
        self._lock = threading.Lock()
        self._relay: _CancelRelay | None = None
        self._stopping = False
        self._pgid_file = pgid_file

    def attach(self, relay: _CancelRelay) -> None:
        """Make *relay* the job a signal cancels, cancelling it at once when a stop came first.

        With a *pgid_file*, a helper thread records the job's process group there once its child
        exists, and keeps it current while the job runs.
        """
        with self._lock:
            self._relay = relay
            stopping = self._stopping
        if self._pgid_file is not None:
            threading.Thread(target=self._record_pgid, args=(relay,), daemon=True).start()
        if stopping:
            relay.request()

    def detach(self) -> None:
        """Forget the finished job's relay, and its recorded process group."""
        with self._lock:
            self._relay = None
            if self._pgid_file is not None:
                self._pgid_file.unlink(missing_ok=True)

    def _record_pgid(self, relay: _CancelRelay) -> None:
        recorded: int | None = None
        while True:
            pgid = relay.pgid()
            with self._lock:
                if self._relay is not relay:
                    return
                # The child has gone; drop its group once nothing is left in it, so a supervisor
                # never kills a group number the system may hand to another.
                if (
                    pgid is None
                    and recorded is not None
                    and self._pgid_file is not None
                    and not _group_alive(recorded)
                ):
                    self._pgid_file.unlink(missing_ok=True)
                    recorded = None
                if pgid is not None and pgid != recorded and self._pgid_file is not None:
                    staging = self._pgid_file.with_suffix(".tmp")
                    staging.write_text(f"{pgid}\n", encoding="utf-8")
                    staging.replace(self._pgid_file)
                    recorded = pgid
            time.sleep(0.2)

    def request(self) -> None:
        """Cancel the current job gracefully, and every job leased after it."""
        with self._lock:
            self._stopping = True
            relay = self._relay
        if relay is not None:
            relay.request()

    def pgid(self) -> int | None:
        """The current job's process group, for job control."""
        with self._lock:
            relay = self._relay
        return None if relay is None else relay.pgid()

    def spawning(self) -> bool:
        """Whether the current job's child is still on its way."""
        with self._lock:
            relay = self._relay
        return relay is not None and relay.spawning()

    def kill(self) -> None:
        """End the current job's group at once."""
        with self._lock:
            relay = self._relay
        if relay is not None:
            relay.kill()


def register(app: typer.Typer) -> None:
    """Register this command on the Typer app."""
    app.command()(worker)
