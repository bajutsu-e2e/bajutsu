"""The real-Postgres serve DB harness (BE-0309).

The fast `check` gate runs the serve DB tests against in-memory SQLite alone — the dialect the
hosted, multi-tenant deployment does not use. The `serve_engine` fixture parametrizes a requesting
test over both dialects: the SQLite parameter runs everywhere; the Postgres parameter carries the
`postgres` marker, so the default gate stays SQLite-only, while the serve-db.yml lane runs it with
`-m postgres` against a real Postgres service container. A test opts in simply by requesting
`serve_engine`.
"""

from __future__ import annotations

import pytest
from _fakes.postgres import _DIALECTS, _EngineFactory, _require_postgres_url, _reset_public_schema


@pytest.fixture(params=_DIALECTS)
def serve_engine(request: pytest.FixtureRequest) -> _EngineFactory:
    """A per-dialect engine factory: SQLite in the gate, real Postgres in the serve-db.yml lane."""
    dialect: str = request.param
    if dialect == "postgresql":
        url = _require_postgres_url()
        _reset_public_schema(url)
    else:
        url = "sqlite://"
    return _EngineFactory(dialect, url)
