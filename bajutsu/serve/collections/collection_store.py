"""The seam one organization's evidence collections are read and written through (BE-0574)."""

from __future__ import annotations

import builtins
from collections.abc import Callable
from typing import Any, Protocol

# A guarded edit: mutates the document in place and returns None, or returns a refusal to leave
# the stored document untouched.
Refusal = tuple[Any, int] | None
Change = Callable[[dict[str, Any]], Refusal]


class CollectionStore(Protocol):
    """Reads and writes collection documents, one per slug.

    A document is the plain JSON object `_functions.new_document` builds. The store keeps it
    verbatim and judges nothing, so the local and database shapes cannot drift on what a
    collection means.
    """

    def list(self, *, strict: bool = False) -> builtins.list[dict[str, Any]]:
        """Every stored collection, ordered by slug.

        With *strict*, a collection that cannot be read raises `OSError` instead of being left out,
        for a caller about to remove evidence (BE-0594).
        """

    def get(self, slug: str) -> dict[str, Any] | None:
        """The collection named *slug*, or None."""

    def save(self, doc: dict[str, Any]) -> None:
        """Create or replace the collection named ``doc["slug"]``."""

    def create(self, doc: dict[str, Any]) -> bool:
        """Store *doc* unless its slug is taken, under the same exclusion as `modify`.

        False when it is taken: a save after a separate check could overwrite a protection placed on
        the collection a concurrent create had just made (BE-0594).
        """

    def modify(self, slug: str, change: Change) -> tuple[bool, Refusal]:
        """Apply *change* to the stored collection with no other write between read and save.

        Returns ``(found, refusal)``. Every edit of an existing collection goes through here: a save of a stale read would
        drop a protection placed in between (BE-0594).
        """

    def delete(self, slug: str, *, refuse: Change | None = None) -> tuple[bool, Refusal]:
        """Remove the collection, keeping every run.

        Returns ``(found, refusal)``. *refuse* is asked under the same exclusion as `modify`, and a
        non-None answer keeps the collection.
        """
