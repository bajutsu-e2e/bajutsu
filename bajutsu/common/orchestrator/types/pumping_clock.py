"""A clock whose pauses keep delivering browser events (BE-0565).

The synchronous Playwright API delivers an event only inside one of its calls, so a request the web
driver's header handler has paused waits for the next call. A plain sleep would hold every matching
request for its whole length, and an email wait could hold the request that sends the email. This
clock cuts each pause into short slices and hands them to the drivers that need events, in turn, so
a pause keeps its duration with any number of targets and adds no fixed wait of its own.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import Any

from .clock import Clock

# A paused request waits at most one slice for its driver's next call.
_SLICE_S = 0.1


class PumpingClock:
    """*inner*, with `sleep` routed through the live drivers that pump events."""

    def __init__(self, inner: Clock, drivers: Callable[[], Sequence[Any]]) -> None:
        self._inner = inner
        self._drivers = drivers

    def now(self) -> float:
        return self._inner.now()

    def sleep(self, seconds: float) -> None:
        # `is True`, so a driver that merely answers every attribute (a test double) never counts.
        pumping = [
            d for d in self._drivers() if getattr(d, "pumps_events", lambda: False)() is True
        ]
        if not pumping or seconds <= 0:
            self._inner.sleep(seconds)
            return
        slices = max(1, math.ceil(seconds / _SLICE_S))
        each = seconds / slices
        for i in range(slices):
            # Rotate who goes first, so no driver's requests wait behind the others' every slice.
            pumping[i % len(pumping)].idle(each)
