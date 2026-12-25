"""A per-org, DB-backed CollectionStore for the hosted backend (BE-0574).

`LocalCollectionStore` (in `serve.collections`) keeps one JSON file per collection beside the
runs. `DbCollectionStore` keeps the same seam in the ``collections`` table, scoped by ``org_id``,
so an org's collections survive a restart and no org reads another's. SQLAlchemy is imported
lazily (behind the `db` extra), so the default serve/CLI path never loads it.
"""

from __future__ import annotations

import builtins
import copy
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine
    from sqlalchemy.orm import Session

    from bajutsu.serve.collections.collection_store import Change, Refusal


class DbCollectionStore:
    """A `CollectionStore` over the ``collections`` table for one org."""

    def __init__(self, engine: Engine, org_id: str) -> None:
        self._engine = engine
        self._org_id = org_id

    def list(self, *, strict: bool = False) -> builtins.list[dict[str, Any]]:  # noqa: ARG002
        # A failed query raises either way, so there is nothing for `strict` to add.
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

    def _lock_writes(self, session: Session) -> None:
        """Make the read and the save that follow one exclusive transaction.

        PostgreSQL does it with the row lock. SQLite ignores FOR UPDATE and opens no transaction for
        a SELECT, so it takes the write lock first, as the session's first statement.
        """
        if self._engine.dialect.name == "sqlite":
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")

    def create(self, doc: dict[str, Any]) -> bool:
        from sqlalchemy.exc import IntegrityError
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import CollectionRow

        with Session(self._engine) as session:
            self._lock_writes(session)
            if session.get(CollectionRow, (self._org_id, doc["slug"])) is not None:
                return False
            session.add(CollectionRow(org_id=self._org_id, slug=doc["slug"], doc=doc))
            try:
                session.commit()
            except IntegrityError:  # PostgreSQL: a concurrent create took the slug first
                return False
            return True

    def modify(self, slug: str, change: Change) -> tuple[bool, Refusal]:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import CollectionRow

        with Session(self._engine) as session:
            self._lock_writes(session)
            row = session.get(CollectionRow, (self._org_id, slug), with_for_update=True)
            if row is None:
                return False, None
            # A copy, so the in-place edit reads as a change to the JSON column.
            doc = copy.deepcopy(row.doc)
            refusal = change(doc)
            if refusal is None:
                row.doc = doc
                session.commit()
            return True, refusal

    def delete(self, slug: str, *, refuse: Change | None = None) -> tuple[bool, Refusal]:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import CollectionRow

        with Session(self._engine) as session:
            self._lock_writes(session)
            row = session.get(CollectionRow, (self._org_id, slug), with_for_update=True)
            if row is None:
                return False, None
            refusal = refuse(dict(row.doc)) if refuse is not None else None
            if refusal is None:
                session.delete(row)
                session.commit()
            return True, refusal
