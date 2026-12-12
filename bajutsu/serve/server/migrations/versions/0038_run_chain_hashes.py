"""keep the step hashes a supervised run reported while it executed (BE-0581)

Revision ID: 0038
Revises: 0037
Create Date: 2026-12-12
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0038"
down_revision: str | None = "0037"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "run_chain_hashes",
        sa.Column("job_id", sa.String(), primary_key=True),
        sa.Column("scenario_key", sa.String(), primary_key=True),
        sa.Column("idx", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("digest", sa.String(), nullable=False),
        sa.Column("run_id", sa.String(), nullable=True),
        sa.Column("org_id", sa.String(), nullable=True),
    )
    op.create_index("ix_run_chain_hashes_run_id", "run_chain_hashes", ["run_id"])


def downgrade() -> None:
    op.drop_index("ix_run_chain_hashes_run_id", table_name="run_chain_hashes")
    op.drop_table("run_chain_hashes")
