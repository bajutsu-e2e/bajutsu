"""BE-0581 unit 3: serve keeps the step hashes a supervised run reported and compares a run's
manifest with them, naming the first record that differs."""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from _run_import import RUN_ID, real_run
from _shared import FakeObjectStore
from sqlalchemy import Engine

from bajutsu.common.report.archive import archive_run_dir
from bajutsu.common.run_identity.step_chain import record_hashes
from bajutsu.serve import operations as ops
from bajutsu.serve.operations import run_chain
from bajutsu.serve.server.artifacts import ObjectStorageArtifactStore
from bajutsu.serve.server.db import SqlRepository
from bajutsu.serve.server.models import Base
from bajutsu.serve.state import ServeState

HASH = "a" * 64


def _state(serve_engine: Callable[..., Engine], tmp_path: Path) -> tuple[ServeState, SqlRepository]:
    engine = serve_engine()
    Base.metadata.create_all(engine)
    repo = SqlRepository(engine)
    repo.ensure_org("default", slug="default", name="default")
    state = ServeState(runs_dir=tmp_path / "runs", repository=repo)
    state.object_store = FakeObjectStore()
    state.artifacts = ObjectStorageArtifactStore(state.object_store, prefix="artifacts/")
    return state, repo


def _run(tmp_path: Path) -> tuple[Path, dict[str, Any]]:
    run = real_run(tmp_path / "src")
    return run, json.loads((run / "manifest.json").read_text())


def _report(repo: SqlRepository, run: Path, manifest: dict[str, Any]) -> None:
    """What a supervised run would have reported, minus the closing record only the manifest holds."""
    for scenario in manifest["scenarios"]:
        key = f"{scenario['evidence_prefix']}/{scenario['sid']}"
        hashes = record_hashes(scenario, run)[:-1]
        repo.put_run_chain_hashes("job", [(key, i, h) for i, h in enumerate(hashes)])
    repo.link_run_chain("job", RUN_ID, "default")


def _import(
    state: ServeState, run: Path, manifest: dict[str, Any], tmp_path: Path
) -> tuple[Any, int]:
    zip_path = tmp_path / "run.zip"
    zip_path.write_bytes(
        archive_run_dir(run, replace={"manifest.json": json.dumps(manifest).encode()})
    )
    return ops.import_run(state, zip_path, actor="editor")


def test_the_repository_keeps_reported_hashes_by_run(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    _, repo = _state(serve_engine, tmp_path)
    repo.put_run_chain_hashes("job", [("/00-a", 0, "h0"), ("/00-a", 1, "h1")])
    assert repo.get_run_chain_hashes("r1", "default") == {}
    repo.link_run_chain("job", "r1", "default")
    assert repo.get_run_chain_hashes("r1", "default") == {"/00-a": {0: "h0", 1: "h1"}}


def test_a_restart_marker_starts_the_scenarios_chain_again(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    _, repo = _state(serve_engine, tmp_path)
    repo.put_run_chain_hashes("job", [("/a", 0, "x"), ("/a", 1, "y"), ("/b", 0, "z")])
    repo.put_run_chain_hashes("job", [("/a", -1, "seed"), ("/a", 0, "x2")])  # a crash retry
    repo.link_run_chain("job", "r1", "default")
    assert repo.get_run_chain_hashes("r1", "default") == {"/a": {0: "x2"}, "/b": {0: "z"}}


def test_a_matching_run_imports(serve_engine: Callable[..., Engine], tmp_path: Path) -> None:
    state, repo = _state(serve_engine, tmp_path)
    run, manifest = _run(tmp_path)
    _report(repo, run, manifest)
    assert _import(state, run, manifest, tmp_path)[1] == 200


def test_a_run_with_no_reported_hashes_imports(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, _ = _state(serve_engine, tmp_path)
    run, manifest = _run(tmp_path)
    assert _import(state, run, manifest, tmp_path)[1] == 200


def test_a_step_dropped_after_it_was_reported_is_refused_at_its_index(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, repo = _state(serve_engine, tmp_path)
    run, manifest = _run(tmp_path)
    _report(repo, run, manifest)
    del manifest["scenarios"][0]["steps"][0]

    body, status = _import(state, run, manifest, tmp_path)

    assert status == 400
    assert "record 0 of scenario" in body["error"]


def test_a_reported_scenario_the_manifest_dropped_is_refused(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, repo = _state(serve_engine, tmp_path)
    run, manifest = _run(tmp_path)
    _report(repo, run, manifest)
    manifest["scenarios"] = []

    body, status = _import(state, run, manifest, tmp_path)

    assert status == 400
    assert "the manifest has none" in body["error"]


def _chain(
    state: ServeState, job: str = "job", worker: str = "w1", records: Any = None, **kw: Any
) -> tuple[Any, int]:
    body = {"worker_id": worker, "job_id": job, "records": records}
    return ops.worker_chain(state, body, **kw)


def test_the_chain_route_refuses_what_is_not_a_worker(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, _ = _state(serve_engine, tmp_path)
    assert _chain(state, records=[], from_worker=False)[1] == 403


def test_the_chain_route_needs_the_lease(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, _ = _state(serve_engine, tmp_path)
    assert _chain(state, records=[{"key": "/a", "i": 0, "h": HASH}])[1] == 409


def test_the_chain_route_stores_records_from_the_lease_holder(
    serve_engine: Callable[..., Engine], tmp_path: Path, monkeypatch: Any
) -> None:
    state, repo = _state(serve_engine, tmp_path)
    monkeypatch.setattr(repo, "holds_lease", lambda job, worker: True)
    assert _chain(state, records=[{"key": "/a", "i": 0, "h": HASH}]) == ({"ok": True}, 200)
    repo.link_run_chain("job", "r1", "default")
    assert repo.get_run_chain_hashes("r1", "default") == {"/a": {0: HASH}}


def test_the_chain_route_validates_each_record(
    serve_engine: Callable[..., Engine], tmp_path: Path, monkeypatch: Any
) -> None:
    state, repo = _state(serve_engine, tmp_path)
    monkeypatch.setattr(repo, "holds_lease", lambda job, worker: True)
    bad: list[Any] = [
        "x",
        ["not a record"],
        [{"key": "/a", "i": -2, "h": HASH}],
        [{"key": "/a", "i": True, "h": HASH}],
        [{"key": "/a", "i": 0, "h": "nothex"}],
        [{"key": 3, "i": 0, "h": HASH}],
        [{"key": "/a", "i": 0, "h": HASH}] * 501,
    ]
    assert [_chain(state, records=r)[1] for r in bad] == [400] * len(bad)


def test_hashes_of_another_org_are_not_compared(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    _, repo = _state(serve_engine, tmp_path)
    repo.put_run_chain_hashes("job", [("/a", 0, "x")])
    repo.link_run_chain("job", "r1", "default")
    assert repo.get_run_chain_hashes("r1", "other") == {}


def test_a_scenario_that_failed_before_any_step_ignores_an_earlier_attempts_hashes(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, repo = _state(serve_engine, tmp_path)
    run, manifest = _run(tmp_path)
    _report(repo, run, manifest)
    scenario = manifest["scenarios"][0]
    scenario.update(ok=False, steps=[], before_outcomes=[], after_outcomes=[], expect_results=[])
    assert _import(state, run, manifest, tmp_path)[1] == 200


def _local_run(state: ServeState, tmp_path: Path, manifest: dict[str, Any] | None = None) -> None:
    run, data = _run(tmp_path)
    target = state.base_cwd / state.runs_dir / RUN_ID
    shutil.copytree(run, target, dirs_exist_ok=True)
    (target / "manifest.json").write_text(json.dumps(manifest if manifest is not None else data))


def test_a_finished_workers_run_is_linked_and_a_mismatch_is_audited(
    serve_engine: Callable[..., Engine], tmp_path: Path, caplog: Any
) -> None:
    from bajutsu.serve.operations.worker import _check_chain

    state, repo = _state(serve_engine, tmp_path)
    run, manifest = _run(tmp_path)
    _report(repo, run, manifest)
    repo.put_run_chain_hashes("job", [])
    del manifest["scenarios"][0]["steps"][0]
    _local_run(state, tmp_path, manifest)
    with caplog.at_level("WARNING"):
        _check_chain(state, "job", RUN_ID, "default")
    assert "does not match the step hash" in caplog.text
    assert repo.get_run_chain_hashes(RUN_ID, "default")


def test_a_finished_workers_run_with_matching_hashes_raises_nothing(
    serve_engine: Callable[..., Engine], tmp_path: Path, caplog: Any
) -> None:
    from bajutsu.serve.operations.worker import _check_chain

    state, repo = _state(serve_engine, tmp_path)
    run, manifest = _run(tmp_path)
    _report(repo, run, manifest)
    _local_run(state, tmp_path)
    _check_chain(state, "job", RUN_ID, "default")
    assert "does not match" not in caplog.text


def test_a_run_whose_files_are_not_local_is_only_linked(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    from bajutsu.serve.operations.worker import _check_chain

    state, repo = _state(serve_engine, tmp_path)
    repo.put_run_chain_hashes("job", [("/a", 0, "x")])
    _check_chain(state, "job", RUN_ID, "default")
    assert repo.get_run_chain_hashes(RUN_ID, "default") == {"/a": {0: "x"}}


def test_a_manifest_that_is_not_an_object_is_left_alone(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    from bajutsu.serve.operations.worker import _check_chain

    state, _ = _state(serve_engine, tmp_path)
    target = state.base_cwd / state.runs_dir / RUN_ID
    target.mkdir(parents=True)
    (target / "manifest.json").write_text("[]")
    _check_chain(state, "job", RUN_ID, "default")


def test_a_broken_manifest_never_strands_finalization(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    from bajutsu.serve.operations.worker import _check_chain

    state, _ = _state(serve_engine, tmp_path)
    target = state.base_cwd / state.runs_dir / RUN_ID
    target.mkdir(parents=True)
    (target / "manifest.json").write_text("{not json")
    _check_chain(state, "job", RUN_ID, "default")


def test_an_audit_failure_is_logged_not_raised(
    serve_engine: Callable[..., Engine], tmp_path: Path, monkeypatch: Any
) -> None:
    from bajutsu.serve.operations import run_chain

    state, _ = _state(serve_engine, tmp_path)

    def boom(*_a: Any, **_k: Any) -> None:
        raise RuntimeError("no audit table")

    monkeypatch.setattr(run_chain, "_record_audit", boom)
    run_chain.audit_mismatch(state, "default", RUN_ID, "why")


def test_a_server_with_no_database_checks_nothing() -> None:
    from bajutsu.serve.operations.worker import _check_chain

    _check_chain(ServeState(runs_dir=Path("runs")), "job", RUN_ID, "default")


def test_a_restart_marker_posted_through_the_route_replaces_the_last_attempt(
    serve_engine: Callable[..., Engine], tmp_path: Path, monkeypatch: Any
) -> None:
    state, repo = _state(serve_engine, tmp_path)
    monkeypatch.setattr(repo, "holds_lease", lambda job, worker: True)
    first = [{"key": "/a", "i": i, "h": HASH} for i in (0, 1)]
    retry = [{"key": "/a", "i": -1, "h": HASH}, {"key": "/a", "i": 0, "h": HASH}]
    assert _chain(state, records=first)[1] == 200
    assert _chain(state, records=retry)[1] == 200
    repo.link_run_chain("job", "r1", "default")
    assert repo.get_run_chain_hashes("r1", "default") == {"/a": {0: HASH}}


def test_pruning_drops_only_old_unlinked_rows(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    _, repo = _state(serve_engine, tmp_path)
    repo.put_run_chain_hashes("ci:default:acme/app:old", [("/a", 0, "x")])
    repo.put_run_chain_hashes("ci:default:acme/app:kept", [("/a", 0, "y")])
    repo.link_run_chain("ci:default:acme/app:kept", "r1", "default")
    repo.put_run_chain_hashes("worker-job", [("/a", 0, "z")])
    future = datetime.now(UTC) + timedelta(days=1)

    assert repo.prune_unlinked_chain_hashes(datetime.now(UTC) - timedelta(days=1)) == 0
    assert repo.prune_unlinked_chain_hashes(future) == 2  # the CI row and the worker's
    assert repo.get_run_chain_hashes("r1", "default") == {"/a": {0: "y"}}


def test_a_ci_report_prunes_rows_older_than_the_retention(
    serve_engine: Callable[..., Engine], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state, repo = _state(serve_engine, tmp_path)
    body = {"runId": RUN_ID, "records": [{"key": "/a", "i": 0, "h": "a" * 64}]}
    repo.put_run_chain_hashes("ci:default:acme/app:kept", [("/a", 0, "x")])
    # The real retention is far past the rows' age, so a report leaves another job's rows alone.
    assert ops.ci_chain(state, body, actor="repo:acme/app", machine_org="default")[1] == 200
    repo.link_run_chain("ci:default:acme/app:kept", "r8", "default")
    assert repo.get_run_chain_hashes("r8", "default") == {"/a": {0: "x"}}

    repo.put_run_chain_hashes("ci:default:acme/app:old", [("/a", 0, "x")])
    monkeypatch.setattr(run_chain, "UNLINKED_CHAIN_RETENTION", timedelta(days=-1))
    assert ops.ci_chain(state, body, actor="repo:acme/app", machine_org="default")[1] == 200
    repo.link_run_chain("ci:default:acme/app:old", "r9", "default")
    assert repo.get_run_chain_hashes("r9", "default") == {}


def test_a_worker_report_prunes_rows_of_a_job_that_never_linked(
    serve_engine: Callable[..., Engine], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state, repo = _state(serve_engine, tmp_path)
    monkeypatch.setattr(repo, "holds_lease", lambda job, worker: True)
    repo.put_run_chain_hashes("kept-job", [("/a", 0, "y")])
    assert _chain(state, records=[{"key": "/a", "i": 0, "h": HASH}])[1] == 200
    repo.link_run_chain("kept-job", "r8", "default")
    assert repo.get_run_chain_hashes("r8", "default") == {"/a": {0: "y"}}

    repo.put_run_chain_hashes("cancelled-job", [("/a", 0, "x")])
    monkeypatch.setattr(run_chain, "UNLINKED_CHAIN_RETENTION", timedelta(days=-1))
    assert _chain(state, records=[{"key": "/a", "i": 0, "h": HASH}])[1] == 200
    repo.link_run_chain("cancelled-job", "r9", "default")
    assert repo.get_run_chain_hashes("r9", "default") == {}
