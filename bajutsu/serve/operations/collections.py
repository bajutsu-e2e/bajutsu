"""Evidence collections (BE-0574): the `/api/collections` routes and their helpers.

A collection is a named list of references to runs, scenarios, and steps. These operations edit the
list and read it back resolved; none of them touches a run or computes a verdict. Reads are open to
every role and writes are the editor's, by path in `authz.required_role`. Another org's collection
answers 404 like an absent one, because the store is per org.
"""

from __future__ import annotations

import io
import json
import logging
import zipfile
from typing import Any

from bajutsu.common.run_meta.files import RUN_TOMBSTONE
from bajutsu.common.run_meta.id import valid_run_id
from bajutsu.serve import oplog
from bajutsu.serve.authz import _record_audit
from bajutsu.serve.collections import (
    MEMBERS_MAX,
    NOTE_MAX,
    SLUG_RE,
    TITLE_MAX,
    CollectionStore,
    check_text,
    new_document,
    now_iso,
    parse_member,
)
from bajutsu.serve.collections.archive import build_archive
from bajutsu.serve.collections.resolve import Reader, resolve
from bajutsu.serve.state import ServeState

_logger = logging.getLogger(__name__)

ARCHIVE_MAX_BYTES = 512 * 1024 * 1024
_NOT_FOUND = ({"error": "no such collection"}, 404)
_NO_STORE = ({"error": "collections need a collection store"}, 409)


def _context(
    state: ServeState, actor: str | None
) -> tuple[str, CollectionStore, Reader] | tuple[Any, int]:
    org = state.org_of(actor)
    bundle = state.for_org(org)
    if bundle.collections is None:
        return _NO_STORE
    artifacts = bundle.artifacts

    def read(run: str, rel: str) -> bytes | None:
        # A trashed run reads as absent on both stores: the local store moves the directory
        # away, while an object store keeps the keys behind a tombstone (BE-0239).
        if not valid_run_id(run) or artifacts.exists(f"{run}/{RUN_TOMBSTONE}"):
            return None
        return artifacts.open_bytes(f"{run}/{rel}")

    return org, bundle.collections, read


def _trashed(artifacts: Any, run: str) -> bool:
    return bool(artifacts.exists(f"{run}/{RUN_TOMBSTONE}"))


def _expanded_size(blob: bytes | None) -> int:
    """The bytes *blob*'s entries occupy once decompressed; 0 for a missing or unreadable zip."""
    if not blob:
        return 0
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as zf:
            return sum(i.file_size for i in zf.infolist())
    except zipfile.BadZipFile:
        return 0


def _summary(doc: dict[str, Any], read: Reader) -> dict[str, Any]:
    view = resolve(doc, read)
    return {
        "slug": view["slug"] or "",
        "title": doc.get("title", ""),
        "members": len(view["members"]),
        "runs": sorted({str(m["run"]) for m in view["members"]}),
        "consistency": view["consistency"]["state"],
        "updatedAt": doc.get("updatedAt"),
    }


def list_collections(state: ServeState, *, actor: str | None = None) -> tuple[Any, int]:
    """Every collection with its member count and consistency state."""
    ctx = _context(state, actor)
    if len(ctx) == 2:
        return ctx
    _, store, read = ctx
    return {"collections": [_summary(d, read) for d in store.list()]}, 200


def get_collection(state: ServeState, slug: str, *, actor: str | None = None) -> tuple[Any, int]:
    """The resolved view: rerun chains, each cell's latest outcome, missing members, consistency."""
    ctx = _context(state, actor)
    if len(ctx) == 2:
        return ctx
    _, store, read = ctx
    doc = store.get(slug)
    return (resolve(doc, read), 200) if doc is not None else _NOT_FOUND


def _members_from(raw: object) -> list[dict[str, str]] | str:
    if not isinstance(raw, list):
        return "members must be a list"
    out: list[dict[str, str]] = []
    for entry in raw:
        member = parse_member(entry)
        if isinstance(member, str):
            return member
        out.append(member)
    return out


def _rerun_runs(read: Reader, ids: list[str], known: list[str]) -> list[str]:
    """Runs among *known* that rerun any of *ids*, directly or through another rerun."""
    parents: dict[str, str] = {}
    for run in known:  # one manifest read per run, then the chains are walked in memory
        raw = read(run, "manifest.json")
        try:
            of = json.loads(raw).get("rerunOf") if raw else None
        except (ValueError, AttributeError):
            of = None
        if isinstance(of, str):
            parents[run] = of
    wanted = set(ids)
    found: list[str] = []
    grew = True
    while grew:
        grew = False
        for run, of in parents.items():
            if run not in wanted and of in wanted:
                wanted.add(run)
                found.append(run)
                grew = True
    return found


def _merge(doc: dict[str, Any], additions: list[dict[str, str]]) -> str | None:
    have = {m["id"] for m in doc["members"]}
    for member in additions:
        if member["id"] not in have:
            doc["members"].append(member)
            have.add(member["id"])
    if len(doc["members"]) > MEMBERS_MAX:
        return f"a collection holds at most {MEMBERS_MAX} members"
    return None


def create_collection(
    state: ServeState, body: dict[str, Any], *, actor: str | None = None
) -> tuple[Any, int]:
    """Create a collection from ``{slug, title?, note?, members?}``."""
    ctx = _context(state, actor)
    if len(ctx) == 2:
        return ctx
    org, store, _ = ctx
    slug = body.get("slug")
    if not isinstance(slug, str) or not SLUG_RE.match(slug):
        return {"error": "slug must be lowercase letters, digits, and hyphens"}, 400
    for key, limit in (("title", TITLE_MAX), ("note", NOTE_MAX)):
        if (problem := check_text(body, key, limit)) is not None:
            return {"error": problem}, 400
    if store.get(slug) is not None:
        return {"error": f"a collection named {slug!r} exists"}, 409
    doc = new_document(slug, body.get("title") or slug, body.get("note") or "")
    members = _members_from(body.get("members", []))
    if isinstance(members, str):
        return {"error": members}, 400
    if (problem := _merge(doc, members)) is not None:
        return {"error": problem}, 400
    store.save(doc)
    _audit(state, actor, org, "collection.create", "collection.created", slug)
    return {"ok": True, "slug": slug}, 200


def update_collection(
    state: ServeState, slug: str, body: dict[str, Any], *, actor: str | None = None
) -> tuple[Any, int]:
    """Rename, edit the note, or reorder: ``{title?, note?, order?}`` (`order` lists member ids)."""
    ctx = _context(state, actor)
    if len(ctx) == 2:
        return ctx
    org, store, _ = ctx
    doc = store.get(slug)
    if doc is None:
        return _NOT_FOUND
    for key, limit in (("title", TITLE_MAX), ("note", NOTE_MAX)):
        if (problem := check_text(body, key, limit)) is not None:
            return {"error": problem}, 400
    if body.get("title") == "":
        return {"error": "title must not be empty"}, 400
    order = body.get("order")
    if order is not None:
        current = {m["id"]: m for m in doc["members"]}
        if (
            not isinstance(order, list)
            or not all(isinstance(i, str) for i in order)
            or len(order) != len(current)
            or set(order) != set(current)
        ):
            return {"error": "order must list every member id exactly once"}, 400
        doc["members"] = [current[i] for i in order]
    for key in ("title", "note"):
        if body.get(key) is not None:
            doc[key] = body[key]
    doc["updatedAt"] = now_iso()
    store.save(doc)
    _audit(state, actor, org, "collection.update", "collection.updated", slug)
    return {"ok": True, "slug": slug}, 200


def delete_collection(state: ServeState, slug: str, *, actor: str | None = None) -> tuple[Any, int]:
    """Delete the collection and keep every run."""
    ctx = _context(state, actor)
    if len(ctx) == 2:
        return ctx
    org, store, _ = ctx
    if not store.delete(slug):
        return _NOT_FOUND
    _audit(state, actor, org, "collection.delete", "collection.deleted", slug)
    return {"ok": True}, 200


def add_members(
    state: ServeState, slug: str, body: dict[str, Any], *, actor: str | None = None
) -> tuple[Any, int]:
    """Add ``{members: [...], includeReruns?: bool}``; a run's reruns join with it when asked."""
    ctx = _context(state, actor)
    if len(ctx) == 2:
        return ctx
    org, store, read = ctx
    doc = store.get(slug)
    if doc is None:
        return _NOT_FOUND
    members = _members_from(body.get("members"))
    if isinstance(members, str):
        return {"error": members}, 400
    if body.get("includeReruns") is True:
        runs = [m["run"] for m in members if m["kind"] == "run"]
        known = [r["id"] for r in state.for_org(org).artifacts.list_runs() if "id" in r]
        extra = _rerun_runs(read, runs, known)
        members += [m for r in extra if not isinstance(m := parse_member({"run": r}), str)]
    before = len(doc["members"])
    if (problem := _merge(doc, members)) is not None:
        return {"error": problem}, 400
    doc["updatedAt"] = now_iso()
    store.save(doc)
    _audit(state, actor, org, "collection.add", "collection.member_added", slug)
    return {"ok": True, "added": len(doc["members"]) - before}, 200


def remove_member(
    state: ServeState, slug: str, member: str, *, actor: str | None = None
) -> tuple[Any, int]:
    """Remove one member by its id, keeping the run."""
    ctx = _context(state, actor)
    if len(ctx) == 2:
        return ctx
    org, store, _ = ctx
    doc = store.get(slug)
    if doc is None:
        return _NOT_FOUND
    kept = [m for m in doc["members"] if m["id"] != member]
    if len(kept) == len(doc["members"]):
        return {"error": "no such member"}, 404
    doc["members"] = kept
    doc["updatedAt"] = now_iso()
    store.save(doc)
    _audit(state, actor, org, "collection.remove", "collection.member_removed", slug)
    return {"ok": True}, 200


def collection_archive(
    state: ServeState, slug: str, *, actor: str | None = None
) -> tuple[bytes, None] | tuple[Any, int]:
    """The zip of every member's evidence, or a 404/409 payload and status."""
    ctx = _context(state, actor)
    if len(ctx) == 2:
        return ctx
    org, store, read = ctx
    doc = store.get(slug)
    if doc is None:
        return _NOT_FOUND
    view = resolve(doc, read)
    artifacts = state.for_org(org).artifacts
    zips: dict[str, bytes | None] = {}
    total = 0
    for run in sorted({m["run"] for m in view["members"]}):
        # A trashed run is `missing` in the view, so its files stay out of the zip as well.
        art = None if _trashed(artifacts, run) else artifacts.archive(run)
        zips[run] = art.body if art is not None else None
        # Count the expanded size too: the build holds the compressed blobs, the decompressed
        # files, and the output at once, so the compressed size alone bounds nothing.
        total += len(zips[run] or b"") + _expanded_size(zips[run])
        if total > ARCHIVE_MAX_BYTES:
            return {"error": f"the collection's runs are over {ARCHIVE_MAX_BYTES} bytes"}, 413
    return build_archive(slug, view, zips), None


def collections_holding(
    state: ServeState, org: str, run_id: str, *, docs: list[dict[str, Any]] | None = None
) -> list[str]:
    """Slugs of *org*'s collections that hold a member of *run_id*, for the Trash warning.

    Never raises: a stored run must stay removable, so a hand-edited collection file that does not
    parse reads as holding nothing. Pass *docs* to reuse one listing across many runs.
    """
    store = state.for_org(org).collections
    if docs is None:
        docs = store.list() if store is not None else []
    held: list[str] = []
    for doc in docs:
        members = doc.get("members")
        if isinstance(members, list) and any(
            isinstance(m, dict) and m.get("run") == run_id for m in members
        ):
            held.append(str(doc.get("slug")))
    return held


def _audit(
    state: ServeState, actor: str | None, org: str, action: str, event: str, slug: str
) -> None:
    _record_audit(state, actor, org, action, slug, {})
    oplog.log_event(_logger, event, event, slug=slug, org=org, actor=actor)
