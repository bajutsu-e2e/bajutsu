"""Tests for the BaselineStore seam (BE-0015 visual-regression baselines).

The local store confines baselines to a dir; the object store keeps them under
``<prefix>baselines/``. Both share the same contract (open_bytes / write / names) and the same
name guard, so a crafted name can't escape either.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from _shared import FakeObjectStore

from bajutsu.serve.baselines import LocalBaselineStore
from bajutsu.serve.server.baselines import ObjectBaselineStore


def test_local_baseline_store_round_trips_and_lists(tmp_path: Path) -> None:
    store = LocalBaselineStore(tmp_path / "baselines")
    written = store.write("home.png", b"\x89PNG")  # keep the write out of the assert (-O strips it)
    assert written == "home.png"
    assert (tmp_path / "baselines" / "home.png").read_bytes() == b"\x89PNG"
    assert store.open_bytes("home.png") == b"\x89PNG"
    assert store.open_bytes("missing.png") is None
    assert store.names() == ["home.png"]


def test_local_baseline_store_rejects_escapes(tmp_path: Path) -> None:
    store = LocalBaselineStore(tmp_path / "baselines")
    # "." resolves to the baselines root itself — must be rejected, not write_bytes() a directory.
    for bad in ("../evil.png", "/abs.png", "a\x00.png", "", "."):
        written = store.write(bad, b"x")
        assert written is None, bad
        assert store.open_bytes(bad) is None, bad
    assert not (tmp_path / "evil.png").exists()


def test_object_baseline_store_names_are_sorted_and_filtered() -> None:
    obj = FakeObjectStore()
    obj.objects["baselines/b.png"] = b"b"
    obj.objects["baselines/a.png"] = b"a"
    obj.objects["baselines/"] = b""  # a stray marker object -> empty name, dropped
    assert ObjectBaselineStore(obj).names() == ["a.png", "b.png"]


def test_object_baseline_store_round_trips_under_prefix() -> None:
    obj = FakeObjectStore()
    store = ObjectBaselineStore(obj, prefix="tenant/")
    written = store.write("home.png", b"\x89PNG")  # keep the write out of the assert (-O strips it)
    assert written == "home.png"
    assert obj.objects["tenant/baselines/home.png"] == b"\x89PNG"
    assert store.open_bytes("home.png") == b"\x89PNG"
    assert store.names() == ["home.png"]
    rejected = store.write("../evil.png", b"x")  # unsafe name rejected
    assert rejected is None


def test_approve_writes_to_the_baseline_store(tmp_path: Path) -> None:
    # approve_baseline reads the screenshot from the artifact store and writes it via the baseline
    # store — so on the server it lands in object storage, not the filesystem.
    from bajutsu import serve as srv
    from bajutsu.serve import operations as ops

    runs = tmp_path / "runs"
    (runs / "r1" / "00-home").mkdir(parents=True)
    (runs / "r1" / "00-home" / "visual-actual.png").write_bytes(b"PNG")
    state = srv.ServeState(runs_dir=runs, cwd=tmp_path)
    obj = FakeObjectStore()
    state.baselines = ObjectBaselineStore(obj)

    payload, code = ops.approve_baseline(
        state, {"runId": "r1", "sid": "00-home", "baseline": "home.png"}
    )
    assert code == 200 and payload["ok"] is True
    assert obj.objects["baselines/home.png"] == b"PNG"

    bad, code = ops.approve_baseline(
        state, {"runId": "r1", "sid": "00-home", "baseline": "../escape.png"}
    )
    assert code == 400 and "invalid baseline name" in bad["error"]


def test_approve_is_recorded_in_the_audit_log(tmp_path: Path) -> None:
    # A baseline decides what later runs pass against, so the log names the images it swapped.
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session

    from bajutsu import serve as srv
    from bajutsu.serve import operations as ops
    from bajutsu.serve.server.db import SqlRepository
    from bajutsu.serve.server.models import AuditLog, Base

    shot = tmp_path / "runs" / "r1" / "00-home" / "visual-actual.png"
    shot.parent.mkdir(parents=True)
    engine = create_engine(f"sqlite:///{tmp_path / 'serve.db'}")
    Base.metadata.create_all(engine)
    repo = SqlRepository(engine)
    repo.ensure_org("default", slug="default", name="Default")
    repo.upsert_user("alice", org_id="default", github_login="alice", email="a@x")
    state = srv.ServeState(runs_dir=tmp_path / "runs", cwd=tmp_path, repository=repo)
    state.baselines = ObjectBaselineStore(FakeObjectStore())
    body = {"runId": "r1", "sid": "00-home", "baseline": "home.png"}
    for image in (b"old", b"new"):
        shot.write_bytes(image)
        _, code = ops.approve_baseline(state, body, actor="alice")
        assert code == 200
    # A rejected approval swapped nothing, so it must not appear in the log.
    _, code = ops.approve_baseline(state, {**body, "baseline": "../escape.png"}, actor="alice")
    assert code == 400

    with Session(engine) as session:
        rows = list(session.scalars(select(AuditLog).order_by(AuditLog.id)))
    old, new = hashlib.sha256(b"old").hexdigest(), hashlib.sha256(b"new").hexdigest()
    assert [(r.action, r.actor_id, r.target) for r in rows] == [
        ("baseline.approve", "alice", "home.png")
    ] * 2
    detail = {"runId": "r1", "sid": "00-home"}
    logged = [dict(r.detail or {}) for r in rows]
    assert {**detail, "oldSha256": None, "newSha256": old} in logged
    assert {**detail, "oldSha256": old, "newSha256": new} in logged
