"""The registry of an organization's execution environments (BE-0581)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import DateTime

from ._functions import _created_at
from .base import Base


class RunExecutor(Base):
    """One registered worker or runner. Only its public key is stored: the seed stays on the machine.

    A revoked row stays, so an identifier that signed a stored run is still recognized as revoked
    rather than unknown.
    """

    __tablename__ = "run_executors"

    id: Mapped[str] = mapped_column(primary_key=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("orgs.id"), index=True)
    name: Mapped[str]
    kind: Mapped[str]
    public_key: Mapped[str]
    # Plain, like `api_keys.created_by`: a shared-token admin has no identity.
    created_by: Mapped[str | None] = mapped_column(default=None)
    created_at: Mapped[datetime] = _created_at()
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
