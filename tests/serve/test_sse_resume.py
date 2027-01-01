"""A reconnecting log stream resumes where it left off, and an open one holds no thread."""

from __future__ import annotations

import asyncio
import concurrent.futures
import re
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from _shared import _serve
from fastapi.testclient import TestClient

from bajutsu import serve as srv
from bajutsu.common.handoff import REQUEST_LINE_PREFIX
from bajutsu.serve import operations as ops
from bajutsu.serve.logbus import InMemoryLogBus, Pause, Sleep, blocking, drive
from bajutsu.serve.server.app import make_app


def _state(tmp_path: Path, *lines: str, closed: bool = True) -> srv.ServeState:
    state = srv.ServeState(scenarios_dir=tmp_path, runs_dir=tmp_path, cwd=tmp_path)
    state.jobs["j"] = srv.Job(id="j", cmd=[])
    for line in lines:
        state.logbus.publish("j", line)
    if closed:
        state.logbus.close("j")
    return state


def _frames(state: srv.ServeState, last: str | None = None) -> list[str]:
    frames = ops.job_sse(state, "j", keepalive=0.01, last_event_id=last)
    assert frames is not None
    return list(frames)


def _data(frames: list[str], event: str = "log") -> list[str]:
    return [m for f in frames for m in re.findall(rf"^event: {event}\ndata: (.*)$", f, re.M)]


def _ids(frames: list[str]) -> list[str]:
    return [m for f in frames for m in re.findall(r"^id: (\S+)$", f, re.M)]


def test_a_reconnect_gets_only_the_lines_after_its_last_event_id(tmp_path: Path) -> None:
    state = _state(tmp_path, "one", "two", "three")
    ids = _ids(_frames(state))
    assert len(set(ids)) == 3
    resumed = _frames(state, ids[1])
    assert _data(resumed) == ["three"]
    assert not any(f.startswith("event: reset") for f in resumed)
    assert _data(_frames(state, ids[2])) == []


def test_line_endings_do_not_defeat_a_resume(tmp_path: Path) -> None:
    # The live lines come bare and `console.log`'s keep their newline.
    first = _ids(_frames(_state(tmp_path, "one", "two")))
    assert _data(_frames(_state(tmp_path, "one\n", "two\n", "three\n"), first[1])) == ["three"]


def test_a_log_with_other_content_is_sent_again_after_a_reset(tmp_path: Path) -> None:
    seen = _ids(_frames(_state(tmp_path, "one", "two")))[-1]
    resumed = _frames(_state(tmp_path, "one", "other", "three"), seen)
    assert resumed[0] == "event: reset\ndata: \n\n"
    assert _data(resumed) == ["one", "other", "three"]


def test_a_shorter_log_is_sent_again_after_a_reset(tmp_path: Path) -> None:
    seen = _ids(_frames(_state(tmp_path, "one", "two")))[-1]
    resumed = _frames(_state(tmp_path, "only"), seen)
    assert resumed[0].startswith("event: reset") and _data(resumed) == ["only"]


def test_an_idle_stream_shorter_than_the_page_does_not_wait_for_the_job(tmp_path: Path) -> None:
    seen = _ids(_frames(_state(tmp_path, "one", "two")))[-1]
    frames = ops.job_sse(
        _state(tmp_path, "new", closed=False), "j", keepalive=0.01, last_event_id=seen
    )
    assert frames is not None
    assert next(frames).startswith("event: reset")
    assert "data: new" in next(frames)
    assert next(frames) == ":keepalive\n\n"
    frames.close()


def test_an_empty_log_leaves_the_page_alone(tmp_path: Path) -> None:
    resumed = _frames(_state(tmp_path), "4-0000abcd")
    assert [f.split("\n")[0] for f in resumed] == ["event: done"]


def test_a_malformed_last_event_id_replays_from_the_start(tmp_path: Path) -> None:
    state = _state(tmp_path, "one")
    for bad in ("", "x", "1", "-1-0", "0-0", "1-zz"):
        assert _data(_frames(state, bad)) == ["one"]


def test_parked_streams_hold_no_thread() -> None:
    # One pool thread, a hundred open streams: other work still gets the thread, and every stream
    # still receives the line published afterwards.
    async def main() -> None:
        bus = InMemoryLogBus()
        loop = asyncio.get_running_loop()
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:

            async def offload(fn: Callable[[], Any]) -> Any:
                return await loop.run_in_executor(pool, fn)

            async def read() -> list[str | None]:
                return [x async for batch in drive(bus.steps("j"), offload) for x in batch]

            readers = [asyncio.create_task(read()) for _ in range(100)]

            async def registered() -> None:
                while len(bus._chan("j").wakers) < 100:
                    await asyncio.sleep(0.01)

            await asyncio.wait_for(registered(), 5)
            assert await asyncio.wait_for(offload(lambda: "api"), 1) == "api"
            bus.publish("j", "line")
            bus.close("j")
            assert await asyncio.wait_for(asyncio.gather(*readers), 5) == [["line"]] * 100
            assert not bus._chan("j").wakers

    asyncio.run(main())


def test_drive_splits_a_long_backlog_and_waits_out_a_timed_pause() -> None:
    async def main() -> None:
        async def offload(fn: Callable[[], Any]) -> Any:
            return fn()

        def steps() -> Iterator[int | Pause]:
            yield from range(1200)
            yield Sleep(0.001)
            yield 1200

        batches = [b async for b in drive(steps(), offload)]
        assert [len(b) for b in batches] == [500, 500, 200, 1]

    asyncio.run(main())


def test_a_timed_wait_on_a_quiet_channel_ends_in_a_heartbeat() -> None:
    async def main() -> None:
        async def offload(fn: Callable[[], Any]) -> Any:
            return fn()

        batches = drive(InMemoryLogBus().steps("j", timeout=0.01), offload)
        assert await anext(batches) == [None]
        await batches.aclose()

    asyncio.run(main())


def test_closing_a_blocking_stream_closes_its_steps() -> None:
    closed: list[bool] = []

    def steps() -> Iterator[str | Pause]:
        try:
            yield Sleep(0)
            yield "a"
            yield "b"
        finally:
            closed.append(True)

    stream = blocking(steps())
    assert next(stream) == "a"
    stream.close()
    assert closed == [True]


def test_both_transports_resume_from_the_last_event_id_header(tmp_path: Path) -> None:
    state = _state(tmp_path, "one", "two")
    headers = {"Last-Event-ID": _ids(_frames(state))[0]}
    server, port = _serve(state)
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/jobs/j/events", headers=headers
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            stdlib = response.read().decode()
    finally:
        server.shutdown()
        server.server_close()
    client = TestClient(make_app(state), base_url="http://127.0.0.1")
    hosted = client.get("/api/jobs/j/events", headers=headers).text
    for body in (stdlib, hosted):
        assert _data([body]) == ["two"]
    assert client.get("/api/jobs/nope/events").status_code == 404


def test_a_line_published_before_the_wait_ends_it_at_once() -> None:
    bus = InMemoryLogBus()
    steps = bus.steps("j")
    pause = next(steps)
    assert pause is not None and not isinstance(pause, str)
    bus.publish("j", "line")
    asyncio.run(asyncio.wait_for(pause.wait(), 1))
    assert next(steps) == "line"


def test_a_resume_counts_an_answered_handoff_request_without_sending_it(tmp_path: Path) -> None:
    answered = REQUEST_LINE_PREFIX + "{}"
    seen = _ids(_frames(_state(tmp_path, "one", answered, "two")))
    resumed = _frames(_state(tmp_path, "one", answered, "two", "three"), seen[-1])
    assert _data(resumed) == ["three"]
    assert _data(resumed, "human-request") == []


def test_a_long_withheld_run_still_hands_the_server_a_turn(tmp_path: Path) -> None:
    # A position past the log's end never confirms, so every frame stays withheld while the job runs.
    state = _state(tmp_path, *[str(n) for n in range(1200)], closed=False)
    steps = ops.job_sse_steps(state, "j", keepalive=60, last_event_id="5000-00000000")
    assert steps is not None

    async def main() -> list[str]:
        async def offload(fn: Callable[[], Any]) -> Any:
            return fn()

        batches = drive(steps, offload)
        first = await asyncio.wait_for(anext(batches), 5)
        await batches.aclose()
        return first

    assert asyncio.run(main()) == []
