"""The run_chain_hashes table: the step hashes a supervised run reported while it executed (BE-0581)."""

from __future__ import annotations

from sqlalchemy import Index
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class RunChainHash(Base):
    """One record's hash of one scenario run's chain, as the worker relayed it.

    Keyed by the job, because the run id is not known to serve until the run ends; `run_id` is
    filled in once it is. Plain strings with no foreign key: a hash can arrive before any row of
    the run exists, and it outlives neither.
    """

    __tablename__ = "run_chain_hashes"
    __table_args__ = (Index("ix_run_chain_hashes_run_id", "run_id"),)

    job_id: Mapped[str] = mapped_column(primary_key=True)
    scenario_key: Mapped[str] = mapped_column(primary_key=True)
    idx: Mapped[int] = mapped_column(primary_key=True)
    digest: Mapped[str]
    run_id: Mapped[str | None] = mapped_column(default=None)
    org_id: Mapped[str | None] = mapped_column(default=None)
