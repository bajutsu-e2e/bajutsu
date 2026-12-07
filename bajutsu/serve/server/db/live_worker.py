"""One live worker as the seam reports it (BE-0558)."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class LiveWorker:
    """A worker seen within the lease timeout, with the jobs it holds."""

    id: str
    capabilities: list[str]
    last_seen_seconds_ago: float
    leased_jobs: list[str] = field(default_factory=list)
