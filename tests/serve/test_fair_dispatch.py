"""Tests for weighted-fair cross-org dispatch (BE-0170).

A job over a concurrency cap is held in its org's queue rather than refused, and each freed slot goes
to the next org by weighted round-robin. The four invariants the item pins run against the registry
and `ServeState` alone, with no Simulator: fair alternation, no org over its cap, single-tenant FIFO,
and admission in proportion to weight.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import Engine

from bajutsu import serve as srv
from bajutsu.serve import operations as ops
from bajutsu.serve.logbus import InMemoryLogBus
from bajutsu.serve.operations.dispatch import _register_and_dispatch, _register_or_refuse
from bajutsu.serve.operations.metrics import render_metrics
from bajutsu.serve.operations.reads import cancel_job, job_view
from bajutsu.serve.operations.worker import worker_lease
from bajutsu.serve.orgs import OrgConfig, org_weights, parse_orgs
from bajutsu.serve.server.db import SqlRepository
from bajutsu.serve.server.db_executor import DbQueueExecutor
from bajutsu.serve.server.models import Base
from bajutsu.serve.state import HoldQueueFull
from bajutsu.serve.state.job_registry import JobRegistry


@dataclass
class _Pool:
    """A registry with its caps and weights fixed, as `ServeState` holds them for it."""

    total: int = 0
    per_user: int = 0
    per_org: int = 0
    weights: dict[str, int] = field(default_factory=dict)
    reg: JobRegistry = field(default_factory=lambda: JobRegistry(logbus=InMemoryLogBus()))

    def submit(self, org: str = "default", actor: str | None = None) -> list[srv.Job]:
        job = srv.Job(cmd=[], org=org, actor=actor)
        return self.reg.submit(job, **self._caps(), weights=self.weights)

    def drain(self) -> list[srv.Job]:
        return self.reg.drain(**self._caps(), weights=self.weights)

    def serve_one_at_a_time(self, running: list[srv.Job], rounds: int) -> list[srv.Job]:
        """Finish what runs and drain, *rounds* times, collecting every admission in order."""
        order = list(running)
        for _ in range(rounds):
            _finish(*running)
            running = self.drain()
            order.extend(running)
        return order

    def _caps(self) -> dict[str, int]:
        return {
            "max_concurrent": self.total,
            "max_concurrent_per_user": self.per_user,
            "max_concurrent_per_org": self.per_org,
        }


def _finish(*jobs: srv.Job) -> None:
    for job in jobs:
        job.status = "done"


def test_contending_orgs_alternate() -> None:
    pool = _Pool(total=1)
    seed = pool.submit("seed")
    assert len(seed) == 1  # the one slot is taken
    for _ in range(3):
        assert pool.submit("acme") == []
    for _ in range(3):
        assert pool.submit("globex") == []
    order = pool.serve_one_at_a_time(seed, 6)
    assert [j.org for j in order[1:]] == ["acme", "globex"] * 3


def test_a_burst_does_not_hold_back_a_later_org() -> None:
    pool = _Pool(total=1)
    admitted = [j for _ in range(5) for j in pool.submit("acme")]
    pool.submit("globex")
    # globex arrived after acme's whole burst, yet takes the very next slot.
    order = pool.serve_one_at_a_time(admitted, 1)
    assert [j.org for j in order] == ["acme", "globex"]


def test_an_org_never_exceeds_its_cap() -> None:
    pool = _Pool(total=3, per_org=1)
    admitted = [j for _ in range(4) for j in pool.submit("acme")]
    admitted += pool.submit("globex")
    # The global cap leaves a slot free, but acme is at its own cap: it sits the round out.
    assert sorted(j.org for j in admitted) == ["acme", "globex"]
    assert pool.reg.pending_by_org() == {"acme": 3}
    acme = [j for j in admitted if j.org == "acme"]
    for _ in range(3):
        _finish(*acme)
        acme = pool.drain()
        assert [j.org for j in acme] == ["acme"]
        assert pool.reg.in_flight_by_org()["acme"] == 1
    assert pool.reg.pending_by_org() == {}


def test_a_user_at_their_cap_does_not_block_a_colleague() -> None:
    pool = _Pool(per_user=1)
    assert len(pool.submit(actor="alice")) == 1
    assert pool.submit(actor="alice") == []
    assert pool.submit(actor="alice") == []
    # bob shares alice's org, yet his job runs at once past her two held jobs.
    (bob,) = pool.submit(actor="bob")
    assert bob.actor == "bob" and pool.reg.pending_by_org() == {"default": 2}


def test_held_jobs_of_one_user_keep_their_submission_order() -> None:
    pool = _Pool(per_user=1)
    (first,) = pool.submit(actor="alice")
    second, third = srv.Job(cmd=[], actor="alice"), srv.Job(cmd=[], actor="alice")
    for job in (second, third):
        pool.reg.submit(job, **pool._caps(), weights=pool.weights)
    _finish(first)
    assert pool.drain() == [second]
    _finish(second)
    assert pool.drain() == [third]


@pytest.mark.parametrize("total", [0, 1])
def test_a_single_tenant_stays_fifo(total: int) -> None:
    pool = _Pool(total=total)
    admitted = [j for _ in range(5) for j in pool.submit()]
    order = pool.serve_one_at_a_time(admitted, 5)
    assert [j.id for j in order] == ["1", "2", "3", "4", "5"]


def test_without_caps_every_job_is_admitted_at_once() -> None:
    pool = _Pool()
    for org in ["acme", "globex", "acme"]:
        (job,) = pool.submit(org)
        assert job.org == org and job.status == "running"


def test_weights_set_each_orgs_share() -> None:
    pool = _Pool(total=1, weights={"acme": 3})
    seed = pool.submit("seed")
    for _ in range(12):
        pool.submit("acme")
        pool.submit("globex")
    order = [j.org for j in pool.serve_one_at_a_time(seed, 8)[1:]]
    # Three to one in every four turns, interleaved rather than in a burst.
    assert order == ["acme", "globex", "acme", "acme"] * 2


def test_withdraw_takes_a_held_job_out_of_the_queue() -> None:
    pool = _Pool(total=1)
    running = pool.submit()
    held = srv.Job(cmd=[])
    pool.reg.submit(held, max_concurrent=1)
    assert pool.reg.withdraw(held)
    assert pool.reg.pending_by_org() == {}
    _finish(*running)
    assert pool.drain() == []
    assert not pool.reg.withdraw(running[0])  # an admitted job is not the queue's to give back


# --- the control plane around the registry ------------------------------------------------------


class _Recording:
    def __init__(self) -> None:
        self.jobs: list[srv.Job] = []

    def dispatch(self, _state: srv.ServeState, job: srv.Job) -> None:
        self.jobs.append(job)


def _state(**kwargs: object) -> tuple[srv.ServeState, _Recording]:
    recorder = _Recording()
    state = srv.ServeState(runs_dir=Path("runs"), executor=recorder, **kwargs)  # type: ignore[arg-type]
    return state, recorder


def test_only_admitted_jobs_reach_the_executor() -> None:
    state, recorder = _state(max_concurrent=1)
    first = _register_and_dispatch(state, srv.Job(cmd=[], org="acme"))
    held = _register_and_dispatch(state, srv.Job(cmd=[], org="acme"))
    assert recorder.jobs == [first] and held.status == "queued"
    first.status = "done"
    ops.dispatch.dispatch_admitted(state)
    assert recorder.jobs == [first, held] and held.status == "running"


def test_a_held_job_says_why_it_waits() -> None:
    state, _ = _state(max_concurrent=1)
    _register_and_dispatch(state, srv.Job(cmd=[]))
    held = _register_and_dispatch(state, srv.Job(cmd=[]))
    view, status = job_view(state, held.id)
    assert status == 200 and view["status"] == "queued"
    assert "concurrency caps" in view["notice"]


def test_cancelling_a_held_job_ends_it_without_dispatch() -> None:
    state, recorder = _state(max_concurrent=1)
    first = _register_and_dispatch(state, srv.Job(cmd=[]))
    held = _register_and_dispatch(state, srv.Job(cmd=[]))
    assert cancel_job(state, held.id) == ({"cancelled": True}, 200)
    assert held.status == "done" and held.cancelled
    first.status = "done"
    ops.dispatch.dispatch_admitted(state)
    assert recorder.jobs == [first]


def test_metrics_count_held_jobs_by_org() -> None:
    state, _ = _state(max_concurrent=1)
    _register_and_dispatch(state, srv.Job(cmd=[], org="acme"))
    _register_and_dispatch(state, srv.Job(cmd=[], org="acme"))
    text, _ = render_metrics(state)
    assert 'bajutsu_held_jobs{org="acme"} 1' in text


def test_a_worker_lease_admits_the_job_a_finished_one_held_back(
    tmp_path: Path, serve_engine: Callable[..., Engine]
) -> None:
    """The control plane sees a slot free only in the jobs table, so the lease poll drains."""
    engine = serve_engine()
    Base.metadata.create_all(engine)
    repo = SqlRepository(engine)
    state = srv.ServeState(
        runs_dir=tmp_path / "runs",
        executor=DbQueueExecutor(repo),
        repository=repo,
        max_concurrent=1,
    )
    first = _register_and_dispatch(state, srv.Job(cmd=[], org="acme"))
    held = _register_and_dispatch(state, srv.Job(cmd=[], org="globex"))
    assert held.status == "queued" and repo.get_job(held.id) is None

    body, status = worker_lease(state, "w")
    assert status == 200 and body["job_id"] == first.id
    assert worker_lease(state, "w")[1] == 204  # still at the cap
    assert repo.fail_job(first.id, error="boom", worker_id="w")

    body, status = worker_lease(state, "w")
    assert status == 200 and body["job_id"] == held.id


# --- the weight's configuration --------------------------------------------------------------------


def test_org_weight_defaults_to_one_and_rejects_zero() -> None:
    assert OrgConfig().weight == 1
    with pytest.raises(ValidationError):
        OrgConfig(weight=0)


def test_org_weights_names_only_the_weighted_orgs() -> None:
    orgs = parse_orgs({"acme": {"weight": 3}, "globex": {}})
    assert org_weights(orgs) == {"acme": 3}


def test_the_launch_config_sets_the_weights(tmp_path: Path) -> None:
    from bajutsu.serve.bootstrap import _launch_org_weights

    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text("targets: {}\norgs:\n  acme:\n    weight: 2\n")
    assert _launch_org_weights(cfg) == {"acme": 2}
    assert _launch_org_weights(None) == {}


def test_a_held_jobs_event_stream_opens_with_the_held_notice_and_clears_it() -> None:
    state, _ = _state(max_concurrent=1)
    first = _register_and_dispatch(state, srv.Job(cmd=[]))
    held = _register_and_dispatch(state, srv.Job(cmd=[]))
    frames = ops.job_sse(state, held.id, keepalive=0.01)
    assert frames is not None
    opened = next(frames)
    assert opened.startswith("event: notice\n") and "concurrency caps" in opened
    first.status = "done"
    ops.dispatch.dispatch_admitted(state)  # the freed slot admits the held job
    cleared = next(f for f in frames if f.startswith("event: notice"))
    assert '"notice": null' in cleared
    frames.close()


def test_a_dispatch_that_raises_does_not_strand_the_rest_of_the_batch() -> None:
    class _Flaky:
        def __init__(self) -> None:
            self.jobs: list[srv.Job] = []

        def dispatch(self, _state: srv.ServeState, job: srv.Job) -> None:
            if job.org == "acme":
                raise RuntimeError("database is down")
            self.jobs.append(job)

    flaky = _Flaky()
    state = srv.ServeState(runs_dir=Path("runs"), executor=flaky, max_concurrent=1)
    running = _register_and_dispatch(state, srv.Job(cmd=[], org="seed"))
    broken = _register_and_dispatch(state, srv.Job(cmd=[], org="acme"))
    next_up = _register_and_dispatch(state, srv.Job(cmd=[], org="globex"))
    running.status = "done"
    ops.dispatch.dispatch_admitted(state)
    # The failed job ends and gives its slot up, so the next org's job is admitted in its place.
    assert broken.status == "done" and broken.exit_code != 0
    ops.dispatch.dispatch_admitted(state)
    assert next_up in flaky.jobs and next_up.status == "running"


def test_a_requests_own_failed_dispatch_still_raises_after_the_batch_went_out() -> None:
    class _Down:
        def __init__(self) -> None:
            self.jobs: list[srv.Job] = []

        def dispatch(self, _state: srv.ServeState, job: srv.Job) -> None:
            if job.org == "acme":
                raise RuntimeError("database is down")
            self.jobs.append(job)

    down = _Down()
    state = srv.ServeState(runs_dir=Path("runs"), executor=down, max_concurrent=2)
    seeds = [_register_and_dispatch(state, srv.Job(cmd=[], org="seed")) for _ in range(2)]
    next_up = _register_and_dispatch(state, srv.Job(cmd=[], org="globex"))
    assert next_up.status == "queued"
    _finish(*seeds)
    # Two slots free: acme's request admits globex's held job and its own, in one batch. Its own
    # dispatch fails, so the caller gets the error (a 500), yet globex's job still went out.
    with pytest.raises(RuntimeError, match="could not dispatch job"):
        _register_and_dispatch(state, srv.Job(cmd=[], org="acme"))
    assert down.jobs == [*seeds, next_up]


# --- the bound on held jobs -----------------------------------------------------------------------


def test_an_orgs_held_queue_is_bounded() -> None:
    pool = _Pool(total=1)
    seed = pool.submit("acme")
    held = [srv.Job(cmd=[], org="acme") for _ in range(2)]
    for job in held:
        pool.reg.submit(job, max_concurrent=1, max_pending_per_org=2)
    refused = srv.Job(cmd=[], org="acme")
    with pytest.raises(HoldQueueFull) as full:
        pool.reg.submit(refused, max_concurrent=1, max_pending_per_org=2)
    assert full.value.limit == 2 and full.value.org == "acme"
    # A refusal leaves no entry and no queue slot.
    assert refused.id == "" and pool.reg.pending_by_org() == {"acme": 2}
    assert [j.id for j in pool.reg.jobs.values()] == [seed[0].id, *(j.id for j in held)]


def test_one_orgs_full_queue_does_not_refuse_another_org() -> None:
    pool = _Pool(total=1)
    pool.submit("acme")
    pool.reg.submit(srv.Job(cmd=[], org="acme"), max_concurrent=1, max_pending_per_org=1)
    pool.reg.submit(srv.Job(cmd=[], org="globex"), max_concurrent=1, max_pending_per_org=1)
    assert pool.reg.pending_by_org() == {"acme": 1, "globex": 1}


def test_a_drain_makes_room_in_a_full_queue() -> None:
    pool = _Pool(total=1)
    (running,) = pool.submit("acme")
    pool.reg.submit(srv.Job(cmd=[], org="acme"), max_concurrent=1, max_pending_per_org=1)
    _finish(running)
    assert len(pool.drain()) == 1
    pool.reg.submit(srv.Job(cmd=[], org="acme"), max_concurrent=1, max_pending_per_org=1)


def test_the_bound_answers_429_and_logs_the_rejection() -> None:
    state, _ = _state(max_concurrent=1, max_pending_per_org=1)
    job, refusal = _register_or_refuse(state, srv.Job(cmd=[], org="acme"))
    assert refusal is None and job is not None and job.status == "running"
    job, refusal = _register_or_refuse(state, srv.Job(cmd=[], org="acme"))
    assert refusal is None and job is not None and job.status == "queued"
    job, refusal = _register_or_refuse(state, srv.Job(cmd=[], org="acme"))
    assert job is None and refusal is not None
    body, status = refusal
    assert status == 429 and "too many jobs waiting" in body["error"]


def test_the_bound_defaults_to_one_hundred_and_zero_lifts_it() -> None:
    from bajutsu.serve.bootstrap import _max_pending_from_env

    assert _max_pending_from_env(None) == 100 and _max_pending_from_env("") == 100
    assert _max_pending_from_env("5") == 5
    assert _max_pending_from_env("0") == 0
    with pytest.raises(ValueError, match="BAJUTSU_MAX_PENDING_PER_ORG"):
        _max_pending_from_env("-1")


def test_a_full_queue_does_not_refuse_a_job_the_caps_start_at_once() -> None:
    pool = _Pool(per_user=1)
    for _ in range(3):
        pool.reg.submit(
            srv.Job(cmd=[], org="acme", actor="alice"),
            max_concurrent_per_user=1,
            max_pending_per_org=2,
        )
    bob = srv.Job(cmd=[], org="acme", actor="bob")
    admitted = pool.reg.submit(bob, max_concurrent_per_user=1, max_pending_per_org=2)
    assert admitted == [bob] and bob.status == "running"
