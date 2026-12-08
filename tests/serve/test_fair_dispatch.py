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
from bajutsu.serve.operations.dispatch import _register_and_dispatch
from bajutsu.serve.operations.metrics import render_metrics
from bajutsu.serve.operations.reads import cancel_job, job_view
from bajutsu.serve.operations.worker import worker_lease
from bajutsu.serve.orgs import OrgConfig, org_weights, parse_orgs
from bajutsu.serve.server.db import SqlRepository
from bajutsu.serve.server.db_executor import DbQueueExecutor
from bajutsu.serve.server.models import Base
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


def test_a_blocked_actor_holds_its_orgs_queue_in_order() -> None:
    pool = _Pool(per_user=1)
    assert len(pool.submit(actor="alice")) == 1
    assert pool.submit(actor="alice") == []
    # bob's job is in the same (default) org, behind alice's held one, which keeps its place.
    assert pool.submit(actor="bob") == []
    assert pool.reg.pending_by_org() == {"default": 2}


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
    from bajutsu.serve import _launch_org_weights

    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text("targets: {}\norgs:\n  acme:\n    weight: 2\n")
    assert _launch_org_weights(cfg) == {"acme": 2}
    assert _launch_org_weights(None) == {}
