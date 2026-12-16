"""The seam for a backend whose snapshot can carry the tagged layer on request."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from typing import Protocol, runtime_checkable


@runtime_checkable
class TaggedReadProvider(Protocol):
    """A backend advertising `tagSelector` (BE-0577): its `query()` can add the tagged layer.

    The runner turns the mode on once per scenario when a `tag` selector appears anywhere the
    scenario or its target can run one. While on, every `query()` returns a `TaggedElements`; a
    selector without `tag` never sees the layer's elements, so one mode serves every step. A narrow
    opt-in like `SettledReadProvider`, not a `Driver` requirement.
    """

    # Returns the previous mode, so a caller that turns it on for one wait can restore what it found.
    def set_tagged_reads(self, on: bool) -> bool: ...


@contextmanager
def tagged_reads(driver: object, on: bool = True) -> Generator[None]:
    """Read the tagged layer inside the block when `on` and the backend offers it, then restore the mode.

    A backend without `TaggedReadProvider` is left alone: preflight refuses a `tag` selector there
    before any device work, so reaching it here means a config path preflight does not read, which
    config load refuses.
    """
    if not on or not isinstance(driver, TaggedReadProvider):
        yield
        return
    previous = driver.set_tagged_reads(True)
    try:
        yield
    finally:
        driver.set_tagged_reads(previous)
