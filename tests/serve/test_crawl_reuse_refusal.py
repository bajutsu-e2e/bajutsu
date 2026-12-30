"""`POST /api/crawl` refuses to continue or resume a run that a crawl job is still writing."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from _shared import project
from sqlalchemy import Engine

from bajutsu import serve as srv
from bajutsu.serve import operations as ops
from bajutsu.serve.server.db import SqlRepository
from bajutsu.serve.server.models import Base

_CONTINUE = {"target": "demo", "continue": True}
_RESUME = {"target": "demo", "resumeSrc": "abc", "resumeKey": "tap tab"}


class _Parked:
    """An executor that leaves every job unfinished."""

    def dispatch(self, state: srv.ServeState, job: Any) -> None:
        pass


def _state(tmp_path: Path) -> srv.ServeState:
    scn_dir, cfg, runs = project(tmp_path)
    state = srv.ServeState(scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path)
    state.executor = _Parked()
    return state


@pytest.mark.parametrize("again", [_CONTINUE, _RESUME], ids=["continue", "resume"])
def test_an_unfinished_crawl_of_the_run_refuses_a_second_one(
    tmp_path: Path, again: dict[str, Any]
) -> None:
    state = _state(tmp_path)
    first, status = ops.start_crawl(state, {"target": "demo"})
    assert status == 200, first

    payload, status = ops.start_crawl(state, {**again, "runId": first["runId"]})
    assert status == 409, payload
    assert len(state.jobs) == 1

    state.jobs[first["jobId"]].status = "done"
    payload, status = ops.start_crawl(state, {**again, "runId": first["runId"]})
    assert status == 200, payload


def test_another_run_is_not_refused(tmp_path: Path) -> None:
    state = _state(tmp_path)
    first, status = ops.start_crawl(state, {"target": "demo"})
    assert status == 200, first
    payload, status = ops.start_crawl(state, {**_CONTINUE, "runId": "20260101-000000"})
    assert status == 200, payload


def test_a_queued_row_this_process_never_registered_refuses_too(
    tmp_path: Path, serve_engine: Callable[..., Engine]
) -> None:
    engine = serve_engine()
    Base.metadata.create_all(engine)
    repo = SqlRepository(engine)
    state = _state(tmp_path)
    state.repository = repo
    org = state.org_of(None)
    repo.ensure_org(org, slug=org, name=org)
    cmd = ["python", "-m", "bajutsu", "crawl", "--out", "/elsewhere/runs/20260101-000000"]
    repo.enqueue_job("other-1", org_id=org, spec={"cmd": cmd}, capabilities=[])

    payload, status = ops.start_crawl(state, {**_CONTINUE, "runId": "20260101-000000"})
    assert status == 409, payload
