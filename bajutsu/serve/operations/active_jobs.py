"""The caller's unfinished jobs, so a page that lost its job ids can find them again."""

from __future__ import annotations

from typing import Any

from bajutsu.serve.operations._common import may_read_org
from bajutsu.serve.orgs import DEFAULT_ORG
from bajutsu.serve.state import ServeState
from bajutsu.serve.state.job_from_row import job_from_row


def active_jobs(
    state: ServeState, *, actor: str | None = None, machine_org: str | None = None
) -> tuple[Any, int]:
    """The jobs the caller started that have not finished, oldest first.

    The jobs table answers for every job it holds, so the list survives a restart and is the same on
    every replica. A job with no row (held at the caps on a local start, or run with no database) is
    known only to this process. A caller with no identity gets the jobs started without one.

    Returns:
        ``{"jobs": [{"id", "kind", "status", "groupId"}]}`` and 200, where ``status`` is ``queued``
        or ``running``. Jobs of an org the caller cannot read are left out.
    """
    found: dict[str, dict[str, Any]] = {}
    rows = [] if state.repository is None else state.repository.unfinished_jobs(actor)
    for row in rows:
        if not may_read_org(state, row["org_id"], actor, machine_org):
            continue
        found[row["id"]] = _entry(
            row["id"],
            job_from_row(row["id"], row).kind,
            queued=row["status"] == "queued",
            group_id=row["group_id"],
        )
    for job in state.job_registry.unfinished():
        if job.id in found or job.actor != actor:
            continue
        if not may_read_org(state, job.org or DEFAULT_ORG, actor, machine_org):
            continue
        # An in-process job a worker finished has a terminal row, which the query above left out.
        if state.repository is not None and state.repository.job_status(job.id) is not None:
            continue
        found[job.id] = _entry(
            job.id, job.kind, queued=job.status == "queued", group_id=job.group_id
        )
    return {"jobs": list(found.values())}, 200


def _entry(job_id: str, kind: str | None, *, queued: bool, group_id: str | None) -> dict[str, Any]:
    return {
        "id": job_id,
        "kind": kind,
        "status": "queued" if queued else "running",
        "groupId": group_id,
    }
