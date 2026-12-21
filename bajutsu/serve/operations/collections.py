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
from datetime import UTC, datetime
from typing import Any

from bajutsu.common.run_meta.files import RUN_TOMBSTONE
from bajutsu.common.run_meta.hold import HOLD_REASON_MAX, RunHold, hold_reason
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
    protection_of,
)
from bajutsu.serve.collections.archive import build_archive
from bajutsu.serve.collections.resolve import Reader, resolve
from bajutsu.serve.state import ServeState

_logger = logging.getLogger(__name__)

ARCHIVE_MAX_BYTES = 512 * 1024 * 1024
_NOT_FOUND = ({"error": "no such collection"}, 404)
_NO_STORE = ({"error": "collections need a collection store"}, 409)
# Removing a member or the collection would release a hold without the admin role (BE-0594).
_PROTECTED = ({"error": "protected"}, 409)
# A removal that cannot read what protects the evidence refuses. The fixed text keeps the server
# path an `OSError` names out of the response.
UNREADABLE = ({"error": "a collection could not be read; try again"}, 503)


def _refuse_protected(doc: dict[str, Any]) -> tuple[Any, int] | None:
    return _PROTECTED if protection_of(doc) is not None else None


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
        "protection": view["protection"],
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
    if doc is None:
        return _NOT_FOUND
    view = resolve(doc, read)
    # Each member names its run's holds here, since the run list shows only its newest runs.
    from bajutsu.serve.operations.holds import held_runs  # holds imports this module

    holds = held_runs(state, state.org_of(actor))
    protected = protections(store.list())
    for member in view["members"]:
        hold = holds.get(member["run"])
        member["hold"] = hold.as_dict() if hold is not None else None
        member["protectedBy"] = protected.get(member["run"], [])
    return view, 200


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
    taken = ({"error": f"a collection named {slug!r} exists"}, 409)
    if store.get(slug) is not None:
        return taken
    doc = new_document(slug, body.get("title") or slug, body.get("note") or "")
    members = _members_from(body.get("members", []))
    if isinstance(members, str):
        return {"error": members}, 400
    if (problem := _merge(doc, members)) is not None:
        return {"error": problem}, 400
    try:
        created = store.create(doc)
    except OSError:
        _logger.warning("collection create refused: its slug could not be read", exc_info=True)
        return UNREADABLE
    if not created:
        return taken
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

    def change(doc: dict[str, Any]) -> tuple[Any, int] | None:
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
        return None

    found, refusal = store.modify(slug, change)
    if not found:
        return _NOT_FOUND
    if refusal is not None:
        return refusal
    _audit(state, actor, org, "collection.update", "collection.updated", slug)
    return {"ok": True, "slug": slug}, 200


def delete_collection(state: ServeState, slug: str, *, actor: str | None = None) -> tuple[Any, int]:
    """Delete the collection and keep every run. 409 ``protected`` while it is protected."""
    ctx = _context(state, actor)
    if len(ctx) == 2:
        return ctx
    org, store, _ = ctx
    try:
        found, refusal = store.delete(slug, refuse=_refuse_protected)
    except OSError:
        _logger.warning("collection delete refused: it could not be read", exc_info=True)
        return UNREADABLE
    if not found:
        return _NOT_FOUND
    if refusal is not None:
        return refusal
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
    if store.get(slug) is None:
        return _NOT_FOUND
    members = _members_from(body.get("members"))
    if isinstance(members, str):
        return {"error": members}, 400
    if body.get("includeReruns") is True:
        runs = [m["run"] for m in members if m["kind"] == "run"]
        known = [r["id"] for r in state.for_org(org).artifacts.list_runs() if "id" in r]
        extra = _rerun_runs(read, runs, known)
        members += [m for r in extra if not isinstance(m := parse_member({"run": r}), str)]
    added: list[int] = []

    def change(doc: dict[str, Any]) -> tuple[Any, int] | None:
        before = len(doc["members"])
        if (problem := _merge(doc, members)) is not None:
            return {"error": problem}, 400
        doc["updatedAt"] = now_iso()
        added.append(len(doc["members"]) - before)
        return None

    found, refusal = store.modify(slug, change)
    if not found:
        return _NOT_FOUND
    if refusal is not None:
        return refusal
    _audit(state, actor, org, "collection.add", "collection.member_added", slug)
    return {"ok": True, "added": added[0]}, 200


def remove_member(
    state: ServeState, slug: str, member: str, *, actor: str | None = None
) -> tuple[Any, int]:
    """Remove one member by its id, keeping the run. 409 ``protected`` while protected."""
    ctx = _context(state, actor)
    if len(ctx) == 2:
        return ctx
    org, store, _ = ctx

    def change(doc: dict[str, Any]) -> tuple[Any, int] | None:
        kept = [m for m in doc["members"] if m["id"] != member]
        if len(kept) == len(doc["members"]):
            return {"error": "no such member"}, 404
        if (refused := _refuse_protected(doc)) is not None:
            return refused
        doc["members"] = kept
        doc["updatedAt"] = now_iso()
        return None

    found, refusal = store.modify(slug, change)
    if not found:
        return _NOT_FOUND
    if refusal is not None:
        return refusal
    _audit(state, actor, org, "collection.remove", "collection.member_removed", slug)
    return {"ok": True}, 200


def protect_collection(
    state: ServeState, slug: str, body: dict[str, Any], *, actor: str | None = None
) -> tuple[Any, int]:
    """Protect *slug* with ``{"reason": "…"}``, holding every member's run (BE-0594).

    A second protection replaces the reason. 400 for a missing or over-long reason.
    """
    ctx = _context(state, actor)
    if len(ctx) == 2:
        return ctx
    org, store, _ = ctx
    reason = hold_reason(body)
    if reason is None:
        return {"error": f"reason must be 1 to {HOLD_REASON_MAX} characters"}, 400
    record = RunHold(by=actor, at=datetime.now(UTC).isoformat(), reason=reason)

    def change(doc: dict[str, Any]) -> None:
        doc["protection"] = record.as_dict()

    if not store.modify(slug, change)[0]:
        return _NOT_FOUND
    detail = {"reason": reason}
    _audit(state, actor, org, "collection.protect", "collection.protected", slug, detail)
    return {"ok": True, "protection": record.as_dict()}, 200


def unprotect_collection(
    state: ServeState, slug: str, *, actor: str | None = None
) -> tuple[Any, int]:
    """Release *slug*'s protection. 404 when the collection is absent or unprotected.

    A member whose deletion time is already past the retention window is purged by the next sweep.
    """
    ctx = _context(state, actor)
    if len(ctx) == 2:
        return ctx
    org, store, _ = ctx
    released: list[RunHold] = []

    def change(doc: dict[str, Any]) -> tuple[Any, int] | None:
        previous = protection_of(doc)
        if previous is None:
            return {"error": "the collection is not protected"}, 404
        released.append(previous)
        doc["protection"] = None
        return None

    found, refusal = store.modify(slug, change)
    if not found:
        return _NOT_FOUND
    if refusal is not None:
        return refusal
    detail = {"reason": released[0].reason}
    _audit(state, actor, org, "collection.unprotect", "collection.unprotected", slug, detail)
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


def collection_docs(state: ServeState, org: str, *, strict: bool = False) -> list[dict[str, Any]]:
    """*org*'s collection documents, read once for a caller that asks about many runs.

    A purge path passes *strict*: a collection it cannot read may be the one that holds the run.
    """
    store = state.for_org(org).collections
    return store.list(strict=strict) if store is not None else []


def _member_runs(doc: dict[str, Any]) -> set[str]:
    # A hand-edited file may hold anything; only a well-formed member names a run.
    members = doc.get("members")
    return {
        m["run"]
        for m in (members if isinstance(members, list) else [])
        if isinstance(m, dict) and isinstance(m.get("run"), str)
    }


def collections_holding(
    state: ServeState, org: str, run_id: str, *, docs: list[dict[str, Any]] | None = None
) -> list[str]:
    """Slugs of *org*'s collections that hold a member of *run_id*, for the Trash warning.

    Never raises: a stored run must stay removable, so a hand-edited collection file that does not
    parse reads as holding nothing. Pass *docs* to reuse one listing across many runs.
    """
    if docs is None:
        docs = collection_docs(state, org)
    return [str(doc.get("slug")) for doc in docs if run_id in _member_runs(doc)]


def protections(docs: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Each run a protected collection among *docs* holds, with those protections (BE-0594).

    A purge removes a whole run, so a scenario or step member holds its whole run.
    """
    out: dict[str, list[dict[str, Any]]] = {}
    for doc in docs:
        if (protection := protection_of(doc)) is None:
            continue
        entry = {"slug": str(doc.get("slug")), **protection.as_dict()}
        for run_id in _member_runs(doc):
            out.setdefault(run_id, []).append(entry)
    return out


def _audit(
    state: ServeState,
    actor: str | None,
    org: str,
    action: str,
    event: str,
    slug: str,
    detail: dict[str, Any] | None = None,
) -> None:
    _record_audit(state, actor, org, action, slug, detail or {})
    oplog.log_event(_logger, event, event, slug=slug, org=org, actor=actor)
