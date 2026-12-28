"""The job-id counter: the one row every replica draws its job ids from."""

from __future__ import annotations

from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class JobIdCounter(Base):
    """The highest job id handed out so far (BE-0521).

    A per-process counter gives two replicas over one database the same next id, so the second
    insert into ``jobs`` collides. One row, raised by a single ``UPDATE ... RETURNING``, lets the
    database order the draws. A sequence would do it on PostgreSQL alone; SQLite has none.
    """

    __tablename__ = "job_id_counter"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    last: Mapped[int] = mapped_column(default=0)
