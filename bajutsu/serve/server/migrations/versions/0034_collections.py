"""add the evidence collections table (BE-0574)

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-10
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

# JSONB on Postgres, portable JSON elsewhere: must match the model's column type.
_JSON = sa.JSON().with_variant(JSONB, "postgresql")

# revision identifiers, used by Alembic.
revision: str = "0034"
down_revision: str | None = "0033"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "collections",
        sa.Column("org_id", sa.String(), sa.ForeignKey("orgs.id"), primary_key=True),
        sa.Column("slug", sa.String(), primary_key=True),
        sa.Column("doc", _JSON, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("collections")
