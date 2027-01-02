"""The seam a job's log lines travel from producer to live subscribers through."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Protocol

from .pause import Pause

# Marks a live artifact snapshot on a job's channel (BE-0449 unit 8): the worker of a crawl posts its
# growing screen map, and the server publishes it as one line under this prefix, which the event
# stream turns into an `artifact` event rather than a `log` line. The control characters keep it
# from colliding with narration, as the handoff request's own prefix does; a log line that starts
# with either is dropped before it reaches the bus, so a run cannot forge one.
ARTIFACT_LINE_PREFIX = "\x1eBAJUTSU-ARTIFACT\x1e"


class LogBus(Protocol):
    """Carries a job's log lines from producer to live subscribers."""

    def publish(self, job_id: str, line: str) -> None:
        """Append one log *line* to *job_id*'s channel."""

    def publish_many(self, job_id: str, lines: list[str]) -> None:
        """Append *lines* to *job_id*'s channel in order, as one write where the store allows."""

    def close(self, job_id: str, final: str | None = None) -> None:
        """Signal that no more lines will be published for *job_id* (the job finished), optionally
        recording its terminal status payload (a JSON view) for `final` to return."""

    def discard(self, job_id: str) -> None:
        """Forget *job_id*'s buffered lines and final payload, once nothing can read the job again."""

    def stream(self, job_id: str, *, timeout: float | None = None) -> Iterator[str | None]:
        """Yield the buffered backlog then any live lines, ending once the job is closed. With
        *timeout*, yield ``None`` as a heartbeat when no new line arrives within that many seconds
        and the job isn't closed — so a caller can emit a keepalive and check for a disconnect;
        without it, block until the next line or close (never yielding ``None``)."""

    def steps(self, job_id: str, *, timeout: float | None = None) -> Iterator[str | Pause | None]:
        """`stream` without the waiting: a `Pause` wherever `stream` would block, which the caller
        waits out before asking for the next item."""

    def final(self, job_id: str) -> str | None:
        """The terminal status payload recorded at `close`, or None if the job hasn't finished (or
        finished without one). Lets a control-plane replica read a worker-run job's result."""
