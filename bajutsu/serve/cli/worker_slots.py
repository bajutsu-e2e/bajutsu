"""The slot model of a device-cloud worker: several leased jobs at once (BE-0448)."""

from __future__ import annotations

import functools
import logging
import shutil
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import typer

from bajutsu.common.capability.worker_capability import (
    BATCH_PROVIDERS,
)
from bajutsu.serve.cli.worker_capabilities import _claim_refusal
from bajutsu.serve.cli.worker_execution import _run_with_heartbeat
from bajutsu.serve.cli.worker_lease import (
    _SHARE_FIELDS,
    _finish_job,
    _lease_bundle,
    _lease_secret_env,
    _override_urls,
)
from bajutsu.serve.cli.worker_log import _LogStreamer, _post_log, _TeeLogBus
from bajutsu.serve.cli.worker_upload import PresignedWorkerIO
from bajutsu.serve.cli.worker_workspace import _BATCH_JOBS_DIR, _GroupDir, _GroupDirs, _SlotDirs
from bajutsu.serve.operations.worker import (
    MAX_LEASE_JOBS,
)
from bajutsu.serve.server.worker_job import CancelRelay as _CancelRelay

_logger = logging.getLogger("bajutsu.worker")


def _serve_slots(
    *,
    url: str,
    auth_token: str | None,
    worker_id: str,
    caps: list[str],
    work: Path,
    poll_interval: float,
    heartbeat_interval: float,
    worker_file: Path | None,
    slots: int,
    shutdown: _SlotShutdown,
    stopped: Callable[[], bool],
    environment: str,
    lease_bundle: Callable[..., list[dict[str, Any]]] | None = None,
    run_job: Callable[..., tuple[dict[str, Any] | None, bool, Path]] | None = None,
) -> None:
    """Lease jobs into at most *slots* concurrent slots until stopped; the slot model (BE-0448).

    A job counts against *slots* from its lease until its result is posted, so a slot that is only
    uploading evidence frees its place, and no lease request goes out while every place is taken.
    Each request asks for every free place, which the control plane fills from one `run-set` group
    when it can (BE-0484). The
    slot's own heartbeat keeps the worker live meanwhile, so its advertised set never changes. Each
    slot runs on a thread of its own, in a workspace no other running or uploading job shares.

    Once *stopped* answers True or *shutdown* is requested, the loop leases nothing more and lets
    every in-flight lease lapse (`_SlotShutdown`). It then waits for the slots to end: those uploading
    finish, and the others leave their runs. A second SIGINT ends the wait at once.
    """
    places = threading.Condition()
    busy = 0
    dirs = _SlotDirs(work)
    groups = _GroupDirs(work)
    threads: list[threading.Thread] = []

    def free() -> None:
        nonlocal busy
        with places:
            busy -= 1
            places.notify_all()

    slot: dict[str, Any] = {
        "dirs": dirs,
        "groups": groups,
        "free": free,
        "shutdown": shutdown,
        "url": url,
        "auth_token": auth_token,
        "worker_id": worker_id,
        "heartbeat_interval": heartbeat_interval,
        "worker_file": worker_file,
        "environment": environment,
        "run_job": run_job,
    }

    try:
        while not (stopped() or shutdown.stopping):
            with places:
                free_slots = slots - busy
                if free_slots <= 0:
                    places.wait(timeout=poll_interval)
                    continue
            # The control plane refuses a larger ask; the slots past it fill on the next poll.
            bodies = (lease_bundle or _lease_bundle)(
                url, auth_token, worker_id, caps, min(free_slots, MAX_LEASE_JOBS), environment
            )
            if not bodies:
                time.sleep(poll_interval)
                continue
            for body in bodies:
                with places:
                    busy += 1
                thread = threading.Thread(
                    target=_run_slot, kwargs={"body": body, **slot}, daemon=True
                )
                try:
                    thread.start()
                except BaseException:
                    free()  # no slot ever owned the place, so give it back here
                    raise
                threads = [t for t in threads if t.is_alive()] + [thread]
    finally:
        # Whatever ends the loop, an exception included, the leases in flight lapse as on a stop.
        shutdown.request()
        for thread in threads:
            while thread.is_alive() and not shutdown.now:
                thread.join(timeout=0.2)


def _run_slot(
    *,
    body: dict[str, Any],
    dirs: _SlotDirs,
    groups: _GroupDirs,
    free: Callable[[], None],
    shutdown: _SlotShutdown,
    url: str,
    auth_token: str | None,
    worker_id: str,
    heartbeat_interval: float,
    worker_file: Path | None,
    environment: str,
    run_job: Callable[..., tuple[dict[str, Any] | None, bool, Path]] | None = None,
) -> None:
    """Run one leased job in a slot of its own, and give its place back once its result is posted.

    The slot owns everything the job touches: its workspace directory, log bus, live-log streamer,
    heartbeat, and cancel relay. Its *lost* flag is the one `_SlotShutdown` sets to let the lease
    lapse. The place is freed exactly once, after the result post or, when nothing is posted, at the
    end.
    """
    freed = False

    def post_done() -> None:
        nonlocal freed
        if not freed:
            freed = True
            free()

    # Read inside the try, so a malformed lease body still gives the place back.
    job_id = str(body.get("job_id"))
    slot_work: Path | None = None
    group: _GroupDir | None = None
    lost = threading.Event()
    try:
        spec = dict(body["spec"])
        # The lease names the job's group apart from its spec (BE-0484); the provider shares the
        # job's uploads under them. An override job runs from a tree of its own
        # (`_override_workspace`) whose binary the group's compatibility key does not digest, so it
        # shares neither the group's uploads nor its staging directory.
        if spec.get("overrides") is None:
            spec.update({k: body[k] for k in _SHARE_FIELDS if body.get(k)})
        typer.echo(f"  leased job {job_id}")
        slot_work = dirs.acquire()
        # A job that ships its files stages them with its group's; a bundle's tree already holds
        # every scenario of the target, and only a batch run packages the group's directory.
        if (
            spec.get("group_id")
            and spec.get("materials")
            and spec.get("bundle") is None
            and environment in BATCH_PROVIDERS
        ):
            try:
                group = groups.acquire(str(spec["group_id"]))
            except (OSError, RuntimeError):
                # Staged alone, the job is still correct; it only loses the group's shared package.
                _logger.warning("job %s runs without its group's directory", job_id, exc_info=True)
        io = PresignedWorkerIO(
            url=url,
            auth_token=auth_token,
            job_id=job_id,
            worker_id=worker_id,
            baseline_urls=body.get("baseline_urls"),
        )
        relay = _CancelRelay()
        post = functools.partial(
            _post_log, url, worker_id, job_id, auth_token, relay=relay, lost=lost
        )
        streamer = _LogStreamer(post)
        shutdown.attach(lost)
        try:
            result, abandoned, job_work = (run_job or _run_with_heartbeat)(
                spec,
                job_id=job_id,
                work=slot_work,
                bundle_urls=body.get("bundle_urls"),
                override_urls=_override_urls(body),
                batch_run_arn=body.get("batch_run_arn"),
                app_url=body.get("app_url"),
                bus=_TeeLogBus(streamer.add),
                url=url,
                worker_id=worker_id,
                auth_token=auth_token,
                heartbeat_interval=heartbeat_interval,
                io=io,
                worker_config=worker_file,
                streamer=streamer,
                secret_env=_lease_secret_env(body),
                cancel=relay,
                environment=environment,
                lost=lost,
                claim_check=functools.partial(
                    _claim_refusal, body.get("capabilities"), worker_file
                ),
                group=group,
            )
        finally:
            shutdown.detach(lost)
        _finish_job(
            url=url,
            auth_token=auth_token,
            worker_id=worker_id,
            job_id=job_id,
            spec=spec,
            outcome=(result, abandoned, job_work),
            on_posted=post_done,
        )
    except Exception:  # one slot's failure never takes the worker, or its other slots, down
        _logger.exception("slot for job %s failed", job_id)
    finally:
        # First, so a failing cleanup below never leaves the group's directory held.
        if group is not None:
            groups.release(group)
        post_done()
        if slot_work is not None:
            # The slot held this one job, so every cloud-batch tree under it is this job's: removed
            # on every exit, a failed run included, before the directory goes back to the pool.
            shutil.rmtree(slot_work / _BATCH_JOBS_DIR, ignore_errors=True)
            dirs.release(slot_work)


class _SlotShutdown:
    """What a stop signal does to a slot worker: stop leasing, and let in-flight leases lapse (BE-0448).

    Unlike `_CurrentJob`, it cancels nothing. Each in-flight slot's lease is treated as lost: the
    slot stops its heartbeat and posts nothing, so the lease lapses and the job is re-leased. A run
    whose ARN the server holds keeps running, and a restart or another worker resumes it; a run whose
    ARN the server does not hold yet is stopped, since nobody could resume it. A second SIGINT ends
    the wait for the slots at once (`kill`). It serves `cancel_on_signals` as the child.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._slots: set[threading.Event] = set()
        self._stopping = threading.Event()
        self._now = threading.Event()

    @property
    def stopping(self) -> bool:
        """Whether a stop was requested: the worker leases nothing more."""
        return self._stopping.is_set()

    @property
    def now(self) -> bool:
        """Whether a second SIGINT asked the worker not to wait for its slots."""
        return self._now.is_set()

    def attach(self, lost: threading.Event) -> None:
        """Track a slot's *lost* flag, setting it at once when a stop came first."""
        with self._lock:
            self._slots.add(lost)
            stopping = self.stopping
        if stopping:
            lost.set()

    def detach(self, lost: threading.Event) -> None:
        """Stop tracking a slot whose job has ended."""
        with self._lock:
            self._slots.discard(lost)

    def request(self) -> None:
        """Stop leasing, and let the lease of every in-flight slot lapse."""
        with self._lock:
            self._stopping.set()
            slots = list(self._slots)
        for lost in slots:
            lost.set()

    def pgid(self) -> int | None:
        """No process group: a slot submits to a device cloud and spawns no run of its own."""
        return None

    def spawning(self) -> bool:
        """Never: no child is on its way."""
        return False

    def kill(self) -> None:
        """Stop waiting for the slots."""
        self._now.set()
