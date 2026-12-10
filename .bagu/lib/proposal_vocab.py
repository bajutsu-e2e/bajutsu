"""The per-language vocabulary of a proposal's machine-read metadata block.

Tools reason in one canonical vocabulary: the English field names in `FIELD_ORDER`, the configured
`proposals.statuses`, and the configured `proposals.topics`. A language table lets a file in
another language write its header row, field names, status words, topic names, and tracking link
text in that language instead. Reading maps them back to the canonical words before any check
runs; writing (`proposals.py new`) maps the other way.

A table is merged from two places, later keys winning entry by entry:

1. `templates/packs/<lang>/metadata.toml` in the kit, shipped by a language pack;
2. `.bagu/metadata/<lang>.toml` in the project, for project topics, renamed statuses, and the
   language's display name.

Standard library only, like the rest of `lib/`.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bagu_config import ConfigError

KIT_DIR = Path(__file__).resolve().parents[1]
PROJECT_TABLE_DIR = Path(".bagu/metadata")

FIELD_ORDER = [
    "Proposal",
    "Author",
    "Status",
    "Tracking issue",
    "Implementing PR",
    "Topic",
    "Related",
    "Superseded by",
    "Origin",
]
CANONICAL_HEADER = ("Field", "Value")
CANONICAL_SEARCH = "Search"

_TABLE_KEYS = frozenset({"name", "header", "search", "fields", "statuses", "topics"})


@dataclass(frozen=True)
class Vocabulary:
    """How one language writes the metadata block.

    Every mapping is keyed by the canonical word. A status or topic maps to one or more written
    forms: the first is what `new` writes, the rest are accepted when read, so a project can keep
    older spellings valid.
    """

    lang: str
    name: str = ""
    header: tuple[str, str] = CANONICAL_HEADER
    search: str = CANONICAL_SEARCH
    fields: Mapping[str, str] = field(default_factory=dict)
    statuses: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    topics: Mapping[str, tuple[str, ...]] = field(default_factory=dict)

    @property
    def label(self) -> str:
        """The language's name in the language switch line; the code when the table names none."""
        return self.name or self.lang

    @property
    def header_row(self) -> str:
        return f"| {self.header[0]} | {self.header[1]} |"

    def header_rows(self) -> set[str]:
        """Header rows a file in this language may open with: its own, or the canonical one."""
        return {self.header_row, "| {} | {} |".format(*CANONICAL_HEADER)}

    def search_texts(self) -> set[str]:
        return {self.search, CANONICAL_SEARCH}

    def write_field(self, canonical: str) -> str:
        return self.fields.get(canonical, canonical)

    def read_field(self, written: str) -> str | None:
        """The canonical field for a written key, or None when it is neither canonical nor translated."""
        for canonical, translated in self.fields.items():
            if translated == written:
                return canonical
        return written if written in FIELD_ORDER else None

    def write_status(self, canonical: str) -> str:
        return _first(self.statuses, canonical)

    def read_status(self, written: str, statuses: Sequence[str]) -> str:
        """The canonical status for a written word; the word itself when nothing maps it."""
        return _read(self.statuses, written, statuses)

    def write_topic(self, canonical: str) -> str:
        return _first(self.topics, canonical)

    def read_topic(self, written: str, topics: Sequence[str]) -> str:
        return _read(self.topics, written, topics or list(self.topics))


def _first(table: Mapping[str, tuple[str, ...]], canonical: str) -> str:
    forms = table.get(canonical)
    return forms[0] if forms else canonical


def _read(table: Mapping[str, tuple[str, ...]], written: str, allowed: Sequence[str]) -> str:
    # Only the configured words map back: a pack ships translations for the default statuses, and
    # a project that renamed them must not have a stale default claim one of its translations.
    for canonical in allowed:
        if written == canonical or written in table.get(canonical, ()):
            return canonical
    return written


def _forms(where: str, value: Any) -> tuple[str, ...]:
    items = [value] if isinstance(value, str) else value
    if not isinstance(items, list) or not items or not all(isinstance(v, str) and v.strip() for v in items):
        raise ConfigError(f"{where} must be a non-blank string or a non-empty list of them")
    return tuple(items)


def _read_table(path: Path) -> dict[str, Any]:
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: {exc}") from exc
    unknown = set(raw) - _TABLE_KEYS
    if unknown:
        raise ConfigError(f"{path}: unknown key(s) {', '.join(sorted(unknown))}; allowed: {', '.join(sorted(_TABLE_KEYS))}")
    for key in ("name", "search"):
        if key in raw and not (isinstance(raw[key], str) and raw[key].strip()):
            raise ConfigError(f"{path}: `{key}` must be a non-blank string")
    if "header" in raw:
        header = raw["header"]
        if not (isinstance(header, list) and len(header) == 2 and all(isinstance(h, str) and h.strip() for h in header)):
            raise ConfigError(f"{path}: `header` must be two non-blank strings")
    for key in ("fields", "statuses", "topics"):
        if key in raw and not isinstance(raw[key], dict):
            raise ConfigError(f"{path}: [{key}] must be a table")
    for canonical, value in raw.get("fields", {}).items():
        if canonical not in FIELD_ORDER:
            raise ConfigError(f"{path}: [fields] names {canonical!r}, not a metadata field ({', '.join(FIELD_ORDER)})")
        if not (isinstance(value, str) and value.strip()):
            raise ConfigError(f"{path}: fields.{canonical} must be a non-blank string")
    return raw


def load_vocabulary(root: Path, lang: str, *, statuses: Sequence[str], topics: Sequence[str]) -> Vocabulary:
    """Merge the kit's and the project's table for `lang`.

    Raises:
        ConfigError: a table is malformed, or two field names, two configured statuses, or two
            configured topics would read back from the same written word.
    """
    merged: dict[str, Any] = {"fields": {}, "statuses": {}, "topics": {}}
    for path in (KIT_DIR / "templates" / "packs" / lang / "metadata.toml", root / PROJECT_TABLE_DIR / f"{lang}.toml"):
        if not path.is_file():
            continue
        raw = _read_table(path)
        for key, value in raw.items():
            if key in ("fields", "statuses", "topics"):
                merged[key].update(value)
            else:
                merged[key] = value
    where = f"the `{lang}` metadata table"
    header = merged.get("header", CANONICAL_HEADER)
    vocab = Vocabulary(
        lang=lang,
        name=merged.get("name", ""),
        header=(header[0], header[1]),
        search=merged.get("search", CANONICAL_SEARCH),
        fields=dict(merged["fields"]),
        statuses={k: _forms(f"{where}: statuses.{k}", v) for k, v in merged["statuses"].items()},
        topics={k: _forms(f"{where}: topics.{k}", v) for k, v in merged["topics"].items()},
    )
    _unambiguous(where, "field", {k: (vocab.write_field(k), k) for k in FIELD_ORDER})
    _unambiguous(where, "status", {s: (s, *vocab.statuses.get(s, ())) for s in statuses})
    _unambiguous(where, "topic", {t: (t, *vocab.topics.get(t, ())) for t in (topics or vocab.topics)})
    return vocab


def _unambiguous(where: str, kind: str, forms: Mapping[str, tuple[str, ...]]) -> None:
    owner: dict[str, str] = {}
    for canonical, written in forms.items():
        for word in set(written):
            if word in owner and owner[word] != canonical:
                raise ConfigError(f"{where}: {word!r} would read as both {kind} {owner[word]!r} and {canonical!r}")
            owner[word] = canonical
