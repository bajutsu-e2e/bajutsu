"""A read-only `Job` for a jobs-table row this process never registered."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .job import Job, RunIntent


def job_from_row(job_id: str, row: Mapping[str, Any]) -> Job:
    """The `Job` that answers reads of *row* on a replica that did not create it (BE-0521).

    Its status stays ``running``, as the creating replica's own `Job` does for a queued job: the
    terminal view comes from the log bus, which reads the row. It carries only what a read needs,
    and is never registered, so it holds no concurrency-cap slot.
    """
    spec = row.get("spec") or {}
    intent = spec.get("intent")
    job = Job(
        id=job_id,
        cmd=list(spec.get("cmd") or []),
        intent=RunIntent(**intent) if intent else None,
        cancelled=bool(row.get("cancel_requested")) or row.get("status") == "cancelled",
        actor=spec.get("actor"),
    )
    if org := row.get("org_id"):
        job.org = org
    return job
