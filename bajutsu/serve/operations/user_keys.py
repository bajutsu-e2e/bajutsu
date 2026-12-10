"""A signed-in person's own API keys: `/api/account/keys`.

A personal key acts for its holder inside one org, so a run uploaded with it is recorded as that
user's upload by key. It is never wider than the holder is: the role their last sign-in recorded
for the org caps it on
every use (`api_keys.admit`). Any signed-in person may manage their own, with no role gate: a viewer's
key can only ever be a viewer's, which reaches nothing it cannot already read. An org's admins see
these keys in the org's list and can revoke them there.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from bajutsu.serve.operations.api_keys import _audit, issue_api_key
from bajutsu.serve.state import ServeState

_NEEDS_USER = ({"error": "personal API keys need a signed-in user and a database"}, 409)


def _holder(state: ServeState, actor: str | None) -> bool:
    """Whether *actor* is a person with a user row, which a personal key is tied to."""
    return (
        bool(actor)
        and state.repository is not None
        and state.repository.user_org(actor or "") is not None
    )


def create_user_api_key(
    state: ServeState, body: dict[str, Any], *, actor: str | None
) -> tuple[Any, int]:
    """Issue the caller a key from ``{name, role, org?, expiresInDays?}``.

    *org* defaults to the caller's active org and must be one they may act as. The reply is the only
    place the key ever appears.
    """
    if not _holder(state, actor) or state.repository is None or actor is None:
        return _NEEDS_USER
    eligible = state.eligible_orgs(actor)
    org = body.get("org", state.org_of(actor))
    if not isinstance(org, str) or org not in eligible:
        return {"error": "you may not act as that org"}, 403
    if state.repository.get_org(org) is None:
        return {"error": f"no org named {org!r}"}, 404
    return issue_api_key(
        state, state.repository, org, body, actor=actor, user_id=actor, max_role=eligible[org]
    )


def list_user_api_keys(state: ServeState, *, actor: str | None) -> tuple[Any, int]:
    """The caller's unrevoked personal keys, across their orgs. No secret and no hash leaves."""
    if not _holder(state, actor) or state.repository is None or actor is None:
        return _NEEDS_USER
    return {
        "keys": [
            {
                "id": key.id,
                "name": key.name,
                "role": key.role,
                "org": key.org_id,
                "expiresAt": key.expires_at.isoformat(),
                "lastUsedAt": key.last_used_at.isoformat() if key.last_used_at else None,
            }
            for key in state.repository.list_user_api_keys(actor)
        ]
    }, 200


def revoke_user_api_key(state: ServeState, key_id: str, *, actor: str | None) -> tuple[Any, int]:
    """Revoke the caller's own key. Another person's key, or an org's, answers 404 as if it did not
    exist, so the route does not confirm that it does."""
    if not _holder(state, actor) or state.repository is None or actor is None:
        return _NEEDS_USER
    key = state.repository.get_api_key(key_id)
    if key is None or key.user_id != actor:
        return {"error": "no such key"}, 404
    if not state.repository.revoke_user_api_key(key_id, user_id=actor, at=datetime.now(UTC)):
        return {"error": "no such key"}, 404
    _audit(state, actor, "apikey.revoke", key.org_id, key_id, {}, personal=True)
    return {"ok": True, "id": key_id}, 200
