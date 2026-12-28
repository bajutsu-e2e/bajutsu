"""Two serve replicas over one database answer for each other's jobs (BE-0521).

Each replica is its own `ServeState`, so it holds its own job registry and live-log bus, and shares
only the repository, as two processes behind a load balancer do.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sqlalchemy import Engine

from bajutsu import serve as srv
from bajutsu.serve import operations as ops
from bajutsu.serve.server.db import SqlRepository
from bajutsu.serve.server.db_executor import DbQueueExecutor
from bajutsu.serve.server.models import Base
from bajutsu.serve.server.queue_logbus import QueueLogBus, live_log_bus
from bajutsu.serve.state.job import RunIntent
from bajutsu.serve.state.job_from_row import job_from_row

_CMD = ["python", "-m", "bajutsu", "run"]


def _replicas(serve_engine: Callable[..., Engine], tmp_path: Path) -> list[srv.ServeState]:
    engine = serve_engine()
    Base.metadata.create_all(engine)
    states = []
    for name in ("a", "b"):
        repo = SqlRepository(engine)
        states.append(
            srv.ServeState(
                runs_dir=tmp_path / name / "runs",
                repository=repo,
                executor=DbQueueExecutor(repo),
                logbus=QueueLogBus(repo, live_log_bus(None), poll_interval=0.01),
            )
        )
    return states


def _submit(state: srv.ServeState, **fields: Any) -> str:
    job = state.register(srv.Job(**{"cmd": list(_CMD), **fields}))
    state.executor.dispatch(state, job)
    return job.id


def test_two_replicas_never_hand_out_one_id(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    a, b = _replicas(serve_engine, tmp_path)
    ids = [_submit(a), _submit(b), _submit(a), _submit(b)]
    assert len(set(ids)) == 4


def test_a_replica_answers_the_view_of_a_job_it_did_not_create(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    a, b = _replicas(serve_engine, tmp_path)
    job_id = _submit(a)

    view, status = ops.job_view(b, job_id)

    assert status == 200
    assert view == ops.job_view(a, job_id)[0]
    assert b.jobs == {}  # read from the row, never registered, so it holds no cap slot


def test_a_replica_streams_the_end_of_a_job_it_did_not_create(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    a, b = _replicas(serve_engine, tmp_path)
    job_id = _submit(a)
    ops.cancel_job(a, job_id)

    events = ops.job_log_events(b, job_id)
    frames = ops.job_sse(b, job_id, keepalive=1.0)

    assert events is not None and frames is not None
    ((event, data),) = list(events)
    assert event == "done" and json.loads(data)["cancelled"] is True
    assert list(frames)[-1].startswith("event: done\n")


def test_a_cancel_taken_by_one_replica_shows_on_the_other(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    a, b = _replicas(serve_engine, tmp_path)
    job_id = _submit(a)
    assert a.repository is not None
    assert a.repository.lease_job("w1") is not None  # leased, so the cancel is only a request

    result, status = ops.cancel_job(b, job_id)

    assert status == 200 and result["cancelled"] is True
    assert ops.job_view(a, job_id)[0]["cancelled"] is True
    assert ops.job_view(b, job_id)[0]["cancelled"] is True
    live = b.logbus.stream(job_id, timeout=0.01)
    assert next(live) == "cancelled"


def test_an_unknown_job_stays_unknown(serve_engine: Callable[..., Engine], tmp_path: Path) -> None:
    a, _ = _replicas(serve_engine, tmp_path)
    assert ops.job_view(a, "999")[1] == 404
    assert ops.job_log_events(a, "999") is None


def test_a_job_read_from_its_row_stays_scoped_to_its_org(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    # Ids are sequential and any replica reads any row, so the row's org is what guards it.
    a, b = _replicas(serve_engine, tmp_path)
    job_id = _submit(a, org="acme")

    assert ops.job_view(b, job_id, machine_org="acme")[1] == 200
    assert ops.job_view(b, job_id, machine_org="globex")[1] == 404
    assert ops.job_log_events(b, job_id, machine_org="globex") is None
    assert ops.job_sse(b, job_id, keepalive=1.0, machine_org="globex") is None


def test_an_evicted_job_answers_from_its_row(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    a, _ = _replicas(serve_engine, tmp_path)
    a.job_registry.finished_retention = 0
    job_id = _submit(a)
    ops.cancel_job(a, job_id)
    a.jobs[job_id].status = "done"
    _submit(a)  # registration is where eviction runs
    assert job_id not in a.jobs

    view, status = ops.job_view(a, job_id)

    assert status == 200 and view["cancelled"] is True


def test_reading_a_finished_job_from_its_row_caches_nothing(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    a, b = _replicas(serve_engine, tmp_path)
    job_id = _submit(a)
    assert a.repository is not None
    a.repository.cancel_job(job_id)  # terminal, with no close reaching either bus

    assert ops.job_view(b, job_id)[1] == 200
    assert isinstance(b.logbus, QueueLogBus)
    assert b.logbus._finals == {}


def test_a_run_set_job_read_from_its_row_keeps_its_no_worker_notice(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    a, b = _replicas(serve_engine, tmp_path)
    intent = RunIntent(
        scenario="s.yaml", target="web", config="c.yaml", platform="web", app_path=""
    )
    job_id = _submit(a, cmd=[], intent=intent)

    view, _ = ops.job_view(b, job_id)

    assert "no worker" in view["notice"]


def test_a_row_with_no_org_reads_as_the_default_org() -> None:
    job = job_from_row("1", {"org_id": "", "status": "cancelled", "spec": {}})

    assert job.org == "default"
    assert job.cancelled is True
