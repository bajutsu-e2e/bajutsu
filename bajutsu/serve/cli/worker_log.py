"""Shipping a leased job's log: the live stream, the relays, and ``console.log`` (BE-0449)."""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from bajutsu.common.evidence.redaction import LineCredentialMasker, Redactor
from bajutsu.common.evidence.sink import RunArtifactWriter
from bajutsu.common.handoff import REQUEST_LINE_PREFIX
from bajutsu.common.run_identity.step_chain import CHAIN_LINE_PREFIX
from bajutsu.common.run_meta.files import DEFAULT_RUNS_DIR
from bajutsu.serve import InMemoryLogBus
from bajutsu.serve.cli import worker_http
from bajutsu.serve.cli.worker_devices import JobDevices
from bajutsu.serve.cli.worker_lease import _abandon_run
from bajutsu.serve.jobs import _runs_dir_of
from bajutsu.serve.operations.worker import (
    WORKER_LOG_BATCH_BYTES,
    WORKER_LOG_MAX_LINE_CHARS,
    WORKER_LOG_MAX_LINES,
)
from bajutsu.serve.server.worker_job import CancelRelay as _CancelRelay
from bajutsu.serve.state import Job

_logger = logging.getLogger("bajutsu.worker")


# How often a leased job's new log lines are posted to the control plane (BE-0449): short enough
# that the browser's console reads as live, long enough that a chatty run sends a batch, not a
# request per line.
DEFAULT_LOG_FLUSH_INTERVAL = 1.0

# How long a run that prints nothing goes before an empty log post asks whether it was cancelled.
_LOG_IDLE_POLL = 3.0

# Per-request timeout for one log batch, so a stalled control plane delays the live console and
# never the job; the final flush before the result post waits at most this long per batch.
_LOG_POST_TIMEOUT = 10.0

# The most time the last flush after a job may spend, so a slow control plane delays the result
# post by seconds rather than by one timeout per pending batch.
_LOG_FINAL_FLUSH_BUDGET = 5.0

# The shortest timeout the final flush gives a post, so a budget that is all but spent can still
# deliver the omitted-lines notice.
_LOG_MIN_POST_TIMEOUT = 1.0

# The pause between the final flush's tries of a post that failed for a transient reason.
_LOG_RETRY_DELAY = 0.5

# Lines that may wait to post before the oldest are dropped, so a run that prints faster than the
# control plane accepts cannot grow the worker's memory without bound. Twenty full batches.
_LOG_MAX_PENDING = 10_000

# Gateway timeouts: the control plane may have accepted the batch and only its answer was lost, so,
# as for a post with no answer at all, sending it again could show the lines twice.
_LOG_ANSWER_LOST = frozenset({504, 524})

# Statuses that mean the control plane predates the log route, so no later post can succeed.
_LOG_ROUTE_ABSENT = frozenset({401, 404, 405})


class _LogStreamer:
    """Posts a leased job's log lines to the control plane in batches while it runs (BE-0449).

    Best-effort by design: the uploaded ``console.log`` is the durable copy, so nothing here can
    fail or hold up the job. A batch that fails with a 5xx stays queued, within the pending cap, for
    the next flush. A post with no answer (or a gateway timeout) is not sent again, because the
    route is not idempotent. Lines the streamer gives up on are counted, and a later post says how
    many. A 409 means the lease is gone, as on the heartbeat: `lost` turns True and no further line
    is sent. A control plane older than the log route (404 / 405, or 401 from a gate that does not
    know it) turns the streamer off for the rest of the job. *post* is called with one batch and a
    ``timeout`` in seconds, and returns the HTTP status, or None when the request did not complete.
    *clock* bounds the final flush, *sleep* paces its retries, and both are injectable for tests.
    """

    def __init__(
        self,
        post: Callable[..., int | None],
        *,
        clock: Callable[[], float] = time.monotonic,
        max_pending: int = _LOG_MAX_PENDING,
        sleep: Callable[[float], None] = time.sleep,
        idle_poll: float | None = None,
    ) -> None:
        self._post = post
        # None reads the module default when the flusher checks it.
        self._idle_poll = idle_poll
        self._sleep = sleep
        self._clock = clock
        self._max_pending = max_pending
        # One masker for the whole job, so a private key block spanning two lines (or two batches)
        # stays masked to its END line.
        self._masker = LineCredentialMasker()
        self._lock = threading.Lock()  # guards `_pending`, the counts, and the masker
        # Held for a whole flush, so the timed flusher and the final flush never interleave
        # batches and the server receives lines in the order the run printed them.
        self._flushing = threading.Lock()
        self._pending: list[str] = []
        self._dropped = 0  # lines discarded because the control plane fell behind
        self._omitted = 0  # lines given up on that the live log has not been told about
        self._lost = threading.Event()
        self._disabled = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def lost(self) -> bool:
        """Whether the log route answered 409: the lease is no longer this worker's."""
        return self._lost.is_set()

    @property
    def dropped(self) -> int:
        """How many lines were discarded because more than the pending cap waited to post."""
        with self._lock:
            return self._dropped

    def add(self, line: str) -> None:
        """Queue one line for the next flush, masked and cut to the server's line length."""
        if self._lost.is_set() or self._disabled.is_set():
            return
        with self._lock:
            self._pending.append(self._masker.mask(line)[:WORKER_LOG_MAX_LINE_CHARS])
            self._trim()

    def _trim(self) -> None:
        """Cut the queue to its cap; the caller holds `_lock`."""
        overflow = len(self._pending) - self._max_pending
        if overflow > 0:
            # Keep the newest lines: a live console is about what the run does now.
            del self._pending[:overflow]
            self._dropped += overflow
            self._omitted += overflow

    def _requeue(self, lines: list[str]) -> None:
        """Put unsent *lines* back ahead of what arrived since, to post in the order printed."""
        with self._lock:
            self._pending[:0] = lines
            self._trim()

    def flush(self, *, deadline: float | None = None) -> None:
        """Post every queued line, in batches the server accepts, until *deadline* on the clock.

        A post refused for what it holds counts its lines as omitted and the flush carries on.
        Without a deadline a 5xx or an unanswered post ends the flush, and the next one carries
        on. With one, an unanswered post (a 504 or 524 too) is not resent, any other 5xx is
        retried until the deadline, and what is then left is reported as omitted.
        """
        with self._flushing:
            with self._lock:
                batch, self._pending = self._pending, []
            self._report_omitted(deadline)
            start = 0
            while start < len(batch):
                if self._lost.is_set() or self._disabled.is_set():
                    return
                if deadline is None and self._stop.is_set():
                    # A background flush yields to `stop`: the rest goes back to the front of the
                    # queue for the final flush, which posts it within its own budget, so `stop`
                    # never waits on a long backlog here.
                    self._requeue(batch[start:])
                    return
                if deadline is not None and self._clock() >= deadline:
                    _logger.warning(
                        "log flush ran out of time; dropping %d lines", len(batch) - start
                    )
                    with self._lock:
                        self._omitted += len(batch) - start
                    break
                end = _post_end(batch, start)
                code = self._send(batch[start:end], deadline)
                if code is not None and code >= 500 and code not in _LOG_ANSWER_LOST:
                    if deadline is None:
                        self._requeue(batch[start:])
                        return
                    self._sleep(min(_LOG_RETRY_DELAY, max(0.0, deadline - self._clock())))
                    continue
                if code != 200 and code != 409 and code not in _LOG_ROUTE_ABSENT:
                    # Refused for what it holds, or unanswered and perhaps already published:
                    # either way it is not sent again.
                    with self._lock:
                        self._omitted += end - start
                    if deadline is None and (code is None or code in _LOG_ANSWER_LOST):
                        # Keep the backlog for a control plane that answers.
                        self._requeue(batch[end:])
                        return
                start = end
            if deadline is not None:
                self._report_omitted(deadline)

    def _send(self, lines: list[str], deadline: float | None) -> int | None:
        """Post one batch, acting on the answers that end the stream."""
        timeout = _LOG_POST_TIMEOUT
        if deadline is not None:
            # The final flush's posts share its budget: the lease is no longer renewed by then.
            timeout = min(timeout, max(_LOG_MIN_POST_TIMEOUT, deadline - self._clock()))
        code = self._post(lines, timeout=timeout)
        if code == 409:
            self._lost.set()
        elif code in _LOG_ROUTE_ABSENT:
            _logger.warning(
                "the control plane has no worker log route (HTTP %s); "
                "streaming the live log is off for this job",
                code,
            )
            self._disabled.set()
        return code

    def _report_omitted(self, deadline: float | None) -> None:
        """Tell the live log how many lines it is missing; the count stays until a post lands."""
        with self._lock:
            count = self._omitted
        if not count or self._lost.is_set() or self._disabled.is_set():
            return
        if self._send([f"[{count} lines omitted from the live log]"], deadline) == 200:
            with self._lock:
                self._omitted -= count

    def start(self, interval: float) -> None:
        """Flush every *interval* seconds on a background thread until `stop`."""
        self._thread = threading.Thread(target=self._run, args=(interval,), daemon=True)
        self._thread.start()

    def stop(self, *, flush: bool, budget: float = _LOG_FINAL_FLUSH_BUDGET) -> None:
        """End the background flushes, then post what is still queued when *flush* is True.

        A post already in flight finishes first; the final flush then spends about *budget*
        seconds, plus at most `_LOG_MIN_POST_TIMEOUT` for each post started as it runs out.
        """
        self._stop.set()
        if self._thread is not None:
            self._thread.join()
        if flush:
            self.flush(deadline=self._clock() + budget)
        if self.dropped:
            _logger.warning("the live log dropped %d lines it could not post in time", self.dropped)

    def _run(self, interval: float) -> None:
        quiet = 0.0
        while not self._stop.wait(interval):
            with self._lock:
                waiting = bool(self._pending)
            self.flush()
            quiet = 0.0 if waiting else quiet + interval
            idle_poll = _LOG_IDLE_POLL if self._idle_poll is None else self._idle_poll
            if quiet >= idle_poll and not (self._lost.is_set() or self._disabled.is_set()):
                quiet = 0.0
                self._send([], None)


def _post_end(batch: list[str], start: int) -> int:
    """Where the post beginning at *start* ends: within the server's line count and body size.

    Sized the way `post_json` encodes the lines, so a batch heavy in escaped characters is split
    before the server would refuse its body. A post always carries at least one line, and one line
    cut to `WORKER_LOG_MAX_LINE_CHARS` always fits.
    """
    end = min(len(batch), start + WORKER_LOG_MAX_LINES)
    size = 0
    for i in range(start, end):
        size += len(json.dumps(batch[i])) + 2  # the quoted line and its ", " separator
        if size > WORKER_LOG_BATCH_BYTES and i > start:
            return i
    return end


class _TeeLogBus(InMemoryLogBus):
    """The worker's log buffer, which also hands each line to the live stream (BE-0449).

    The buffer still becomes ``console.log`` after the run, unchanged. A handoff request line
    (BE-0179) stays out of the live log: it goes to *on_request* instead, the handoff relay that
    carries it to the page on a route of its own and brings the person's answer back (unit 8).
    """

    def __init__(self, on_line: Callable[[str], None]) -> None:
        super().__init__()
        self._on_line = on_line
        # Set by `_run_with_heartbeat` once the job's handoff relay exists; until then, and for a
        # job with no relay, a request line is dropped.
        self.on_request: Callable[[str], None] | None = None
        # The relay of a supervised run's step hashes (BE-0581): a chain line goes there and nowhere
        # else, so it neither reaches the live log nor fills `console.log`.
        self.on_chain: Callable[[str], None] | None = None

    def publish(self, job_id: str, line: str) -> None:
        if self._relay_chain(line):
            return
        super().publish(job_id, line)
        self._tee([line])

    def publish_many(self, job_id: str, lines: list[str]) -> None:
        lines = [line for line in lines if not self._relay_chain(line)]
        super().publish_many(job_id, lines)
        self._tee(lines)

    def _relay_chain(self, line: str) -> bool:
        """Hand a step-hash line to the chain relay; whether *line* was one (BE-0581)."""
        if not line.startswith(CHAIN_LINE_PREFIX):
            return False
        if self.on_chain is not None:
            self.on_chain(line)
        return True

    def _tee(self, lines: list[str]) -> None:
        for line in lines:
            if not line.startswith(REQUEST_LINE_PREFIX):
                self._on_line(line)
            elif self.on_request is not None:
                self.on_request(line)


def _post_relay(
    url: str,
    worker_id: str,
    job_id: str,
    auth_token: str | None,
    path: str,
    body: dict[str, Any],
    *,
    timeout: float = _LOG_POST_TIMEOUT,
) -> tuple[int | None, Any]:
    """Post one relay request for the job (BE-0449 unit 8); ``(None, None)`` when it failed.

    The relays are best effort, like the live log: a failure is logged and never reaches the job.
    """
    try:
        return worker_http.post_json(
            f"{url}{path}",
            {"worker_id": worker_id, "job_id": job_id, **body},
            token=auth_token,
            timeout=timeout,
        )
    except Exception as e:  # noqa: BLE001  # a relay post must never reach the job, whatever went wrong
        _logger.warning("relay post %s failed for job %s: %s", path, job_id, e)
        return None, None


def _post_log(
    url: str,
    worker_id: str,
    job_id: str,
    auth_token: str | None,
    lines: list[str],
    *,
    timeout: float = _LOG_POST_TIMEOUT,
    relay: _CancelRelay | None = None,
    lost: threading.Event | None = None,
) -> int | None:
    """Post one batch of log lines; the HTTP status, or None when the post failed (logged).

    A reply carrying ``cancel`` cancels the run through *relay*, and a 409 sets *lost* first.
    """
    try:
        code, body = worker_http.post_json(
            f"{url}/api/worker/log",
            {"worker_id": worker_id, "job_id": job_id, "lines": lines},
            token=auth_token,
            timeout=timeout,
        )
    except Exception as e:  # noqa: BLE001  # a live-log post must never reach the job, whatever went wrong
        _logger.warning("log post failed for job %s; dropping %d lines: %s", job_id, len(lines), e)
        return None
    if code not in (200, 409):
        _logger.warning("log post for job %s answered HTTP %s; dropping it", job_id, code)
    if code == 409:
        _abandon_run(relay, lost)
    elif relay is not None and isinstance(body, dict) and body.get("cancel") is True:
        relay.request()
    return code


def _finish_job_log(work: Path, bus: InMemoryLogBus, devices: JobDevices | None, job: Job) -> None:
    """Complete the job's log before the run tree uploads: console.log travels with it and is the
    durable copy the server's log stream falls back to (BE-0449)."""
    if devices is not None:
        devices.report_problems()
    _write_job_console_log(work, bus, job)


def _write_job_console_log(work: Path, bus: InMemoryLogBus, job: Job) -> None:
    """`_write_console_log` for a finished job, when it produced a run.

    The file goes into the runs directory the run wrote, which is the workspace's for a job that
    shipped its files, and the server's own for a local start's run that names it by path (BE-0449),
    where the server reads it without an upload.
    """
    if job.run_id:
        runs = _runs_dir_of(job.cmd, job.cwd or work)
        _write_run_console_log(runs / job.run_id, bus, job.id)


def _write_console_log(work: Path, run_id: str, bus: InMemoryLogBus, job_id: str) -> None:
    """Write the job's buffered log to runs/<run_id>/console.log under *work* for upload."""
    _write_run_console_log(work / DEFAULT_RUNS_DIR / run_id, bus, job_id)


def _write_run_console_log(run_dir: Path, bus: InMemoryLogBus, job_id: str) -> None:
    """Write the job's buffered log to *run_dir*/console.log.

    The log is whatever the run printed, so it goes through the sink like every other run artifact
    (BE-0331). The redactor is inert here and only the sink's pattern backstop, which needs no
    configuration, reaches this text; the run masks its own `${secrets.X}` values as it prints them.
    """
    if not run_dir.is_dir():
        return
    lines = list(bus.stream(job_id, timeout=0.0))
    if not lines:
        return
    RunArtifactWriter(run_dir, Redactor(None)).write_text(
        "console.log",
        # The bus carries lines without their newline (`jobs.py` strips it), and a viewer that
        # missed the live stream replays this file line by line.
        "".join(line if line.endswith("\n") else f"{line}\n" for line in lines if line is not None),
    )
