"""The seam one organization's evidence collections are read and written through (BE-0574)."""

from __future__ import annotations

from typing import Any, Protocol


class CollectionStore(Protocol):
    """Reads and writes collection documents, one per slug.

    A document is the plain JSON object `_functions.new_document` builds. The store keeps it
    verbatim and judges nothing, so the local and database shapes cannot drift on what a
    collection means.
    """

    def list(self) -> list[dict[str, Any]]:
        """Every stored collection, ordered by slug."""
        ...

    def get(self, slug: str) -> dict[str, Any] | None:
        """The collection named *slug*, or None."""
        ...

    def save(self, doc: dict[str, Any]) -> None:
        """Create or replace the collection named ``doc["slug"]``."""
        ...

    def delete(self, slug: str) -> bool:
        """Remove the collection, keeping every run. True when one existed."""
        ...
