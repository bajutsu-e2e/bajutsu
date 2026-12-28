"""Which queued jobs the concurrency caps hold, read from the jobs table (BE-0521)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

from .concurrency_caps import ConcurrencyCaps


@dataclass
class Slots:
    """The concurrency slots taken, counted as the jobs taking them are added."""

    total: int = 0
    by_org: Counter[str] = field(default_factory=Counter)
    by_actor: Counter[str] = field(default_factory=Counter)

    def take(self, org_id: str, actor: str | None) -> None:
        self.total += 1
        self.by_org[org_id] += 1
        if actor:
            self.by_actor[actor] += 1

    def blocks(self, caps: ConcurrencyCaps, org_id: str, actor: str | None) -> bool:
        """Whether a cap leaves no room for one more job of *org_id* and *actor*."""
        if caps.total > 0 and self.total >= caps.total:
            return True
        if caps.per_org > 0 and self.by_org[org_id] >= caps.per_org:
            return True
        return bool(actor and caps.per_user > 0 and self.by_actor[actor] >= caps.per_user)

    @classmethod
    def of(cls, jobs: Iterable[tuple[str, str | None]]) -> Slots:
        slots = cls()
        for org_id, actor in jobs:
            slots.take(org_id, actor)
        return slots


@dataclass(frozen=True)
class QuotaSnapshot:
    """The caps as they stand, where jobs wait in the table rather than in one server's memory.

    Attributes:
        slots: Taken by every leased job, and by each queued one the caps would let a live worker
            take now.
        held: Each queued plain job the caps hold back, mapped to its org.
        unserved: Each queued plain job no cap blocks and no live worker serves, mapped to its org.
            It takes no slot, so it blocks nobody, but it waits all the same.
        in_flight: Jobs per org that are leased or queued and not held.
        live: The capability sets of the live workers.
    """

    slots: Slots = field(default_factory=Slots)
    held: dict[str, str] = field(default_factory=dict)
    unserved: dict[str, str] = field(default_factory=dict)
    in_flight: Counter[str] = field(default_factory=Counter)
    live: tuple[tuple[str, ...], ...] = ()

    def waiting_in(self, org_id: str) -> int:
        """How many of *org_id*'s jobs wait, held at a cap or for a worker."""
        return sum(
            1 for jobs in (self.held, self.unserved) for org in jobs.values() if org == org_id
        )
