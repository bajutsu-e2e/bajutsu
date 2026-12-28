"""The shared config bindings: which configuration each session, and the deployment, is bound to."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Mapped, mapped_column

from ._shared import _JSON
from .base import Base


class ConfigBindingRow(Base):
    """One binding every replica reads (BE-0521).

    Keyed by login session and acting org, as the in-process slots are (BE-0393 unit 2). The row
    with both empty is the deployment's fallback, which a bind carrying no session replaces.
    `source` names what to materialize, or is None for a session that reads the fallback.
    """

    __tablename__ = "config_bindings"

    session_id: Mapped[str] = mapped_column(primary_key=True)
    org_id: Mapped[str] = mapped_column(primary_key=True)
    # A fresh value on every write, so a replica knows whether what it materialized still stands.
    version: Mapped[str] = mapped_column()
    source: Mapped[dict[str, Any] | None] = mapped_column(_JSON, default=None)
    origin: Mapped[str] = mapped_column(default="session")
    # The digest of the launch configuration the fallback row was written over, so deploying a
    # different one discards it.
    launch: Mapped[str] = mapped_column(default="")
