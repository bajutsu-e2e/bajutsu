"""A stand-in for the recorder and log-stream child processes that interval captures spawn."""

from __future__ import annotations

import time


class FakeProc:
    """A spawned child stand-in; `confirms` decides whether its stderr ever reports the start."""

    def __init__(self, *, confirms: bool = True) -> None:
        self.stopped_with: int | None = None
        self.stopped_timeout: float | None = None
        self.awaited: list[tuple[str, float]] = []
        self.awaited_stdout: list[float] = []
        self._confirms = confirms

    def signal(self, sig: int) -> None:
        self.stopped_with = sig

    def wait(self, timeout: float) -> None:
        self.stopped_timeout = timeout

    def await_stderr(self, needle: str, timeout: float) -> float | None:
        self.awaited.append((needle, timeout))
        return time.monotonic() if self._confirms else None

    def await_stdout(self, timeout: float) -> float | None:
        self.awaited_stdout.append(timeout)
        return time.monotonic() if self._confirms else None
