"""An organization's evidence collection, stored as one JSON document (BE-0574)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from ._shared import _JSON
from .base import Base


class CollectionRow(Base):
    """One evidence collection (BE-0574). The document holds the title, note, and member
    references and never a copy of any run's evidence; ``(org_id, slug)`` is the key, so a
    slug is unique per organization and one org cannot read another's."""

    __tablename__ = "collections"

    org_id: Mapped[str] = mapped_column(ForeignKey("orgs.id"), primary_key=True)
    slug: Mapped[str] = mapped_column(primary_key=True)
    doc: Mapped[dict[str, Any]] = mapped_column(_JSON, default=dict)
