"""A hosted server holds capped jobs in the jobs table and applies the caps at lease time (BE-0521).

Two `ServeState`s over one database, as two replicas behind a load balancer.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine

from bajutsu import serve as srv
from bajutsu.serve import operations as ops
from bajutsu.serve.operations import dispatch
from bajutsu.serve.operations._common import HELD_NOTICE, NO_WORKER_NOTICE, no_worker_notice
from bajutsu.serve.server.db import ConcurrencyCaps, QueuedJob, Slots, SqlRepository
from bajutsu.serve.server.db_executor import DbQueueExecutor
from bajutsu.serve.server.models import Base
from bajutsu.serve.server.queue_logbus import QueueLogBus, live_log_bus
from bajutsu.serve.state import HoldQueueFull

_CMD = ["python", "-m", "bajutsu", "run"]


@pytest.fixture
def engine(serve_engine: Callable[..., Engine]) -> Engine:
    built = serve_engine()
    Base.metadata.create_all(built)
    return built


def _replica(engine: Engine, tmp_path: Path, **caps: Any) -> srv.ServeState:
    repo = SqlRepository(engine)
    return srv.ServeState(
        runs_dir=tmp_path / "runs",
        repository=repo,
        hosted=True,
        executor=DbQueueExecutor(repo),
        logbus=QueueLogBus(repo, live_log_bus(None), poll_interval=0.01),
        **{"max_concurrent": 0, **caps},
    )


def _submit(state: srv.ServeState, org: str = "acme", actor: str | None = None) -> str:
    job = srv.Job(cmd=list(_CMD), org=org, actor=actor)
    return dispatch._register_and_dispatch(state, job).id


def _lease(state: srv.ServeState) -> str | None:
    payload, status = ops.worker_lease(state, "w1", [], relay_secrets=False)
    return str(payload["job_id"]) if status == 200 else None


def _finish(state: srv.ServeState, job_id: str) -> None:
    assert state.repository is not None
    state.repository.complete_job(job_id, {"status": "done"}, worker_id="w1")


def test_a_cap_holds_for_the_deployment_not_each_replica(engine: Engine, tmp_path: Path) -> None:
    a, b = (_replica(engine, tmp_path, max_concurrent_per_org=1) for _ in range(2))
    first, second = _submit(a), _submit(b)

    assert _lease(a) == first
    assert _lease(b) is None  # the other replica sees the slot taken
    _finish(a, first)
    assert _lease(b) == second


def test_a_held_job_is_seen_cancelled_and_kept_by_any_replica(
    engine: Engine, tmp_path: Path
) -> None:
    a, b = (_replica(engine, tmp_path, max_concurrent=1) for _ in range(2))
    a.repository.register_worker("w1", [])  # type: ignore[union-attr]
    running, held = _submit(a), _submit(a)

    view = ops.job_view(b, held)[0]
    assert (view["status"], view["notice"]) == ("queued", HELD_NOTICE)
    assert ops.job_view(b, running)[0]["status"] == "running"
    restarted = _replica(engine, tmp_path, max_concurrent=1)
    assert ops.job_view(restarted, held)[0]["notice"] == HELD_NOTICE

    assert ops.cancel_job(b, held)[0]["cancelled"] is True
    assert ops.job_view(a, held)[0]["cancelled"] is True
    assert _lease(a) == running and _lease(a) is None


def test_an_org_at_its_held_bound_is_refused_on_any_replica(engine: Engine, tmp_path: Path) -> None:
    a, b = (_replica(engine, tmp_path, max_concurrent=1, max_pending_per_org=1) for _ in range(2))
    a.repository.register_worker("w1", [])  # type: ignore[union-attr]
    _submit(a)
    _submit(a)  # held

    with pytest.raises(HoldQueueFull):
        _submit(b)
    _submit(b, org="globex")  # another org's queue is its own


def test_a_full_deployment_cap_goes_to_the_org_running_least_for_its_weight(
    engine: Engine, tmp_path: Path
) -> None:
    state = _replica(engine, tmp_path, max_concurrent=4, org_weights={"big": 3})
    for org in ("big", "small"):
        for _ in range(4):
            _submit(state, org=org)

    leased = [_lease(state) for _ in range(4)]

    assert state.repository is not None
    rows = [state.repository.get_job(job_id) for job_id in leased if job_id]
    orgs = [row["org_id"] for row in rows if row is not None]
    assert sorted(orgs) == ["big", "big", "big", "small"]


def test_a_user_at_their_cap_lets_a_colleague_go_first(engine: Engine, tmp_path: Path) -> None:
    state = _replica(engine, tmp_path, max_concurrent_per_user=1)
    alice, _, bob = (
        _submit(state, actor="alice"),
        _submit(state, actor="alice"),
        _submit(state, actor="bob"),
    )

    assert [_lease(state), _lease(state), _lease(state)] == [alice, bob, None]


def test_a_job_no_live_worker_serves_takes_no_slot(engine: Engine, tmp_path: Path) -> None:
    state = _replica(engine, tmp_path, max_concurrent=1)
    assert state.repository is not None
    state.repository.register_worker("w1", [])
    stuck = srv.Job(cmd=list(_CMD), org="acme", capabilities=["platform:nowhere"])
    dispatch._register_and_dispatch(state, stuck)

    assert ops.job_view(state, _submit(state))[0]["status"] == "running"


@pytest.mark.parametrize("inherited", [False, True])
def test_the_held_bound_judges_the_capabilities_a_job_is_queued_with(
    engine: Engine, tmp_path: Path, inherited: bool
) -> None:
    # A job naming files on the server's machine is routed there, so another host's worker is none.
    state = _replica(engine, tmp_path, max_concurrent=4, max_pending_per_org=1, cwd=tmp_path)
    repo = state.repository
    assert isinstance(repo, SqlRepository)
    state.executor = DbQueueExecutor(repo, machine_id="server")
    repo.register_worker("elsewhere", [])

    def submit() -> None:
        job = srv.Job(cmd=list(_CMD), org="acme", cwd=None if inherited else tmp_path)
        dispatch._register_and_dispatch(state, job)

    submit()
    with pytest.raises(HoldQueueFull):
        submit()


def test_a_job_no_worker_serves_is_not_held_by_a_full_cap(engine: Engine, tmp_path: Path) -> None:
    # A freed slot would not start it, so it must say that a worker is missing.
    state = _replica(engine, tmp_path, max_concurrent=1)
    repo = state.repository
    assert isinstance(repo, SqlRepository)
    repo.register_worker("w1", [])
    running = _submit(state)
    assert _lease(state) == running
    stuck = srv.Job(cmd=list(_CMD), org="acme", capabilities=["platform:nowhere"])
    dispatch._register_and_dispatch(state, stuck)

    assert repo.held_by_caps(stuck.id, state.concurrency_caps) is False
    assert no_worker_notice(state, state.find_job(stuck.id)) == NO_WORKER_NOTICE  # type: ignore[arg-type]


def test_every_replica_reports_the_same_queue_gauges(engine: Engine, tmp_path: Path) -> None:
    a, b = (_replica(engine, tmp_path, max_concurrent=1) for _ in range(2))
    a.repository.register_worker("w1", [])  # type: ignore[union-attr]
    _submit(a)
    _submit(a)

    for state in (a, b):
        text = ops.render_metrics(state)[0]
        assert 'bajutsu_in_flight_jobs{org="acme"} 1' in text
        assert 'bajutsu_held_jobs{org="acme"} 1' in text


@pytest.mark.parametrize(
    ("caps", "org", "actor", "blocked"),
    [
        (ConcurrencyCaps(), "acme", "alice", False),
        (ConcurrencyCaps(total=2), "globex", None, True),
        (ConcurrencyCaps(per_org=1), "acme", None, True),
        (ConcurrencyCaps(per_org=1), "umbrella", None, False),
        (ConcurrencyCaps(per_user=1), "acme", "alice", True),
        (ConcurrencyCaps(per_user=1), "acme", None, False),
    ],
)
def test_which_cap_blocks_one_more_job(
    caps: ConcurrencyCaps, org: str, actor: str | None, blocked: bool
) -> None:
    slots = Slots.of([("acme", "alice"), ("globex", "bob")])

    assert slots.blocks(caps, org, actor) is blocked


@pytest.mark.parametrize("capabilities", [[], ["platform:nowhere"]])
def test_the_held_bound_covers_jobs_no_worker_takes(
    engine: Engine, tmp_path: Path, capabilities: list[str]
) -> None:
    # With no worker, or none that serves them, jobs would otherwise pile up without limit.
    state = _replica(engine, tmp_path, max_concurrent=4, max_pending_per_org=5)
    if capabilities:
        state.repository.register_worker("w1", [])  # type: ignore[union-attr]

    def submit() -> None:
        job = srv.Job(cmd=list(_CMD), org="acme", capabilities=list(capabilities))
        dispatch._register_and_dispatch(state, job)

    for _ in range(5):
        submit()
    with pytest.raises(HoldQueueFull):
        submit()


def test_only_a_queued_plain_job_under_a_cap_reads_the_queue(
    engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    capped, uncapped = _replica(engine, tmp_path, max_concurrent=1), _replica(engine, tmp_path)
    repo = capped.repository
    assert isinstance(repo, SqlRepository)
    repo.register_worker("w1", [])
    running, waiting = _submit(capped), _submit(capped)
    assert _lease(capped) == running
    assert repo.held_by_caps(waiting, capped.concurrency_caps) is True
    group = [QueuedJob(id="900", spec={}, capabilities=[])]
    repo.register_job_group("g", org_id="acme", key="g", digest="d", compat_key="c", jobs=group)

    def refuse(*_args: Any) -> None:
        raise AssertionError("scanned the queue")

    monkeypatch.setattr(SqlRepository, "quota_snapshot", refuse)

    assert repo.held_by_caps(running, capped.concurrency_caps) is False
    assert repo.held_by_caps("900", capped.concurrency_caps) is False
    assert repo.held_by_caps(waiting, uncapped.concurrency_caps) is False
    assert repo.held_by_caps("404", capped.concurrency_caps) is False


def test_a_job_the_queue_refuses_fails_and_raises(
    engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _replica(engine, tmp_path, max_concurrent=1)

    def refuse(*_args: Any, **_kw: Any) -> None:
        raise OSError("database is down")

    monkeypatch.setattr(SqlRepository, "enqueue_job", refuse)

    with pytest.raises(RuntimeError, match="could not dispatch"):
        _submit(state)


def test_an_executor_that_routes_nothing_gets_the_job_as_it_is(
    engine: Engine, tmp_path: Path
) -> None:
    state = _replica(engine, tmp_path, max_concurrent=1)
    taken: list[str] = []

    class _Recorder:
        def dispatch(self, state: srv.ServeState, job: srv.Job) -> None:
            taken.append(job.id)

    state.executor = _Recorder()
    job = srv.Job(cmd=list(_CMD), org="acme")
    dispatch._register_and_dispatch(state, job)

    assert taken == [job.id]
