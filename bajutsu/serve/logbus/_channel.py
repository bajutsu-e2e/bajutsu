"""One job's buffered lines and the subscribers waiting on them."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field


@dataclass
class _Channel:
    lines: list[str] = field(default_factory=list)
    closed: bool = False
    final: str | None = None  # terminal status payload recorded at close (a JSON view)
    cond: threading.Condition = field(default_factory=threading.Condition)
    wakers: set[Callable[[], None]] = field(default_factory=set)  # event loops awaiting a change

    def wake(self) -> None:
        """Wake every waiter, on a thread or on an event loop. Caller must hold ``cond``."""
        self.cond.notify_all()
        for waker in self.wakers:
            waker()
