"""The caller's unfinished jobs are listed from the jobs table, and from memory where no row exists."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from bajutsu import serve as srv
from bajutsu.serve import operations as ops
from bajutsu.serve.server.app import make_app
from bajutsu.serve.server.db import SqlRepository, engine_from_url
from bajutsu.serve.server.models import Base

_RUN = {"cmd": ["python", "-m", "bajutsu.run.internal"]}
_INTENT = {"scenario": "a", "target": "t", "config": "c", "platform": "ios", "app_path": "x"}


def _repo(tmp_path: Path) -> SqlRepository:
    engine = engine_from_url(f"sqlite:///{tmp_path / 'queue.db'}")
    Base.metadata.create_all(engine)
    return SqlRepository(engine)


def _state(tmp_path: Path, repo: SqlRepository | None) -> srv.ServeState:
    return srv.ServeState(scenarios_dir=tmp_path, runs_dir=tmp_path, cwd=tmp_path, repository=repo)


def test_a_restarted_server_lists_the_rows_that_have_not_finished(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    repo.enqueue_job("1", org_id="default", spec=_RUN)
    repo.enqueue_job("2", org_id="default", spec={"intent": _INTENT})
    repo.enqueue_job("3", org_id="default", spec=_RUN)
    repo.enqueue_job("4", org_id="default", spec=_RUN, actor="alice")
    assert repo.lease_job("w1") is not None  # job 1
    repo.cancel_job("3")
    state = _state(tmp_path, repo)  # a fresh process: nothing in memory

    payload, status = ops.active_jobs(state)

    assert status == 200
    assert payload["jobs"] == [
        {"id": "1", "kind": "run", "status": "running", "groupId": None},
        {"id": "2", "kind": "run-set", "status": "queued", "groupId": None},
    ]


def test_a_caller_sees_only_their_own_jobs_in_orgs_they_read(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    repo.enqueue_job("1", org_id="default", spec=_RUN, actor="alice")
    repo.enqueue_job("2", org_id="globex", spec=_RUN, actor="alice")
    repo.enqueue_job("3", org_id="default", spec=_RUN, actor="bob")
    state = _state(tmp_path, repo)
    state.jobs["9"] = srv.Job(id="9", cmd=[], actor="alice", org="globex")

    assert [j["id"] for j in ops.active_jobs(state, actor="alice")[0]["jobs"]] == ["1"]
    assert ops.active_jobs(state, machine_org="globex")[0]["jobs"] == []


def test_a_job_with_no_row_is_listed_from_memory_and_a_finished_one_is_not(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    repo.enqueue_job("1", org_id="default", spec=_RUN)
    assert repo.lease_job("w1") is not None
    assert repo.complete_job("1", {"ok": True}, worker_id="w1")
    for repository in (repo, None):
        state = _state(tmp_path, repository)
        state.jobs["2"] = srv.Job(id="2", cmd=[], status="queued")
        state.jobs["3"] = srv.Job(id="3", cmd=[], status="done")
        if repository is not None:
            state.jobs["1"] = srv.Job(id="1", cmd=[])  # still "running" here, done in its row
        assert [(j["id"], j["status"]) for j in ops.active_jobs(state)[0]["jobs"]] == [
            ("2", "queued")
        ]


def test_the_list_is_served_over_http(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    repo.enqueue_job("1", org_id="default", spec=_RUN)
    client = TestClient(make_app(_state(tmp_path, repo)), base_url="http://127.0.0.1")
    assert [job["id"] for job in client.get("/api/jobs").json()["jobs"]] == ["1"]


def test_a_job_row_of_an_org_the_machine_cannot_read_is_left_out(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    repo.enqueue_job("1", org_id="globex", spec=_RUN)
    repo.enqueue_job("2", org_id="default", spec=_RUN)
    state = _state(tmp_path, repo)

    assert [j["id"] for j in ops.active_jobs(state, machine_org="globex")[0]["jobs"]] == ["1"]


def test_a_queued_job_whose_row_already_ended_is_left_out(tmp_path: Path) -> None:
    # A held job holds no cap slot, so nothing releases it when its row ends elsewhere.
    repo = _repo(tmp_path)
    repo.enqueue_job("1", org_id="default", spec=_RUN)
    repo.cancel_job("1")
    state = _state(tmp_path, repo)
    state.jobs["1"] = srv.Job(id="1", cmd=[], status="queued")

    assert ops.active_jobs(state)[0]["jobs"] == []
