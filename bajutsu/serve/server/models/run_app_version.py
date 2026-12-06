"""The run_app_versions table: the deployed version each web target of a run exercised (BE-0532)."""

from __future__ import annotations

from sqlalchemy import ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class RunAppVersion(Base):
    __tablename__ = "run_app_versions"
    # A run can drive more than one web target, so the version is a child row rather than a column
    # of `runs`; the history filter reads it by value.
    __table_args__ = (Index("ix_run_app_versions_version", "version"),)

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True)
    target: Mapped[str] = mapped_column(primary_key=True)
    version: Mapped[str]
