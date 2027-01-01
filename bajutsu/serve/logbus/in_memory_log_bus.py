"""The in-memory log bus, buffering each job's lines — serve's default."""

from __future__ import annotations

import asyncio
import contextlib
import threading
from collections import deque
from collections.abc import Iterator

from ._channel import _Channel
from .pause import Pause, blocking

# How many discarded jobs keep an empty ended stub channel (see `InMemoryLogBus.discard`).
_KEEP_DISCARDED = 10_000


class InMemoryLogBus:
    """Buffers each job's lines in memory — the default for `bajutsu serve`.

    The buffer (not a fire-and-forget pub/sub) is what lets a late subscriber replay the whole
    log; the server backend's `PostCompletionLogBus` gets the same property by reading the
    worker's uploaded console.log after the job completes.
    """

    def __init__(self) -> None:
        self._chans: dict[str, _Channel] = {}
        self._lock = threading.Lock()
        self._discarded: deque[str] = deque()

    def _chan(self, job_id: str) -> _Channel:
        with self._lock:
            return self._chans.setdefault(job_id, _Channel())

    def publish(self, job_id: str, line: str) -> None:
        ch = self._chan(job_id)
        with ch.cond:
            ch.lines.append(line)
            ch.wake()

    def publish_many(self, job_id: str, lines: list[str]) -> None:
        ch = self._chan(job_id)
        with ch.cond:
            ch.lines.extend(lines)
            ch.wake()

    def discard(self, job_id: str) -> None:
        """Release *job_id*'s buffered lines and leave an empty ended channel in their place.

        `stream` revives a missing id through `_chan`, so a reader arriving after the discard would
        park forever on a fresh open channel nothing will publish to. The ended stub makes it see
        an ended stream instead. Stubs are bounded: past `_KEEP_DISCARDED` the oldest is dropped.
        """
        with self._lock:
            old = self._chans.get(job_id)
            self._chans[job_id] = _Channel(closed=True)
            if job_id not in self._discarded:
                self._discarded.append(job_id)
            while len(self._discarded) > _KEEP_DISCARDED:
                self._chans.pop(self._discarded.popleft(), None)
        if old is not None:
            # A reader already waiting holds the old channel itself, so end that one too.
            with old.cond:
                old.closed = True
                old.wake()

    def close(self, job_id: str, final: str | None = None) -> None:
        ch = self._chan(job_id)
        with ch.cond:
            ch.closed = True
            if final is not None:
                ch.final = final
            ch.wake()

    def final(self, job_id: str) -> str | None:
        with self._lock:
            ch = self._chans.get(job_id)
        if ch is None:
            return None
        with ch.cond:  # `close` writes ch.final under this lock — read it the same way
            return ch.final

    def stream(self, job_id: str, *, timeout: float | None = None) -> Iterator[str | None]:
        return blocking(self.steps(job_id, timeout=timeout))

    def steps(self, job_id: str, *, timeout: float | None = None) -> Iterator[str | Pause | None]:
        ch = self._chan(job_id)
        i = 0
        waited = False
        while True:
            with ch.cond:
                batch = ch.lines[i:]
                i = len(ch.lines)
                done = ch.closed
            if batch:
                waited = False
                yield from batch  # yield outside the lock so a slow consumer can't block producers
            elif done:
                return
            elif waited and timeout is not None:
                waited = False
                yield None  # waited `timeout` with no new line and not closed → heartbeat
            else:  # first read, or (no timeout) a spurious wakeup with no lines — wait again
                waited = True
                yield _ChannelPause(ch, i, timeout)


class _ChannelPause:
    """A wait for *ch* to hold more than *seen* lines or to close, for at most *timeout*."""

    def __init__(self, ch: _Channel, seen: int, timeout: float | None) -> None:
        self._ch = ch
        self._seen = seen
        self._timeout = timeout

    def _ready(self) -> bool:
        return self._ch.closed or len(self._ch.lines) > self._seen

    def block(self) -> None:
        with self._ch.cond:
            self._ch.cond.wait_for(self._ready, self._timeout)

    async def wait(self) -> None:
        loop = asyncio.get_running_loop()
        changed = asyncio.Event()

        def waker() -> None:
            # A publisher thread can outlive the loop that was waiting on it.
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(changed.set)

        with self._ch.cond:
            if self._ready():
                return
            self._ch.wakers.add(waker)
        try:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(changed.wait(), self._timeout)
        finally:
            with self._ch.cond:
                self._ch.wakers.discard(waker)
