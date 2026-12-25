"""Protected collections (BE-0594): a protection holds the run of every member against every purge.

Covers the protect and release operations with their audit entries and role gate, the two edits a
protection refuses, every purge path that must honour it, the listings' `protectedBy` field, the
store's guarded edits on both backends, both transports' routes, and the archive that leaves the
protection out. Local seams, no mocks.
"""

from __future__ import annotations

import io
import json
import threading
import zipfile
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from _shared import _get_json, _post, _serve
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from bajutsu.common.run_meta.hold import HOLD_REASON_MAX
from bajutsu.serve import operations as ops
from bajutsu.serve.authz import required_role
from bajutsu.serve.collections import (
    CollectionStore,
    LocalCollectionStore,
    new_document,
    protection_of,
)
from bajutsu.serve.server.app import make_app
from bajutsu.serve.server.collection_store import DbCollectionStore
from bajutsu.serve.server.db import SqlRepository, engine_from_url
from bajutsu.serve.server.models import AuditLog, Base
from bajutsu.serve.state import ServeState

_LATER = timedelta(days=40)


def _run_dir(state: ServeState, run_id: str) -> None:
    d = state.runs_dir / run_id
    d.mkdir(parents=True)
    (d / "manifest.json").write_text('{"ok": true, "scenarios": []}')


def _state(tmp_path: Path, *runs: str) -> ServeState:
    state = ServeState(runs_dir=tmp_path / "runs")
    state.run_retention_days = 30
    for run_id in runs:
        _run_dir(state, run_id)
    return state


def _collect(state: ServeState, slug: str, *runs: str) -> None:
    members = [{"run": r} for r in runs]
    assert ops.create_collection(state, {"slug": slug, "members": members})[1] == 200


def _protect(state: ServeState, slug: str, reason: str = "release 1.4") -> None:
    assert ops.protect_collection(state, slug, {"reason": reason})[1] == 200


def _member_ids(state: ServeState, slug: str) -> list[str]:
    return [m["id"] for m in ops.get_collection(state, slug)[0]["members"]]


@pytest.mark.parametrize("body", [{}, {"reason": "  "}, {"reason": "x" * (HOLD_REASON_MAX + 1)}])
def test_protecting_needs_a_reason_of_bounded_length(
    tmp_path: Path, body: dict[str, object]
) -> None:
    state = _state(tmp_path, "r1")
    _collect(state, "rel", "r1")
    assert ops.protect_collection(state, "rel", body)[1] == 400
    assert ops.get_collection(state, "rel")[0]["protection"] is None


def test_protect_and_release_of_an_absent_or_unprotected_collection_is_404(tmp_path: Path) -> None:
    state = _state(tmp_path, "r1")
    assert ops.protect_collection(state, "nope", {"reason": "keep"})[1] == 404
    assert ops.unprotect_collection(state, "nope")[1] == 404
    _collect(state, "rel", "r1")
    assert ops.unprotect_collection(state, "rel")[1] == 404


def test_a_second_protection_replaces_the_reason(tmp_path: Path) -> None:
    state = _state(tmp_path, "r1")
    _collect(state, "rel", "r1")
    _protect(state, "rel", "first")
    _protect(state, "rel", "second")
    listed = ops.list_collections(state)[0]["collections"]
    assert listed[0]["protection"]["reason"] == "second"


def test_a_protected_collection_refuses_the_two_edits_that_drop_a_hold(tmp_path: Path) -> None:
    state = _state(tmp_path, "r1", "r2")
    _collect(state, "rel", "r1")
    _protect(state, "rel")
    (member,) = _member_ids(state, "rel")

    assert ops.remove_member(state, "rel", member) == ({"error": "protected"}, 409)
    assert ops.delete_collection(state, "rel") == ({"error": "protected"}, 409)
    assert ops.remove_member(state, "rel", "m-absent")[1] == 404
    assert ops.add_members(state, "rel", {"members": [{"run": "r2"}]})[1] == 200
    assert ops.delete_run(state, "r2", purge=True)[1] == 409  # the later member's run is held too
    body = {"title": "New", "note": "n", "order": _member_ids(state, "rel")[::-1]}
    assert ops.update_collection(state, "rel", body)[1] == 200
    assert ops.get_collection(state, "rel")[0]["protection"]["reason"] == "release 1.4"

    assert ops.unprotect_collection(state, "rel")[1] == 200
    assert ops.remove_member(state, "rel", member)[1] == 200
    assert ops.delete_collection(state, "rel")[1] == 200


@pytest.mark.parametrize(
    "member",
    [
        {"run": "r1"},
        {"run": "r1", "scenario": "s"},
        {"run": "r1", "scenario": "s", "step": "main-0"},
    ],
)
def test_any_member_kind_holds_its_whole_run_against_a_purge(
    tmp_path: Path, member: dict[str, str]
) -> None:
    state = _state(tmp_path, "r1")
    assert ops.create_collection(state, {"slug": "rel", "members": [member]})[1] == 200
    _protect(state, "rel")

    payload, status = ops.delete_run(state, "r1", purge=True)

    assert status == 409 and payload["error"] == "held"
    assert [(h["kind"], h["slug"], h["reason"]) for h in payload["holds"]] == [
        ("collection", "rel", "release 1.4")
    ]
    assert (state.runs_dir / "r1").is_dir()


def test_bulk_and_soft_delete_honour_a_protection(tmp_path: Path) -> None:
    state = _state(tmp_path, "r1", "r2", "r3")
    _collect(state, "rel", "r1", "r3")
    _protect(state, "rel")

    purged = ops.bulk_delete_runs(state, {"ids": ["r1", "r2"], "purge": True})[0]
    assert purged["held"] == ["r1"] and purged["deleted"] == ["r2"]

    trashed, status = ops.delete_run(state, "r3")
    assert status == 200 and [h["slug"] for h in trashed["holds"]] == ["rel"]


def test_the_sweep_keeps_a_protected_run_until_the_release(tmp_path: Path) -> None:
    state = _state(tmp_path, "r1", "r2")
    _collect(state, "rel", "r1")
    _protect(state, "rel")
    for run_id in ("r1", "r2"):
        assert ops.delete_run(state, run_id)[1] == 200
    later = datetime.now(UTC) + _LATER

    assert ops.sweep_expired_trash(state, now=later) == 1
    assert [e["id"] for e in state.artifacts.list_trashed_runs()] == ["r1"]

    assert ops.unprotect_collection(state, "rel")[1] == 200
    assert ops.sweep_expired_trash(state, now=later) == 1


def test_listings_name_the_protections_apart_from_the_runs_own_hold(tmp_path: Path) -> None:
    state = _state(tmp_path, "r1", "r2")
    crawl = state.runs_dir / "c1"
    crawl.mkdir()
    (crawl / "screenmap.json").write_text('{"nodes": [], "edges": []}')
    _collect(state, "rel", "r1", "c1")
    _protect(state, "rel")

    runs = {r["id"]: r for r in ops.runs_payload(state)[0]}
    assert runs["r1"]["hold"] is None
    assert [p["slug"] for p in runs["r1"]["protectedBy"]] == ["rel"]
    assert runs["r2"]["protectedBy"] == []
    assert [p["slug"] for p in ops.crawl_runs_payload(state)[0][0]["protectedBy"]] == ["rel"]
    ops.delete_run(state, "r1")
    assert [p["slug"] for p in ops.trashed_runs_payload(state)[0][0]["protectedBy"]] == ["rel"]


def test_a_hand_damaged_protection_still_protects() -> None:
    assert protection_of({"protection": None}) is None
    assert protection_of({}) is None
    damaged: tuple[object, ...] = ("yes", [], {}, False)
    for raw in damaged:
        assert protection_of({"protection": raw}) is not None


def test_the_archive_leaves_the_protection_out(tmp_path: Path) -> None:
    state = _state(tmp_path, "r1")
    _collect(state, "rel", "r1")
    _protect(state, "rel", "secret sign-off")

    body, _ = ops.collection_archive(state, "rel")

    assert isinstance(body, bytes)
    with zipfile.ZipFile(io.BytesIO(body)) as zf:
        exported = json.loads(zf.read("rel/collection.json"))
    assert "protection" not in exported


@pytest.fixture(params=["local", "db"])
def store(
    request: pytest.FixtureRequest, tmp_path: Path, serve_engine: Callable[..., Engine]
) -> CollectionStore:
    if request.param == "local":
        return LocalCollectionStore(tmp_path / "collections")
    engine = serve_engine()
    Base.metadata.create_all(engine)
    SqlRepository(engine).ensure_org("acme", slug="acme", name="acme")
    return DbCollectionStore(engine, "acme")


def test_a_guarded_edit_saves_only_when_it_is_not_refused(store: CollectionStore) -> None:
    store.save(new_document("a", "A", ""))

    def retitle(doc: dict[str, Any]) -> None:
        doc["title"] = "B"

    def refuse(doc: dict[str, Any]) -> tuple[Any, int]:
        doc["title"] = "lost"
        return {"error": "protected"}, 409

    assert store.modify("a", retitle) == (True, None)
    assert store.modify("a", refuse) == (True, ({"error": "protected"}, 409))
    refused = store.delete("a", refuse=refuse)
    assert refused == (True, ({"error": "protected"}, 409))
    saved = store.get("a")
    assert saved is not None and saved["title"] == "B"
    assert store.modify("absent", retitle) == (False, None)
    removed = store.delete("a", refuse=lambda _: None)
    assert removed == (True, None)


def test_create_never_overwrites_a_stored_collection(store: CollectionStore) -> None:
    assert store.create(new_document("a", "A", ""))
    store.modify("a", lambda doc: doc.update(protection={"reason": "keep"}))

    assert not store.create(new_document("a", "B", ""))

    saved = store.get("a")
    assert saved is not None and saved["title"] == "A" and protection_of(saved) is not None


def test_creating_over_an_unreadable_collection_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _state(tmp_path)
    _collect(state, "rel")

    def fail(path: Path, *args: Any, **kwargs: Any) -> str:
        raise OSError("too many open files")

    monkeypatch.setattr(Path, "read_text", fail)

    assert ops.create_collection(state, {"slug": "rel"})[1] == 503


def test_protection_changes_are_audited(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    engine = serve_engine()
    Base.metadata.create_all(engine)
    repo = SqlRepository(engine)
    repo.ensure_org("default", slug="default", name="default")
    repo.upsert_user("admin", org_id="default", github_login="admin", email="a@x", role="admin")
    repo.upsert_user("editor", org_id="default", github_login="editor", email="e@x", role="editor")
    state = ServeState(runs_dir=tmp_path / "runs", repository=repo)
    assert ops.create_collection(state, {"slug": "rel"}, actor="editor")[1] == 200

    assert ops.protect_collection(state, "rel", {"reason": "keep"}, actor="editor")[1] == 200
    assert ops.unprotect_collection(state, "rel", actor="admin")[1] == 200

    with engine.connect() as conn:
        rows = conn.execute(select(AuditLog.action, AuditLog.target, AuditLog.detail)).all()
    audited = {str(r[0]): (str(r[1]), dict(r[2] or {})) for r in rows}
    for action in ("collection.protect", "collection.unprotect"):
        assert audited[action] == ("rel", {"reason": "keep"})
    assert ops.config_info(state, actor="editor")[0]["canRelease"] is False
    assert ops.config_info(state, actor="admin")[0]["canRelease"] is True


@pytest.mark.parametrize(
    ("method", "path", "role"),
    [
        ("POST", "/api/collections/rel/protection", "editor"),
        ("DELETE", "/api/collections/rel/protection", "admin"),
        ("DELETE", "/api/collections/protection", "editor"),
        ("DELETE", "/api/collections/rel/members/protection", "editor"),
    ],
)
def test_required_role_for_protection(method: str, path: str, role: str) -> None:
    assert required_role(method, path) == role


def test_stdlib_protection_routes(tmp_path: Path) -> None:
    state = _state(tmp_path, "r1")
    _collect(state, "rel", "r1")
    server, port = _serve(state)
    try:
        status, _ = _post(port, "/api/collections/rel/protection", {"reason": "keep"})
        assert status == 200
        assert _get_json(port, "/api/collections/rel")["protection"]["reason"] == "keep"
    finally:
        server.shutdown()
        server.server_close()


def test_fastapi_protection_routes(tmp_path: Path) -> None:
    state = _state(tmp_path, "r1")
    _collect(state, "rel", "r1")
    client = TestClient(make_app(state), base_url="http://127.0.0.1")
    headers = {"Origin": "http://127.0.0.1"}

    protected = client.post(
        "/api/collections/rel/protection", json={"reason": "keep"}, headers=headers
    )
    assert protected.status_code == 200
    refused = client.delete("/api/collections/rel", headers=headers)
    assert refused.status_code == 409
    released = client.delete("/api/collections/rel/protection", headers=headers)
    assert released.status_code == 200


@pytest.mark.parametrize("second", ["protect", "delete"])
def test_sqlite_edits_never_interleave(tmp_path: Path, second: str) -> None:
    engine = engine_from_url(f"sqlite:///{tmp_path / 'serve.db'}")
    Base.metadata.create_all(engine)
    SqlRepository(engine).ensure_org("acme", slug="acme", name="acme")
    store = DbCollectionStore(engine, "acme")
    store.save(new_document("a", "A", ""))
    inside, resume = threading.Event(), threading.Event()

    def protect(doc: dict[str, Any]) -> None:
        doc["protection"] = {"reason": "keep"}

    def slow(doc: dict[str, Any]) -> None:
        inside.set()
        assert resume.wait(10)
        if second == "delete":
            protect(doc)
        else:
            doc["title"] = "B"

    first = threading.Thread(target=store.modify, args=("a", slow))
    first.start()
    assert inside.wait(10)
    if second == "delete":

        def refuse(doc: dict[str, Any]) -> tuple[Any, int] | None:
            return None if protection_of(doc) is None else ({}, 409)

        other = threading.Thread(target=lambda: store.delete("a", refuse=refuse))
    else:
        other = threading.Thread(target=store.modify, args=("a", protect))
    other.start()
    other.join(0.2)  # blocked on the write lock, so still running
    resume.set()
    first.join(10)
    other.join(10)

    saved = store.get("a")
    assert saved is not None and protection_of(saved) is not None


def test_an_unreadable_collection_blocks_every_purge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _state(tmp_path, "r1")
    _collect(state, "rel", "r1")
    _protect(state, "rel")
    assert ops.delete_run(state, "r1")[1] == 200
    read = Path.read_text

    def fail(path: Path, *args: Any, **kwargs: Any) -> str:
        if path.name == "rel.json":
            raise OSError("too many open files")
        return read(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", fail)

    refusals = [
        ops.delete_run(state, "r1", purge=True),
        ops.bulk_delete_runs(state, {"ids": ["r1"], "purge": True}),
        ops.delete_collection(state, "rel"),
    ]
    # The fixed text keeps the server path an `OSError` names out of the response.
    assert refusals == [({"error": "a collection could not be read; try again"}, 503)] * 3
    assert ops.sweep_expired_trash(state, now=datetime.now(UTC) + _LATER) == 0
    assert [e["id"] for e in state.artifacts.list_trashed_runs()] == ["r1"]


def test_one_runs_hold_and_each_members_hold_are_readable(tmp_path: Path) -> None:
    state = _state(tmp_path, "r1", "r2")
    _collect(state, "rel", "r1", "r2")
    assert ops.hold_run(state, "r1", {"reason": "audit"})[1] == 200

    one = ops.get_run_hold(state, "r1")[0]
    assert one["hold"]["reason"] == "audit" and one["protectedBy"] == []
    assert ops.get_run_hold(state, "../x")[1] == 404
    members = ops.get_collection(state, "rel")[0]["members"]
    assert [bool(m["hold"]) for m in members] == [True, False]
    _collect(state, "other", "r2")
    _protect(state, "other")
    members = ops.get_collection(state, "rel")[0]["members"]
    assert [[p["slug"] for p in m["protectedBy"]] for m in members] == [[], ["other"]]


def test_an_unlistable_collection_directory_blocks_every_purge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _state(tmp_path, "r1")
    _collect(state, "rel", "r1")
    _protect(state, "rel")
    assert ops.delete_run(state, "r1")[1] == 200
    scan = Path.iterdir

    def fail(path: Path) -> Any:
        if path.name == "collections":
            raise OSError("too many open files")
        return scan(path)

    monkeypatch.setattr(Path, "iterdir", fail)

    assert state.collections.list() == []
    assert ops.delete_run(state, "r1", purge=True)[1] == 503
    assert ops.bulk_delete_runs(state, {"ids": ["r1"], "purge": True})[1] == 503
    assert ops.sweep_expired_trash(state, now=datetime.now(UTC) + _LATER) == 0
    assert [e["id"] for e in state.artifacts.list_trashed_runs()] == ["r1"]


def test_a_lone_read_of_an_unreadable_collection_answers_as_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = LocalCollectionStore(tmp_path / "collections")
    store.save(new_document("a", "A", ""))

    def fail(path: Path, *args: Any, **kwargs: Any) -> str:
        raise OSError("too many open files")

    monkeypatch.setattr(Path, "read_text", fail)

    assert store.get("a") is None
    assert store.list() == []


def test_postgresql_takes_no_write_lock_of_its_own() -> None:
    engine = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
    session = SimpleNamespace()  # any use of it would raise: the row lock is the whole guard

    DbCollectionStore(cast(Engine, engine), "acme")._lock_writes(cast(Session, session))


def test_a_create_that_loses_the_slug_to_a_concurrent_one_answers_taken(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = engine_from_url(f"sqlite:///{tmp_path / 'serve.db'}")
    Base.metadata.create_all(engine)
    SqlRepository(engine).ensure_org("acme", slug="acme", name="acme")
    store = DbCollectionStore(engine, "acme")
    assert store.create(new_document("a", "A", ""))
    # PostgreSQL locks no absent row, so both creates can read the slug as free.
    monkeypatch.setattr(Session, "get", lambda *args, **kwargs: None)

    assert not store.create(new_document("a", "B", ""))

    monkeypatch.undo()
    saved = store.get("a")
    assert saved is not None and saved["title"] == "A"
