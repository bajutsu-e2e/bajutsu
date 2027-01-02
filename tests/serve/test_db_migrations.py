"""The initial Alembic migration must build the same schema as the ORM metadata (BE-0015 7a-2) —
a guard against the migration drifting from models.py. It compares a per-table schema signature
(columns + types + nullability, primary key, foreign keys, unique constraints, indexes), not just
the set of table names, so a column, constraint, or index that drifts is caught too.

The upgrade/downgrade tests are parametrized over both dialects (BE-0309): the fast gate runs them
against a throwaway SQLite file, and the serve-db.yml lane reruns the same assertions against a real
Postgres service — the only place the dialect-specific migration code (0010's `postgresql` FK branch
and the JSONB column variants) actually executes. Running against Postgres requires both
`BAJUTSU_TEST_POSTGRES_URL` and `BAJUTSU_REQUIRE_POSTGRES` to be set (the URL alone skips, so a
developer who accidentally exports the URL against a non-throwaway database can't silently destroy
data via the `DROP SCHEMA public CASCADE` reset)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

# Shared with the serve_engine fixture in tests/serve/conftest.py: constants, dialect params, and the
# double opt-in URL resolver have a single source of truth there so both suites stay in sync.
from _fakes.postgres import _DIALECTS, _require_postgres_url
from alembic.config import Config
from sqlalchemy import (
    Column,
    ForeignKey,
    MetaData,
    String,
    Table,
    create_engine,
    inspect,
    text,
)
from sqlalchemy.engine import Engine

import bajutsu.serve.server as server_pkg
from bajutsu.serve.server.models import Base


def _alembic_config() -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(server_pkg.__file__).parent / "migrations"))
    return cfg


def _schema_signature(engine: Engine) -> dict[str, Any]:
    """Per-table (columns+types+nullability, primary key, foreign keys with `ondelete`, unique
    constraints, indexes) for every table but Alembic's own bookkeeping one — enough to catch
    column/constraint/index drift, not just a missing table. A batch rebuild that loses an index or
    an FK action would otherwise pass."""
    insp = inspect(engine)
    signature: dict[str, Any] = {}
    for table in insp.get_table_names():
        if table == "alembic_version":
            continue
        columns = {(c["name"], str(c["type"]), c["nullable"]) for c in insp.get_columns(table)}
        foreign_keys = {
            (
                tuple(fk["constrained_columns"]),
                fk["referred_table"],
                tuple(fk["referred_columns"]),
                (fk.get("options") or {}).get("ondelete"),
            )
            for fk in insp.get_foreign_keys(table)
        }
        uniques = {tuple(u["column_names"]) for u in insp.get_unique_constraints(table)}
        primary_key = tuple(insp.get_pk_constraint(table)["constrained_columns"])
        indexes = {
            (i["name"], tuple(i["column_names"]), bool(i["unique"]))
            for i in insp.get_indexes(table)
        }
        signature[table] = (columns, foreign_keys, uniques, primary_key, indexes)
    return signature


def _load_migration(name: str) -> ModuleType:
    """Load a migration module by filename stem (e.g. '0010_run_project_fk_set_null')."""
    path = Path(server_pkg.__file__).parent / "migrations" / "versions" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _reset_schema(url: str) -> None:
    """Drop every table so an upgrade or `create_all` starts from an empty database. The SQLite
    branch uses a throwaway file per test (fresh), but the shared Postgres service persists across
    tests, so each test must clear it explicitly to avoid leftover tables from a prior parameter."""
    engine = create_engine(url)
    try:
        if engine.dialect.name == "postgresql":
            with engine.begin() as conn:
                conn.execute(text("DROP SCHEMA public CASCADE"))
                conn.execute(text("CREATE SCHEMA public"))
        else:
            meta = MetaData()
            meta.reflect(bind=engine)
            meta.drop_all(engine)
    finally:
        engine.dispose()


@pytest.fixture
def migration_db_url(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> str:
    """A clean, empty database URL for the requested dialect, wired into `BAJUTSU_DATABASE_URL` so
    the Alembic config resolves it. SQLite uses a throwaway file; Postgres uses the service from
    `BAJUTSU_TEST_POSTGRES_URL`. Both env vars must be set together: the URL without the flag skips
    rather than running the destructive schema reset, so a developer who accidentally exports the URL
    against a non-throwaway database can't silently destroy data. The dedicated lane sets both.
    A missing URL with the flag set fails loudly so the lane can't report a false green."""
    if request.param == "postgresql":
        url = _require_postgres_url()
    else:
        url = f"sqlite:///{tmp_path / 'm.db'}"
    _reset_schema(url)
    monkeypatch.setenv("BAJUTSU_DATABASE_URL", url)
    return url


def test_project_id_fk_name_reflects_the_correct_constraint() -> None:
    # Exercises the reflection helper from migration 0010 against a SQLite schema where the FK
    # is created with an explicit name — simulating the Postgres auto-name the migration assumes.
    # Guards that the constrained_columns filter and name extraction work correctly.
    meta = MetaData()
    Table("projects", meta, Column("id", String, primary_key=True))
    Table(
        "runs",
        meta,
        Column("id", String, primary_key=True),
        Column("project_id", String, ForeignKey("projects.id", name="runs_project_id_fkey")),
    )
    engine = create_engine("sqlite://")
    meta.create_all(engine)

    mod = _load_migration("0010_run_project_fk_set_null")
    with engine.connect() as conn:
        name = mod._project_id_fk_name(conn)
    assert name == "runs_project_id_fkey"


@pytest.mark.parametrize("migration_db_url", _DIALECTS, indirect=True)
def test_initial_migration_matches_the_orm_schema(migration_db_url: str) -> None:
    from alembic import command

    command.upgrade(_alembic_config(), "head")
    migrated_engine = create_engine(migration_db_url)
    try:
        migrated = _schema_signature(migrated_engine)
    finally:
        # Dispose before `_reset_schema` drops the Postgres `public` schema, so this test invocation
        # fully owns its connections and no pooled connection lingers during the DDL.
        migrated_engine.dispose()

    _reset_schema(migration_db_url)
    fresh = create_engine(migration_db_url)
    try:
        Base.metadata.create_all(fresh)
        assert migrated == _schema_signature(fresh)
    finally:
        fresh.dispose()


@pytest.mark.parametrize("migration_db_url", _DIALECTS, indirect=True)
def test_0017_carries_a_single_editor_team_into_the_list(migration_db_url: str) -> None:
    # The one migration in this series that moves data, not just columns (BE-0375 unit 9): an
    # `editor_team` an admin set through the API lives nowhere but this row, since the write stamps
    # `membership_seeded_at` and no later startup reseeds it from the `orgs:` block. Dropping the
    # column without the copy would demote every editor of such an org to viewer, silently.
    from alembic import command

    cfg = _alembic_config()
    command.upgrade(cfg, "0016")
    engine = create_engine(migration_db_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO orgs (id, slug, name, editor_team) "
                    "VALUES ('acme', 'acme', 'Acme', 'acme-gh/scenario-maintainers')"
                )
            )
            # A row that never had one must not gain an entry the copy invented.
            conn.execute(
                text("INSERT INTO orgs (id, slug, name) VALUES ('globex', 'globex', 'Globex')")
            )
    finally:
        engine.dispose()

    command.upgrade(cfg, "0017")
    engine = create_engine(migration_db_url)
    try:
        with engine.connect() as conn:
            rows: dict[str, str] = dict(
                conn.execute(text("SELECT id, editor_teams FROM orgs")).all()  # type: ignore[arg-type]
            )
        # SQLite hands back the stored JSON text; Postgres decodes JSONB into Python. Compare
        # through `json.loads` on the string form so one assertion covers both dialects.
        acme = rows["acme"]
        assert (json.loads(acme) if isinstance(acme, str) else acme) == [
            "acme-gh/scenario-maintainers"
        ]
        assert rows["globex"] is None
    finally:
        engine.dispose()

    # The way back carries the first entry, so downgrading an org that never gained a second Team is
    # lossless — the only direction an operator can reverse this migration in without losing a role.
    command.downgrade(cfg, "0016")
    engine = create_engine(migration_db_url)
    try:
        with engine.connect() as conn:
            back: dict[str, str] = dict(
                conn.execute(text("SELECT id, editor_team FROM orgs")).all()
            )
        assert back == {"acme": "acme-gh/scenario-maintainers", "globex": None}
    finally:
        engine.dispose()


@pytest.mark.parametrize("migration_db_url", _DIALECTS, indirect=True)
def test_downgrade_base_removes_the_tables(migration_db_url: str) -> None:
    from alembic import command

    cfg = _alembic_config()
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")

    engine = create_engine(migration_db_url)
    try:
        remaining = set(inspect(engine).get_table_names()) - {"alembic_version"}
    finally:
        engine.dispose()
    assert remaining == set()


@pytest.mark.parametrize("migration_db_url", _DIALECTS, indirect=True)
def test_0020_carries_live_sessions_and_orgs_through_the_table_rebuild(
    migration_db_url: str,
) -> None:
    """0020's downgrade drops columns, which SQLite can only do by rebuilding the table. Every
    other migration test starts from an empty database, so a rebuild that silently dropped live
    rows — signing every user out, or losing an org's membership — would go unnoticed."""
    from alembic import command

    cfg = _alembic_config()
    command.upgrade(cfg, "0019")
    engine = create_engine(migration_db_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO orgs (id, slug, name, members) "
                    "VALUES ('acme', 'acme', 'Acme', '[]')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO sessions (id, identity, expires_at) "
                    "VALUES ('s1', 'alice', '2099-01-01 00:00:00')"
                )
            )
        command.upgrade(cfg, "0020")
        with engine.begin() as conn:
            # Additive and unbackfilled: the live session stays live and reads as human, and the
            # org admits no pipeline until an operator lists one.
            assert [tuple(r) for r in conn.execute(text("SELECT org, kind FROM sessions"))] == [
                (None, None)
            ]
            assert [
                tuple(r) for r in conn.execute(text("SELECT allowed_repositories FROM orgs"))
            ] == [(None,)]
        command.downgrade(cfg, "0019")
        with engine.begin() as conn:
            assert [tuple(r) for r in conn.execute(text("SELECT id, identity FROM sessions"))] == [
                ("s1", "alice")
            ]
            assert [tuple(r) for r in conn.execute(text("SELECT id FROM orgs"))] == [("acme",)]
    finally:
        engine.dispose()


@pytest.mark.parametrize("migration_db_url", _DIALECTS, indirect=True)
def test_0022_adds_an_unset_cancel_flag_to_existing_jobs(migration_db_url: str) -> None:
    """0022 lands under a live queue: a job leased before it must read as not cancelled. The
    downgrade's table rebuild on SQLite must keep every job, and turn `cancelled` into `failed`."""
    from alembic import command

    cfg = _alembic_config()
    command.upgrade(cfg, "0021")
    engine = create_engine(migration_db_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO jobs (id, org_id, spec, capabilities, status, attempts, result, "
                    "batch_state) VALUES ('j1', 'o', '{}', '[]', 'leased', 0, '{}', '{}')"
                )
            )
        command.upgrade(cfg, "0022")
        with engine.begin() as conn:
            assert [tuple(r) for r in conn.execute(text("SELECT cancel_requested FROM jobs"))] == [
                (False,)
            ]
            conn.execute(
                text(
                    "INSERT INTO jobs (id, org_id, spec, capabilities, status, attempts, result, "
                    "batch_state) VALUES ('j2', 'o', '{}', '[]', 'cancelled', 0, '{}', '{}')"
                )
            )
        command.downgrade(cfg, "0021")
        with engine.begin() as conn:
            # The older code knows no `cancelled`, so the downgrade folds it into `failed`.
            rows = conn.execute(text("SELECT id, status FROM jobs ORDER BY id"))
            assert [tuple(r) for r in rows] == [("j1", "leased"), ("j2", "failed")]
    finally:
        engine.dispose()


@pytest.mark.parametrize("migration_db_url", _DIALECTS, indirect=True)
def test_0023_adds_an_idle_handoff_to_existing_jobs(migration_db_url: str) -> None:
    """0023 lands under a live queue: a job leased before it waits on nobody and holds no answer.
    The downgrade's table rebuild on SQLite must keep every job."""
    from alembic import command

    cfg = _alembic_config()
    command.upgrade(cfg, "0022")
    engine = create_engine(migration_db_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO jobs (id, org_id, spec, capabilities, status, attempts, result, "
                    "batch_state) VALUES ('j1', 'o', '{}', '[]', 'leased', 0, '{}', '{}')"
                )
            )
        command.upgrade(cfg, "0023")
        with engine.begin() as conn:
            rows = conn.execute(text("SELECT handoff_pending, handoff_response FROM jobs"))
            assert [tuple(r) for r in rows] == [(False, None)]
        command.downgrade(cfg, "0022")
        with engine.begin() as conn:
            rows = conn.execute(text("SELECT id, status FROM jobs"))
            assert [tuple(r) for r in rows] == [("j1", "leased")]
    finally:
        engine.dispose()


@pytest.mark.parametrize("migration_db_url", _DIALECTS, indirect=True)
def test_0024_adds_run_coordinates_null_on_existing_runs(migration_db_url: str) -> None:
    """0024 adds the coordinates column; a run recorded before it carries none (BE-0452)."""
    from alembic import command

    cfg = _alembic_config()
    command.upgrade(cfg, "0023")
    engine = create_engine(migration_db_url)
    try:
        command.upgrade(cfg, "0024")
        columns = {c["name"] for c in inspect(engine).get_columns("runs")}
        assert "run_coordinates" in columns
        command.downgrade(cfg, "0023")
        columns = {c["name"] for c in inspect(engine).get_columns("runs")}
        assert "run_coordinates" not in columns
    finally:
        engine.dispose()


@pytest.mark.parametrize("migration_db_url", _DIALECTS, indirect=True)
def test_0025_adds_job_groups_and_leaves_existing_jobs_ungrouped(migration_db_url: str) -> None:
    """0025 adds the group table and the job columns; a job queued before it belongs to no group."""
    from alembic import command

    cfg = _alembic_config()
    command.upgrade(cfg, "0024")
    engine = create_engine(migration_db_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO jobs (id, org_id, spec, capabilities, status, attempts, result, "
                    "batch_state) VALUES ('1', 'o', '{}', '[]', 'queued', 0, '{}', '{}')"
                )
            )
        command.upgrade(cfg, "0025")
        assert inspect(engine).has_table("job_groups")
        with engine.connect() as conn:
            row = conn.execute(text("SELECT group_id, actor FROM jobs WHERE id = '1'")).one()
        assert tuple(row) == (None, None)
        command.downgrade(cfg, "0024")
        assert not inspect(engine).has_table("job_groups")
        assert "group_id" not in {c["name"] for c in inspect(engine).get_columns("jobs")}
    finally:
        engine.dispose()


@pytest.mark.parametrize("migration_db_url", _DIALECTS, indirect=True)
def test_0026_makes_a_group_key_unique_within_its_org(migration_db_url: str) -> None:
    """0026 keeps a group written before it and refuses a second group under its org and key."""
    from alembic import command
    from sqlalchemy.exc import IntegrityError

    cfg = _alembic_config()
    command.upgrade(cfg, "0025")
    engine = create_engine(migration_db_url)
    insert = "INSERT INTO job_groups (id, org_id, key) VALUES (:id, :org, 'k')"
    try:
        with engine.begin() as conn:
            conn.execute(text(insert), {"id": "g1", "org": "o"})
        command.upgrade(cfg, "0026")
        with engine.connect() as conn:
            assert conn.execute(text("SELECT digest FROM job_groups")).scalar_one() is None
        with engine.begin() as conn:
            conn.execute(text(insert), {"id": "g2", "org": "other"})
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(text(insert), {"id": "g3", "org": "o"})
        command.downgrade(cfg, "0025")
        assert "digest" not in {c["name"] for c in inspect(engine).get_columns("job_groups")}
    finally:
        engine.dispose()


@pytest.mark.parametrize("migration_db_url", _DIALECTS, indirect=True)
def test_0030_adds_an_unset_notify_and_an_empty_group_events_table(migration_db_url: str) -> None:
    """0030 lands under a live queue: an existing group notifies no sink, and each event is owed once
    per group and sink. The downgrade drops the table and keeps the group."""
    from alembic import command
    from sqlalchemy.exc import IntegrityError

    cfg = _alembic_config()
    command.upgrade(cfg, "0029")
    engine = create_engine(migration_db_url)
    event = (
        "INSERT INTO group_events (id, group_id, sink, event, occurred_at, state, attempts, "
        "next_attempt_at) VALUES (:id, 'g1', 'github', 'queued', CURRENT_TIMESTAMP, 'pending', 0, "
        "CURRENT_TIMESTAMP)"
    )
    try:
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO job_groups (id, org_id, key) VALUES ('g1', 'o', 'k')"))
        command.upgrade(cfg, "0030")
        with engine.connect() as conn:
            assert conn.execute(text("SELECT notify FROM job_groups")).scalar_one() is None
            assert conn.execute(text("SELECT count(*) FROM group_events")).scalar_one() == 0
        with engine.begin() as conn:
            conn.execute(text(event), {"id": "e1"})
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(text(event), {"id": "e2"})
        command.downgrade(cfg, "0029")
        assert "group_events" not in inspect(engine).get_table_names()
        assert "notify" not in {c["name"] for c in inspect(engine).get_columns("job_groups")}
        with engine.connect() as conn:
            assert conn.execute(text("SELECT id FROM job_groups")).scalar_one() == "g1"
    finally:
        engine.dispose()


@pytest.mark.parametrize("migration_db_url", _DIALECTS, indirect=True)
def test_0031_adds_an_empty_run_app_versions_table(migration_db_url: str) -> None:
    """0031 only adds a table, so existing runs are untouched; the downgrade drops it (BE-0532)."""
    from alembic import command

    cfg = _alembic_config()
    command.upgrade(cfg, "0030")
    engine = create_engine(migration_db_url)
    try:
        command.upgrade(cfg, "0031")
        assert "run_app_versions" in inspect(engine).get_table_names()
        with engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM run_app_versions")).scalar_one() == 0
        command.downgrade(cfg, "0030")
        assert "run_app_versions" not in inspect(engine).get_table_names()
    finally:
        engine.dispose()


@pytest.mark.parametrize("migration_db_url", _DIALECTS, indirect=True)
def test_0027_adds_an_unset_fail_fast_flag_and_cancel_reason_to_existing_rows(
    migration_db_url: str,
) -> None:
    """0027 lands under a live queue: an existing group does not stop on a failure, and an existing
    job holds no cancel reason. The downgrade's table rebuilds on SQLite must keep both rows."""
    from alembic import command

    cfg = _alembic_config()
    command.upgrade(cfg, "0026")
    engine = create_engine(migration_db_url)
    try:
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO job_groups (id, org_id, key) VALUES ('g1', 'o', 'k')"))
            conn.execute(
                text(
                    "INSERT INTO jobs (id, org_id, spec, capabilities, status, attempts, result, "
                    "batch_state) VALUES ('j1', 'o', '{}', '[]', 'leased', 0, '{}', '{}')"
                )
            )
        command.upgrade(cfg, "0027")
        with engine.connect() as conn:
            assert [tuple(r) for r in conn.execute(text("SELECT fail_fast FROM job_groups"))] == [
                (False,)
            ]
            assert conn.execute(text("SELECT cancel_reason FROM jobs")).scalar_one() is None
        command.downgrade(cfg, "0026")
        assert "fail_fast" not in {c["name"] for c in inspect(engine).get_columns("job_groups")}
        assert "cancel_reason" not in {c["name"] for c in inspect(engine).get_columns("jobs")}
        with engine.connect() as conn:
            assert conn.execute(text("SELECT id FROM job_groups")).scalar_one() == "g1"
            assert [tuple(r) for r in conn.execute(text("SELECT id, status FROM jobs"))] == [
                ("j1", "leased")
            ]
    finally:
        engine.dispose()


@pytest.mark.parametrize("migration_db_url", _DIALECTS, indirect=True)
def test_0028_adds_the_api_keys_table_and_drops_it_again(migration_db_url: str) -> None:
    from alembic import command

    cfg = _alembic_config()
    command.upgrade(cfg, "0028")
    engine = create_engine(migration_db_url)
    try:
        assert "api_keys" in inspect(engine).get_table_names()
        command.downgrade(cfg, "0027")
        assert "api_keys" not in inspect(engine).get_table_names()
    finally:
        engine.dispose()


@pytest.mark.parametrize("migration_db_url", _DIALECTS, indirect=True)
def test_0032_adds_a_null_rerun_of_that_older_runs_keep(migration_db_url: str) -> None:
    """0032 adds one nullable column; a run recorded before it reads as an ordinary run (BE-0531)."""
    from alembic import command

    cfg = _alembic_config()
    command.upgrade(cfg, "0031")
    engine = create_engine(migration_db_url)
    try:
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO orgs (id, slug, name) VALUES ('o', 'o', 'O')"))
            conn.execute(
                text(
                    "INSERT INTO runs (id, org_id, status, summary) VALUES ('r1', 'o', 'done', '{}')"
                )
            )
        command.upgrade(cfg, "0032")
        with engine.connect() as conn:
            assert conn.execute(text("SELECT rerun_of FROM runs")).scalar_one() is None
        command.downgrade(cfg, "0031")
        assert "rerun_of" not in {c["name"] for c in inspect(engine).get_columns("runs")}
    finally:
        engine.dispose()


@pytest.mark.parametrize("migration_db_url", _DIALECTS, indirect=True)
def test_0034_adds_the_collections_table_and_drops_it_again(migration_db_url: str) -> None:
    from alembic import command

    cfg = _alembic_config()
    command.upgrade(cfg, "0034")
    engine = create_engine(migration_db_url)
    try:
        assert "collections" in inspect(engine).get_table_names()
        command.downgrade(cfg, "0033")
        assert "collections" not in inspect(engine).get_table_names()
    finally:
        engine.dispose()


@pytest.mark.parametrize("migration_db_url", _DIALECTS, indirect=True)
def test_0035_adds_null_executor_columns_that_older_runs_keep(migration_db_url: str) -> None:
    """0035 adds four nullable columns; a run recorded before it reads as an unknown executor (BE-0576)."""
    from alembic import command

    cfg = _alembic_config()
    command.upgrade(cfg, "0034")
    engine = create_engine(migration_db_url)
    try:
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO orgs (id, slug, name) VALUES ('o', 'o', 'O')"))
            conn.execute(
                text(
                    "INSERT INTO runs (id, org_id, status, summary) VALUES ('r1', 'o', 'done', '{}')"
                )
            )
        command.upgrade(cfg, "0035")
        with engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT executor, original_executor, executor_id, original_executor_id FROM runs"
                )
            ).one()
            assert tuple(row) == (None, None, None, None)
        assert {"ix_runs_executor_id", "ix_runs_original_executor_id"} <= {
            i["name"] for i in inspect(engine).get_indexes("runs")
        }
        command.downgrade(cfg, "0034")
        cols = {c["name"] for c in inspect(engine).get_columns("runs")}
        assert not cols & {"executor", "original_executor", "executor_id", "original_executor_id"}
    finally:
        engine.dispose()


@pytest.mark.parametrize("migration_db_url", _DIALECTS, indirect=True)
def test_0036_adds_a_null_public_key_that_older_keys_keep(migration_db_url: str) -> None:
    """0036 adds one nullable column; a key issued before it admits a bearer and cannot sign (BE-0576)."""
    from alembic import command

    cfg = _alembic_config()
    command.upgrade(cfg, "0035")
    engine = create_engine(migration_db_url)
    try:
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO orgs (id, slug, name) VALUES ('o', 'o', 'O')"))
            conn.execute(
                text(
                    "INSERT INTO api_keys (id, org_id, name, role, secret_hash, expires_at) "
                    "VALUES ('k', 'o', 'n', 'viewer', 'h', '2030-01-01 00:00:00')"
                )
            )
        command.upgrade(cfg, "0036")
        with engine.connect() as conn:
            assert conn.execute(text("SELECT public_key FROM api_keys")).scalar_one() is None
        command.downgrade(cfg, "0035")
        assert "public_key" not in {c["name"] for c in inspect(engine).get_columns("api_keys")}
    finally:
        engine.dispose()


@pytest.mark.parametrize("migration_db_url", _DIALECTS, indirect=True)
def test_0019_keeps_existing_runs_through_the_project_column_rebuild(migration_db_url: str) -> None:
    """0019 drops `runs.project_id` through a SQLite batch rebuild; a rebuild that lost rows or the
    table's indexes would pass an empty-database run (BE-0404)."""
    from alembic import command

    cfg = _alembic_config()
    command.upgrade(cfg, "0018")
    engine = create_engine(migration_db_url)
    try:
        before = {i["name"] for i in inspect(engine).get_indexes("runs")}
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO orgs (id, slug, name) VALUES ('o', 'o', 'O')"))
            conn.execute(text("INSERT INTO projects (id, org_id, name) VALUES ('p', 'o', 'proj')"))
            conn.execute(
                text(
                    "INSERT INTO runs (id, org_id, project_id, status, summary) "
                    "VALUES ('r1', 'o', 'p', 'done', '{}')"
                )
            )
        command.upgrade(cfg, "0019")
        with engine.connect() as conn:
            row = conn.execute(text("SELECT id, org_id, status, label, target FROM runs")).one()
            assert tuple(row) == ("r1", "o", "done", None, None)
        cols = {c["name"] for c in inspect(engine).get_columns("runs")}
        assert "project_id" not in cols
        assert before <= {i["name"] for i in inspect(engine).get_indexes("runs")}
        # The way back rebuilds `runs` once more to re-add the FK-bearing column; the run must
        # survive that too, unattached to the empty `projects` table the downgrade recreates.
        command.downgrade(cfg, "0018")
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT id, project_id FROM runs"))
            assert [tuple(r) for r in rows] == [("r1", None)]
    finally:
        engine.dispose()


@pytest.mark.parametrize("migration_db_url", _DIALECTS, indirect=True)
def test_0039_dates_existing_chain_hashes_through_the_table_rebuild(migration_db_url: str) -> None:
    """0039 adds a NOT NULL `reported_at` with a server default to a populated table; an existing
    row must survive with a date, and the table's index must survive the rebuild (BE-0581)."""
    from alembic import command

    cfg = _alembic_config()
    command.upgrade(cfg, "0038")
    engine = create_engine(migration_db_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO run_chain_hashes (job_id, scenario_key, idx, digest) "
                    "VALUES ('j', 's', 0, 'd')"
                )
            )
        command.upgrade(cfg, "0039")
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT job_id, digest, reported_at FROM run_chain_hashes")
            ).one()
            assert tuple(row[:2]) == ("j", "d")
            assert row[2] is not None
        assert "ix_run_chain_hashes_run_id" in {
            i["name"] for i in inspect(engine).get_indexes("run_chain_hashes")
        }
        command.downgrade(cfg, "0038")
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT job_id, digest FROM run_chain_hashes"))
            assert [tuple(r) for r in rows] == [("j", "d")]
        cols = {c["name"] for c in inspect(engine).get_columns("run_chain_hashes")}
        assert "reported_at" not in cols
        assert "ix_run_chain_hashes_run_id" in {
            i["name"] for i in inspect(engine).get_indexes("run_chain_hashes")
        }
    finally:
        engine.dispose()


@pytest.mark.parametrize("migration_db_url", _DIALECTS, indirect=True)
def test_0041_indexes_session_expiry_and_keeps_existing_sessions(migration_db_url: str) -> None:
    """0041 adds an index only; a session issued before it survives and the downgrade drops it."""
    from alembic import command

    cfg = _alembic_config()
    command.upgrade(cfg, "0040")
    engine = create_engine(migration_db_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text("INSERT INTO sessions (id, expires_at) VALUES ('s', '2030-01-01 00:00:00')")
            )
        command.upgrade(cfg, "0041")
        assert "ix_sessions_expires_at" in {
            i["name"] for i in inspect(engine).get_indexes("sessions")
        }
        with engine.connect() as conn:
            assert conn.execute(text("SELECT id FROM sessions")).scalar_one() == "s"
        command.downgrade(cfg, "0040")
        assert "ix_sessions_expires_at" not in {
            i["name"] for i in inspect(engine).get_indexes("sessions")
        }
    finally:
        engine.dispose()


@pytest.mark.parametrize("migration_db_url", _DIALECTS, indirect=True)
def test_0042_adds_the_job_id_counter(migration_db_url: str) -> None:
    """0042 creates an empty counter; the server seeds it, and the downgrade drops it."""
    from alembic import command

    cfg = _alembic_config()
    command.upgrade(cfg, "0042")
    engine = create_engine(migration_db_url)
    try:
        with engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM job_id_counter")).scalar_one() == 0
        command.downgrade(cfg, "0041")
        assert "job_id_counter" not in inspect(engine).get_table_names()
    finally:
        engine.dispose()


@pytest.mark.parametrize("migration_db_url", _DIALECTS, indirect=True)
def test_0043_adds_shared_bindings_and_the_provider_language(migration_db_url: str) -> None:
    """0043 adds `config_bindings` and a language on provider settings; the downgrade drops both."""
    from alembic import command

    cfg = _alembic_config()
    command.upgrade(cfg, "0043")
    engine = create_engine(migration_db_url)
    try:
        assert "config_bindings" in inspect(engine).get_table_names()
        assert "language" in {c["name"] for c in inspect(engine).get_columns("provider_settings")}
        command.downgrade(cfg, "0042")
        assert "config_bindings" not in inspect(engine).get_table_names()
        assert "language" not in {
            c["name"] for c in inspect(engine).get_columns("provider_settings")
        }
    finally:
        engine.dispose()


@pytest.mark.parametrize("migration_db_url", _DIALECTS, indirect=True)
def test_0044_indexes_runs_by_org_and_age(migration_db_url: str) -> None:
    """0044 adds the run history index only; the downgrade drops it."""
    from alembic import command

    cfg = _alembic_config()
    command.upgrade(cfg, "0044")
    engine = create_engine(migration_db_url)
    try:
        indexes = {i["name"]: i["column_names"] for i in inspect(engine).get_indexes("runs")}
        assert indexes["ix_runs_org_id_created_at"] == ["org_id", "created_at"]
        command.downgrade(cfg, "0043")
        assert "ix_runs_org_id_created_at" not in {
            i["name"] for i in inspect(engine).get_indexes("runs")
        }
    finally:
        engine.dispose()
