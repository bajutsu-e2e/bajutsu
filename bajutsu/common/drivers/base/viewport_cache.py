"""The seam for dropping a backend's cached screen size from outside the driver."""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class ViewportCache(Protocol):
    """A backend that caches its screen size, which a rotation swaps (BE-0585).

    The device turns under every driver on it, so whatever rotates it calls `forget_viewport()` on
    each. Not implementing this means "no cached size to drop".
    """

    def forget_viewport(self) -> None:
        """Drop the cached screen size, so the next read asks the device."""
