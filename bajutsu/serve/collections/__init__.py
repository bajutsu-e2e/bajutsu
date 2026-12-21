"""Named groups of runs, scenarios, and steps — evidence collections (BE-0574).

A collection holds references and never copies evidence. The local, file-backed store lives here;
the per-organization database store a hosted deployment uses lives in
`serve.server.collection_store`.
"""

from ._functions import (
    MEMBERS_MAX,
    NOTE_MAX,
    RUN,
    SCENARIO,
    SLUG_RE,
    STEP,
    TITLE_MAX,
    check_text,
    member_runs,
    new_document,
    now_iso,
    parse_member,
    protection_of,
    protections,
)
from .collection_store import CollectionStore
from .local_collection_store import LocalCollectionStore

__all__ = [
    "MEMBERS_MAX",
    "NOTE_MAX",
    "RUN",
    "SCENARIO",
    "SLUG_RE",
    "STEP",
    "TITLE_MAX",
    "CollectionStore",
    "LocalCollectionStore",
    "check_text",
    "member_runs",
    "new_document",
    "now_iso",
    "parse_member",
    "protection_of",
    "protections",
]
