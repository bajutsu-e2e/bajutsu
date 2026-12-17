"""Run holds (BE-0594): a hold keeps every purge away from a run's evidence.

Covers the hold record, both artifact stores' ``.hold`` entry, the repository's ``hold_*`` columns,
the hold and release operations with their audit entries and role gate, every purge path that must
honour a hold (the retention sweep, a single purge, a bulk purge), the `hold` field of the run, crawl
and Trash listings, the move of a store hold onto a run's later row, the routes through both
transports, and the run archive that leaves ``.hold`` out. The bundle upload's refusal of a ``.hold`` entry sits with its other refusals in
`test_run_import_bundle.py`. Local seams, no mocks.
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from _shared import FakeObjectStore, _get_json, _post, _serve
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select

from bajutsu.common.report.archive import archive_run_dir
from bajutsu.common.run_meta.hold import HOLD_REASON_MAX, RunHold
from bajutsu.serve import operations as ops
from bajutsu.serve.artifacts import LocalArtifactStore
from bajutsu.serve.authz import _is_hold_path, forbidden_for_role, required_role
from bajutsu.serve.server.app import make_app
from bajutsu.serve.server.artifacts import ObjectStorageArtifactStore
from bajutsu.serve.server.db import RunRecord, SqlRepository
from bajutsu.serve.server.models import AuditLog, Base
from bajutsu.serve.state import ServeState, StoreBundle

_HOLD = RunHold(by="alice", at="2026-12-01T00:00:00+00:00", reason="release 1.4 sign-off")
_LATER = timedelta(days=40)


def _local_state(tmp_path: Path) -> ServeState:
    state = ServeState(runs_dir=tmp_path / "runs")
    state.run_retention_days = 30
    return state


def _hosted_state(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> tuple[ServeState, SqlRepository]:
    engine = serve_engine()
    Base.metadata.create_all(engine)
    repo = SqlRepository(engine)
    repo.ensure_org("default", slug="default", name="default")
    repo.upsert_user("admin", org_id="default", github_login="admin", email="a@x", role="admin")
    repo.upsert_user("editor", org_id="default", github_login="editor", email="e@x", role="editor")
    state = ServeState(runs_dir=tmp_path / "runs", repository=repo)
    state.run_retention_days = 30
    return state, repo


def _run_dir(state: ServeState, run_id: str) -> None:
    d = state.runs_dir / run_id
    d.mkdir(parents=True)
    (d / "manifest.json").write_text('{"ok": true, "scenarios": []}')


def _audit(repo: SqlRepository) -> list[tuple[str, str, dict[str, object]]]:
    with repo._engine.connect() as conn:
        rows = conn.execute(select(AuditLog.action, AuditLog.target, AuditLog.detail)).all()
    return [(str(r[0]), str(r[1]), dict(r[2] or {})) for r in rows]


def _hold(state: ServeState, run_id: str, reason: str = "keep", actor: str | None = None) -> int:
    return ops.hold_run(state, run_id, {"reason": reason}, actor=actor)[1]


# --- the record ---


def test_hold_record_round_trips_through_json() -> None:
    assert RunHold.from_json(_HOLD.to_json()) == _HOLD
    assert RunHold.from_json(None) is None


@pytest.mark.parametrize("raw", ["{nope", "[]", b"\xff"])
def test_an_unreadable_hold_entry_still_holds(raw: str | bytes) -> None:
    # Losing the guard on a parse error would let a purge through.
    assert RunHold.from_json(raw) == RunHold(by=None, at="", reason="")


# --- the local store ---


def test_local_hold_moves_with_the_run_into_the_trash(tmp_path: Path) -> None:
    state = _local_state(tmp_path)
    _run_dir(state, "r1")
    store = state.artifacts
    assert store.hold_run("r1", _HOLD)
    assert store.soft_delete_run("r1")
    assert (state.runs_dir / ".trash" / "r1" / ".hold").is_file()
    assert store.run_hold("r1") == _HOLD
    assert store.restore_run("r1")
    assert store.run_hold("r1") == _HOLD
    assert store.release_run("r1") and store.run_hold("r1") is None
    assert not store.release_run("r1")


def test_local_hold_needs_a_run_and_never_serves(tmp_path: Path) -> None:
    state = _local_state(tmp_path)
    store = state.artifacts
    assert not store.hold_run("ghost", _HOLD)
    assert not store.hold_run("../x", _HOLD)
    _run_dir(state, "r1")
    store.hold_run("r1", _HOLD)
    assert store.get("r1/.hold") is None
    assert not store.exists("r1/.hold")


def test_local_archive_leaves_the_hold_out(tmp_path: Path) -> None:
    state = _local_state(tmp_path)
    _run_dir(state, "r1")
    state.artifacts.hold_run("r1", _HOLD)
    names = zipfile.ZipFile(io.BytesIO(archive_run_dir(state.runs_dir / "r1"))).namelist()
    assert names == ["r1/manifest.json"]


def test_local_held_runs_reads_live_and_trashed_in_one_pass(tmp_path: Path) -> None:
    state = _local_state(tmp_path)
    for run_id in ("r1", "r2", "r3"):
        _run_dir(state, run_id)
    store = state.artifacts
    store.hold_run("r1", _HOLD)
    store.hold_run("r2", _HOLD)
    store.soft_delete_run("r2")
    assert store.held_runs() == {"r1": _HOLD, "r2": _HOLD}
    assert _local_state(tmp_path / "empty").artifacts.held_runs() == {}


# --- the object store ---


def _object_store() -> tuple[ObjectStorageArtifactStore, FakeObjectStore]:
    fake = FakeObjectStore({"runs/r1/manifest.json": b'{"ok": true, "scenarios": []}'})
    return ObjectStorageArtifactStore(fake, prefix="runs/"), fake


def test_object_store_hold_lifecycle() -> None:
    store, fake = _object_store()
    assert not store.hold_run("ghost", _HOLD)
    assert store.hold_run("r1", _HOLD)
    assert store.run_hold("r1") == _HOLD
    assert store.get("r1/.hold") is None
    assert store.open_bytes("r1/.hold") is None and not store.exists("r1/.hold")
    assert store.soft_delete_run("r1")
    assert store.run_hold("r1") == _HOLD  # a tombstone leaves the hold where it is
    assert store.release_run("r1") and store.run_hold("r1") is None
    assert not store.release_run("r1")
    store.hold_run("r1", _HOLD)
    assert store.purge_run("r1")
    assert fake.list_keys("runs/") == []  # the purge takes the hold with the evidence


def test_object_store_held_runs() -> None:
    store, _ = _object_store()
    assert store.held_runs() == {}
    store.hold_run("r1", _HOLD)
    assert store.held_runs() == {"r1": _HOLD}


def test_object_store_archive_leaves_the_hold_out() -> None:
    store, _ = _object_store()
    store.hold_run("r1", _HOLD)
    art = store.archive("r1")
    assert art is not None and art.body is not None
    assert zipfile.ZipFile(io.BytesIO(art.body)).namelist() == ["r1/manifest.json"]


# --- the repository ---


def test_repository_hold_columns(serve_engine: Callable[..., Engine]) -> None:
    engine = serve_engine()
    Base.metadata.create_all(engine)
    repo = SqlRepository(engine)
    for org in ("acme", "globex"):
        repo.ensure_org(org, slug=org, name=org)
    repo.record_run(RunRecord(id="r1", org_id="acme", status="done", ok=True))
    assert repo.run_hold("r1", org_id="acme") is None
    assert not repo.hold_run("r1", org_id="globex", hold=_HOLD)  # another org's row
    assert not repo.hold_run("ghost", org_id="acme", hold=_HOLD)
    assert repo.hold_run("r1", org_id="acme", hold=_HOLD)
    assert repo.run_hold("r1", org_id="acme") == _HOLD
    assert repo.run_hold("r1", org_id="globex") is None
    assert repo.held_runs(org_id="acme") == {"r1": _HOLD}
    assert repo.held_runs(org_id="globex") == {}
    # A status re-record leaves the hold alone, as it leaves the soft-delete marker.
    repo.record_run(RunRecord(id="r1", org_id="acme", status="done", ok=False))
    assert [r.hold for r in repo.list_runs(org_id="acme")] == [_HOLD]
    assert repo.release_run("r1", org_id="acme")
    assert not repo.release_run("r1", org_id="acme")
    assert repo.run_hold("r1", org_id="acme") is None


# --- the operations ---


@pytest.mark.parametrize(
    "body", [{}, {"reason": ""}, {"reason": "   "}, {"reason": 3}, {"reason": "x" * 501}]
)
def test_hold_needs_a_reason_of_bounded_length(tmp_path: Path, body: dict[str, object]) -> None:
    state = _local_state(tmp_path)
    _run_dir(state, "r1")
    assert ops.hold_run(state, "r1", body)[1] == 400
    assert ops.hold_run(state, "r1", {"reason": "x" * HOLD_REASON_MAX})[1] == 200


def test_hold_and_release_an_absent_run_is_404(tmp_path: Path) -> None:
    state = _local_state(tmp_path)
    assert _hold(state, "ghost") == 404
    assert _hold(state, "../x") == 404
    assert ops.release_run(state, "../x")[1] == 404
    _run_dir(state, "r1")
    assert ops.release_run(state, "r1") == ({"error": "no hold covers the run"}, 404)


def test_a_second_hold_replaces_the_reason(tmp_path: Path) -> None:
    state = _local_state(tmp_path)
    _run_dir(state, "r1")
    _hold(state, "r1", "first")
    payload, status = ops.hold_run(state, "r1", {"reason": " second "})
    assert status == 200 and payload["hold"]["reason"] == "second"
    assert state.artifacts.run_hold("r1") == RunHold(
        by=None, at=payload["hold"]["at"], reason="second"
    )


def test_local_purge_of_a_held_run_is_409(tmp_path: Path) -> None:
    state = _local_state(tmp_path)
    _run_dir(state, "r1")
    _hold(state, "r1", "audit")
    payload, status = ops.delete_run(state, "r1", purge=True)
    assert status == 409 and payload["error"] == "held"
    assert [h["reason"] for h in payload["holds"]] == ["audit"]
    assert (state.runs_dir / "r1").is_dir()
    # The move to the Trash still goes, and names the hold.
    payload, status = ops.delete_run(state, "r1")
    assert status == 200 and payload["holds"][0]["kind"] == "run"
    assert ops.delete_run(state, "r1", purge=True)[1] == 409


def test_bulk_purge_keeps_held_runs_and_removes_the_rest(tmp_path: Path) -> None:
    state = _local_state(tmp_path)
    for run_id in ("r1", "r2"):
        _run_dir(state, run_id)
    _hold(state, "r1")
    payload, status = ops.bulk_delete_runs(state, {"ids": ["r1", "r2", "ghost"], "purge": True})
    assert status == 200
    assert (payload["deleted"], payload["notFound"], payload["held"]) == (["r2"], ["ghost"], ["r1"])
    assert (state.runs_dir / "r1").is_dir() and not (state.runs_dir / "r2").exists()


def test_bulk_soft_delete_trashes_held_runs_and_lists_them(tmp_path: Path) -> None:
    state = _local_state(tmp_path)
    _run_dir(state, "r1")
    _hold(state, "r1")
    payload, _ = ops.bulk_delete_runs(state, {"ids": ["r1"]})
    assert (payload["deleted"], payload["held"]) == (["r1"], ["r1"])


def test_sweep_skips_a_held_run_until_it_is_released(tmp_path: Path) -> None:
    state = _local_state(tmp_path)
    _run_dir(state, "r1")
    _hold(state, "r1", "open bug")
    ops.delete_run(state, "r1")
    later = datetime.now(UTC) + _LATER
    assert ops.sweep_expired_trash(state, now=later) == 0
    trash, _ = ops.trashed_runs_payload(state)
    assert [(r["id"], r["hold"]["reason"]) for r in trash] == [("r1", "open bug")]
    # Released past the window, the run goes at the next sweep.
    assert ops.release_run(state, "r1")[1] == 200
    assert ops.sweep_expired_trash(state, now=later) == 1
    assert state.artifacts.list_trashed_runs() == []


def test_run_and_crawl_listings_carry_the_hold(tmp_path: Path) -> None:
    state = _local_state(tmp_path)
    _run_dir(state, "r1")
    _run_dir(state, "r2")
    crawl = state.runs_dir / "c1"
    crawl.mkdir()
    (crawl / "screenmap.json").write_text('{"nodes": [], "edges": [], "crashes": []}')
    _hold(state, "r1", "keep r1")
    _hold(state, "c1", "keep c1")
    runs = {r["id"]: r["hold"] for r in ops.runs_payload(state)[0]}
    assert runs["r2"] is None and runs["r1"]["reason"] == "keep r1"
    crawls = ops.crawl_runs_payload(state)[0]
    assert [(r["id"], r["hold"]["reason"]) for r in crawls] == [("c1", "keep c1")]


def test_hosted_hold_lives_on_the_row(serve_engine: Callable[..., Engine], tmp_path: Path) -> None:
    state, repo = _hosted_state(serve_engine, tmp_path)
    repo.record_run(RunRecord(id="r1", org_id="default", status="done", ok=True))
    _run_dir(state, "r1")
    assert _hold(state, "r1", "sign-off", actor="editor") == 200
    hold = repo.run_hold("r1", org_id="default")
    assert hold is not None and (hold.by, hold.reason) == ("editor", "sign-off")
    assert state.artifacts.run_hold("r1") is None  # one home per write
    assert [r["hold"]["reason"] for r in ops.runs_payload(state, actor="editor")[0]] == ["sign-off"]
    assert ops.delete_run(state, "r1", purge=True, actor="admin")[1] == 409
    assert ops.release_run(state, "r1", actor="admin")[1] == 200
    assert ops.delete_run(state, "r1", purge=True, actor="admin")[1] == 200
    entries = [(a, t, d) for a, t, d in _audit(repo) if a.startswith("run.")]
    assert entries == [
        ("run.hold", "r1", {"reason": "sign-off"}),
        ("run.release", "r1", {"reason": "sign-off"}),
        ("run.purge", "r1", {}),
    ]


def test_hosted_trash_lists_a_row_hold(serve_engine: Callable[..., Engine], tmp_path: Path) -> None:
    # The Trash lists from the store, while this run's hold lives on its row.
    state, repo = _hosted_state(serve_engine, tmp_path)
    repo.record_run(RunRecord(id="r1", org_id="default", status="done", ok=True))
    _run_dir(state, "r1")
    _hold(state, "r1", "row hold", actor="editor")
    ops.delete_run(state, "r1", actor="editor")
    trash, _ = ops.trashed_runs_payload(state, actor="editor")
    assert [(r["id"], r["hold"]["reason"]) for r in trash] == [("r1", "row hold")]


def test_hosted_run_with_no_row_holds_in_the_store(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, _repo = _hosted_state(serve_engine, tmp_path)
    _run_dir(state, "r1")  # bytes but no row, as a crawl run has
    assert _hold(state, "r1", actor="editor") == 200
    assert state.artifacts.run_hold("r1") is not None
    assert ops.delete_run(state, "r1", purge=True, actor="admin")[1] == 409


def test_indexing_a_held_tree_moves_its_hold_onto_the_row(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    # A run written outside the server is held before it has a row; the row the index writes then
    # takes the hold, so the DB-backed history lists it held.
    from bajutsu.serve.jobs import index_run_trees

    state, repo = _hosted_state(serve_engine, tmp_path)
    state.local_file_store = True
    _run_dir(state, "r1")
    assert _hold(state, "r1", "cli run", actor="editor") == 200
    assert state.artifacts.run_hold("r1") is not None
    assert index_run_trees(state) == 1
    hold = repo.run_hold("r1", org_id="default")
    assert hold is not None and hold.reason == "cli run"
    assert state.artifacts.run_hold("r1") is None  # one home again
    assert [r["hold"]["reason"] for r in ops.runs_payload(state, actor="editor")[0]] == ["cli run"]


def test_a_completed_run_moves_its_hold_onto_the_row(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    from bajutsu.serve.jobs import persist_run

    state, repo = _hosted_state(serve_engine, tmp_path)
    _run_dir(state, "r1")
    state.artifacts.hold_run("r1", _HOLD)
    persist_run(state, run_id="r1", org="default", actor=None, label=None, ok=True)
    assert repo.run_hold("r1", org_id="default") == _HOLD
    assert state.artifacts.run_hold("r1") is None


def test_an_unreadable_store_hold_still_moves_onto_the_row(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    # An unreadable `.hold` reads as a hold with no time; the row still takes it.
    from bajutsu.serve.jobs import adopt_store_hold

    state, repo = _hosted_state(serve_engine, tmp_path)
    repo.record_run(RunRecord(id="r1", org_id="default", status="done", ok=True))
    _run_dir(state, "r1")
    (state.runs_dir / "r1" / ".hold").write_text("{nope", encoding="utf-8")
    adopt_store_hold(state, "r1", "default")
    hold = repo.run_hold("r1", org_id="default")
    assert hold is not None and hold.at and hold.reason == ""
    assert state.artifacts.run_hold("r1") is None


def test_a_row_hold_wins_over_a_store_copy(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    from bajutsu.serve.jobs import adopt_store_hold

    state, repo = _hosted_state(serve_engine, tmp_path)
    repo.record_run(RunRecord(id="r1", org_id="default", status="done", ok=True))
    _run_dir(state, "r1")
    row_hold = RunHold(by="admin", at="2026-12-02T00:00:00+00:00", reason="row")
    repo.hold_run("r1", org_id="default", hold=row_hold)
    state.artifacts.hold_run("r1", _HOLD)
    adopt_store_hold(state, "r1", "default")
    assert repo.run_hold("r1", org_id="default") == row_hold
    assert state.artifacts.run_hold("r1") is None


def test_adopting_a_hold_with_no_row_keeps_the_store_copy(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    from bajutsu.serve.jobs import adopt_store_hold

    state, _repo = _hosted_state(serve_engine, tmp_path)
    _run_dir(state, "r1")
    state.artifacts.hold_run("r1", _HOLD)
    adopt_store_hold(state, "r1", "default")
    assert state.artifacts.run_hold("r1") == _HOLD
    adopt_store_hold(_local_state(tmp_path / "x"), "r1", "default")  # no repository: a no-op


def test_hosted_sweep_skips_a_row_held_run(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    # Trashed in the database alone (no store bytes), so only the row's hold can save it.
    state, repo = _hosted_state(serve_engine, tmp_path)
    repo.record_run(RunRecord(id="r1", org_id="default", status="done", ok=True))
    old = datetime.now(UTC) - _LATER
    repo.soft_delete_run("r1", org_id="default", deleted_by="editor", at=old)
    assert _hold(state, "r1", actor="editor") == 200
    assert ops.sweep_expired_trash(state, actor="editor") == 0
    assert repo.get_run("r1") is not None


def test_hold_is_org_scoped(serve_engine: Callable[..., Engine], tmp_path: Path) -> None:
    # Another org's run answers 404, as it does for a read: each org reads its own store and rows.
    state, repo = _hosted_state(serve_engine, tmp_path)
    repo.ensure_org("other", slug="other", name="other")
    repo.upsert_user("ed2", org_id="other", github_login="ed2", email="e2@x", role="editor")
    bundles = {
        org: StoreBundle(
            artifacts=LocalArtifactStore(tmp_path / org / "runs"),
            scenarios=state.scenarios,
            baselines=state.baselines,
            secrets=state.secrets,
            provider_settings=state.providers.store,
        )
        for org in ("default", "other")
    }
    state.org_stores = lambda org: bundles[org]
    repo.record_run(RunRecord(id="r1", org_id="default", status="done", ok=True))
    (tmp_path / "default" / "runs" / "r1").mkdir(parents=True)
    assert _hold(state, "r1", actor="ed2") == 404
    assert _hold(state, "r1", actor="editor") == 200
    assert ops.release_run(state, "r1", actor="ed2")[1] == 404


# --- the role gate ---


@pytest.mark.parametrize(
    ("method", "path", "role"),
    [
        ("POST", "/api/runs/r1/hold", "editor"),
        ("DELETE", "/api/runs/r1/hold", "admin"),
        ("POST", "/api/crawl/runs/r1/hold", "editor"),
        ("DELETE", "/api/crawl/runs/r1/hold", "admin"),
        ("DELETE", "/api/runs/hold", "editor"),  # a run whose id is `hold`
        ("GET", "/api/runs/r1/hold", None),
    ],
)
def test_required_role_for_holds(method: str, path: str, role: str | None) -> None:
    assert required_role(method, path) == role


def test_hold_path_shape() -> None:
    assert _is_hold_path("/api/runs/r1/hold")
    assert not _is_hold_path("/api/runs/a/b/hold")
    assert not _is_hold_path("/api/other/r1/hold")


def test_an_editor_cannot_release_a_hold(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, _repo = _hosted_state(serve_engine, tmp_path)
    assert not forbidden_for_role(state, "editor", "POST", "/api/runs/r1/hold")
    assert forbidden_for_role(state, "editor", "DELETE", "/api/runs/r1/hold")
    assert not forbidden_for_role(state, "admin", "DELETE", "/api/runs/r1/hold")


# --- the routes ---


def test_stdlib_hold_routes(tmp_path: Path) -> None:
    import urllib.request

    state = _local_state(tmp_path)
    _run_dir(state, "r1")
    server, port = _serve(state)
    try:
        status, payload = _post(port, "/api/runs/r1/hold", {"reason": "keep"})
        assert status == 200 and payload["hold"]["reason"] == "keep"
        assert _get_json(port, "/api/runs")[0]["hold"]["reason"] == "keep"
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/runs/r1/hold", method="DELETE")
        with urllib.request.urlopen(req) as r:
            assert r.status == 200
        assert _get_json(port, "/api/runs")[0]["hold"] is None
    finally:
        server.shutdown()


def test_fastapi_hold_routes(tmp_path: Path) -> None:
    state = _local_state(tmp_path)
    crawl = state.runs_dir / "c1"
    crawl.mkdir(parents=True)
    (crawl / "screenmap.json").write_text('{"nodes": [], "edges": [], "crashes": []}')
    client = TestClient(make_app(state))
    held = client.post("/api/crawl/runs/c1/hold", json={"reason": "keep"})
    assert held.status_code == 200
    purge = client.delete("/api/crawl/runs/c1?purge=true")
    assert purge.status_code == 409 and purge.json()["error"] == "held"
    released = client.delete("/api/crawl/runs/c1/hold")
    assert released.status_code == 200
    purged = client.delete("/api/crawl/runs/c1?purge=true")
    assert purged.status_code == 200
