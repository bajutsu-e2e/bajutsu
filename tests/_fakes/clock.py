"""A virtual replacement for a module's `time`."""

from __future__ import annotations

import time
from typing import Any


class VirtualClock:
    """A stand-in for a module's `time`: `sleep` advances `monotonic` instead of blocking.

    Everything else (`time()`, `perf_counter()`, ...) stays the real clock, so only a
    sleep-to-a-deadline loop is affected.
    """

    def __init__(self) -> None:
        self.now = time.monotonic()

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        # Never stand still: a zero poll under a clock that only sleep advances would spin forever.
        self.now += max(seconds, 0.001)

    def __getattr__(self, name: str) -> Any:
        return getattr(time, name)
