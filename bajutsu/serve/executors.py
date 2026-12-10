"""Resolve the executor a hosted run is attributed to from the caller serve authenticated (BE-0576).

The value comes from the request's principal and travels with the job, never from the worker's
payload, so a worker cannot name a different executor. It is metadata only and never enters a verdict.
"""

from __future__ import annotations

import hashlib
import hmac
from typing import TYPE_CHECKING

from bajutsu.common.run_identity.executor import (
    Executor,
    api_key_executor,
    ci_job_executor,
    user_executor,
)
from bajutsu.serve.sessions.principal import api_key_id, machine_repository

if TYPE_CHECKING:
    from bajutsu.serve.state.serve_state import ServeState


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
        # An address never goes into a manifest that leaves in a zip export, so the id becomes a
        # keyed digest of it and the label a generic word. Unkeyed, anyone holding the zip could
        # test a guessed address against it. With no key, nothing is stamped and the run keeps the
        # CLI's own claim.
        if state.executor_key is None:
            return None
        digest = hmac.new(state.executor_key, actor.encode(), hashlib.sha256).hexdigest()
        return user_executor("user-" + digest[:12], "user")
    return user_executor(actor, actor)
