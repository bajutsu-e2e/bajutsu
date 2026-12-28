"""API keys (BE-0509): their format, their hashing, and the bearer check.

A key is either the organization's (acts for nobody, within its own role) or a person's (`user_id`
set: acts for that user, capped by the role their last sign-in recorded for the org). Both
are written `bajutsu_<id>_<secret>`. The identifier is random but not secret, so it finds the
row; the secret is stored only as a SHA-256 hash. A fast hash is enough because the secret is
random, not a password a person chose. A key also has an Ed25519 pair for signing an exported run
(BE-0576): serve stores the public half, and the seed is issued once as a separate token, so the
bearer value never carries it.

`admit` is the one entry point both serve backends call, so they cannot disagree on who a key is
(BE-0253). It must import without FastAPI or SQLAlchemy, like `gate`.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from bajutsu.common.run_identity.signing import format_signing_key, generate_signing_pair
from bajutsu.serve import oplog
from bajutsu.serve.authz import _ROLE_RANK, _record_audit
from bajutsu.serve.gate import forbidden_for_api_key
from bajutsu.serve.sessions import API_KEY, Principal, api_key_identity
from bajutsu.serve.state import ServeState

_logger = logging.getLogger(__name__)

_PREFIX = "bajutsu"
_ID_BYTES = 8
_SECRET_BYTES = 32
_ID_RE = re.compile(rf"[0-9a-f]{{{_ID_BYTES * 2}}}")

# A key is never `admin`, so it can never issue or revoke keys.
KEY_ROLES = ("viewer", "editor")
DEFAULT_EXPIRY_DAYS = 90
MAX_EXPIRY_DAYS = 365

# How stale the recorded last-used time may be: one write a minute for each key, however busy.
_TOUCH_INTERVAL = timedelta(minutes=1)


@dataclass(frozen=True)
class NewKey:
    """A freshly generated key. `value` is the only copy of the secret there will ever be."""

    id: str
    secret_hash: str
    value: str
    # The public half of the key's signing pair, which serve stores, and the token carrying the seed,
    # which is shown once beside `value` and never stored (BE-0576).
    public_key: str = ""
    signing_key: str = ""


@dataclass(frozen=True)
class Refusal:
    """How to turn away a request whose key does not admit it. The body says no more than that."""

    status: int
    error: str


_UNAUTHORIZED = Refusal(401, "unauthorized")
_FORBIDDEN = Refusal(403, "forbidden")


def new_key() -> NewKey:
    """Generate an identifier and a secret."""
    key_id = secrets.token_hex(_ID_BYTES)
    secret = secrets.token_urlsafe(_SECRET_BYTES)
    seed, public_key = generate_signing_pair()
    return NewKey(
        id=key_id,
        secret_hash=hash_secret(secret),
        value=f"{_PREFIX}_{key_id}_{secret}",
        public_key=public_key,
        signing_key=format_signing_key(key_id, seed),
    )


def hash_secret(secret: str) -> str:
    """The stored form of a key's secret."""
    return hashlib.sha256(secret.encode()).hexdigest()


def parse_key(value: str) -> tuple[str, str] | None:
    """`(identifier, secret)` when *value* has the key shape, else None.

    The identifier holds no underscore, so the first two splits are unambiguous even though the
    secret may hold more.
    """
    parts = value.split("_", 2)
    if len(parts) != 3 or parts[0] != _PREFIX or not _ID_RE.fullmatch(parts[1]) or not parts[2]:
        return None
    return parts[1], parts[2]


def bearer_key(authorization: str) -> tuple[str, str] | None:
    """`(identifier, secret)` when the `Authorization` header carries a key-shaped bearer.

    Reads no database, so a caller can skip `admit` for every other request.
    """
    if not authorization.startswith("Bearer "):
        return None
    return parse_key(authorization[len("Bearer ") :])


def admit(
    state: ServeState, authorization: str, method: str, path: str
) -> Principal | Refusal | None:
    """Judge the request's `Authorization` header as an API key.

    None means it is not one — no bearer, not the key shape, an identifier no row has, or no
    database — and the caller carries on to the shared-token and session checks, so an operator's
    token that happens to look like a key keeps working.

    A key that is recognized is judged here and nowhere else: 401 with no hint when its secret is
    wrong, it expired, it was revoked, its org is gone, or a personal key's holder no longer belongs to
    that org; 403 off the allowlist or above its role.
    Every admitted use is audited; a refused one at most once a minute for each key, and always
    logged. A 401 is only logged, with the reason the caller is not told.
    """
    repository = state.repository
    parsed = bearer_key(authorization)
    if repository is None or parsed is None:
        return None
    key_id, secret = parsed
    key = repository.get_api_key(key_id)
    if key is None:
        return None
    now = datetime.now(UTC)
    reason = None
    if not hmac.compare_digest(hash_secret(secret), key.secret_hash):
        reason = "bad_secret"
    elif key.revoked_at is not None:
        reason = "revoked"
    elif key.expires_at <= now:
        reason = "expired"
    # A retired org is a soft delete, so no cascade ever reaches its keys.
    elif repository.get_org(key.org_id) is None:
        reason = "org_retired"
    role = key.role
    if reason is None and key.user_id is not None:
        # A personal key is never wider than its holder's membership, as `user_orgs` records it. That
        # table is rewritten at each successful sign-in, so a role lost shows here from the holder's
        # next one. A holder no org admits is refused before that write, so their row stays and the
        # key keeps its role until it expires: an admin ends it in the org's key list.
        held = state.eligible_orgs(key.user_id).get(key.org_id)
        if held is None:
            reason = "membership_lost"
        else:
            role = min(role, held, key=_ROLE_RANK.__getitem__)
    if reason is not None:
        oplog.log_event(
            _logger,
            "apikey.denied",
            f"refused api key {key.id}: {reason}",
            org=key.org_id,
            reason=reason,
        )
        return _UNAUTHORIZED
    principal = Principal(
        identity=api_key_identity(key.id), org=key.org_id, kind=API_KEY, role=role
    )
    refused = forbidden_for_api_key(method, path, role=role)
    oplog.bind_actor(api_key_identity(key.id))
    touched = repository.touch_api_key(key.id, at=now, min_interval=_TOUCH_INTERVAL)
    # A refused request reached nothing, so recording each one would only let the caller grow
    # `audit_log` at a rate of their choosing. It is bounded like the touch; the log line is not.
    if touched or not refused:
        _record_audit(
            state,
            principal.identity,
            key.org_id,
            "apikey.use",
            path,
            {"method": method, "allowed": not refused},
        )
    oplog.log_event(
        _logger,
        "apikey.use",
        f"api key {key.id} used for {oplog.escape_line_breaks(method)} "
        f"{oplog.escape_line_breaks(path)}",
        org=key.org_id,
        allowed=not refused,
    )
    return _FORBIDDEN if refused else principal
