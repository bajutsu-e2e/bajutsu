"""A worker's job may name only its own run id: the one assigned to its lease, or, for a job that
takes none, an id no run or job holds."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from _evidence_uploads import FakeStore, leased_state, org_repo, upload_body, upload_target
from sqlalchemy import Engine

from bajutsu.common.run_meta import id as run_id_mod
from bajutsu.serve import operations as ops
from bajutsu.serve.capabilities import RUN_INTENT_CAPABILITY
from bajutsu.serve.server.db import LeasedJob, QueuedJob, RunRecord, SqlRepository
from bajutsu.serve.server.models import Base
from bajutsu.serve.state import ServeState

_PAST = "20200101-000000"
_RUN_CMD = ["python", "-m", "bajutsu.run.internal", "--target", "demo"]
_INTENT = {
    "scenario": "s.yaml",
    "target": "demo",
    "config": "c.yaml",
    "platform": "ios",
    "app_path": "a.ipa",
}


def _with_past_run(tmp_path: Path) -> ServeState:
    state = leased_state(tmp_path, evidence=upload_target())
    state.object_store = FakeStore()
    assert state.repository is not None
    state.repository.record_run(RunRecord(id=_PAST, org_id="acme", status="done", ok=False))
    return state


def _serving(tmp_path: Path) -> ServeState:
    state = ServeState(runs_dir=tmp_path / "runs", cwd=tmp_path, repository=org_repo())
    state.object_store = FakeStore()
    state.evidence = upload_target()
    return state


def _lease(
    state: ServeState,
    job_id: str,
    spec: dict[str, Any],
    *,
    worker: str = "w1",
    capabilities: tuple[str, ...] = (),
) -> LeasedJob:
    assert state.repository is not None
    # A run intent is routed by this token, so a device-cloud worker may lease it too.
    required = [RUN_INTENT_CAPABILITY] if "intent" in spec else []
    state.repository.enqueue_job(job_id, org_id="acme", spec=spec, capabilities=required)
    leased = state.repository.lease_job(worker, (*capabilities, *required))
    assert leased is not None and leased.id == job_id
    return leased


def _result(state: ServeState, job_id: str, **result: Any) -> tuple[Any, int]:
    return ops.worker_result(state, {"job_id": job_id, "worker_id": "w1", "result": result})


def _sign(state: ServeState, job_id: str, run_id: str) -> tuple[int, int]:
    """The statuses of the two upload-URL routes for *run_id*."""
    body = {"job_id": job_id, "worker_id": "w1", "files": ["manifest.json"]}
    return (
        ops.worker_artifact_urls(state, {**body, "run_id": run_id})[1],
        ops.generate_upload_urls(state, run_id, body)[1],
    )


def test_artifact_urls_refuse_a_past_run(tmp_path: Path) -> None:
    state = _with_past_run(tmp_path)
    _, status = ops.worker_artifact_urls(state, upload_body("manifest.json", run_id=_PAST))
    assert status == 409


def test_evidence_urls_refuse_a_past_run(tmp_path: Path) -> None:
    state = _with_past_run(tmp_path)
    _, status = ops.generate_upload_urls(state, _PAST, upload_body("manifest.json"))
    assert status == 409


def test_a_result_does_not_rewrite_a_past_run(tmp_path: Path) -> None:
    state = _with_past_run(tmp_path)
    ops.worker_result(
        state,
        {
            "job_id": "j1",
            "worker_id": "w1",
            "result": {"runId": _PAST, "ok": True, "exitCode": 0},
        },
    )
    assert state.repository is not None
    run = state.repository.get_run(_PAST)
    assert run is not None and run.ok is False


def test_a_run_job_is_assigned_a_timestamp_id(tmp_path: Path) -> None:
    leased = _lease(_serving(tmp_path), "j1", {"cmd": _RUN_CMD})
    assert run_id_mod.parse_run_id_timestamp(leased.spec["assigned_run_id"]) is not None


def test_the_assigned_id_stays_acceptable_after_the_run_is_recorded(tmp_path: Path) -> None:
    state = _serving(tmp_path)
    run_id = _lease(state, "j1", {"cmd": _RUN_CMD}).spec["assigned_run_id"]
    assert state.repository is not None
    # A worker holding its own database records the run before it uploads and posts.
    state.repository.record_run(RunRecord(id=run_id, org_id="acme", status="done", ok=True))
    assert _sign(state, "j1", run_id) == (200, 200)
    assert _sign(state, "j1", run_id) == (200, 200)
    assert _result(state, "j1", runId=run_id, ok=True, exitCode=0)[1] == 200


def test_a_run_job_cannot_name_an_unused_id_of_its_own(tmp_path: Path) -> None:
    state = _serving(tmp_path)
    _lease(state, "j1", {"cmd": _RUN_CMD})
    assert _sign(state, "j1", _PAST) == (409, 409)


def test_a_refused_result_ends_the_job_and_records_nothing(tmp_path: Path) -> None:
    state = _serving(tmp_path)
    _lease(state, "j1", {"cmd": _RUN_CMD})
    payload, status = _result(state, "j1", runId=_PAST, ok=True, exitCode=0)
    assert status == 409 and "update the worker" in payload["error"]
    assert state.repository is not None
    job = state.repository.get_job("j1")
    assert job is not None and job["status"] == "failed"
    assert state.repository.get_run(_PAST) is None


def test_a_refused_cancelled_result_stays_cancelled(tmp_path: Path) -> None:
    state = _serving(tmp_path)
    _lease(state, "j1", {"cmd": _RUN_CMD})
    assert _result(state, "j1", runId=_PAST, ok=False, cancelled=True)[1] == 409
    assert state.repository is not None
    job = state.repository.get_job("j1")
    assert job is not None and job["status"] == "cancelled" and "runId" not in job["result"]


def test_a_stale_workers_result_leaves_the_current_attempt_leased(tmp_path: Path) -> None:
    state = _serving(tmp_path)
    _lease(state, "j1", {"cmd": _RUN_CMD})
    stale = {"job_id": "j1", "worker_id": "w2", "result": {"runId": _PAST, "ok": True}}
    assert ops.worker_result(state, stale)[1] == 409
    assert state.repository is not None
    assert state.repository.holds_lease("j1", "w1")


def test_each_lease_attempt_gets_a_new_id(tmp_path: Path) -> None:
    state = _serving(tmp_path)
    first = _lease(state, "j1", {"cmd": _RUN_CMD}).spec["assigned_run_id"]
    assert state.repository is not None
    assert state.repository.decline_job("j1", "w1", reason="busy", environment="leased")
    second = state.repository.lease_job("w1")
    assert second is not None and second.spec["assigned_run_id"] != first
    assert _sign(state, "j1", first) == (409, 409)


def test_ids_of_one_second_stay_distinct(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run_id_mod, "new_run_id", lambda prefix="": "20300101-000000")
    state = _serving(tmp_path)
    assert state.repository is not None
    state.repository.record_run(RunRecord(id="20300101-000000", org_id="other", status="done"))
    crawl = ["python", "-m", "bajutsu", "crawl", "--out", "/x/runs/20300101-000000-02"]
    state.repository.enqueue_job("c1", org_id="acme", spec={"cmd": crawl}, capabilities=["mac"])
    first = _lease(state, "j1", {"cmd": _RUN_CMD}).spec["assigned_run_id"]
    second = _lease(state, "j2", {"cmd": _RUN_CMD}).spec["assigned_run_id"]
    assert (first, second) == ("20300101-000000-03", "20300101-000000-04")


def test_a_group_leased_together_gets_one_id_per_job(tmp_path: Path) -> None:
    state = _serving(tmp_path)
    assert state.repository is not None
    jobs = [QueuedJob(id=f"j{i}", spec={"intent": _INTENT}, capabilities=[]) for i in (1, 2, 3)]
    state.repository.register_job_group(
        "g", org_id="acme", key="k", digest="d", compat_key="c", jobs=jobs
    )
    leased = state.repository.lease_jobs("w1", [], max_jobs=3)
    assert len({job.spec["assigned_run_id"] for job in leased}) == 3


@pytest.mark.parametrize(
    ("spec", "capabilities"),
    [
        ({"intent": _INTENT}, ("environment:devicefarm",)),
        ({"batch": {"provider": "devicefarm"}}, ()),
        ({"cmd": ["python", "-m", "bajutsu", "record", "--out", "s.yaml"]}, ()),
        ({"cmd": ["python", "-m", "bajutsu", "triage", "runs/x"]}, ()),
    ],
    ids=["cloud-intent", "cloud-batch", "record", "triage"],
)
def test_a_job_with_no_assigned_id_names_only_an_unheld_one(
    tmp_path: Path, spec: dict[str, Any], capabilities: tuple[str, ...]
) -> None:
    state = _serving(tmp_path)
    assert state.repository is not None
    held = _lease(state, "other", {"cmd": _RUN_CMD}, worker="w9").spec["assigned_run_id"]
    state.repository.record_run(RunRecord(id=_PAST, org_id="acme", status="done", ok=False))
    leased = _lease(state, "j1", spec, capabilities=capabilities)
    assert "assigned_run_id" not in leased.spec
    assert _sign(state, "j1", _PAST) == (409, 409)
    assert _sign(state, "j1", held) == (409, 409)
    assert _sign(state, "j1", "20190101-000000") == (200, 200)
    assert _result(state, "j1", runId="20190101-000000", ok=True, exitCode=0)[1] == 200


@pytest.mark.parametrize("out", [_PAST, "crawl-of-ours"])
def test_a_crawl_job_names_exactly_its_own_run_directory(tmp_path: Path, out: str) -> None:
    state = _serving(tmp_path)
    crawl = ["python", "-m", "bajutsu", "crawl", "--out", f"/x/runs/{out}", "--continue"]
    _lease(state, "j1", {"cmd": crawl})
    assert _sign(state, "j1", out) == (200, 200)
    assert _sign(state, "j1", "20190101-000000") == (409, 409)
    assert _result(state, "j1", runId="20190101-000000", ok=True, exitCode=0)[1] == 409


def test_a_fresh_crawl_id_avoids_a_held_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bajutsu.serve.operations import dispatch

    monkeypatch.setattr(run_id_mod, "new_run_id", lambda prefix="": "20300101-000000")
    state = _serving(tmp_path)
    _lease(state, "j1", {"cmd": _RUN_CMD})
    assert dispatch._fresh_crawl_id(state) == "20300101-000000-02"


def test_a_lease_reads_the_ids_other_jobs_hold_on_either_database(
    serve_engine: Callable[..., Engine], monkeypatch: pytest.MonkeyPatch
) -> None:
    # The held ids come from JSON reads whose SQL differs between SQLite and PostgreSQL.
    monkeypatch.setattr(run_id_mod, "new_run_id", lambda prefix="": "20300101-000000")
    engine = serve_engine()
    Base.metadata.create_all(engine)
    repo = SqlRepository(engine)
    repo.ensure_org("acme", slug="acme", name="acme")
    crawl = ["python", "-m", "bajutsu", "crawl", "--out", "/x/runs/20300101-000000"]
    # A token no worker here advertises keeps the crawl queued; the intent spec carries no `cmd`.
    repo.enqueue_job("c1", org_id="acme", spec={"cmd": crawl}, capabilities=["mac"])
    repo.enqueue_job("i1", org_id="acme", spec={"intent": _INTENT}, capabilities=["mac"])
    for job_id in ("j1", "j2"):
        repo.enqueue_job(job_id, org_id="acme", spec={"cmd": _RUN_CMD})

    ids = []
    for _ in range(2):
        leased = repo.lease_job("w1")
        assert leased is not None
        ids.append(leased.spec["assigned_run_id"])

    assert ids == ["20300101-000000-02", "20300101-000000-03"]
    assert all(run_id_mod.parse_run_id_timestamp(run_id) for run_id in ids)
    assert repo.run_id_taken("20300101-000000")
    assert not repo.run_id_taken(ids[0], job_id="j1")
    assert repo.mint_run_id() == "20300101-000000-04"
