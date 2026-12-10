"""A snapshot that carries the web backend's tagged layer, and the error for one that does not."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .element import Element


class TagSnapshotMissing(RuntimeError):
    """A `tag` selector reached a snapshot the tagged query did not run for (BE-0577).

    Without the tagged layer such a selector would match nothing, and so pass `negate`, `count: 0`,
    and `until: gone` in silence. It is a programming error (a place that takes a selector was not
    routed), so it sits outside `SelectorError` and `ValueError`, which some callers read as "no
    match" or a passing fault.
    """


class TaggedElements(list["Element"]):
    """A snapshot the tagged query ran for: the page query's records plus the `tagOnly` ones.

    A subclass rather than a flag on each element, so the record of "the tagged query ran" survives
    on a page that lists no tagged element and cannot be forged by a stray record. Anything that
    copies the list into a plain one drops the mark, which makes a `tag` selector fail loudly.
    """
