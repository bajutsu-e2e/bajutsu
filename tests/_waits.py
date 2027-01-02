"""The one real-time wait for tests that watch another thread or process."""

from __future__ import annotations

import time
from collections.abc import Callable


def wait_until(predicate: Callable[[], object], timeout: float, *, interval: float = 0.01) -> bool:
    """Poll *predicate* every *interval* seconds until it is truthy or *timeout* seconds pass.

    Returns:
        Whether the predicate held, so the caller asserts with its own message.
    """
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval)
    return True
