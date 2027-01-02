"""Keeping a lease alive while its job runs, and stopping the run when the lease is lost."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING
from urllib.error import URLError

from bajutsu.serve.cli import worker_http
from bajutsu.serve.server.worker_job import CancelRelay as _CancelRelay

if TYPE_CHECKING:
    from bajutsu.serve.cli.worker_log import _LogStreamer

_logger = logging.getLogger("bajutsu.worker")


# Heartbeat well under the control plane's default lease timeout (DEFAULT_LEASE_TIMEOUT_SECONDS) so
# a legitimately long run is never mistaken for a dead worker and reclaimed (BE-0016).
DEFAULT_HEARTBEAT_INTERVAL = 30.0


def _abandon_run(relay: _CancelRelay | None, lost: threading.Event | None) -> None:
    """Stop a run whose lease another worker may now hold; its result is dropped."""
    # *lost* first: a cloud-batch poll seeing both leaves the remote run to the new holder.
    if lost is not None:
        lost.set()
    if relay is not None:
        relay.request()


def _beat_and_stream(
    runner: threading.Thread,
    *,
    beat: Callable[[], int | None],
    interval: float,
    lost: threading.Event,
    streamer: _LogStreamer | None,
    log_flush_interval: float,
) -> bool:
    """`_beat_until_done`, with the live log flushed alongside; True when the lease was lost.

    The streamer is stopped whatever happens, so its thread never outlives the job. Its tail is
    posted here, before the caller posts the result, so the result route closes a stream that
    already holds every line; a heartbeat loop that raised or lost the lease posts no tail.
    """
    if streamer is None:
        return _beat_until_done(runner, beat=beat, interval=interval, lost=lost, streamer=None)
    abandoned: bool | None = None
    streamer.start(log_flush_interval)
    try:
        abandoned = _beat_until_done(
            runner, beat=beat, interval=interval, lost=lost, streamer=streamer
        )
    finally:
        streamer.stop(flush=abandoned is False)
    return abandoned or streamer.lost


def _beat_until_done(
    runner: threading.Thread,
    *,
    beat: Callable[[], int | None],
    interval: float,
    lost: threading.Event,
    streamer: _LogStreamer | None,
) -> bool:
    """Heartbeat every *interval* until *runner* ends; True when the lease was lost on the way.

    A 409 from the heartbeat or from the log route both mean another worker may now own the job.
    So does *lost* set from outside, by a slot worker's shutdown: the lease is left to lapse.
    """
    while runner.is_alive():
        runner.join(timeout=interval)
        if not runner.is_alive():
            return lost.is_set()
        if lost.is_set() or beat() == 409 or (streamer is not None and streamer.lost):
            lost.set()  # seen in time, this stops _run before it ever calls execute_job_spec
            runner.join()  # wait it out so this worker never runs two jobs at once
            return True
    # Reached when *runner* had already ended at the first check: a shutdown that set *lost* first
    # still leaves the lease to lapse, the same answer as the exit inside the loop.
    return lost.is_set()


def _heartbeat(
    url: str,
    worker_id: str,
    job_id: str,
    auth_token: str | None,
    interval: float,
    cancel: _CancelRelay,
    lost: threading.Event,
) -> int | None:
    """Renew the lease once; the HTTP status, or None on a transport failure (logged), which the
    loop rides out until the next beat.

    A reply carrying ``cancel`` stops the run through *cancel*, which still reports a cancelled
    result. A 409 sets *lost* as well: the lease is another worker's now, so the run stops and its
    result is dropped rather than posted.
    """
    try:
        code, beat = worker_http.post_json(
            f"{url}/api/worker/heartbeat",
            {"worker_id": worker_id, "job_id": job_id},
            token=auth_token,
            # Bounded by one interval: without a timeout a stalled connection blocks the loop
            # indefinitely and the lease lapses anyway — the failure the loop exists to prevent,
            # arriving through the renewal path itself.
            timeout=interval,
        )
    except (URLError, OSError) as e:
        _logger.warning("heartbeat failed for job %s: %s", job_id, e)
        return None
    if code == 200 and isinstance(beat, dict) and beat.get("cancel") is True:
        # The loop keeps heart-beating afterwards: the row stays leased while a `run` winds down
        # gracefully, and only this worker's cancelled result finishes it (BE-0449).
        cancel.request()
    elif code == 409:
        _abandon_run(cancel, lost)
    return code
