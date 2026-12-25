"""One JSON file per collection beside the runs — the local-serve shape (BE-0574)."""

from __future__ import annotations

import builtins
import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

from ._functions import SLUG_RE
from .collection_store import Change, Refusal

# One lock for every local store: serve is threaded, and two stores may name one directory.
_WRITES = threading.RLock()


class LocalCollectionStore:
    """A `CollectionStore` over a directory of `<slug>.json` files.

    `bajutsu export --collection` reads the same files, so the CLI and a local serve agree
    without a database.
    """

    def __init__(self, directory: Path) -> None:
        self._dir = directory

    def _path(self, slug: str) -> Path | None:
        # The slug grammar has no separator or dot, so a valid slug cannot leave the directory.
        return self._dir / f"{slug}.json" if SLUG_RE.match(slug) else None

    def list(self, *, strict: bool = False) -> builtins.list[dict[str, Any]]:
        try:
            # Not `glob`, which reads a directory it cannot scan as an empty one.
            names = sorted(p.name for p in self._dir.iterdir())
        except FileNotFoundError:
            return []
        except OSError:
            if strict:
                raise
            return []
        read = self._read if strict else self.get
        docs = (read(n.removesuffix(".json")) for n in names if n.endswith(".json"))
        return [d for d in docs if d is not None]

    def get(self, slug: str) -> dict[str, Any] | None:
        try:
            return self._read(slug)
        except OSError:
            return None

    def _read(self, slug: str) -> dict[str, Any] | None:
        """`get`, except that a file the system fails to read raises rather than reading as absent."""
        path = self._path(slug)
        if path is None or not path.is_file():
            return None
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:  # bad JSON and non-UTF-8 bytes: damaged for good, not merely unread
            return None
        return doc if isinstance(doc, dict) else None

    def save(self, doc: dict[str, Any]) -> None:
        path = self._path(str(doc["slug"]))
        if path is None:
            raise ValueError(f"invalid collection slug {doc['slug']!r}")
        self._dir.mkdir(parents=True, exist_ok=True)
        # Write-then-replace, with a unique temp name: serve is threaded, so two saves must not
        # share an in-flight file.
        fd, tmp = tempfile.mkstemp(dir=self._dir, prefix=path.name + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(json.dumps(doc, indent=2, ensure_ascii=False))
            Path(tmp).replace(path)
        except OSError:
            Path(tmp).unlink(missing_ok=True)
            raise

    def create(self, doc: dict[str, Any]) -> bool:
        with _WRITES:
            # `_read`, so a file the system cannot read is never overwritten as absent.
            if self._read(str(doc["slug"])) is not None:
                return False
            self.save(doc)
            return True

    def modify(self, slug: str, change: Change) -> tuple[bool, Refusal]:
        with _WRITES:
            doc = self.get(slug)
            if doc is None:
                return False, None
            refusal = change(doc)
            if refusal is None:
                self.save(doc)
            return True, refusal

    def delete(self, slug: str, *, refuse: Change | None = None) -> tuple[bool, Refusal]:
        with _WRITES:
            path = self._path(slug)
            if path is None or not path.is_file():
                return False, None
            # A damaged file has no protection to honour, so it stays deletable.
            doc = self._read(slug)
            refusal = refuse(doc) if refuse is not None and doc is not None else None
            if refusal is None:
                path.unlink()
            return True, refusal
