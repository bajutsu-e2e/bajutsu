"""Resolve the executor a hosted run is attributed to from the caller serve authenticated (BE-0576).

The value comes from the request's principal and travels with the job, never from the worker's
payload, so a worker cannot name a different executor. It is metadata only and never enters a verdict.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Final

from bajutsu.common.run_identity.executor import (
    Executor,
    api_key_executor,
    ci_job_executor,
    user_executor,
)
from bajutsu.serve.sessions.principal import api_key_id, machine_repository

if TYPE_CHECKING:
    from bajutsu.serve.state.serve_state import ServeState

DEPLOYMENT_VARIABLE: Final = "BAJUTSU_DEPLOYMENT_ID"
DEFAULT_DEPLOYMENT: Final = "default"


def deployment_id() -> str:
    """The name this deployment gives itself, which an executor's attestation is bound to (BE-0581).

    Two deployments that share one executor key accept each other's signed runs only when they carry
    the same name, so an operator who runs more than one sets it on each.
    """
    return os.environ.get(DEPLOYMENT_VARIABLE, "").strip() or DEFAULT_DEPLOYMENT


def executor_for(
    state: ServeState, actor: str | None, ci_job: dict[str, str] | None = None
) -> dict[str, str] | None:
    """The manifest block for *actor*, or None when serve authenticated nobody (a shared-token or
    local request), so the run keeps the CLI's own claim."""
    if not actor:
        return None
    resolved = _resolve(state, actor, ci_job)
    return resolved.to_dict() if resolved is not None else None


def _resolve(state: ServeState, actor: str, ci_job: dict[str, str] | None) -> Executor | None:
    repository = machine_repository(actor)
    if repository is not None:
        job = ci_job or {}
        return ci_job_executor(repository, job.get("checkRunId"), run_id=job.get("runId"))
    key_id = api_key_id(actor)
    if key_id is not None:
        key = state.repository.get_api_key(key_id) if state.repository is not None else None
        name = key.name if key is not None else key_id
        # A key's name is free text, and the label leaves in a zip export: an address never does.
        return api_key_executor(key_id, key_id if "@" in name else name)
    if "@" in actor:
        # An address never goes into a manifest that leaves in a zip export, and no hash of one
        # would hide it from anyone who can guess it. Nothing is stamped, so the run keeps the CLI's
        # own claim, as for a request that authenticated nobody.
        return None
    return user_executor(actor, actor)
