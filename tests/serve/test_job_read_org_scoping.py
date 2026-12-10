"""The job view and live log stream are scoped to the caller's orgs (BE-0425).

The two writes (`cancel_job`, `respond_human`) already scope by membership (BE-0449); these cover
the reads, which answered any caller for any job id.
"""

from __future__ import annotations

from pathlib import Path

from bajutsu import serve as srv
from bajutsu.serve import operations as ops
from bajutsu.serve.server.db import SqlRepository
from bajutsu.serve.server.db._functions import engine_from_url
from bajutsu.serve.server.models import Base
from bajutsu.serve.state import Job


def _state(tmp_path: Path) -> tuple[srv.ServeState, SqlRepository]:
    engine = engine_from_url(f"sqlite:///{tmp_path / 'q.db'}")
    Base.metadata.create_all(engine)
    repo = SqlRepository(engine)
    for org, member in (("acme", "alice"), ("globex", "bob")):
        repo.ensure_org(org, slug=org, name=org)
        repo.upsert_user(member, org_id=org, github_login=member, email=f"{member}@x")
        repo.set_user_orgs(member, {org: "editor"})
    state = srv.ServeState(runs_dir=tmp_path / "runs", repository=repo)
    return state, repo


def _register(state: srv.ServeState, org: str) -> Job:
    return state.register(Job(cmd=["bajutsu", "run"], org=org))


def test_a_member_of_another_org_cannot_view_the_job(tmp_path: Path) -> None:
    state, _ = _state(tmp_path)
    job = _register(state, "acme")
    refused = ops.job_view(state, job.id, actor="bob")
    assert refused[1] == 404
    # Indistinguishable from an id that names nothing at all.
    assert refused == ops.job_view(state, "nope", actor="bob")
    assert ops.job_view(state, job.id, actor="alice")[1] == 200


def test_a_member_still_views_the_job_after_switching_org(tmp_path: Path) -> None:
    state, repo = _state(tmp_path)
    repo.set_user_orgs("alice", {"acme": "editor", "globex": "editor"})
    job = _register(state, "acme")
    assert repo.select_active_org("alice", "globex", role="editor")
    assert ops.job_view(state, job.id, actor="alice")[1] == 200
    assert ops.job_log_events(state, job.id, actor="alice") is not None


def test_a_machine_views_only_its_own_orgs_job(tmp_path: Path) -> None:
    state, _ = _state(tmp_path)
    job = _register(state, "acme")
    assert ops.job_view(state, job.id, machine_org="acme")[1] == 200
    assert ops.job_view(state, job.id, machine_org="globex")[1] == 404


def test_single_tenant_callers_are_unscoped(tmp_path: Path) -> None:
    state = srv.ServeState(runs_dir=tmp_path / "runs")
    job = _register(state, "default")
    assert ops.job_view(state, job.id)[1] == 200
    assert ops.job_view(state, job.id, actor="anyone")[1] == 200
    assert ops.job_log_events(state, job.id, actor="anyone") is not None


def test_both_stream_entry_points_refuse_another_orgs_job(tmp_path: Path) -> None:
    state, _ = _state(tmp_path)
    job = _register(state, "acme")
    assert ops.job_log_events(state, job.id, actor="bob") is None
    assert ops.job_sse(state, job.id, keepalive=1.0, actor="bob") is None
    assert ops.job_log_events(state, job.id, machine_org="globex") is None
    state.logbus.close(job.id, "{}")
    assert ops.job_log_events(state, job.id, actor="alice") is not None
    assert ops.job_sse(state, job.id, keepalive=1.0, actor="alice") is not None
