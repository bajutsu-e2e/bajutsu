"""record who executed a run, on the run row (BE-0576)

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-10
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

# revision identifiers, used by Alembic.
revision: str = "0034"
down_revision: str | None = "0033"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# JSONB on Postgres, portable JSON on the SQLite gate — the same variant `models._JSON` picks.
_JSON = sa.JSON().with_variant(JSONB, "postgresql")


def upgrade() -> None:
    # Plain columns, not FKs: the SQLite gate cannot ALTER-ADD an FK, and an executor may be an API
    # key or a CI job, which no table names. All nullable: a run recorded before this reads as an
    # unknown executor.
    op.add_column("runs", sa.Column("executor", _JSON, nullable=True))
    op.add_column("runs", sa.Column("original_executor", _JSON, nullable=True))
    op.add_column("runs", sa.Column("executor_id", sa.String(), nullable=True))
    op.add_column("runs", sa.Column("original_executor_id", sa.String(), nullable=True))
    op.create_index("ix_runs_executor_id", "runs", ["executor_id"])
    op.create_index("ix_runs_original_executor_id", "runs", ["original_executor_id"])


def downgrade() -> None:
    op.drop_index("ix_runs_original_executor_id", table_name="runs")
    op.drop_index("ix_runs_executor_id", table_name="runs")
    op.drop_column("runs", "original_executor_id")
    op.drop_column("runs", "executor_id")
    op.drop_column("runs", "original_executor")
    op.drop_column("runs", "executor")
