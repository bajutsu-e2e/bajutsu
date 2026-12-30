"""Lapsed leases end without a worker poll, and jobs no worker can serve block no cap slot."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, update
from sqlalchemy.orm import Session

from bajutsu import serve as srv
from bajutsu.serve import lease_reaper
from bajutsu.serve import operations as ops
from bajutsu.serve.operations import dispatch
from bajutsu.serve.server.db import SqlRepository, engine_from_url
from bajutsu.serve.server.db_executor import DbQueueExecutor
from bajutsu.serve.server.models import Base, JobRecord
from bajutsu.serve.server.queue_logbus import QueueLogBus, live_log_bus

_CMD = ["python", "-m", "bajutsu", "run"]
_TIMEOUT = timedelta(seconds=60)


@pytest.fixture
def engine(serve_engine: Callable[..., Engine]) -> Engine:
    built = serve_engine()
    Base.metadata.create_all(built)
    return built


def _state(engine: Engine, tmp_path: Path, **kwargs: Any) -> srv.ServeState:
    repo = SqlRepository(engine, lease_timeout=_TIMEOUT, max_attempts=1)
    return srv.ServeState(
        runs_dir=tmp_path / "runs",
        repository=repo,
        executor=DbQueueExecutor(repo),
        logbus=QueueLogBus(repo, live_log_bus(None), poll_interval=0.01),
        **{"max_concurrent": 0, **kwargs},
    )


def _submit(state: srv.ServeState, *capabilities: str, actor: str | None = None) -> srv.Job:
    job = srv.Job(cmd=list(_CMD), org="acme", actor=actor, capabilities=list(capabilities))
    return dispatch._register_and_dispatch(state, job)


def _lease(state: srv.ServeState, *capabilities: str) -> str:
    payload, status = ops.worker_lease(state, "w1", list(capabilities), relay_secrets=False)
    assert status == 200
    return str(payload["job_id"])


def _lapse(engine: Engine, job_id: str) -> None:
    with Session(engine) as session:
        session.execute(
            update(JobRecord)
            .where(JobRecord.id == job_id)
            .values(leased_at=datetime.now(UTC) - 2 * _TIMEOUT)
        )
        session.commit()


def _status(state: srv.ServeState, job_id: str) -> str:
    assert state.repository is not None
    row = state.repository.get_job(job_id)
    assert row is not None
    return str(row["status"])


def test_a_sweep_fails_a_lapsed_lease_without_a_worker_poll(engine: Engine, tmp_path: Path) -> None:
    state = _state(engine, tmp_path)
    job_id = _submit(state).id
    _lease(state)
    _lapse(engine, job_id)
    lease_reaper.sweep(state)
    assert _status(state, job_id) == "failed"


def test_the_reaper_thread_sweeps_until_stopped(tmp_path: Path) -> None:
    # A file database: an in-memory SQLite one is private to the thread that opened it.
    engine = engine_from_url(f"sqlite:///{tmp_path / 'queue.db'}")
    Base.metadata.create_all(engine)
    state = _state(engine, tmp_path)
    job_id = _submit(state).id
    _lease(state)
    _lapse(engine, job_id)
    stop = threading.Event()
    thread = lease_reaper.start_lease_reaper(state, stop=stop, interval=0.01)
    assert thread is not None
    try:
        deadline = time.monotonic() + 5
        while _status(state, job_id) == "leased" and time.monotonic() < deadline:
            stop.wait(0.01)
        assert _status(state, job_id) == "failed"
    finally:
        stop.set()
        thread.join(timeout=5)


def test_no_reaper_without_a_repository(tmp_path: Path) -> None:
    state = srv.ServeState(runs_dir=tmp_path / "runs")
    assert lease_reaper.start_lease_reaper(state) is None


def test_a_cancel_of_a_lapsed_lease_ends_at_once(engine: Engine, tmp_path: Path) -> None:
    state = _state(engine, tmp_path)
    job_id = _submit(state).id
    _lease(state)
    _lapse(engine, job_id)
    payload, code = ops.cancel_job(state, job_id)
    assert (code, payload["status"]) == (200, "cancelled")
    assert _status(state, job_id) == "cancelled"
    assert state.logbus.final(job_id) is not None


def test_a_cancel_of_a_live_lease_waits_for_the_worker(engine: Engine, tmp_path: Path) -> None:
    state = _state(engine, tmp_path)
    job_id = _submit(state).id
    _lease(state)
    payload, _ = ops.cancel_job(state, job_id)
    assert payload["status"] == "leased"


def test_a_job_no_live_worker_serves_holds_no_slot(engine: Engine, tmp_path: Path) -> None:
    state = _state(engine, tmp_path, max_concurrent=1)
    assert state.repository is not None
    state.repository.register_worker("web", ["web"])
    ios = _submit(state, "ios")
    web = _submit(state, "web")
    assert (ios.status, web.status) == ("running", "running")
    assert _status(state, web.id) == "queued"


def test_stranded_jobs_stay_bounded_by_the_cap(engine: Engine, tmp_path: Path) -> None:
    state = _state(engine, tmp_path, max_concurrent=1)
    assert state.repository is not None
    state.repository.register_worker("web", ["web"])
    first = _submit(state, "ios")
    second = _submit(state, "ios")
    assert (first.status, second.status) == ("running", "queued")


def test_a_servable_job_still_holds_its_slot(engine: Engine, tmp_path: Path) -> None:
    state = _state(engine, tmp_path, max_concurrent=1)
    assert state.repository is not None
    state.repository.register_worker("web", ["web"])
    _submit(state, "web")
    assert _submit(state, "web").status == "queued"


@pytest.mark.parametrize(
    ("cap", "actor"), [("max_concurrent_per_org", None), ("max_concurrent_per_user", "alice")]
)
def test_a_stranded_job_blocks_no_servable_job_under_a_scoped_cap(
    engine: Engine, tmp_path: Path, cap: str, actor: str | None
) -> None:
    state = _state(engine, tmp_path, **{cap: 1})
    assert state.repository is not None
    state.repository.register_worker("web", ["web"])
    ios = _submit(state, "ios", actor=actor)
    web = _submit(state, "web", actor=actor)
    assert (ios.status, web.status) == ("running", "running")


@pytest.mark.parametrize(
    ("cap", "actor"), [("max_concurrent_per_org", None), ("max_concurrent_per_user", "alice")]
)
def test_stranded_jobs_stay_bounded_by_a_scoped_cap(
    engine: Engine, tmp_path: Path, cap: str, actor: str | None
) -> None:
    state = _state(engine, tmp_path, **{cap: 1})
    assert state.repository is not None
    state.repository.register_worker("web", ["web"])
    first = _submit(state, "ios", actor=actor)
    second = _submit(state, "ios", actor=actor)
    assert (first.status, second.status) == ("running", "queued")


@pytest.mark.parametrize(
    ("cap", "actor"),
    [
        ("max_concurrent", None),
        ("max_concurrent_per_org", None),
        ("max_concurrent_per_user", "alice"),
    ],
)
def test_a_late_worker_leases_no_job_beyond_a_cap(
    engine: Engine, tmp_path: Path, cap: str, actor: str | None
) -> None:
    state = _state(engine, tmp_path, **{cap: 1})
    assert state.repository is not None
    state.repository.register_worker("web", ["web"])
    ios = _submit(state, "ios", actor=actor)
    web = _submit(state, "web", actor=actor)
    assert (_status(state, ios.id), _status(state, web.id)) == ("queued", "queued")
    assert _lease(state, "web") == web.id
    assert ops.worker_lease(state, "mac", ["ios"], relay_secrets=False)[1] == 204
    assert _status(state, ios.id) == "queued"


def test_a_failed_sweep_does_not_end_the_reaper(
    engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _state(engine, tmp_path)
    stop = threading.Event()
    swept: list[int] = []

    def flaky(_state: srv.ServeState) -> None:
        swept.append(1)
        if len(swept) == 1:
            raise RuntimeError("store blip")
        stop.set()

    monkeypatch.setattr(lease_reaper, "sweep", flaky)
    thread = lease_reaper.start_lease_reaper(state, stop=stop, interval=0.01)
    assert thread is not None
    thread.join(timeout=5)
    assert len(swept) == 2
