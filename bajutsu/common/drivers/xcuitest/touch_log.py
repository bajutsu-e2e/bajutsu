"""The table of synthesis windows and dropped events read out of a Simulator's log (BE-0462)."""

from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

TouchVerdict = Literal["delivered", "dropped", "unverified"]

_MARKER = re.compile(r"bajutsu\.synthesis (begin|end|fence|abort|serving) ([0-9a-f]+(?:/\d+)?)")

# `backboardd`'s own report that it discarded part of a touch. Its two neighbouring messages,
# `unknown digitizer` and `from unsupported service`, also appear for a touch the app received in
# full, so neither alone may count: re-issuing that touch would perform the action twice (BE-0462).
_DROP_FRAGMENT = "skipping event"


@dataclass
class _Window:
    begin: float | None = None
    end: float | None = None
    aborted: bool = False
    fenced: bool = False


class TouchLog:
    """What the log stream has said so far, safe to feed from one thread and read from another."""

    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._windows: dict[str, _Window] = {}
        self._drops: list[float] = []
        self._serving = False
        self._closed = False

    def feed(self, line: str) -> None:
        """Take one `log stream --style ndjson` line; anything that is not a log event is ignored."""
        try:
            event: Any = json.loads(line)
            timestamp = datetime.strptime(event["timestamp"], "%Y-%m-%d %H:%M:%S.%f%z").timestamp()
            message = str(event["eventMessage"])
        except (ValueError, KeyError, TypeError):
            return
        process = str(event.get("processImagePath", "")).rsplit("/", 1)[-1]
        with self._changed:
            if process == "backboardd":
                if _DROP_FRAGMENT in message:
                    self._drops.append(timestamp)
                return
            marker = _MARKER.search(message) if event.get("subsystem") == "bajutsu.runner" else None
            if marker is None:
                return
            kind, key = marker.groups()
            if kind == "serving":
                self._serving = True
            else:
                window = self._windows.setdefault(key, _Window())
                if kind == "begin":
                    window.begin = timestamp
                elif kind == "fence":
                    window.fenced = True
                else:
                    window.end = timestamp
                    window.aborted = kind == "abort"
            self._changed.notify_all()

    def close(self) -> None:
        """Record that no more lines will come, releasing every waiter."""
        with self._changed:
            self._closed = True
            self._changed.notify_all()

    @property
    def closed(self) -> bool:
        """Whether the stream has ended."""
        with self._changed:
            return self._closed

    def wait_serving(self, timeout: float) -> bool:
        """Wait until a runner's startup marker arrives; False if it never does."""
        with self._changed:
            self._changed.wait_for(lambda: self._serving or self._closed, timeout)
            return self._serving

    def wait_settled(self, key: str, timeout: float) -> bool:
        """Wait until *key*'s window can be judged: its fence (or abort) marker has arrived.

        The fence is stamped after the window's end, so its arrival is what says no drop line for
        the window is still in flight.
        """

        def settled() -> bool:
            window = self._windows.get(key)
            return window is not None and (window.fenced or window.aborted)

        with self._changed:
            self._changed.wait_for(lambda: settled() or self._closed, timeout)
            return settled()

    def verdict(self, key: str) -> TouchVerdict:
        """Judge *key* on what has arrived: `unverified` unless its whole window is known."""
        with self._changed:
            window = self._windows.get(key)
            if window is None or window.begin is None or window.end is None:
                return "unverified"
            if any(self._innermost(drop) == key for drop in self._drops):
                return "dropped"
            return "delivered" if window.fenced else "unverified"

    def _innermost(self, timestamp: float) -> str | None:
        # The latest-begun closed window containing the instant, so a drop inside the interruption
        # monitor's own touch is never charged to the actuation it interrupted.
        containing = [
            (window.begin, key)
            for key, window in self._windows.items()
            if window.begin is not None
            and window.end is not None
            and window.begin <= timestamp <= window.end
        ]
        return max(containing)[1] if containing else None
