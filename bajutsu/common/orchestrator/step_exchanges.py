"""The exchanges one scenario's `http` steps made, kept for its `network.json` (BE-0524).

The step handler signature carries neither the step's phase nor its outcome index, so the run loop
names them here before it dispatches an `http` step, and the handler reaches the recorder through an
ambient `ContextVar` — the channel `bajutsu.common.drivers.tracing` uses for the same problem. A
worker thread holds its own context, so two scenarios under `workers > 1` never share a recorder,
and a caller with no run loop (the REPL) finds none and records nothing.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from bajutsu.common.evidence.network import NetworkExchange


@dataclass
class StepExchangeRecorder:
    """The step exchanges of one scenario attempt, each with its monotonic completion time.

    The time is the same kind of instant a collector entry carries (`time.monotonic`), so
    `_write_network`'s one conversion to wall-clock time applies to both sources alike.
    """

    _entries: list[tuple[NetworkExchange, float]] = field(default_factory=list)
    _phase: str = ""
    _index: int = 0

    def at(self, phase: str, index: int) -> None:
        """Name the step the next exchange belongs to: its phase (`""` for main) and outcome index."""
        self._phase, self._index = phase, index

    def add(self, exchange: NetworkExchange, completed: float) -> None:
        """Keep *exchange*, finished at monotonic *completed*, stamped with the step `at` named."""
        stamped = exchange.model_copy(
            update={"source": "step", "step_index": self._index, "phase": self._phase or None}
        )
        self._entries.append((stamped, completed))

    def latest(self, phase: str, index: int) -> NetworkExchange | None:
        """The exchange recorded for that step, if it recorded one."""
        for ex, _ in reversed(self._entries):
            if ex.step_index == index and (ex.phase or "") == phase:
                return ex
        return None

    def snapshot_timed(self) -> list[tuple[NetworkExchange, float]]:
        """Each exchange with its completion time, in the order the steps made them."""
        return list(self._entries)


# Set for the length of one scenario attempt by `recording`; `None` outside a run loop.
_RECORDER: ContextVar[StepExchangeRecorder | None] = ContextVar(
    "bajutsu_step_exchanges", default=None
)


@contextmanager
def recording(recorder: StepExchangeRecorder) -> Iterator[StepExchangeRecorder]:
    """Make *recorder* the one this thread's `http` steps report to, until the block exits."""
    token = _RECORDER.set(recorder)
    try:
        yield recorder
    finally:
        _RECORDER.reset(token)


def current_recorder() -> StepExchangeRecorder | None:
    """The recorder of the scenario running on this thread, or None outside a run loop."""
    return _RECORDER.get()
