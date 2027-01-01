"""Run holds (BE-0594): place, release, and look up the holds that keep every purge away from a run.

A hold guards one step, the irreversible removal of a run's evidence; the run still opens, exports,
and moves to the Trash. A run keeps its hold where its listing reads its Trash state: the `runs` row
when it has one, else a ``.hold`` entry in the artifact store. A read asks both homes, since a
repository `None` cannot tell a run with no row from a row with no hold. Placing a hold is the
editor's; releasing one re-enables an irreversible removal, so it is the admin's, like a purge (both
by their route declarations, `Route.role`). A protected collection holds its members' runs too
(`serve.collections`). Deterministic reads and writes of stored state, no verdict.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from bajutsu.common.run_meta.hold import HOLD_REASON_MAX, RunHold, hold_reason
from bajutsu.serve import oplog
from bajutsu.serve.authz import _record_audit
from bajutsu.serve.collections import protections
from bajutsu.serve.helpers import valid_run_id
from bajutsu.serve.state import ServeState

_logger = logging.getLogger("bajutsu.serve.operations")

_NOT_FOUND = ({"error": "no such run"}, 404)


def collection_docs(state: ServeState, org: str, *, strict: bool = False) -> list[dict[str, Any]]:
    """*org*'s collection documents, read once for a caller that asks about many runs.

    A purge path passes *strict*: a collection it cannot read may be the one that holds the run.
    """
    store = state.for_org(org).collections
    return store.list(strict=strict) if store is not None else []


def run_hold(state: ServeState, org: str, run_id: str) -> RunHold | None:
    """*run_id*'s own hold in *org*, from whichever home holds it, or None."""
    repo = state.repository
    if repo is not None and (hold := repo.run_hold(run_id, org_id=org)) is not None:
        return hold
    return state.for_org(org).artifacts.run_hold(run_id)


def run_holds(
    state: ServeState, org: str, run_id: str, *, docs: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Every hold that covers *run_id* in *org*, as the API lists them; empty when none does.

    The one question every purge path asks first. *docs* is the caller's collection listing: it
    reads it once for many runs, and strictly when it is about to purge.
    """
    hold = run_hold(state, org, run_id)
    holds = [{"kind": "run", **hold.as_dict()}] if hold is not None else []
    holds += [{"kind": "collection", **p} for p in protections(docs).get(run_id, [])]
    return holds


def get_run_hold(state: ServeState, run_id: str, *, actor: str | None = None) -> tuple[Any, int]:
    """The `hold` and `protectedBy` of one run, for a run the listing's newest window leaves out."""
    if not valid_run_id(run_id):
        return _NOT_FOUND
    org = state.org_of(actor)
    hold = run_hold(state, org, run_id)
    return {
        "hold": hold.as_dict() if hold is not None else None,
        "protectedBy": protections(collection_docs(state, org)).get(run_id, []),
    }, 200


def held_runs(state: ServeState, org: str) -> dict[str, RunHold]:
    """Every held run in *org* by run id, from both homes in one pass each, for a listing.

    A per-entry `run_hold` would cost a repository query and a store read for every unheld row.
    """
    held = state.for_org(org).artifacts.held_runs()
    if state.repository is not None:
        held.update(state.repository.held_runs(org_id=org))
    return held


def hold_run(
    state: ServeState, run_id: str, body: dict[str, Any], *, actor: str | None = None
) -> tuple[Any, int]:
    """Hold *run_id* with ``{"reason": "…"}``; a second hold replaces the reason.

    404 for a bad id or a run absent from both homes, live and trashed alike; 400 for a missing or
    over-long reason. The write goes to one home: the row when the run has one, else the store.
    """
    if not valid_run_id(run_id):
        return _NOT_FOUND
    reason = hold_reason(body)
    if reason is None:
        return {"error": f"reason must be 1 to {HOLD_REASON_MAX} characters"}, 400
    org = state.org_of(actor)
    hold = RunHold(by=actor, at=datetime.now(UTC).isoformat(), reason=reason)
    repo = state.repository
    held = repo is not None and repo.hold_run(run_id, org_id=org, hold=hold)
    if not held and not state.for_org(org).artifacts.hold_run(run_id, hold):
        return _NOT_FOUND
    _record_audit(state, actor, org, "run.hold", run_id, {"reason": reason})
    oplog.log_event(_logger, "run.held", "run held", run_id=run_id, org=org, actor=actor)
    return {"ok": True, "hold": hold.as_dict()}, 200


def release_run(state: ServeState, run_id: str, *, actor: str | None = None) -> tuple[Any, int]:
    """Release *run_id*'s hold from both homes. 404 when no hold covered the run.

    A run whose deletion time is already past the retention window is purged by the next sweep.
    """
    if not valid_run_id(run_id):
        return _NOT_FOUND
    org = state.org_of(actor)
    previous = run_hold(state, org, run_id)
    repo = state.repository
    released = repo is not None and repo.release_run(run_id, org_id=org)
    released = state.for_org(org).artifacts.release_run(run_id) or released
    if not released:
        return {"error": "no hold covers the run"}, 404
    detail = {"reason": previous.reason} if previous is not None else {}
    _record_audit(state, actor, org, "run.release", run_id, detail)
    oplog.log_event(_logger, "run.released", "run released", run_id=run_id, org=org, actor=actor)
    return {"ok": True}, 200
