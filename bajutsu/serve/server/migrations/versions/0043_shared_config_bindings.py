"""shared config bindings, and the persisted AI output language

Revision ID: 0043
Revises: 0042
Create Date: 2026-12-27
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0043"
down_revision: str | None = "0042"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "config_bindings",
        sa.Column("session_id", sa.String(), primary_key=True),
        sa.Column("org_id", sa.String(), primary_key=True),
        sa.Column("version", sa.String(), nullable=False),
        sa.Column("source", sa.JSON().with_variant(postgresql.JSONB(), "postgresql")),
        sa.Column("origin", sa.String(), nullable=False),
        sa.Column("launch", sa.String(), nullable=False),
    )
    op.add_column(
        "provider_settings",
        sa.Column("language", sa.String(), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("provider_settings", "language")
    op.drop_table("config_bindings")
