"""Tests for the Redis-backed LogBus (BE-0015 server phase).

`RedisLogBus` is the server implementation of the `LogBus` seam: it must preserve the same
contract as `InMemoryLogBus` (a late subscriber replays the whole log; the stream ends once the
job is closed; channels are isolated per job) but back it by Redis so any control-plane replica
can stream any worker's job log. The redis client is injected, so a small in-memory fake drives
the contract here — no real Redis on the gate.
"""

from __future__ import annotations

import threading

from bajutsu.serve.server.logbus import _DEFAULT_TTL, RedisLogBus


class FakeRedis:
    """The slice of a Redis client RedisLogBus uses, in memory. Returns bytes, like redis-py."""

    def __init__(self) -> None:
        self._lists: dict[str, list[str]] = {}
        self._kv: dict[str, str] = {}
        self.ttls: dict[str, int] = {}  # records expire() calls so tests can assert key lifetimes
        self.rpush_calls = 0  # round trips, so a batch can be asserted to be one push

    def rpush(self, key: str, *values: str) -> int:
        self.rpush_calls += 1
        self._lists.setdefault(key, []).extend(values)
        return len(self._lists[key])

    def lrange(self, key: str, start: int, end: int) -> list[object]:
        items = self._lists.get(key, [])
        stop = len(items) if end == -1 else end + 1
        return [s.encode() for s in items[start:stop]]

    def set(self, key: str, value: str) -> None:
        self._kv[key] = value

    def get(self, key: str) -> bytes | None:
        v = self._kv.get(key)
        return v.encode() if v is not None else None

    def expire(self, key: str, seconds: int) -> None:
        # Mirror real Redis: EXPIRE on a missing key is a no-op (so a test must create the key first).
        if key in self._lists or key in self._kv:
            self.ttls[key] = seconds


def test_close_expires_both_keys_with_the_default_ttl() -> None:
    # Without a TTL, every finished job's lines + done flag would live in Redis forever (a memory
    # leak across runs). close() must bound both keys' lifetime so they self-clean after the job —
    # at the module default when none is injected (so a regression in the default wiring is caught).
    redis = FakeRedis()
    bus = RedisLogBus(redis)  # no ttl override -> exercises the default
    bus.publish("j1", "line A")
    bus.close("j1", '{"status": "done"}')
    assert redis.ttls["bajutsu:log:j1"] == _DEFAULT_TTL
    assert redis.ttls["bajutsu:logdone:j1"] == _DEFAULT_TTL


def test_close_honours_a_custom_ttl() -> None:
    redis = FakeRedis()
    bus = RedisLogBus(redis, ttl=60)
    bus.publish("k", "line")  # create the backlog list so expiring it isn't a real-Redis no-op
    bus.close("k")
    assert redis.ttls["bajutsu:log:k"] == 60
    assert redis.ttls["bajutsu:logdone:k"] == 60


def test_replays_backlog_then_ends_on_close() -> None:
    bus = RedisLogBus(FakeRedis())
    bus.publish("j1", "line A")
    bus.publish("j1", "line B")
    bus.close("j1")
    # A late subscriber still replays everything buffered, then the stream ends.
    assert list(bus.stream("j1")) == ["line A", "line B"]


def test_streams_live_lines() -> None:
    bus = RedisLogBus(FakeRedis(), poll_interval=0.01)
    got: list[str | None] = []

    def consume() -> None:
        got.extend(bus.stream("j2"))

    t = threading.Thread(target=consume, daemon=True)
    t.start()
    bus.publish("j2", "first")
    bus.publish("j2", "second")
    bus.close("j2")
    t.join(timeout=2)
    assert not t.is_alive(), "stream did not end after close()"
    assert got == ["first", "second"]


def test_channels_are_isolated_by_job_id() -> None:
    bus = RedisLogBus(FakeRedis())
    bus.publish("a", "for a")
    bus.close("a")
    bus.publish("b", "for b")
    bus.close("b")
    assert list(bus.stream("a")) == ["for a"]
    assert list(bus.stream("b")) == ["for b"]


def test_close_records_final_status_and_stream_still_ends() -> None:
    # The terminal status rides the existing done key (its presence still ends the stream); `final`
    # returns the payload, or None when close carried none (the bare "1" sentinel).
    bus = RedisLogBus(FakeRedis())
    bus.publish("j", "line")
    bus.close("j", '{"status": "done", "ok": true}')
    assert list(bus.stream("j")) == ["line"]  # presence of the done key still ends the stream
    assert bus.final("j") == '{"status": "done", "ok": true}'
    plain = RedisLogBus(FakeRedis())
    plain.close("k")
    assert plain.final("k") is None  # closed without a payload


def test_stream_timeout_yields_heartbeat_then_line() -> None:
    import threading
    import time

    bus = RedisLogBus(FakeRedis(), poll_interval=0.01)
    got: list[str | None] = []

    def consume() -> None:
        got.extend(bus.stream("j", timeout=0.03))

    t = threading.Thread(target=consume, daemon=True)
    t.start()
    time.sleep(0.12)  # idle long enough for a heartbeat
    bus.publish("j", "x")
    bus.close("j")
    t.join(timeout=2)
    assert not t.is_alive()
    assert None in got  # idle heartbeat
    assert "x" in got


def test_stream_drains_tail_written_just_before_done() -> None:
    # Race: a producer rpushes the final line and sets the done flag between the consumer's empty
    # lrange and its done-check. The stream must re-drain on seeing done, not drop the tail.
    class _RaceRedis(FakeRedis):
        def __init__(self) -> None:
            super().__init__()
            self._armed = True

        def get(self, key: str) -> bytes | None:
            if self._armed and key.startswith("bajutsu:logdone:"):
                self._armed = False  # exactly once, simulating the write landing just before this
                jid = key[len("bajutsu:logdone:") :]
                self.rpush("bajutsu:log:" + jid, "tail line")
                self.set(key, "1")
            return super().get(key)

    got = list(RedisLogBus(_RaceRedis(), poll_interval=0.001).stream("j"))
    assert got == ["tail line"]  # the tail written at the done boundary is not lost


def test_a_batch_is_one_push_and_bounds_the_list_before_close() -> None:
    # BE-0449: a worker posts a batch at a time, and a job whose close never comes must not leave
    # its lines in Redis forever, so every write sets the list's lifetime too.
    r = FakeRedis()
    bus = RedisLogBus(r, poll_interval=0.001, ttl=60)
    bus.publish_many("j1", ["a\n", "b\n", "c\n"])
    assert r.rpush_calls == 1
    assert r.ttls == {"bajutsu:log:j1": 60}
    bus.publish_many("j1", [])  # nothing to write: no round trip
    assert r.rpush_calls == 1
    bus.publish("j1", "d\n")
    bus.close("j1")
    assert list(bus.stream("j1")) == ["a\n", "b\n", "c\n", "d\n"]


def test_discard_is_a_no_op_because_keys_expire() -> None:
    bus = RedisLogBus(FakeRedis())
    bus.publish("j1", "line A")
    bus.close("j1")
    bus.discard("j1")
    assert list(bus.stream("j1")) == ["line A"]
