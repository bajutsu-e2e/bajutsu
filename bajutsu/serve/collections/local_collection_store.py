"""One JSON file per collection beside the runs — the local-serve shape (BE-0574)."""

from __future__ import annotations

import builtins
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from ._functions import SLUG_RE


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

    def list(self) -> builtins.list[dict[str, Any]]:
        if not self._dir.is_dir():
            return []
        docs = (self.get(p.stem) for p in sorted(self._dir.glob("*.json")))
        return [d for d in docs if d is not None]

    def get(self, slug: str) -> dict[str, Any] | None:
        path = self._path(slug)
        if path is None or not path.is_file():
            return None
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):  # ValueError covers bad JSON and non-UTF-8 bytes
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

    def delete(self, slug: str) -> bool:
        path = self._path(slug)
        if path is None or not path.is_file():
            return False
        path.unlink()
        return True
