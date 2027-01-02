"""Waits a log stream hands to its caller, so the caller decides how to wait.

A log stream's `steps` never sleeps: where it would, it yields a `Pause`. `blocking` waits on the
calling thread, and `drive` waits on the event loop, so a server holds no thread per open stream.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Generator, Iterator
from typing import Any, Protocol, TypeIs

# The most items `drive` pulls in one offloaded call, so a long backlog costs few thread hops while
# no single call holds a thread, or a response chunk, for the whole of it.
BATCH = 500


class Pause(Protocol):
    """A wait a stream needs before it has more to say."""

    def block(self) -> None:
        """Wait on the calling thread."""

    async def wait(self) -> None:
        """Wait on the running event loop, holding no thread."""


class Sleep:
    """A plain timed wait, for a stream that polls its source."""

    def __init__(self, seconds: float) -> None:
        self.seconds = seconds

    def block(self) -> None:
        """Sleep on the calling thread."""
        time.sleep(self.seconds)

    async def wait(self) -> None:
        """Sleep on the event loop."""
        await asyncio.sleep(self.seconds)


class Turn(Sleep):
    """No wait: a long run of steps with nothing to send hands the caller back control, so it can
    notice a client that left and free the thread."""

    def __init__(self) -> None:
        super().__init__(0)


def blocking[T](steps: Iterator[T | Pause]) -> Generator[T]:
    """*steps* with each `Pause` waited out on this thread. Closing it closes *steps*."""
    try:
        for item in steps:
            if _is_pause(item):
                item.block()
            else:
                yield item
    finally:
        _close(steps)


async def drive[T](
    steps: Iterator[T | Pause],
    offload: Callable[[Callable[[], Any]], Awaitable[Any]],
) -> AsyncGenerator[list[T]]:
    """*steps* in batches, each produced through *offload* and each `Pause` awaited on the loop.

    A step may read a database or Redis, so it runs off the loop. Only the waits, which are nearly
    all of an open stream's life, stay on it. Closing this closes *steps*.
    """
    try:
        while True:
            batch, pause, done = await offload(lambda: _pull(steps))
            if batch or isinstance(pause, Turn):
                yield batch
            if done:
                return
            if pause is not None:
                await pause.wait()
    finally:
        _close(steps)


def _pull[T](steps: Iterator[T | Pause]) -> tuple[list[T], Pause | None, bool]:
    """The items *steps* has ready, the pause that ended them, and whether it is exhausted."""
    batch: list[T] = []
    for item in steps:
        if _is_pause(item):
            return batch, item, False
        batch.append(item)
        if len(batch) >= BATCH:
            return batch, None, False
    return batch, None, True


def _is_pause(item: object) -> TypeIs[Pause]:
    return hasattr(item, "block") and hasattr(item, "wait")


def _close(steps: object) -> None:
    if isinstance(steps, Generator):
        steps.close()
