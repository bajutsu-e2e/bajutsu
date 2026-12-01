"""One request of a `parallel` step, as the report records it (BE-0522)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ParallelExchange:
    """When one child request started and how it ended.

    Evidence of whether the requests overlapped. Nothing on the verdict path reads the times.
    `status` is None when no response arrived, and `error` then holds the kind of the failure —
    never its message, which may carry a secret or a server name.
    """

    position: int = 0
    start_offset_s: float = 0.0
    duration_s: float = 0.0
    status: int | None = None
    error: str | None = None
