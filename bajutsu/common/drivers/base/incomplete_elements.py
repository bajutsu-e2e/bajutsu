"""A snapshot that left out an on-screen iframe, so absence from it proves nothing."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .tagged_elements import TaggedElements

if TYPE_CHECKING:
    from .element import Element


# What a failed absence check says, so every evaluator words the refusal alike.
INCOMPLETE_REASON = (
    "absence cannot be confirmed: a visible iframe was not read, because a scale, rotation, "
    "skew, 3D transform, or zoom stops its elements from being placed on the screen"
)


class IncompleteElements(list["Element"]):
    """A snapshot missing the content of at least one visible iframe.

    A positive check stays valid against the elements that were read. A check that passes on
    absence (a negated `exists`, an upper-bounded `count`, `wait` for gone) must refuse it. A
    subclass, like `TaggedElements`, so the mark survives a snapshot with no element at all.
    """


class IncompleteTaggedElements(TaggedElements, IncompleteElements):
    """An incomplete snapshot the tagged query ran for (BE-0577)."""
