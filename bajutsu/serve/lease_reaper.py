"""End lapsed leases on a timer, so no job waits for a worker poll that may never come.

`lease_jobs` sweeps on every poll; with every worker stopped, only this thread sweeps.
"""

from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING

from bajutsu.serve import oplog
from bajutsu.serve.jobs import close_cancelled

if TYPE_CHECKING:
    from bajutsu.serve.state import ServeState

_log = logging.getLogger(__name__)


def sweep(state: ServeState) -> None:
    """Reclaim every lapsed lease in *state*'s queue once, ending the jobs a fail-fast stop takes."""
    repository = state.repository
    if repository is None:
        return
    repository.reclaim_expired_leases(
        repository.lease_timeout,
        max_attempts=repository.lease_max_attempts,
        on_stopped=lambda ids: close_cancelled(state, ids),
    )


def start_lease_reaper(
    state: ServeState, *, stop: threading.Event | None = None, interval: float | None = None
) -> threading.Thread | None:
    """Run `sweep` on a daemon thread; None when *state* has no queue to sweep.

    Args:
        stop: Set to end the loop.
        interval: Seconds between sweeps; half the lease timeout when None.
    """
    if state.repository is None:
        return None
    pause = state.repository.lease_timeout_seconds / 2 if interval is None else interval
    halt = stop if stop is not None else threading.Event()

    def loop() -> None:
        while not halt.wait(pause):
            try:
                sweep(state)
            except Exception as e:  # noqa: BLE001  # a store blip ends one sweep, not the loop
                oplog.log_event(
                    _log,
                    "lease.sweep_failed",
                    f"a lapsed-lease sweep failed: {type(e).__name__}: {e}",
                    level=logging.ERROR,
                )

    thread = threading.Thread(target=loop, name="lease-reaper", daemon=True)
    thread.start()
    return thread
