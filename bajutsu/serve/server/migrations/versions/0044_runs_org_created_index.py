"""index runs(org_id, created_at) for the run history listing

Revision ID: 0044
Revises: 0043
Create Date: 2026-12-31
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0044"
down_revision: str | None = "0043"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The history listing filters by org and orders by age; without this it scans and sorts every run.
    op.create_index("ix_runs_org_id_created_at", "runs", ["org_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_runs_org_id_created_at", table_name="runs")
