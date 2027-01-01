"""A post-completion LogBus for the server backend (BE-0106).

In the post-completion model the worker collects all output and uploads it as
``runs/<id>/console.log`` after the run finishes.  This LogBus bridges the existing ``/events``
SSE contract — a stream that a late subscriber can open, that yields periodic heartbeats while
the job is in flight, and that ends with the full log once the job completes.

``publish`` and ``close`` are no-ops: the worker never calls them (it writes to the object store
instead).  ``stream`` polls the jobs table for status; ``final`` reads the terminal result from
the jobs table.  The repository and artifact store are **injected**, so no SQLAlchemy or boto3 is
imported at the top.

The server no longer wires this bus on its own: `QueueLogBus` (BE-0449) extends it with the live
lines workers post, and keeps this read of ``console.log`` as its fallback."""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

from bajutsu.serve.logbus import Pause, Sleep, blocking
from bajutsu.serve.server.db import TERMINAL_JOB_STATUSES

if TYPE_CHECKING:
    from collections.abc import Callable

    from bajutsu.serve.artifacts import ArtifactStore
    from bajutsu.serve.server.db import Repository


class PostCompletionLogBus:
    """LogBus backed by the jobs table + object-store console.log (BE-0106).

    The worker uploads the run's full stdout as ``runs/<id>/console.log``; this bus serves it
    to the ``/events`` SSE endpoint after the job completes.  While the job is in flight, the
    stream yields periodic heartbeats so the connection stays alive.

    ``artifacts_fn`` is a callable that returns an `ArtifactStore` for a given org id, so the
    bus reads from the correct org-scoped prefix."""

    def __init__(
        self,
        repository: Repository,
        artifacts_fn: Callable[[str], ArtifactStore | None] | None = None,
        *,
        poll_interval: float = 2.0,
    ) -> None:
        self._repo = repository
        self._artifacts_fn = artifacts_fn
        self._poll = poll_interval
        self._finals: dict[str, str] = {}

    def publish(self, job_id: str, line: str) -> None:
        _ = job_id, line

    def publish_many(self, job_id: str, lines: list[str]) -> None:
        _ = job_id, lines

    def discard(self, job_id: str) -> None:
        self._finals.pop(job_id, None)

    def close(self, job_id: str, final: str | None = None) -> None:
        if final is not None:
            self._finals[job_id] = final

    def final(self, job_id: str) -> str | None:
        if job_id in self._finals:
            return self._finals[job_id]
        # Polled while a job runs, so the whole row is read only once it has something to answer.
        if self._repo.job_status(job_id) not in TERMINAL_JOB_STATUSES:
            return None
        info = self._repo.get_job(job_id)
        if info is not None:
            result: dict[str, Any] = info["result"]
            import json

            # Not cached: a replica reads jobs it never registered (BE-0521), and `discard` never
            # reaches those, so an entry per read would live as long as the process.
            return json.dumps(result)
        return None

    def stream(self, job_id: str, *, timeout: float | None = None) -> Iterator[str | None]:
        return blocking(self.steps(job_id, timeout=timeout))

    def steps(self, job_id: str, *, timeout: float | None = None) -> Iterator[str | Pause | None]:
        idle = 0.0
        while True:
            if self._repo.job_status(job_id) in TERMINAL_JOB_STATUSES:
                # The row can be gone by this second read; the job has finished either way, so the
                # stream ends rather than polling for a status that never comes back.
                info = self._repo.get_job(job_id)
                if info is not None:
                    yield from self._console_log_of(info, job_id)
                return
            yield Sleep(self._poll)
            if timeout is not None:
                idle += self._poll
                if idle >= timeout:
                    idle = 0.0
                    yield None

    def _console_log_of(self, info: dict[str, Any], job_id: str) -> list[str]:
        """The uploaded console.log of the finished job whose jobs-table row is *info*."""
        run_id = (info.get("result") or {}).get("runId")
        return self._read_console_log(info.get("org_id", ""), run_id or job_id)

    def _read_console_log(self, org_id: str, run_id: str) -> list[str]:
        if self._artifacts_fn is None:
            return []
        store = self._artifacts_fn(org_id)
        if store is None:
            return []
        content = store.open_bytes(f"{run_id}/console.log")
        if content is None:
            return []
        return content.decode("utf-8").splitlines(keepends=True)
