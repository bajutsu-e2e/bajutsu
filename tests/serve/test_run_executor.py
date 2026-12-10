"""BE-0576 units 2-3: a hosted run is attributed to the caller serve authenticated, and a run
subprocess or worker cannot name a different executor."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from _shared import fake_popen, project
from sqlalchemy import Engine

from bajutsu import serve as srv
from bajutsu.serve.executors import executor_for
from bajutsu.serve.operations.worker import _persist_worker_run
from bajutsu.serve.server.db import SqlRepository
from bajutsu.serve.server.models import Base
from bajutsu.serve.server.worker_job import job_spec, spec_executor

_LOCAL = {"kind": "local", "id": "local", "label": "local CLI", "trust": "declared"}
_ALICE = {"kind": "user", "id": "alice", "label": "alice", "trust": "authenticated"}


def _repo(serve_engine: Callable[..., Engine]) -> SqlRepository:
    engine = serve_engine()
    Base.metadata.create_all(engine)
    repo = SqlRepository(engine)
    repo.ensure_org("default", slug="default", name="Default")
    return repo


def _write_manifest(runs: Path, run_id: str, provenance: dict[str, Any]) -> Path:
    run_dir = runs / run_id
    run_dir.mkdir(parents=True)
    (run_dir / "manifest.json").write_text(
        json.dumps(
            {
                "runId": run_id,
                "ok": True,
                "scenarios": [{"scenario": "alpha", "ok": True}],
                "provenance": {"scenarioHash": "sha256:abc", **provenance},
            }
        ),
        encoding="utf-8",
    )
    (run_dir / "report.html").write_text("<html></html>", encoding="utf-8")
    return run_dir


def _state(tmp_path: Path, repo: SqlRepository, run_id: str) -> srv.ServeState:
    scn_dir, cfg, runs = project(tmp_path)
    return srv.ServeState(
        scenarios_dir=scn_dir,
        config=cfg,
        runs_dir=runs,
        cwd=tmp_path,
        repository=repo,
        popen=fake_popen([f"PASS  runs/{run_id}/manifest.json\n"]),
    )


def test_serve_overwrites_the_runs_own_claim_with_the_authenticated_caller(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    repo = _repo(serve_engine)
    state = _state(tmp_path, repo, "r1")
    run_dir = _write_manifest(state.base_cwd / state.runs_dir, "r1", {"executor": _LOCAL})
    job = state.register(srv.Job(cmd=["x"], actor="alice", executor=_ALICE))
    srv.run_job(state, job)

    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["provenance"]["executor"] == _ALICE
    rec = repo.get_run("r1")
    assert rec is not None
    assert rec.executor == _ALICE
    assert rec.original_executor is None


def test_a_run_with_no_authenticated_caller_keeps_the_manifests_claim(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    repo = _repo(serve_engine)
    state = _state(tmp_path, repo, "r2")
    _write_manifest(
        state.base_cwd / state.runs_dir,
        "r2",
        {"executor": _LOCAL, "originalExecutor": {**_ALICE, "trust": "declared"}},
    )
    srv.run_job(state, state.register(srv.Job(cmd=["x"])))

    rec = repo.get_run("r2")
    assert rec is not None
    assert rec.executor == _LOCAL
    assert rec.original_executor == {**_ALICE, "trust": "declared"}


def test_a_run_recorded_before_the_stamp_has_no_executor(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    repo = _repo(serve_engine)
    state = _state(tmp_path, repo, "r3")
    _write_manifest(state.base_cwd / state.runs_dir, "r3", {})
    srv.run_job(state, state.register(srv.Job(cmd=["x"])))

    rec = repo.get_run("r3")
    assert rec is not None
    assert rec.executor is None


def test_a_malformed_manifest_claim_is_not_recorded(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    repo = _repo(serve_engine)
    state = _state(tmp_path, repo, "r4")
    _write_manifest(state.base_cwd / state.runs_dir, "r4", {"executor": {"kind": "robot"}})
    srv.run_job(state, state.register(srv.Job(cmd=["x"])))

    rec = repo.get_run("r4")
    assert rec is not None
    assert rec.executor is None


def test_the_worker_run_is_recorded_from_the_spec_not_the_payload(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    repo = _repo(serve_engine)
    state = _state(tmp_path, repo, "r5")
    # The worker uploaded a manifest that names someone else.
    forged = {"kind": "user", "id": "mallory", "label": "mallory", "trust": "authenticated"}
    _write_manifest(state.base_cwd / state.runs_dir, "r5", {"executor": forged})
    info = {"org_id": "default", "spec": {"actor": "alice", "executor": _ALICE}}
    _persist_worker_run(state, info, {"runId": "r5", "executor": forged}, ok=True)

    rec = repo.get_run("r5")
    assert rec is not None
    assert rec.executor == _ALICE


def test_the_spec_carries_the_executor_and_rejects_a_malformed_one() -> None:
    job = srv.Job(cmd=["x"], actor="alice", executor=_ALICE)
    assert spec_executor(job_spec(job)) == _ALICE
    assert spec_executor({}) is None  # a control plane older than this item
    assert spec_executor({"executor": {"kind": "robot"}}) is None


def test_the_executor_is_resolved_from_the_principal(tmp_path: Path) -> None:
    scn_dir, cfg, runs = project(tmp_path)
    state = srv.ServeState(scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path)
    assert executor_for(state, None) is None
    assert executor_for(state, "alice") == _ALICE
    # An address never reaches a manifest that leaves in a zip export.
    anonymous = executor_for(state, "alice@example.com")
    assert anonymous is not None
    assert anonymous["label"] == "user"
    assert "alice" not in anonymous["id"]
    assert anonymous == executor_for(state, "alice@example.com")  # stable across runs
    machine = executor_for(state, "repo:acme/app", {"checkRunId": "42", "runId": "7"})
    assert machine == {
        "kind": "ciJob",
        "id": "acme/app#42",
        "label": "acme/app#42",
        "trust": "authenticated",
    }
