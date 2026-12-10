"""What a web target's context block put into the browser before the first step (BE-0529)."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class InjectedContext:
    """The names of one web target's injected sign-in state, never its values.

    Disclosed beside the verdict so a reader can tell a scenario that started signed in from one that
    drove a login. Names only: a cookie value is a live credential.
    """

    target: str
    cookies: list[str] = field(default_factory=list)
    # Whether a storage-state file seeded the context. The path is left out: a hand-written one may
    # name a directory the run's evidence has no reason to carry.
    storage_state: bool = False
