"""The events an `http` step's `stream` block read, as the run keeps them (BE-0540).

The in-memory list stays unmasked: the `streamEvents` assertion and `saveEventData` read it, while
`events.json` passes through the run's redactor on the way to disk — the split `network.json` and
the `event` assertion already keep, so a masked value never turns into a false verdict.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class StreamEvent:
    """One dispatched event; ``position`` counts from 1 so a failure message matches the file."""

    position: int
    name: str
    data: str
    id: str | None
    offset_ms: float


@dataclass
class SavedStream:
    """The events of one step, and which of them ended the read.

    ``marker`` is the position of the event that matched an `until` naming `data`: an end marker
    such as `[DONE]`, which `monotonic` and `saveEventData` skip. An `until` on the event name alone
    leaves it `None`, since that event is an ordinary one.
    """

    events: list[StreamEvent] = field(default_factory=list)
    until_position: int | None = None
    marker: int | None = None
    complete: bool = False

    def to_json(self) -> dict[str, Any]:
        """The `events.json` entry: each event with its fields, and how the read ended."""
        return {
            "complete": self.complete,
            "untilPosition": self.until_position,
            "events": [
                {
                    "position": e.position,
                    "event": e.name,
                    "id": e.id,
                    "data": e.data,
                    "offsetMs": round(e.offset_ms, 1),
                }
                for e in self.events
            ],
        }


class DuplicateStreamName(ValueError):
    """A second `saveEvents` write to a name this scenario attempt already holds."""


@dataclass
class StreamStore:
    """The saved lists of one scenario attempt, keyed by their `saveEvents` name."""

    _lists: dict[str, SavedStream] = field(default_factory=dict)

    def reserve(self, name: str) -> None:
        """Fail before a request whose list could not be kept.

        Raises:
            DuplicateStreamName: An earlier step already saved under *name*.
        """
        if name in self._lists:
            raise DuplicateStreamName(
                f"http: saveEvents {name!r} was already saved in this scenario; an overwrite "
                "would drop its evidence, so give each list a distinct name"
            )

    def save(self, name: str, saved: SavedStream) -> None:
        """Keep *saved* under *name*, refusing a second write as `reserve` does."""
        self.reserve(name)
        self._lists[name] = saved

    def get(self, name: str) -> SavedStream | None:
        """The list saved under *name*, if any step saved one."""
        return self._lists.get(name)

    def snapshot(self) -> dict[str, SavedStream]:
        """Every saved list, in the order the steps saved them."""
        return dict(self._lists)


# The store of the scenario attempt running on this thread, set alongside the step-exchange recorder
# (`orchestrator/step_exchanges.recording`). The `streamEvents` evaluator reads it here, as an `http`
# step reaches its recorder, so no evaluation site has to thread the lists through.
_STORE: ContextVar[StreamStore | None] = ContextVar("bajutsu_stream_store", default=None)


def current_streams() -> StreamStore | None:
    """The saved lists of the scenario attempt running on this thread, or None outside a run."""
    return _STORE.get()


@contextmanager
def using_streams(store: StreamStore) -> Generator[StreamStore]:
    """Make *store* the one this thread's `streamEvents` assertions read, until the block exits."""
    token = _STORE.set(store)
    try:
        yield store
    finally:
        _STORE.reset(token)
