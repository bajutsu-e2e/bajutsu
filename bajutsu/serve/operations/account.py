"""The caller's own identity, for the Web UI's Account page (BE-0571)."""

from __future__ import annotations

import logging
from typing import Any

from bajutsu.serve import oplog
from bajutsu.serve.state import ServeState

_logger = logging.getLogger(__name__)


def account_info(
    state: ServeState, *, actor: str | None, machine_org: str | None = None
) -> tuple[Any, int]:
    """Who this request is, which org it acts as, and the role the request gate enforces on it.

    `kind` says why a login name is missing: `github` for a session bound to a login, `shared-token`
    for a token session with none, `local` when no token is configured at all. `role` is what
    `forbidden_for_role` reads (an unknown user defaults to viewer), and only a `github` session on a
    deployment with a database is gated by it, so every other caller reports `role: None` with
    `roleGated: False` — "no role limits this session", which the page must not read as "no
    permissions". Discloses nothing about other users or orgs.
    """
    kind = "github" if actor else ("local" if state.auth.token is None else "shared-token")
    gated = actor is not None and state.repository is not None
    role = None
    if gated and actor is not None and state.repository is not None:
        role = state.repository.user_role(actor) or "viewer"
    return {
        "actor": actor,
        "kind": kind,
        "org": state.org_for(actor, machine_org),
        "role": role,
        "roleGated": gated,
    }, 200


def logout(state: ServeState, sid: str | None, *, actor: str | None) -> tuple[Any, int]:
    """End the caller's own session (BE-0571).

    The shell clears the cookie. A request with no session of its own — a Bearer-token call, or a
    local serve with no authentication — has nothing to end, so it is refused rather than reported
    as signed out. By the time this runs the gate has admitted *sid*, so a repeated call never gets
    here: the dropped session answers 401 first.
    """
    if sid is None or not state.auth.revoke_session(sid):
        return {"error": "no session"}, 400
    oplog.log_event(
        _logger,
        "oauth.logout",
        f"{actor} signed out" if actor else "shared-token session signed out",
        actor=actor,
    )
    return {"ok": True}, 200
