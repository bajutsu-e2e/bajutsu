"""The worker list an admin reads (BE-0558): `GET /api/workers`."""

from __future__ import annotations

from typing import Any

from bajutsu.serve.state import ServeState

# Named for the boot read too, which reports it as the `workers` capability's reason.
NO_WORKER_QUEUE_ERROR = "the worker list needs a database"


def list_workers_view(state: ServeState) -> tuple[Any, int]:
    """Every live worker, by id, and the timeout that decides who is live.

    Admin-only (`authz.required_role`): a worker belongs to no org, and its tokens name the machine.
    """
    if state.repository is None:
        return {"error": NO_WORKER_QUEUE_ERROR}, 400
    workers = sorted(state.repository.list_live_workers(), key=lambda w: w.id)
    return {
        "workers": [
            {
                "id": w.id,
                "capabilities": w.capabilities,
                "lastSeenSecondsAgo": round(w.last_seen_seconds_ago, 1),
                "leasedJobs": w.leased_jobs,
            }
            for w in workers
        ],
        "leaseTimeoutSeconds": state.repository.lease_timeout_seconds,
    }, 200
