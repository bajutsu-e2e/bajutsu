"""add user-scoped API keys and the run's upload-by-key attribution

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-10
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0033"
down_revision: str | None = "0032"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The user a personal key acts for. Null for an organization key, which acts for nobody. A plain
    # column, not an FK, like `created_by`: SQLite cannot ALTER-ADD an FK column, and the row must
    # outlive the user it names.
    op.add_column("api_keys", sa.Column("user_id", sa.String(), nullable=True))
    # The key a run was uploaded with, so a run that arrived by API key reads as such whether the key
    # was the org's or a person's. Null for every run recorded before, and for one not uploaded by key.
    op.add_column("runs", sa.Column("uploaded_via_key", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("runs", "uploaded_via_key")
    op.drop_column("api_keys", "user_id")
