"""A wall clock a test moves by hand, for stores that take their clock as an argument."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta


class FakeUtcClock:
    """Reads as `start` until `at` moves it to a number of seconds after `start`."""

    def __init__(self, start: datetime = datetime(2026, 1, 1, tzinfo=UTC)) -> None:
        self.start = start
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def at(self, seconds: float) -> None:
        self.now = self.start + timedelta(seconds=seconds)
