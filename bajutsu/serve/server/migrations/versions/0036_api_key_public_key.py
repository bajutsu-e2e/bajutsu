"""store the public half of an API key's signing pair (BE-0576)

Revision ID: 0036
Revises: 0035
Create Date: 2026-12-10
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0036"
down_revision: str | None = "0035"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Null for every key issued before signing: it keeps admitting a bearer and cannot sign a run.
    op.add_column("api_keys", sa.Column("public_key", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("api_keys", "public_key")
