"""A per-org, DB-backed CollectionStore for the hosted backend (BE-0574).

`LocalCollectionStore` (in `serve.collections`) keeps one JSON file per collection beside the
runs. `DbCollectionStore` keeps the same seam in the ``collections`` table, scoped by ``org_id``,
so an org's collections survive a restart and no org reads another's. SQLAlchemy is imported
lazily (behind the `db` extra), so the default serve/CLI path never loads it.
"""

from __future__ import annotations

import builtins
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine


class DbCollectionStore:
    """A `CollectionStore` over the ``collections`` table for one org."""

    def __init__(self, engine: Engine, org_id: str) -> None:
        self._engine = engine
        self._org_id = org_id

    def list(self) -> builtins.list[dict[str, Any]]:
        from sqlalchemy import select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import CollectionRow

        with Session(self._engine) as session:
            rows = session.scalars(
                select(CollectionRow)
                .where(CollectionRow.org_id == self._org_id)
                .order_by(CollectionRow.slug)
            )
            return [dict(r.doc) for r in rows]

    def get(self, slug: str) -> dict[str, Any] | None:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import CollectionRow

        with Session(self._engine) as session:
            row = session.get(CollectionRow, (self._org_id, slug))
            return dict(row.doc) if row is not None else None

    def save(self, doc: dict[str, Any]) -> None:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import CollectionRow

        with Session(self._engine) as session:
            row = session.get(CollectionRow, (self._org_id, doc["slug"]))
            if row is None:
                session.add(CollectionRow(org_id=self._org_id, slug=doc["slug"], doc=doc))
            else:
                row.doc = doc
            session.commit()

    def delete(self, slug: str) -> bool:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import CollectionRow

        with Session(self._engine) as session:
            row = session.get(CollectionRow, (self._org_id, slug))
            if row is None:
                return False
            session.delete(row)
            session.commit()
            return True
