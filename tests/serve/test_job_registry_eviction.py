"""A long-running server must not keep every job it ever ran resident (issue #3047)."""

from __future__ import annotations

import pytest

from bajutsu.serve.logbus import InMemoryLogBus
from bajutsu.serve.state.job import Job
from bajutsu.serve.state.job_registry import JobRegistry


def _registry(retention: int) -> JobRegistry:
    return JobRegistry(logbus=InMemoryLogBus(), finished_retention=retention)


def test_finished_jobs_are_evicted_beyond_retention_and_release_state() -> None:
    reg = _registry(2)
    first = reg.register(Job(cmd=["x"], lines=["out"], secret_env={"K": "v"}))
    first.status = "done"
    for _ in range(3):
        reg.register(Job(cmd=["x"])).status = "done"
    reg.register(Job(cmd=["x"]))
    assert first.id not in reg.jobs
    assert first.lines == [] and first.secret_env == {}
    assert len([j for j in reg.jobs.values() if j.status == "done"]) == 2


def test_eviction_discards_the_bus_channel() -> None:
    bus = InMemoryLogBus()
    reg = JobRegistry(logbus=bus, finished_retention=0)
    job = reg.register(Job(cmd=["x"]))
    bus.publish(job.id, "line")
    bus.close(job.id, '{"status": "done"}')
    job.status = "done"
    reg.register(Job(cmd=["x"]))
    assert bus.final(job.id) is None


def test_running_and_queued_jobs_are_never_evicted() -> None:
    reg = _registry(0)
    live = [reg.register(Job(cmd=["x"])) for _ in range(5)]
    held = reg.register(Job(cmd=["x"]))
    held.status = "queued"
    reg.register(Job(cmd=["x"])).status = "done"
    reg.register(Job(cmd=["x"]))
    assert all(j.id in reg.jobs for j in [*live, held])


def test_released_remote_job_counts_as_finished() -> None:
    reg = _registry(0)
    remote = reg.register(Job(cmd=["x"]))
    remote.released = True
    reg.register(Job(cmd=["x"]))
    assert remote.id not in reg.jobs


def test_finished_group_job_is_released_and_evicted() -> None:
    finished: set[str] = set()
    reg = JobRegistry(
        logbus=InMemoryLogBus(), finished_retention=0, finished_ids=lambda ids: finished & set(ids)
    )
    (job_id,) = reg.reserve_ids(1)
    group = reg.admit(Job(id=job_id, cmd=["x"], group_id="g"))
    reg.active_jobs()
    assert group.id in reg.jobs
    finished.add(group.id)
    reg.active_jobs()
    assert group.released
    reg.register(Job(cmd=["x"]))
    assert group.id not in reg.jobs


def test_admit_alone_releases_and_evicts_finished_group_jobs() -> None:
    finished: set[str] = set()
    reg = JobRegistry(
        logbus=InMemoryLogBus(), finished_retention=0, finished_ids=lambda ids: finished & set(ids)
    )
    first, second = reg.reserve_ids(2)
    old = reg.admit(Job(id=first, cmd=["x"], group_id="g"))
    finished.add(old.id)
    reg.admit(Job(id=second, cmd=["x"], group_id="g"))  # no drain, no metrics scrape
    assert old.id not in reg.jobs


def test_discard_ends_a_stream_already_waiting() -> None:
    import threading

    bus = InMemoryLogBus()
    bus.publish("j1", "line")
    seen: list[str | None] = []
    started = threading.Event()

    def read() -> None:
        for item in bus.stream("j1"):
            seen.append(item)
            started.set()

    t = threading.Thread(target=read, daemon=True)
    t.start()
    assert started.wait(5)
    bus.discard("j1")
    t.join(5)
    assert not t.is_alive()
    assert seen == ["line"]


def test_stream_after_discard_ends_instead_of_parking() -> None:
    bus = InMemoryLogBus()
    bus.publish("j1", "line")
    bus.discard("j1")
    assert list(bus.stream("j1")) == []
    assert bus.final("j1") is None


def test_discarded_stubs_are_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("bajutsu.serve.logbus.in_memory_log_bus._KEEP_DISCARDED", 2)
    bus = InMemoryLogBus()
    for i in range(4):
        bus.discard(f"j{i}")
    assert sorted(bus._chans) == ["j2", "j3"]


def test_discarding_twice_keeps_one_stub() -> None:
    bus = InMemoryLogBus()
    bus.discard("j1")
    bus.discard("j1")
    assert len(bus._discarded) == 1
