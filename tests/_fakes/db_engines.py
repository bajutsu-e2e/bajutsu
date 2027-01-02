"""Dispose the SQLAlchemy engines a test connected. Loaded suite-wide through `pytest_plugins`."""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from sqlalchemy import Connection, Engine


# Every engine that opened a connection since the last test teardown. Held strongly on purpose: an
# engine the code under test builds and drops mid-test (a CLI call, a local start) must survive to
# teardown, or the collector closes its connection first and the warning returns. The tracking
# assumes test engines are function-scoped: an engine that outlives one test is disposed at that
# test's teardown.
_connected_engines: set[Engine] = set()


def _remember_engine(connection: Connection) -> None:
    """Keep the engine alive until teardown disposes it (issue #2870)."""
    _connected_engines.add(connection.engine)


def dispose_test_engines() -> None:
    """Dispose every engine that connected since the last call (issue #2870).

    A test engine left for the garbage collector closes its pooled SQLite connection late and emits
    a `ResourceWarning: unclosed database` that names whichever test was running then, not the one
    that leaked it.
    """
    while _connected_engines:
        _connected_engines.pop().dispose()


@pytest.fixture(scope="session", autouse=True)
def _track_connected_engines() -> Iterator[None]:
    """Record each SQLAlchemy engine on its first connection, whoever created it."""
    from sqlalchemy import Engine, event

    event.listen(Engine, "engine_connect", _remember_engine)
    yield
    # An engine can connect after the last test's teardown (a wider fixture's teardown, a background
    # thread), so dispose once more before the listener goes away.
    dispose_test_engines()
    event.remove(Engine, "engine_connect", _remember_engine)


@pytest.fixture(autouse=True)
def _dispose_connected_engines(_track_connected_engines: None) -> Iterator[None]:
    """Close the test's pooled database connections at its own teardown, after its other fixtures."""
    yield
    dispose_test_engines()
