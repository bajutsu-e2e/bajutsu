"""Waits off the caller's thread for a recorder's start line, stamping when it arrived (BE-0586)."""

from __future__ import annotations

import threading
from collections.abc import Callable

from .proc import Proc


class _StartWatch:
    """One recorder's pending start confirmation.

    The wait runs from the spawn, so its ceiling counts from there and the stamp is the line's
    arrival, however late the caller asks for it. `on_miss` runs at the ceiling (or at the
    recorder's exit) while the stall it reports still persists.
    """

    def __init__(
        self, proc: Proc, needle: str, timeout: float, on_miss: Callable[[], None]
    ) -> None:
        self._cancelled = threading.Event()
        self._found: float | None = None
        self._error: BaseException | None = None

        def watch() -> None:
            try:
                self._found = proc.await_stderr(needle, timeout)
                if self._found is None and not self._cancelled.is_set():
                    on_miss()
            except BaseException as exc:  # noqa: BLE001  # re-raised on the caller's thread by `result`
                self._error = exc

        self._thread = threading.Thread(target=watch, name="recorder-start-watch", daemon=True)
        self._thread.start()

    def result(self) -> float | None:
        """The instant the line arrived, or None when it never did."""
        self._thread.join()
        if self._error is not None:
            raise self._error
        return self._found

    def cancel(self) -> None:
        """Withdraw `on_miss`: the recorder is being stopped, so its silence says nothing."""
        self._cancelled.set()

    def join(self) -> None:
        """Wait for the watch to end, so the process's files can be closed under it."""
        self._thread.join()
