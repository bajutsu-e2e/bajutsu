"""The element trees one report embeds: each row and tree stored once, the whole set compressed.

A step's tree mostly repeats its neighbor's, and an HTML table per step made a long report tens of
megabytes. The report still has to open from `file://`, where a page cannot fetch `elements.json`,
so the trees travel inside it and `report.js` inflates them when a viewer first opens.
"""

from __future__ import annotations

import base64
import gzip
import json
from collections.abc import Callable
from typing import Any

# A row as `report.js` reads it: id, label, value, traits, frame text, then x, y, w, h when the
# element has a frame.
_Row = tuple[str, ...]


class TreeStore:
    """Collects the element trees of one report and encodes them as one blob.

    *mask* scrubs each cell. The blob is opaque to the redaction pass the report file is written
    through, so that pass has to run here, before compression.
    """

    def __init__(self, mask: Callable[[str], str] | None = None) -> None:
        self._mask = mask
        self._masked: dict[str, str] = {}
        self._rows: dict[_Row, int] = {}
        self._trees: dict[tuple[str | None, str | None, tuple[int, ...]], int] = {}

    def add(self, rows: list[dict[str, Any]], screen_w: str | None, screen_h: str | None) -> int:
        """Store one tree and return the index the step's button names it by."""
        indexes = tuple(
            self._rows.setdefault(self._encode_row(row), len(self._rows)) for row in rows
        )
        return self._trees.setdefault((screen_w, screen_h, indexes), len(self._trees))

    def _encode_row(self, row: dict[str, Any]) -> _Row:
        cells = tuple(self._clean(row[k]) for k in ("id", "label", "value", "traits", "frame"))
        rect = row["rect"]
        return cells if rect is None else (*cells, rect["x"], rect["y"], rect["w"], rect["h"])

    def _clean(self, text: str) -> str:
        if self._mask is None or not text:
            return text
        if text not in self._masked:
            self._masked[text] = self._mask(text)
        return self._masked[text]

    def blob(self) -> str:
        """The stored trees as base64 of gzipped JSON, or "" when there are none."""
        if not self._trees:
            return ""
        body = json.dumps(
            {"rows": list(self._rows), "trees": list(self._trees)},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        # A fixed mtime keeps two renders of one run byte-identical.
        packed = gzip.compress(body.encode("utf-8", "surrogatepass"), mtime=0)
        return base64.b64encode(packed).decode("ascii")
