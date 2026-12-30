"""The seam for a sink that names the recordings it had to discard."""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class DroppedCaptureSink(Protocol):
    """A sink that reports discarded recordings, so the result can disclose the gap.

    Separate from `EvidenceSink` for the reason `DeferredScreenshotSink` is: a sink that records
    nothing has nothing to report.
    """

    def take_dropped_captures(self) -> list[tuple[str, str]]:
        """The `(kind, reason)` pairs dropped since the last call."""
        ...
