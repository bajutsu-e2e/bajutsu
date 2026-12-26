"""The sessions table: one row per issued login session."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import DateTime

from ._shared import _JSON
from .base import Base


class SessionRecord(Base):
    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(primary_key=True)
    identity: Mapped[str | None] = mapped_column(default=None)
    # Indexed for the expired-session sweep, whose `DELETE ... WHERE expires_at < now` would
    # otherwise scan the whole table every time it runs.
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    # Who the session belongs to beyond its identity string (BE-0414 unit 1). `kind` is "machine"
    # for a session minted at the OIDC exchange and "human" (or NULL, on a row predating these
    # columns) otherwise; the request gate branches on it, since a human and a pipeline are
    # governed by different gates. `org` is the tenant a machine session acts as, resolved once at
    # the exchange from the token's claims rather than re-read per request from a user row it has
    # none of — NULL for a human session, whose org comes from that row.
    org: Mapped[str | None] = mapped_column(default=None)
    kind: Mapped[str | None] = mapped_column(default=None)
    # The CI job a machine session was minted for, which the audit trail records in place of a
    # user. NULL for a human session and for a machine row predating the column.
    ci_job: Mapped[dict[str, Any] | None] = mapped_column(_JSON, default=None)
