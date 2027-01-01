"""Live-log Server-Sent Events serve operations (BE-0127)."""

from __future__ import annotations

import json
import zlib
from collections.abc import Generator, Iterator

from bajutsu.common.handoff import REQUEST_LINE_PREFIX
from bajutsu.serve.logbus import ARTIFACT_LINE_PREFIX, BATCH, Pause, Turn, blocking
from bajutsu.serve.operations._common import awaiting_human, may_read_org, no_worker_notice
from bajutsu.serve.state import Job, ServeState

# How long an idle stream waits before it sends a `:keepalive` comment: short enough to stay under a
# reverse proxy's idle timeout (BE-0015).
SSE_KEEPALIVE = 15.0


def _classify(line: str) -> tuple[str, str]:
    """A bus line as an ``(event, data)`` pair: a handoff request (BE-0179) becomes a
    ``human-request`` event carrying just its JSON payload, a live artifact snapshot (BE-0449) an
    ``artifact`` event carrying ``{"name", "data"}``; every other line is a ``log``."""
    if line.startswith(REQUEST_LINE_PREFIX):
        return ("human-request", line[len(REQUEST_LINE_PREFIX) :])
    if line.startswith(ARTIFACT_LINE_PREFIX):
        return ("artifact", line[len(ARTIFACT_LINE_PREFIX) :])
    return ("log", line)


def format_sse(event: str, data: str, *, event_id: str | None = None) -> str:
    """One Server-Sent Event frame. *data* is split on line breaks into one ``data:`` line each,
    ended by a single blank line so the browser dispatches it. Splitting matters: a value with an
    embedded newline (a multi-line or crafted log line) would otherwise inject extra SSE fields
    (e.g. a fake ``event:``), and a LogBus line's trailing newline would add a stray blank line."""
    body = "".join(f"data: {line}\n" for line in data.splitlines()) or "data: \n"
    head = f"id: {event_id}\n" if event_id is not None else ""
    return f"{head}event: {event}\n{body}\n"


def job_sse(
    state: ServeState,
    job_id: str,
    *,
    keepalive: float = SSE_KEEPALIVE,
    last_event_id: str | None = None,
    actor: str | None = None,
    machine_org: str | None = None,
) -> Generator[str] | None:
    """`job_sse_steps` with its waits sat out on the calling thread, for a thread-per-request
    server and for reading a finished job's stream whole."""
    steps = job_sse_steps(
        state,
        job_id,
        keepalive=keepalive,
        last_event_id=last_event_id,
        actor=actor,
        machine_org=machine_org,
    )
    return None if steps is None else blocking(steps)


def job_sse_steps(
    state: ServeState,
    job_id: str,
    *,
    keepalive: float = SSE_KEEPALIVE,
    last_event_id: str | None = None,
    actor: str | None = None,
    machine_org: str | None = None,
) -> Generator[str | Pause] | None:
    """The job's log as ready-to-send SSE strings — `log` frames, a terminal `done` frame, and a
    ``:keepalive`` comment whenever the stream is idle for *keepalive* seconds (so a reverse proxy
    won't drop the connection during a quiet stretch) — with a `Pause` wherever it has to wait, or
    None if the job is unknown or outside the caller's orgs (BE-0015, BE-0425).

    A `notice` frame says when a queued job has no live worker, and again when that ends (BE-0449).
    Every line's frame carries an ``id``, and *last_event_id* (the browser's ``Last-Event-ID``) asks
    to resume after it. When the log no longer begins with the lines that id covers, a `reset` frame
    tells the page to clear its pane, and the log is sent from the start.
    A generator so the caller can ``close()`` it to stop the underlying stream on a disconnect."""
    job = state.find_job(job_id)
    # Checked once, before the first frame: the caller's org is fixed for the request, and refusing
    # up front lets each backend answer an ordinary 404 instead of an error inside an open stream.
    if job is None or not may_read_org(state, job.org, actor, machine_org):
        return None
    return _job_sse_frames(state, job, job_id, keepalive, _parse_event_id(last_event_id))


def _job_sse_frames(
    state: ServeState,
    job: Job,
    job_id: str,
    keepalive: float,
    after: tuple[int, int] | None,
) -> Generator[str | Pause]:
    # The no-worker notice (BE-0449) is sent when the stream opens and re-read on every idle beat,
    # and a `notice` event carries each change, so the page shows it while the job waits and drops
    # it once a worker takes the job. A line arriving means a worker is running it, so it clears too.
    notice = no_worker_notice(state, job)
    if notice is not None:
        yield _notice_frame(notice)
    log = _Resumable(after)
    for line in state.logbus.steps(job_id, timeout=keepalive):
        if line is None:
            # Idle with fewer lines than the page already has: its copy is not this log's start.
            yield from log.flush()
            current = no_worker_notice(state, job)
            if current != notice:
                notice = current
                yield _notice_frame(notice)
            yield ":keepalive\n\n"
            continue
        if not isinstance(line, str):
            yield line
            continue
        if notice is not None:
            notice = None
            yield _notice_frame(None)
        yield from log.take(line, drop=_stale_request(state, job, line))
        if log.withholding_a_batch():
            yield Turn()
    yield from log.flush()
    yield format_sse("done", _terminal_payload(state, job, job_id))


class _Resumable:
    """Numbers a log's frames, and withholds those a reconnecting page already has.

    An id is the line count and a running checksum of those lines, not a bus offset: a reconnect can
    land on a log with other content (another replica, a restart, the uploaded ``console.log``), and
    an offset alone would then skip or repeat lines.
    """

    def __init__(self, after: tuple[int, int] | None) -> None:
        self._after = after
        self._count = 0
        self._crc = 0
        self._held: list[str] = []  # frames withheld until the page's position is confirmed

    def take(self, line: str, *, drop: bool) -> Iterator[str]:
        """The frames to send now that *line* is read; none for one dropped or already held."""
        self._count += 1
        # Line endings differ between the live lines and `console.log`, so they are not compared.
        text = line.rstrip("\r\n") + "\n"
        self._crc = zlib.crc32(text.encode("utf-8", "surrogatepass"), self._crc)
        event_id = f"{self._count}-{self._crc:08x}"
        frame = None if drop else format_sse(*_classify(line), event_id=event_id)
        if self._after is None:
            if frame is not None:
                yield frame
            return
        if frame is not None:
            self._held.append(frame)
        count, crc = self._after
        if self._count < count:
            return
        if self._crc == crc:
            self._after, self._held = None, []
        else:
            yield from self.flush()

    def withholding_a_batch(self) -> bool:
        """Whether another `BATCH` lines went by with their frames withheld, which `drive`'s bound
        on frames cannot see."""
        return self._after is not None and self._count % BATCH == 0

    def flush(self) -> Iterator[str]:
        """Give up on resuming: a `reset` and the withheld frames, if any were withheld."""
        if self._after is None or not self._held:
            return  # nothing to replace the page's copy with, so leave it alone
        held, self._after, self._held = self._held, None, []
        yield format_sse("reset", "")
        yield from held


def _parse_event_id(value: str | None) -> tuple[int, int] | None:
    """The ``(count, checksum)`` of a ``Last-Event-ID``, or None to send the log from the start."""
    count, _, crc = (value or "").partition("-")
    try:
        parsed = int(count), int(crc, 16)
    except ValueError:
        return None
    return parsed if parsed[0] > 0 else None


def _terminal_payload(state: ServeState, job: Job, job_id: str) -> str:
    """The job's terminal status (JSON): the worker-recorded view on the bus (server backend), else
    the local Job's (BE-0015 W2). The stream has ended, so `close` ran and any final payload is set.
    Lines are omitted — they already arrived as `log` events, so the done payload needn't repeat
    them."""
    final = state.logbus.final(job_id)
    return final if final is not None else json.dumps(job.view(include_lines=False))


def _stale_request(state: ServeState, job: Job, line: str) -> bool:
    """Whether *line* is a handoff request the job no longer waits on (BE-0449).

    The bus replays a job's whole backlog to a page that connects late or reconnects, and a request
    already answered, or one whose `record` stopped waiting, must not open the handoff pane again.
    A request is published after the job is marked waiting, so a live one always passes.
    """
    return line.startswith(REQUEST_LINE_PREFIX) and not awaiting_human(state, job)


def _notice_frame(notice: str | None) -> str:
    """A ``notice`` event: the job's current notice, or null once it no longer applies."""
    return format_sse("notice", json.dumps({"notice": notice}))
