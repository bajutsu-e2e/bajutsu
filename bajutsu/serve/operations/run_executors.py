"""Register, list, and revoke an organization's execution environments (BE-0581).

The `/api/orgs/{slug}/executors` trio, admin-only by their path (`authz.required_role`'s
`/api/orgs/` branch) and audited. Serve stores only the public key: the seed is in the reply once,
inside a token the machine that runs scenarios keeps.
"""

from __future__ import annotations

import logging
import secrets
from datetime import UTC, datetime
from typing import Any

from bajutsu.common.run_identity.attestation import ExecutorCredential, format_executor_key
from bajutsu.common.run_identity.signing import generate_signing_pair
from bajutsu.serve import oplog
from bajutsu.serve.authz import _record_audit
from bajutsu.serve.executors import deployment_id
from bajutsu.serve.operations.api_keys import _org_repository
from bajutsu.serve.server.db import RunExecutorRecord
from bajutsu.serve.state import ServeState

_logger = logging.getLogger(__name__)

_NAME_MAX = 100
EXECUTOR_KINDS = ("worker", "runner")


def create_run_executor(
    state: ServeState, slug: str, body: dict[str, Any], *, actor: str | None = None
) -> tuple[Any, int]:
    """Register an executor for *slug* from ``{name, kind}``.

    The reply is the only place the token with the private seed ever appears.
    """
    repository = _org_repository(state, slug)
    if isinstance(repository, tuple):
        return repository
    raw_name = body.get("name")
    name = raw_name.strip() if isinstance(raw_name, str) else ""
    if not name or len(name) > _NAME_MAX:
        return {"error": f"name is required, at most {_NAME_MAX} characters"}, 400
    kind = body.get("kind")
    if not isinstance(kind, str) or kind not in EXECUTOR_KINDS:
        return {"error": f"kind must be one of {', '.join(EXECUTOR_KINDS)}"}, 400
    executor_id = secrets.token_hex(8)
    seed, public_key = generate_signing_pair()
    repository.create_run_executor(
        RunExecutorRecord(
            id=executor_id,
            org_id=slug,
            name=name,
            kind=kind,
            public_key=public_key,
            created_by=actor,
            created_at=datetime.now(UTC),
        )
    )
    _audit(state, actor, "executor.register", slug, executor_id, {"name": name, "kind": kind})
    deployment = deployment_id()
    token = format_executor_key(ExecutorCredential(executor_id, slug, deployment, seed))
    return {
        "ok": True,
        "id": executor_id,
        "name": name,
        "kind": kind,
        "deployment": deployment,
        # Shown once like an API key's secret and never stored: `bajutsu run` reads it from
        # $BAJUTSU_EXECUTOR_KEY.
        "executorKey": token,
    }, 200


def list_run_executors(state: ServeState, slug: str) -> tuple[Any, int]:
    """*slug*'s unrevoked executors. Only the public identity leaves the server."""
    repository = _org_repository(state, slug)
    if isinstance(repository, tuple):
        return repository
    return {
        "executors": [
            {
                "id": e.id,
                "name": e.name,
                "kind": e.kind,
                "createdBy": e.created_by,
                "createdAt": e.created_at.isoformat() if e.created_at else None,
            }
            for e in repository.list_run_executors(slug)
        ]
    }, 200


def revoke_run_executor(
    state: ServeState, slug: str, executor_id: str, *, actor: str | None = None
) -> tuple[Any, int]:
    """Revoke one of *slug*'s executors, so serve stops accepting its signatures from then on.

    An identifier of another org answers 404, never 403, so the route does not confirm it exists.
    """
    repository = _org_repository(state, slug)
    if isinstance(repository, tuple):
        return repository
    if not repository.revoke_run_executor(executor_id, org_id=slug, at=datetime.now(UTC)):
        return {"error": "no such executor"}, 404
    _audit(state, actor, "executor.revoke", slug, executor_id, {})
    return {"ok": True, "id": executor_id}, 200


def _audit(
    state: ServeState,
    actor: str | None,
    action: str,
    slug: str,
    executor_id: str,
    detail: dict[str, Any],
) -> None:
    oplog.log_event(_logger, action, f"{action} for org {slug!r}", org=slug)
    detail = {**detail, "org": slug, "executor": executor_id}
    if actor is None and state.repository is not None:
        # The shared token names nobody, which `_record_audit` skips. A registered key is a new
        # credential, so its registration and revocation are recorded anyway.
        state.repository.record_audit(
            org_id=slug, actor_id=None, action=action, target=executor_id, detail=detail
        )
        return
    _record_audit(state, actor, state.org_of(actor), action, executor_id, detail)
