"""The seam for a backend that observes what a page did outside any step's own action."""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class PageEventReporter(Protocol):
    """A backend that reports dialogs it closed and errors the app's page raised.

    A narrow opt-in, like `ChannelHealthReporter`: only the web observes these. Evidence only;
    nothing on the verdict path reads it.
    """

    def drain_page_events(self) -> list[str]:
        """What the page raised since the last call, oldest first."""
