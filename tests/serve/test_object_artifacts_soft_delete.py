"""The object-storage `ArtifactStore` soft-delete / restore / purge seam (BE-0239).

Object storage has no filesystem trash to move a tree into, so a soft-delete writes a
``<run_id>/.deleted`` tombstone (body = the deletion time); `list_runs`/`list_crawl_runs` skip a
tombstoned run, and purge removes every object under the run's prefix. The injected store is an
in-memory fake, so no boto3 / real bucket touches the gate.
"""

from __future__ import annotations

import json
from pathlib import Path

from _run_import import RUN_ID, real_run
from _shared import FakeObjectStore

from bajutsu.serve.server.artifacts import ObjectStorageArtifactStore


def _manifest(run_id: str) -> dict[str, bytes]:
    return {
        f"runs/{run_id}/manifest.json": json.dumps(
            {"ok": True, "scenarios": [{"scenario": "s", "ok": True}]}
        ).encode(),
        f"runs/{run_id}/report.html": b"<html></html>",
    }


def _screenmap(run_id: str) -> dict[str, bytes]:
    return {
        f"runs/{run_id}/screenmap.json": json.dumps(
            {"nodes": [{}], "edges": [], "crashes": []}
        ).encode()
    }


def _store(objects: dict[str, bytes]) -> ObjectStorageArtifactStore:
    return ObjectStorageArtifactStore(FakeObjectStore(objects), prefix="runs/")


def test_soft_delete_writes_a_tombstone_and_delists_the_run() -> None:
    store = _store({**_manifest("r1"), **_manifest("r2")})
    assert store.soft_delete_run("r1") is True
    assert [r["id"] for r in store.list_runs()] == ["r2"]
    assert store.open_bytes("r1/report.html") is None  # bytes remain until purge, but unreachable


def test_soft_delete_also_delists_a_crawl_run() -> None:
    store = _store(_screenmap("c1"))
    assert store.soft_delete_run("c1") is True
    assert store.list_crawl_runs() == []


def test_soft_delete_of_a_run_with_no_objects_is_false() -> None:
    store = _store(_manifest("r1"))
    assert store.soft_delete_run("ghost") is False  # no keys under its prefix
    assert store.soft_delete_run("../escape") is False  # not a safe segment


def test_soft_delete_is_idempotent_second_call_is_false() -> None:
    store = _store(_manifest("r1"))
    assert store.soft_delete_run("r1") is True
    assert store.soft_delete_run("r1") is False  # already tombstoned


def test_restore_clears_the_tombstone() -> None:
    store = _store(_manifest("r1"))
    store.soft_delete_run("r1")
    assert store.restore_run("r1") is True
    assert [r["id"] for r in store.list_runs()] == ["r1"]
    assert store.restore_run("r1") is False  # nothing tombstoned now


def test_purge_removes_every_object_under_the_run() -> None:
    store = _store({**_manifest("r1"), **_manifest("r2")})
    store.soft_delete_run("r1")
    assert store.purge_run("r1") is True
    assert store.get("r1/report.html") is None  # bytes gone
    assert store.purge_run("r1") is False  # nothing left
    assert [r["id"] for r in store.list_runs()] == ["r2"]  # sibling intact


def test_purge_removes_a_live_run_directly() -> None:
    store = _store(_manifest("r1"))
    assert store.purge_run("r1") is True  # never soft-deleted, purged outright
    assert store.list_runs() == []


def test_list_trashed_runs_reports_tombstoned_ids_and_time() -> None:
    store = _store({**_manifest("r1"), **_manifest("r2")})
    store.soft_delete_run("r1")
    trashed = store.list_trashed_runs()
    assert [r["id"] for r in trashed] == ["r1"]
    assert trashed[0]["deletedAt"]  # an ISO timestamp read from the tombstone body


def test_soft_deleted_run_is_unreachable_on_every_read_path() -> None:
    objects = {**_manifest("r1"), "runs/r1/scenario.yaml": b"name: s\n"}
    store = _store(objects)
    assert store.get("r1/report.html") is not None
    assert not store.exists("r1/.deleted")
    store.soft_delete_run("r1")
    assert store.exists("r1/.deleted")  # the probe `collections` relies on stays true
    assert store.open_bytes("r1/.deleted") is None
    assert store.get("r1/report.html") is None
    assert store.open_bytes("r1/manifest.json") is None
    assert not store.exists("r1/manifest.json")
    assert store.render_report("r1") is None
    assert store.archive("r1") is None


def test_restore_makes_the_run_readable_again() -> None:
    store = _store(_manifest("r1"))
    store.soft_delete_run("r1")
    store.restore_run("r1")
    assert store.get("r1/report.html") is not None
    assert store.archive("r1") is not None


def test_a_sibling_run_stays_readable_when_another_is_trashed() -> None:
    store = _store({**_manifest("r1"), **_manifest("r2")})
    store.soft_delete_run("r1")
    assert store.get("r2/report.html") is not None


def test_render_report_is_refused_for_a_trashed_run_that_renders_when_live(
    tmp_path: Path,
) -> None:
    run_dir = real_run(tmp_path)
    objects = {
        f"runs/{RUN_ID}/{p.relative_to(run_dir).as_posix()}": p.read_bytes()
        for p in run_dir.rglob("*")
        if p.is_file()
    }
    store = _store(objects)
    assert store.render_report(RUN_ID) is not None  # the render path is open before the delete
    store.soft_delete_run(RUN_ID)
    assert store.render_report(RUN_ID) is None
