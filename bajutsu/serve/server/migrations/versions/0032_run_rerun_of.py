"""add runs.rerun_of, the run a `run --rerun-failed` run reran (BE-0531)

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-08
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0032"
down_revision: str | None = "0031"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Mirror the manifest's `rerunOf` onto the DB record, so the flakiness view skips a deliberate
    # rerun straight from the DB (BE-0531). Nullable, and null on every row recorded before, which
    # reads as an ordinary run and stays counted. No index: the filter runs in Python over a
    # bounded window of already-fetched rows, as the grouping key's other columns do.
    op.add_column("runs", sa.Column("rerun_of", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("runs", "rerun_of")
