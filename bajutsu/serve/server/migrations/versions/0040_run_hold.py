"""add the hold to the runs record: hold_by / hold_at / hold_reason (BE-0594)

Revision ID: 0040
Revises: 0039
Create Date: 2026-12-17
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0040"
down_revision: str | None = "0039"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A held run keeps every purge away from its evidence (BE-0594). All nullable: every existing
    # run is unheld. `hold_by` is a plain column, not an FK, for the reason 0012 gives `deleted_by`.
    op.add_column("runs", sa.Column("hold_by", sa.String(), nullable=True))
    op.add_column("runs", sa.Column("hold_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("runs", sa.Column("hold_reason", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("runs", "hold_reason")
    op.drop_column("runs", "hold_at")
    op.drop_column("runs", "hold_by")
