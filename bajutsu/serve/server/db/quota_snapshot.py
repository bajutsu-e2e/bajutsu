"""Which queued jobs the concurrency caps hold, read from the jobs table (BE-0521)."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from .concurrency_caps import ConcurrencyCaps


@dataclass(frozen=True)
class QuotaSnapshot:
    """The caps as they stand, where jobs wait in the table rather than in one server's memory.

    Attributes:
        holding: The org and actor of every job taking a slot: each leased one, and each queued one
            the caps would let a live worker take now.
        held: Each queued job the caps hold back, mapped to its org.
        in_flight: Jobs per org that are leased or queued and not held.
    """

    holding: tuple[tuple[str, str | None], ...] = ()
    held: dict[str, str] = field(default_factory=dict)
    in_flight: Counter[str] = field(default_factory=Counter)

    def blocks(self, caps: ConcurrencyCaps, org_id: str, actor: str | None) -> bool:
        """Whether one more job of *org_id* and *actor* would have to wait."""
        return caps_block(caps, self.holding, org_id, actor)

    def held_in(self, org_id: str) -> int:
        """How many of *org_id*'s jobs are held."""
        return sum(1 for org in self.held.values() if org == org_id)


def caps_block(
    caps: ConcurrencyCaps,
    holding: tuple[tuple[str, str | None], ...] | list[tuple[str, str | None]],
    org_id: str,
    actor: str | None,
) -> bool:
    """Whether a cap leaves no room for a job of *org_id* and *actor* beside *holding*."""
    if caps.total > 0 and len(holding) >= caps.total:
        return True
    if caps.per_org > 0 and sum(1 for org, _ in holding if org == org_id) >= caps.per_org:
        return True
    return bool(
        actor and caps.per_user > 0 and sum(1 for _, a in holding if a == actor) >= caps.per_user
    )
