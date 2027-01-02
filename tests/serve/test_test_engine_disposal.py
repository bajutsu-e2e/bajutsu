"""The suite's own engine hygiene (issue #2870): a test engine never waits for the collector."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from _fakes.db_engines import dispose_test_engines
from sqlalchemy import create_engine, text


def test_an_engine_that_connected_is_disposed_with_its_pooled_connection(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'leak.db'}")
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
        raw = connection.connection.driver_connection
    assert isinstance(raw, sqlite3.Connection)
    raw.execute("SELECT 1")  # returned to the pool, still open

    dispose_test_engines()

    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        raw.execute("SELECT 1")


def test_an_engine_that_never_connected_is_not_tracked(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'idle.db'}")
    pool = engine.pool

    dispose_test_engines()

    assert engine.pool is pool  # dispose() would have swapped in a fresh pool


def test_every_test_disposes_its_engines_at_teardown(request: pytest.FixtureRequest) -> None:
    """The tests above call `dispose_test_engines()` directly, so this one guards the autouse wiring."""
    assert "_dispose_connected_engines" in request.fixturenames


def test_an_engine_dropped_mid_test_survives_until_disposal(tmp_path: Path) -> None:
    """Tracking holds engines strongly, so a dropped engine closes at teardown, not on collection."""
    import gc

    engine = create_engine(f"sqlite:///{tmp_path / 'dropped.db'}")
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
        raw = connection.connection.driver_connection
    assert isinstance(raw, sqlite3.Connection)
    del engine, connection  # the tracking set is now the only reference
    gc.collect()

    dispose_test_engines()

    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        raw.execute("SELECT 1")
