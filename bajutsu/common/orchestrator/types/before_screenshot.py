"""Where one step's `before.png` came from, and why a reuse was declined (BE-0588)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

BeforeScreenshotSource = Literal["fresh", "reused"]


@dataclass(frozen=True)
class BeforeScreenshot:
    """The provenance of a step's `before.png`, recorded for the report and the driver trace.

    Attributes:
        source: `reused` for a copy of the previous step's `after.png`, else `fresh`.
        declined: Why a previous screenshot was not copied; empty when it was, or when there was
            none to copy.
    """

    source: BeforeScreenshotSource
    declined: str = ""
