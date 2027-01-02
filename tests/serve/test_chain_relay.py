"""BE-0581 unit 3: a worker lifts a supervised run's step hashes out of its output and posts them."""

from __future__ import annotations

import sys
from itertools import islice
from typing import Any

from bajutsu.common.run_identity.step_chain import CHAIN_LINE_PREFIX, REPORT_ENV
from bajutsu.serve import jobs
from bajutsu.serve.cli.worker_log import _TeeLogBus
from bajutsu.serve.cli.worker_relay import ChainRelay
from bajutsu.serve.logbus import InMemoryLogBus
from bajutsu.serve.state import Job

HASH = "b" * 64
_RUN = [sys.executable, "-m", "bajutsu", "run", "--scenario", "s.yaml"]


def _line(key: str = "/00-a", i: int = 0) -> str:
    return f'{CHAIN_LINE_PREFIX}{{"key":"{key}","i":{i},"h":"{HASH}"}}'


class _Post:
    def __init__(self, code: int | None = 200) -> None:
        self.code = code
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def __call__(self, path: str, body: dict[str, Any]) -> tuple[int | None, Any]:
        self.calls.append((path, body))
        return self.code, None


def test_the_relay_posts_queued_records_in_order() -> None:
    post = _Post()
    relay = ChainRelay(post)
    relay.offer(_line(i=0))
    relay.offer(_line(i=1))
    relay.offer("ordinary output")
    relay.offer(CHAIN_LINE_PREFIX + "{not json")
    relay.flush()
    assert post.calls == [
        (
            "/api/worker/chain",
            {"records": [{"key": "/00-a", "i": 0, "h": HASH}, {"key": "/00-a", "i": 1, "h": HASH}]},
        )
    ]


def test_the_relay_posts_nothing_when_nothing_was_reported() -> None:
    post = _Post()
    ChainRelay(post).flush()
    assert post.calls == []


def test_the_relay_stops_for_good_on_a_lost_lease() -> None:
    post = _Post(409)
    relay = ChainRelay(post)
    relay.offer(_line())
    relay.flush()
    relay.offer(_line(i=1))
    relay.flush()
    assert len(post.calls) == 1


def test_a_failed_post_drops_the_batch_and_the_relay_goes_on() -> None:
    post = _Post(None)
    relay = ChainRelay(post)
    relay.offer(_line())
    relay.flush()
    post.code = 200
    relay.offer(_line(i=1))
    relay.flush()
    assert [c[1]["records"][0]["i"] for c in post.calls] == [0, 1]


def test_the_log_bus_keeps_a_chain_line_out_of_the_log_and_the_live_stream() -> None:
    live: list[str] = []
    bus = _TeeLogBus(live.append)
    got: list[str] = []
    bus.on_chain = got.append
    bus.publish("j", "before")
    bus.publish("j", _line())
    bus.publish_many("j", [_line(i=1), "after"])
    assert got == [_line(), _line(i=1)]
    assert live == ["before", "after"]
    assert list(islice(bus.stream("j", timeout=0.01), 3)) == ["before", "after", None]


def test_a_chain_line_without_a_relay_is_dropped() -> None:
    bus = _TeeLogBus(lambda _line: None)
    bus.publish("j", _line())
    assert list(islice(bus.stream("j", timeout=0.01), 1)) == [None]


def test_a_supervised_run_asks_its_child_to_report() -> None:
    assert jobs._spawn_env(Job(id="j", cmd=["x"], report_chain=True))[REPORT_ENV] == "1"


def test_an_unsupervised_run_does_not(monkeypatch: Any) -> None:
    monkeypatch.delenv(REPORT_ENV, raising=False)
    assert REPORT_ENV not in jobs._spawn_env(Job(id="j", cmd=["x"]))


def test_a_printed_chain_line_reaches_the_bus_only_for_a_supervised_run() -> None:
    sent: list[str] = []
    bus = InMemoryLogBus()
    bus.publish = lambda job_id, line: sent.append(line)  # type: ignore[method-assign]
    supervised = Job(id="j", cmd=_RUN, report_chain=True, bus=bus)
    plain = Job(id="k", cmd=_RUN, bus=bus)
    jobs._take_line(supervised, _line(), produces_run=True)
    jobs._take_line(plain, _line(), produces_run=True)
    assert sent == [_line()]
    assert supervised.lines == [] and plain.lines == []


def test_the_relay_flushes_on_its_own_thread_and_once_more_at_the_end() -> None:
    post = _Post()
    relay = ChainRelay(post)
    relay.start(0.01)
    relay.offer(_line(i=0))
    relay.stop(final=True)
    relay.offer(_line(i=1))  # after stop, only a final flush could carry it
    assert [r["i"] for c in post.calls for r in c[1]["records"]] == [0]


def test_a_batch_past_the_post_size_goes_out_in_several_posts() -> None:
    post = _Post()
    relay = ChainRelay(post)
    for i in range(501):
        relay.offer(_line(i=i))
    relay.flush()
    assert [len(c[1]["records"]) for c in post.calls] == [500, 1]


def test_a_queue_past_its_cap_keeps_the_newest_records() -> None:
    from bajutsu.serve.cli import worker_relay

    post = _Post()
    relay = ChainRelay(post)
    original = worker_relay._CHAIN_MAX_PENDING
    worker_relay._CHAIN_MAX_PENDING = 3
    try:
        for i in range(5):
            relay.offer(_line(i=i))
    finally:
        worker_relay._CHAIN_MAX_PENDING = original
    relay.flush()
    assert [r["i"] for r in post.calls[0][1]["records"]] == [2, 3, 4]


def test_a_missing_route_stops_the_relay() -> None:
    post = _Post(404)
    relay = ChainRelay(post)
    relay.offer(_line())
    relay.flush()
    relay.offer(_line(i=1))
    relay.flush()
    assert len(post.calls) == 1


def test_stopping_a_relay_that_never_started_still_flushes() -> None:
    post = _Post()
    relay = ChainRelay(post)
    relay.offer(_line())
    relay.stop(final=True)
    assert len(post.calls) == 1


def test_a_lost_lease_between_two_batches_drops_the_second() -> None:
    post = _Post(409)
    relay = ChainRelay(post)
    for i in range(501):
        relay.offer(_line(i=i))
    relay.flush()
    assert len(post.calls) == 1
