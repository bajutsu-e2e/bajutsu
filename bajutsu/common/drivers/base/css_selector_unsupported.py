"""The error raised when a `css` selector reaches the element-snapshot matcher."""

from __future__ import annotations

from .selector_error import SelectorError


class CssSelectorUnsupported(SelectorError):
    """A `css` selector reached a path that resolves against the element snapshot (BE-0525).

    The snapshot holds semantic nodes alone, so the matcher cannot evaluate CSS. Only the web
    driver's point actions resolve `css`, against the page itself; the scenario schema accepts the
    field nowhere else. Raising here keeps a path that schema misses from matching every element.
    """
