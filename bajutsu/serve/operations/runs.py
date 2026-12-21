"""Run-lifecycle serve operations: soft-delete / restore / purge a run and its report (BE-0239).

A pure serve-mode lifecycle over already-recorded data — no LLM and no `run`/CI verdict anywhere on
this path (prime directive 1), so it is deterministic by construction. Soft-delete parks a run in
the trash so it drops out of the history lists but stays restorable for the retention window; purge
(admin) is the one irreversible step. Every action is org-scoped (a run in another org's prefix is a
not-found, so BE-0015 multi-tenancy holds for delete too), audit-logged, and emits a structured
`oplog` event so an SRE can grep an irreversible purge (BE-0055).

Both stores diverge in implementation but not contract: the local filesystem store moves a run under
``runs/.trash/``; the object store writes a ``<run_id>/.deleted`` tombstone. On the hosted backend a
run also has a DB row, whose `deleted_at` column drives the DB-backed `list_runs`, so a soft-delete
updates *both* the store (which the object-store crawl listing reads) and the repository.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from bajutsu.serve import oplog
from bajutsu.serve.authz import _record_audit, effective_role, role_allows
from bajutsu.serve.helpers import valid_run_id
from bajutsu.serve.jobs import index_run_trees
from bajutsu.serve.operations.collections import (
    UNREADABLE,
    collection_docs,
    collections_holding,
)
from bajutsu.serve.operations.holds import run_holds
from bajutsu.serve.state import ServeState

_logger = logging.getLogger("bajutsu.serve.operations")

_NOT_FOUND = ({"error": "no such run"}, 404)


def _forbidden_purge(state: ServeState, actor: str | None) -> bool:
    """Whether *actor* may not purge — the admin gate the path-based RBAC can't apply (`?purge=true`
    isn't in the path `required_role` sees). Local (no repository) and a token/operator request (no
    identity) are full-access; an OAuth user needs the admin role."""
    role = effective_role(state, actor)
    return role is not None and not role_allows(role, "admin")


def _apply_delete(
    state: ServeState, org: str, run_id: str, *, purge: bool, actor: str | None, now: datetime
) -> bool:
    """Soft-delete or purge one run in *org*, recording audit + oplog when it acts. Returns whether
    anything was removed — False for a bad id or a run absent from both the store and the DB, which
    the caller maps to a 404. Store and repository are updated together so the object-store crawl
    listing (tombstone) and the DB-backed run listing (`deleted_at`) stay in step."""
    store = state.for_org(org).artifacts
    repo = state.repository
    if purge:
        acted = store.purge_run(run_id)
        if repo is not None:
            acted = repo.purge_run(run_id, org_id=org) or acted
        action, event, msg = "run.purge", "run.purged", "run purged"
    else:
        acted = store.soft_delete_run(run_id)
        if repo is not None:
            acted = repo.soft_delete_run(run_id, org_id=org, deleted_by=actor, at=now) or acted
        action, event, msg = "run.soft_delete", "run.soft_deleted", "run soft-deleted"
    if acted:
        _record_audit(state, actor, org, action, run_id, {})
        oplog.log_event(_logger, event, msg, run_id=run_id, org=org, actor=actor)
    return acted


def delete_run(
    state: ServeState, run_id: str, *, purge: bool = False, actor: str | None = None
) -> tuple[Any, int]:
    """Soft-delete *run_id* (the trash window), or purge it immediately when *purge* (admin-only).

    404 for a bad or absent id; 403 when a non-admin asks to purge; 409 when a hold covers the run
    and the request is a purge (BE-0594). The soft path is reversible via `restore_run` within the
    retention window; purge is not."""
    if not valid_run_id(run_id):
        return _NOT_FOUND
    if purge and _forbidden_purge(state, actor):
        return {"error": "forbidden"}, 403
    org = state.org_of(actor)
    try:
        docs = collection_docs(state, org, strict=purge)
    except OSError:
        _logger.warning("purge refused: a collection could not be read", exc_info=True)
        return UNREADABLE
    holds = run_holds(state, org, run_id, docs=docs)
    # A hold blocks only the step nobody can undo; the move to the Trash still proceeds (BE-0594).
    if purge and holds:
        return {"error": "held", "holds": holds}, 409
    # Named before the move, which still proceeds: a stored run must stay removable (BE-0574).
    held = collections_holding(state, org, run_id, docs=docs)
    if not _apply_delete(state, org, run_id, purge=purge, actor=actor, now=datetime.now(UTC)):
        return _NOT_FOUND
    return {"ok": True, "purged": purge, "collections": held, "holds": holds}, 200


def restore_run(state: ServeState, run_id: str, *, actor: str | None = None) -> tuple[Any, int]:
    """Undo a soft-delete for *run_id*, returning it to the history lists (BE-0239). 404 when no
    trashed run holds the id (a bad id, never-deleted, already-purged, or already-restored run)."""
    if not valid_run_id(run_id):
        return _NOT_FOUND
    org = state.org_of(actor)
    store = state.for_org(org).artifacts
    repo = state.repository
    acted = store.restore_run(run_id)
    if repo is not None:
        acted = repo.restore_run(run_id, org_id=org) or acted
    if not acted:
        return _NOT_FOUND
    _record_audit(state, actor, org, "run.restore", run_id, {})
    oplog.log_event(_logger, "run.restored", "run restored", run_id=run_id, org=org, actor=actor)
    return {"ok": True}, 200


def bulk_delete_runs(
    state: ServeState, body: dict[str, Any], *, actor: str | None = None
) -> tuple[Any, int]:
    """Soft-delete (or purge, admin-only) many runs at once — the bulk-delete case (BE-0239).

    Body: ``{"ids": [...], "purge": bool}``. Each id is applied independently; the response lists
    which ids were `deleted` and which were `notFound`, so one bad id doesn't fail the batch. `held`
    lists the ids a hold covers (BE-0594): a purge keeps them, a soft delete trashes them anyway."""
    ids = body.get("ids")
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        return {"error": "ids must be a list of strings"}, 400
    # Strict JSON boolean, not a truthy coercion: a client sending the string "false" (e.g. copying
    # the DELETE routes' query-string convention) must NOT trigger an irreversible purge — `bool(
    # "false")` is True, so `is True` is the safe check for a destructive default-off flag.
    purge = body.get("purge") is True
    if purge and _forbidden_purge(state, actor):
        return {"error": "forbidden"}, 403
    org = state.org_of(actor)
    now = datetime.now(UTC)
    deleted: list[str] = []
    not_found: list[str] = []
    held_runs: list[str] = []
    held: set[str] = set()
    try:
        docs = collection_docs(state, org, strict=purge)
    except OSError:
        _logger.warning("bulk purge refused: a collection could not be read", exc_info=True)
        return UNREADABLE
    for run_id in ids:
        if valid_run_id(run_id):
            held.update(collections_holding(state, org, run_id, docs=docs))
            if run_holds(state, org, run_id, docs=docs):
                held_runs.append(run_id)
                if purge:
                    continue  # the rest of the batch still goes (BE-0594)
        acted = valid_run_id(run_id) and _apply_delete(
            state, org, run_id, purge=purge, actor=actor, now=now
        )
        (deleted if acted else not_found).append(run_id)
    return {
        "deleted": deleted,
        "notFound": not_found,
        "purged": purge,
        "collections": sorted(held),
        "held": held_runs,
    }, 200


def rescan_runs(state: ServeState, *, actor: str | None = None) -> tuple[Any, int]:
    """Index the run trees under ``runs/`` that the run history does not hold yet (BE-0449).

    The on-demand twin of the index a server start runs, for a run that ``bajutsu run`` wrote from
    the command line while the server was up. Admin-gated in `required_role`; indexing writes under
    the default org, which only an operator should decide. Returns ``{"indexed": <count>}``, which is
    0 without a repository, where the history is the tree itself. A 409 on a deployment whose
    artifacts do not live in the runs tree, since there is nothing of its own there to index.
    Records an audit entry and an oplog event, like every other acting run mutation here.
    """
    if not state.local_file_store:
        return {
            "error": "rescan needs the local file store: this server's runs live elsewhere"
        }, 409
    indexed = index_run_trees(state)
    org = state.org_of(actor)
    _record_audit(state, actor, org, "runs.rescan", "", {"indexed": indexed})
    oplog.log_event(
        _logger, "runs.rescanned", "run trees rescanned", org=org, actor=actor, indexed=indexed
    )
    return {"indexed": indexed}, 200


def sweep_expired_trash(
    state: ServeState,
    *,
    actor: str | None = None,
    now: datetime | None = None,
    machine_org: str | None = None,
) -> int:
    """Purge soft-deleted runs past the retention window for the actor's org, returning how many.

    A run a hold covers is skipped, however old its deletion (BE-0594). A lazy sweep (BE-0239):
    called opportunistically on a history read rather than by a background daemon, matching `SqlSessionStore`'s expiry-on-read (no periodic-job runner exists in serve). A
    no-op when retention is disabled (``run_retention_days <= 0``). *now* is injectable for tests."""
    days = state.run_retention_days
    if days <= 0:
        return 0
    now = now or datetime.now(UTC)
    cutoff = now - timedelta(days=days)
    org = state.org_for(actor, machine_org)
    store = state.for_org(org).artifacts
    repo = state.repository
    # Eligible run ids from both trash records, deduped (dict preserves insertion order): the store's
    # trash-dir/tombstone, plus — on the hosted backend — the DB's `deleted_at`. A run trashed only in
    # the DB (soft-deleted before any evidence upload, so no store tombstone) is invisible to the
    # store scan but still needs auto-purging, and vice versa for a local run with no DB.
    expired: dict[str, None] = {}
    for entry in store.list_trashed_runs():
        deleted_at = _parse_iso(entry.get("deletedAt"))
        if deleted_at is not None and deleted_at <= cutoff:  # skip unknown time / still in-window
            expired[str(entry["id"])] = None
    if repo is not None:
        for rec in repo.list_deleted_runs(org_id=org, before=cutoff):
            expired[rec.id] = None
    purged = 0
    # One collection listing per sweep, and none when nothing has expired.
    try:
        docs = collection_docs(state, org, strict=True) if expired else []
    except OSError:
        # The history read that triggered the sweep still answers; the next one tries again.
        _logger.warning("retention sweep skipped: a collection could not be read", exc_info=True)
        return 0
    for run_id in expired:
        # A held run stays in the Trash past the window (BE-0594). No event: the sweep runs on every
        # history read, so one would repeat each time; the Trash listing shows the hold instead.
        if run_holds(state, org, run_id, docs=docs):
            continue
        purged += 1
        store.purge_run(run_id)
        if repo is not None:
            repo.purge_run(run_id, org_id=org)
        # A retention purge has no human actor, so `_record_audit` (which requires a known actor)
        # would no-op — only `oplog` records it. That still keeps the irreversible removal greppable
        # (BE-0055), just not in the audit_log table like a user-initiated purge (audit parity for
        # automated purges would need a synthetic system user — actor_id is an FK to users.id).
        oplog.log_event(_logger, "run.purged", "run purged by retention", run_id=run_id, org=org)
    return purged


def _parse_iso(value: Any) -> datetime | None:
    """Parse an ISO-8601 deletion timestamp, or None if it's missing/unparseable (so a hand-corrupt
    tombstone is skipped by the sweep, never crashing it)."""
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    # A naive timestamp (no offset) is read as UTC so the comparison against the tz-aware cutoff is
    # well-defined; the stores always write a tz-aware value, so this only hardens a hand-edited one.
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
