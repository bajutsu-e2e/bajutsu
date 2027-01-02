"""The session store over a sessions table, on Postgres or SQLite (BE-0106)."""

from __future__ import annotations

import logging
import secrets
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from bajutsu.serve.sessions import HUMAN, Principal, PrincipalKind

from ._shared import _DEFAULT_TTL

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine

    from bajutsu.serve.server.models import SessionRecord

_LOG = logging.getLogger(__name__)

# Seconds between two sweeps of expired rows by one store. A sweep still costs a query and a
# delete, so it is paced rather than paid on every sign-in; a row outliving its expiry by this
# long costs nothing, since the reads already refuse it.
_SWEEP_INTERVAL = 60

# Rows one sweep deletes at most. A table grown before the sweep existed, or under a burst, is
# drained over successive intervals instead of in one long delete on the sign-in path, and a delete
# that outran a statement timeout would roll back whole and never make progress.
_SWEEP_BATCH = 1000


class SqlSessionStore:
    """SessionStore backed by a Postgres (or SQLite) sessions table (BE-0106).

    Replaces `RedisSessionStore`: sessions survive a restart and span replicas exactly as the Redis
    store did, with no second stateful service. Expiry is enforced on read, and `issue` sweeps the
    expired rows so the table stays bounded; the engine is injected so a test can hand in an
    in-memory SQLite."""

    def __init__(
        self,
        engine: Engine,
        *,
        ttl: int = _DEFAULT_TTL,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._engine = engine
        self._clock = clock
        self._ttl = ttl
        self._last_sweep: datetime | None = None

    def _now(self) -> datetime:
        return datetime.now(UTC) if self._clock is None else self._clock()

    @staticmethod
    def _ensure_aware(dt: datetime) -> datetime:
        # SQLite returns naive datetimes; Postgres returns aware ones.
        if dt.tzinfo is None:
            return dt.replace(tzinfo=UTC)
        return dt

    def issue(
        self,
        identity: str | None = None,
        *,
        expires_at: datetime | None = None,
        org: str | None = None,
        kind: PrincipalKind = HUMAN,
        ci_job: dict[str, str] | None = None,
    ) -> str:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import SessionRecord

        sid = secrets.token_urlsafe(32)
        # A caller's own expiry wins over the store-level time-to-live, never extends it: a machine
        # session is capped by its token's `exp` (BE-0414 unit 1), and the cap is the whole reason
        # the exchange is an improvement on re-presenting that token.
        store_expiry = self._now() + timedelta(seconds=self._ttl)
        expires = store_expiry if expires_at is None else min(expires_at, store_expiry)
        with Session(self._engine) as session:
            session.add(
                SessionRecord(
                    id=sid, identity=identity, expires_at=expires, org=org, kind=kind, ci_job=ci_job
                )
            )
            session.commit()
        self._sweep_if_due()
        return sid

    def _sweep_if_due(self) -> None:
        """Delete a batch of expired rows, at most once per `_SWEEP_INTERVAL`. Runs on `issue` because that
        is the only call that grows the table, and serve has no periodic-job runner to do it."""
        now = self._now()
        if self._last_sweep is not None and now - self._last_sweep < timedelta(
            seconds=_SWEEP_INTERVAL
        ):
            return
        # Claimed before the delete runs, so concurrent sign-ins do not each pay for a scan and a
        # failing sweep is retried at the next interval rather than on every sign-in.
        self._last_sweep = now
        from sqlalchemy.exc import SQLAlchemyError

        try:
            self._delete_expired(now)
        except SQLAlchemyError:
            # The session row is already committed in its own transaction: housekeeping must not
            # turn a successful sign-in into a failed one.
            _LOG.warning("sweeping expired sessions failed; retrying later", exc_info=True)

    def _delete_expired(self, now: datetime) -> int:
        from sqlalchemy import delete, select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import ConfigBindingRow, SessionRecord

        doomed = select(SessionRecord.id).where(SessionRecord.expires_at < now).limit(_SWEEP_BATCH)
        with Session(self._engine) as session:
            result = session.execute(delete(SessionRecord).where(SessionRecord.id.in_(doomed)))
            # A binding outlives no session (BE-0521), however the session ended; the fallback's
            # empty id names none.
            session.execute(
                delete(ConfigBindingRow).where(
                    ConfigBindingRow.session_id != "",
                    ConfigBindingRow.session_id.not_in(select(SessionRecord.id)),
                )
            )
            session.commit()
            return int(getattr(result, "rowcount", 0) or 0)

    def valid(self, sid: str) -> bool:
        return self._live(sid) is not None

    def identity(self, sid: str) -> str | None:
        row = self._live(sid)
        return row.identity if row is not None else None

    def principal(self, sid: str) -> Principal | None:
        row = self._live(sid)
        if row is None:
            return None
        return Principal.from_stored(row.identity, row.org, row.kind, row.ci_job)

    def _live(self, sid: str) -> SessionRecord | None:
        """The row *sid* names while it is still live. Expiry is enforced on read: an expired row
        stops validating at once, however much later the sweep removes it."""
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import SessionRecord

        with Session(self._engine) as session:
            row = session.get(SessionRecord, sid)
            if row is None or self._ensure_aware(row.expires_at) < self._now():
                return None
            session.expunge(row)
            return row

    def revoke(self, sid: str) -> bool:
        from sqlalchemy import delete
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import SessionRecord

        # Deleted, not expired in place, for the same reason `revoke_identities` deletes. A row
        # already past its expiry is not a live session, so it answers False like an unknown id.
        live = self._live(sid) is not None
        with Session(self._engine) as session:
            result = session.execute(delete(SessionRecord).where(SessionRecord.id == sid))
            session.commit()
        # The delete's own row count settles two concurrent sign-outs of one id: only one removed it.
        return live and bool(getattr(result, "rowcount", 0))

    def revoke_identities(self, identities: Iterable[str]) -> int:
        from sqlalchemy import delete
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import SessionRecord

        wanted = list(set(identities))
        if not wanted:
            return 0
        # Rows are removed rather than expired in place: a revoked session must not come back if a
        # clock moves, and `valid`/`identity` both read the row before checking its expiry.
        with Session(self._engine) as session:
            result = session.execute(
                delete(SessionRecord).where(SessionRecord.identity.in_(wanted))
            )
            session.commit()
            return int(getattr(result, "rowcount", 0) or 0)

    def revoke_machine_sessions(self, org: str, *, identity: str | None = None) -> int:
        from sqlalchemy import delete, func
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import SessionRecord

        # "Not NULL and not human", mirroring `kind_from_stored`'s own rule rather than restating
        # the positive literal. The read side governs an unrecognized kind — a row written by a
        # newer version mid-rolling-deploy — as a *machine*, so matching `== MACHINE` here would
        # leave exactly those rows admitted by the gate and untouched by every revocation.
        where = [
            SessionRecord.kind.isnot(None),
            SessionRecord.kind != HUMAN,
            SessionRecord.org == org,
        ]
        if identity is not None:
            # Case-insensitive, matching `same_machine_identity`: a row minted before the folding
            # landed (units 1-2 interpolated the `repository` claim raw) keeps the owner's own
            # casing, and comparing exactly would leave it admitted by the gate and revoked by
            # nothing.
            where.append(func.lower(SessionRecord.identity) == identity.lower())
        # Deleted, not expired in place, for the same reason `revoke_identities` deletes: the reads
        # above fetch the row before checking its expiry, so a row left behind comes back if a clock
        # moves.
        with Session(self._engine) as session:
            result = session.execute(delete(SessionRecord).where(*where))
            session.commit()
            return int(getattr(result, "rowcount", 0) or 0)
