"""date the step hashes a run reported, so unlinked CI rows can expire (BE-0581)

Revision ID: 0039
Revises: 0038
Create Date: 2026-12-13
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0039"
down_revision: str | None = "0038"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("run_chain_hashes") as batch:
        batch.add_column(
            sa.Column(
                "reported_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("run_chain_hashes") as batch:
        batch.drop_column("reported_at")
