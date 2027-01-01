"""Tests for the `parallel` step: several `http` requests sent at the same time (BE-0522)."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Barrier, BrokenBarrierError, Event, Thread
from typing import Any

import pytest
from conftest import el

from bajutsu.analysis.audit import audit_scenario, referenced_ids
from bajutsu.analysis.coverage import step_requests
from bajutsu.codegen import playwright, uiautomator, xcuitest
from bajutsu.common.cancellation import RunCancelled, not_cancelled
from bajutsu.common.capability.capability_preflight import _walk_steps, unsupported
from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.orchestrator import ParallelExchange, RunResult, run_scenario
from bajutsu.common.orchestrator.actions.handlers import http as http_handler
from bajutsu.common.orchestrator.actions.handlers import http_open
from bajutsu.common.orchestrator.actions.handlers import parallel as parallel_handler
from bajutsu.common.orchestrator.actions.handlers.parallel import _do_parallel
from bajutsu.common.orchestrator.evidence_rules import requested_intervals
from bajutsu.common.orchestrator.loop import _step_runner as step_runner
from bajutsu.common.orchestrator.loop._functions import _do_clocked_step
from bajutsu.common.report.html import html_report
from bajutsu.common.report.load import _step
from bajutsu.common.report.richtext import _step_desc_parts
from bajutsu.common.report.rows import _step_run_row
from bajutsu.common.report.tree_store import TreeStore
from bajutsu.common.scenario import Component, Scenario, Step, expand_components
from bajutsu.common.scenario.models.scenario._functions import _iter_steps
from bajutsu.common.scenario.models.scenario._open_urls import _children
from bajutsu.common.scenario.step_walk import nested_steps
from bajutsu.record.loop import execute


def _http(**fields: object) -> dict[str, Any]:
    return {"http": {"url": "https://example.com/orders", **fields}}


def _parallel(*children: dict[str, Any], **fields: object) -> dict[str, Any]:
    return {"parallel": {"steps": list(children), **fields}}


# --- schema and load rules ---


def test_parallel_step_parses() -> None:
    step = Step.model_validate(
        _parallel(
            _http(saveStatus="first") | {"name": "one"},
            _http(saveStatus="second"),
            statusCounts={201: 1, 409: 1},
        )
    )
    assert step.parallel is not None
    assert [c.name for c in step.parallel.steps] == ["one", None]
    assert step.parallel.status_counts == {201: 1, 409: 1}


@pytest.mark.parametrize(
    ("children", "message"),
    [
        ([_http(), {"back": {}}], "child 2 must be an http step"),
        ([_http(), _http() | {"capture": ["screenshot"]}], "capture is not supported"),
        (
            [_http(), _http() | {"extract": {"v": {"sel": {"id": "x"}, "prop": "value"}}}],
            "extract is not supported",
        ),
        ([_http(), _http() | {"target": "app"}], "target is not supported"),
        ([_http(), _http(status=200, timeout=5)], "timeout is not supported"),
        ([_http()], "at least 2"),
        ([_http()] * 33, "at most 32"),
        ([_http(saveBody="a"), _http(saveStatus="a")], "two saves name the variable 'a'"),
        ([_http(saveStatus="a"), _http(saveStatus="a")], "two saves name the variable 'a'"),
        ([_http(saveBody="a", saveStatus="a"), _http()], "must name different variables"),
        ([_http(status=200), _http()], "status is not supported inside parallel"),
    ],
)
def test_parallel_load_errors(children: list[dict[str, Any]], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        Step.model_validate(_parallel(*children))


def test_status_counts_must_cover_every_child() -> None:
    with pytest.raises(ValueError, match=r"must sum to the number of steps \(2\), got 1"):
        Step.model_validate(_parallel(_http(), _http(), statusCounts={201: 1}))


def test_walkers_visit_parallel_children() -> None:
    step = Step.model_validate(_parallel(_http(), _http()))
    assert [s.http is not None for s in nested_steps([step])] == [False, True, True]


def _scenario(steps: list[dict[str, Any]], **fields: object) -> Scenario:
    return Scenario.model_validate({"name": "race", "steps": steps, **fields})


def test_children_need_no_target_under_two_targets() -> None:
    scenario = _scenario([{**_parallel(_http(), _http()), "target": "a"}], targets=["a", "b"])
    assert scenario.steps[0].target == "a"


def test_parallel_itself_needs_a_target_under_two_targets() -> None:
    with pytest.raises(ValueError, match="target"):
        _scenario([_parallel(_http(), _http())], targets=["a", "b"])


# --- running ---


class _Clock:
    def now(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


@contextmanager
def _serving(handler: type[BaseHTTPRequestHandler]) -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def _gated(statuses: dict[str, int], *, window: float = 10.0) -> type[BaseHTTPRequestHandler]:
    """Hold every request until all of `statuses`' paths arrived; answer 504 if they do not.

    A runner that sends one request at a time can never gather them, so it sees 504 and fails
    without this test ever timing the runner.
    """
    barrier = Barrier(len(statuses))

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            try:
                barrier.wait(timeout=window)
                status = statuses[self.path]
            except BrokenBarrierError:
                status = 504
            self.send_response(status)
            self.end_headers()
            self.wfile.write(f"body of {self.path}".encode())

        def log_message(self, *args: object) -> None:
            pass

    return Handler


def _race(base_url: str, *paths: str, **fields: object) -> dict[str, Any]:
    return _parallel(
        *[
            {"http": {"url": base_url + path, "saveStatus": f"s{i}", "saveBody": f"b{i}"}}
            for i, path in enumerate(paths)
        ],
        **fields,
    )


def _run(steps: list[dict[str, Any]], **kwargs: Any) -> RunResult:
    return run_scenario(FakeDriver([el("x", "X")]), _scenario(steps), clock=_Clock(), **kwargs)


def test_requests_overlap_and_statuses_match_in_either_order() -> None:
    with _serving(_gated({"/a": 409, "/b": 201})) as url:
        result = _run([_race(url, "/a", "/b", statusCounts={201: 1, 409: 1})])
    assert result.ok, result.failure
    exchanges = result.steps[0].parallel_exchanges
    assert [(e.position, e.status, e.error) for e in exchanges] == [(1, 409, None), (2, 201, None)]
    assert all(e.start_offset_s >= 0 and e.duration_s >= 0 for e in exchanges)


def test_variables_are_stored_in_child_order_even_when_the_step_fails() -> None:
    bindings: dict[str, str] = {}
    with _serving(_gated({"/a": 500, "/b": 201})) as url:
        step = Step.model_validate(_race(url, "/a", "/b", statusCounts={201: 2}))
        assert step.parallel is not None
        failure = _do_parallel(step.parallel, bindings, _Clock(), not_cancelled, [])
    assert failure == (
        "parallel: statuses did not match statusCounts (201: 2); child 1: 500, child 2: 201; "
        "responses by status: 201: 1, 500: 1"
    )
    assert list(bindings.items()) == [
        ("vars.b0", "body of /a"),
        ("vars.s0", "500"),
        ("vars.b1", "body of /b"),
        ("vars.s1", "201"),
    ]


def test_a_child_without_a_response_fails_the_step_without_quoting_anything() -> None:
    bindings: dict[str, str] = {}
    with _serving(_gated({"/ok": 200})) as url:
        step = Step.model_validate(
            _parallel(
                {"http": {"url": url + "/ok", "saveStatus": "ok"}},
                {"http": {"url": "file:///etc/passwd", "saveStatus": "file"}},
                {"http": {"url": "http://127.0.0.1:1/secret-token", "saveStatus": "down"}},
            )
        )
        assert step.parallel is not None
        failure = _do_parallel(step.parallel, bindings, _Clock(), not_cancelled, [])
    assert failure == (
        "parallel: a request got no response; child 1: 200, child 2: disallowed protocol, "
        "child 3: request error; responses by status: 200: 1"
    )
    assert bindings == {"vars.ok": "200"}


def test_a_timed_out_request_is_reported_as_a_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    def slow(*_: object, **__: object) -> None:
        raise TimeoutError("timed out")

    monkeypatch.setattr(http_open, "open_url", slow)
    step = Step.model_validate(_parallel(_http(), _http()))
    assert step.parallel is not None
    failure = _do_parallel(step.parallel, {}, _Clock(), not_cancelled, [])
    assert "child 1: timeout, child 2: timeout; responses by status: none" in failure


def test_cancel_returns_without_waiting_for_held_requests() -> None:
    release = Event()
    arrived = Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            arrived.set()
            release.wait(timeout=20)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args: object) -> None:
            pass

    with _serving(Handler) as url:
        step = Step.model_validate(_race(url, "/a", "/b"))
        assert step.parallel is not None
        bindings: dict[str, str] = {}
        started = time.monotonic()
        try:
            with pytest.raises(RunCancelled):
                _do_parallel(step.parallel, bindings, _Clock(), arrived.is_set, [])
            # Well under the 20s the server holds the requests, and the 30s request ceiling.
            assert time.monotonic() - started < 10
            assert bindings == {}
        finally:
            release.set()


def test_cancel_is_seen_when_every_request_answered_before_the_join(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Finished(Thread):
        # Done before the join loop looks, so the loop body never reads the cancel source.
        def is_alive(self) -> bool:
            self.join()
            return False

    monkeypatch.setattr("threading.Thread", Finished)
    monkeypatch.setattr(parallel_handler, "_fetch", lambda *_: (200, "ok"))
    step = Step.model_validate(_race("http://127.0.0.1:1", "/a", "/b"))
    assert step.parallel is not None
    bindings: dict[str, str] = {}
    exchanges: list[ParallelExchange] = []
    answers = iter([False, True])
    with pytest.raises(RunCancelled):
        _do_parallel(step.parallel, bindings, _Clock(), lambda: next(answers), exchanges)
    assert bindings == {}
    assert exchanges == []


def test_secrets_and_vars_are_substituted_into_children() -> None:
    with _serving(_gated({"/a": 201, "/b": 201})) as url:
        result = _run(
            [_race("${vars.api}", "/a", "/b", statusCounts={201: 2})], bindings={"vars.api": url}
        )
    assert result.ok, result.failure


def test_exchanges_survive_the_manifest_round_trip() -> None:
    with _serving(_gated({"/a": 201, "/b": 409})) as url:
        result = _run([_race(url, "/a", "/b")])
    stored = json.loads(json.dumps(asdict(result.steps[0])))
    assert _step(stored).parallel_exchanges == result.steps[0].parallel_exchanges
    row = _step_run_row(
        1, {"parallel": {"steps": [{}, {}]}}, result.steps[0], None, TreeStore(), 0.0
    )
    assert [(e["position"], e["result"]) for e in row["parallel_exchanges"]] == [
        (1, "201"),
        (2, "409"),
    ]


def test_a_malformed_exchange_record_is_dropped_on_load() -> None:
    loaded = _step({"index": 0, "action": "parallel", "parallel_exchanges": [{"status": 200}]})
    assert loaded.parallel_exchanges == []


def test_report_detail_names_the_request_count_and_expectation() -> None:
    parts = _step_desc_parts("parallel", {"steps": [{}, {}], "statusCounts": {201: 1, 409: 1}})
    assert "".join(text for _, text in parts) == "2 requests · expecting 201: 1, 409: 1"


def test_a_failed_step_is_never_sent_again(monkeypatch: pytest.MonkeyPatch) -> None:
    # A cleared tip buys other steps one more run; a request must not go out twice.
    monkeypatch.setattr(step_runner, "_dismiss_blocking_tip", lambda *_: True)
    hits: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            hits.append(self.path)
            self.send_response(500)
            self.end_headers()

        def log_message(self, *args: object) -> None:
            pass

    with _serving(Handler) as url:
        result = _run([_race(url, "/a", "/b", statusCounts={201: 2})])
    assert not result.ok
    assert sorted(hits) == ["/a", "/b"]


# --- codegen ---


@pytest.mark.parametrize(
    "emit", [xcuitest._emit_step, playwright._emit_step, uiautomator._emit_step]
)
def test_every_emitter_labels_parallel(emit: Any) -> None:
    step = Step.model_validate(_parallel(_http(), _http()))
    out = emit(step)
    text = out if isinstance(out, str) else "\n".join(out)
    assert text == (
        "// TODO: parallel(2 http requests) — sent together by the runner; not generated"
    )


def test_step_requests_reads_a_while_condition_and_body() -> None:
    scenario = _scenario(
        [
            {
                "while": {
                    "condition": {"request": {"method": "GET", "path": "/a"}},
                    "maxIterations": 2,
                    "steps": [
                        {
                            "wait": {
                                "until": {"request": {"method": "POST", "path": "/b"}},
                                "timeout": 5,
                            }
                        }
                    ],
                }
            }
        ]
    )
    assert [r.path for r in step_requests(scenario.steps[0])] == ["/a", "/b"]


def test_analysis_and_preflight_walk_the_children() -> None:
    scenario = _scenario([_parallel(_http(), _http())])
    assert referenced_ids(scenario) == set()
    assert audit_scenario(scenario).findings == []
    assert list(step_requests(scenario.steps[0])) == []
    plain = _scenario([_http()])
    assert unsupported(scenario, set()) == unsupported(plain, set())
    assert requested_intervals(scenario) == []


def test_a_component_may_hold_a_parallel_step() -> None:
    component = Component.model_validate(
        {"params": ["path"], "steps": [_parallel(_http(), _http(body="${params.path}"))]}
    )
    scenario = _scenario([{"use": {"component": "race", "with": {"path": "x"}}}])
    expand_components([scenario], lambda _: component)
    children = scenario.steps[0].parallel
    assert children is not None
    assert [c.target for c in children.steps] == [None, None]
    assert children.steps[1].http is not None
    assert children.steps[1].http.body == "x"


def test_saving_without_bindings_is_a_no_op() -> None:
    step = Step.model_validate(_parallel(_http(), _http()))
    assert step.parallel is not None
    child = step.parallel.steps[0].http
    assert child is not None
    http_handler._store_response(child, 200, "body", None)


# --- wiring through the run loop ---


def _recording(hits: list[str], status: int) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            hits.append(self.path)
            self.send_response(status)
            self.end_headers()

        def log_message(self, *args: object) -> None:
            pass

    return Handler


def test_a_cleanup_rule_reads_what_a_failed_race_saved() -> None:
    hits: list[str] = []
    with _serving(_recording(hits, 500)) as url:
        scenario = _scenario(
            [_race(url, "/a", "/b", statusCounts={201: 2})],
            cleanup=[{"on": "failure", "steps": [{"http": {"url": url + "/del/${vars.s0}"}}]}],
        )
        result = run_scenario(FakeDriver([el("x", "X")]), scenario, clock=_Clock())
    assert not result.ok
    assert "/del/500" in hits


def test_a_child_without_a_response_unsets_an_earlier_value() -> None:
    step = Step.model_validate(
        _parallel(
            {"http": {"url": "file:///x", "saveStatus": "code", "saveBody": "body"}},
            {"http": {"url": "file:///y"}},
        )
    )
    assert step.parallel is not None
    bindings = {"vars.code": "201", "vars.body": "stale", "vars.other": "kept"}
    _do_parallel(step.parallel, bindings, _Clock(), not_cancelled, [])
    assert bindings == {"vars.other": "kept"}


def test_a_run_cancelled_beforehand_sends_nothing() -> None:
    hits: list[str] = []
    with _serving(_recording(hits, 200)) as url:
        step = Step.model_validate(_race(url, "/a", "/b"))
        assert step.parallel is not None
        with pytest.raises(RunCancelled):
            _do_parallel(step.parallel, {}, _Clock(), lambda: True, [])
    assert hits == []


def test_the_run_loop_hands_its_cancel_source_to_the_step() -> None:
    release = Event()
    arrived = Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            arrived.set()
            release.wait(timeout=20)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args: object) -> None:
            pass

    with _serving(Handler) as url:
        step = Step.model_validate(_race(url, "/a", "/b"))
        try:
            with pytest.raises(RunCancelled):
                _do_clocked_step(step, _Clock(), {}, arrived.is_set, None, [])
        finally:
            release.set()


def test_a_header_the_client_refuses_is_reported_without_its_value(
    caplog: pytest.LogCaptureFixture,
) -> None:
    step = Step.model_validate(
        _parallel(
            {"http": {"url": "http://127.0.0.1:1/", "headers": {"X-Token": "abc\nsecret"}}},
            _http(url="file:///x"),
        )
    )
    assert step.parallel is not None
    failure = _do_parallel(step.parallel, {}, _Clock(), not_cancelled, [])
    assert "child 1: request error" in failure
    assert "secret" not in failure
    assert "child 1 raised ValueError" in caplog.text
    assert "secret" not in caplog.text


def test_an_unexpected_error_is_reported_by_class_alone(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: object, **__: object) -> None:
        raise RuntimeError("secret detail")

    monkeypatch.setattr(http_open, "open_url", broken)
    step = Step.model_validate(_parallel(_http(), _http()))
    assert step.parallel is not None
    failure = _do_parallel(step.parallel, {}, _Clock(), not_cancelled, [])
    assert "child 1: request error" in failure
    assert "child 1 raised RuntimeError" in caplog.text
    assert "secret" not in failure + caplog.text


def test_any_status_passes_without_status_counts() -> None:
    with _serving(_gated({"/a": 201, "/b": 500})) as url:
        result = _run([_race(url, "/a", "/b")])
    assert result.ok, result.failure


def test_enrich_replay_sends_the_requests_and_stops_on_a_failure() -> None:
    hits: list[str] = []
    with _serving(_recording(hits, 500)) as url:
        step = Step.model_validate(_race(url, "/a", "/b", statusCounts={201: 2}))
        with pytest.raises(base.SelectorError, match="did not match statusCounts"):
            execute(FakeDriver([el("x", "X")]), step, _Clock())
    assert sorted(hits) == ["/a", "/b"]


def test_a_wrong_typed_exchange_record_is_dropped_on_load() -> None:
    good = {"position": 1, "start_offset_s": 0.0, "duration_s": 0.1, "status": 200}
    bad = [good | {"duration_s": None}, good | {"start_offset_s": "x"}, good | {"status": None}]
    loaded = _step({"index": 0, "action": "parallel", "parallel_exchanges": [good, *bad, "junk"]})
    assert [e.status for e in loaded.parallel_exchanges] == [200]


def test_the_report_lists_each_request_under_its_step() -> None:
    with _serving(_gated({"/a": 201, "/b": 409})) as url:
        result = _run([_race(url, "/a", "/b")])
    page = html_report("run", [result])
    assert 'request 1</span> <span class="tk str">201' in page
    assert 'request 2</span> <span class="tk str">409' in page


def test_thirty_two_children_and_a_from_phrase_load() -> None:
    step = Step.model_validate(_parallel(*[_http() | {"from": "order twice"}] * 32))
    assert step.parallel is not None
    assert len(step.parallel.steps) == 32


def test_each_walker_reaches_the_children() -> None:
    step = Step.model_validate(_parallel(_http(), _http()))
    assert len(list(_walk_steps([step]))) == 3
    assert len(list(_iter_steps([step]))) == 3
    assert len(list(nested_steps([step]))) == 3
    assert len(_children(step)[0][0]) == 2


def test_enrich_replay_continues_past_a_passing_step() -> None:
    with _serving(_gated({"/a": 201, "/b": 409})) as url:
        step = Step.model_validate(_race(url, "/a", "/b", statusCounts={201: 1, 409: 1}))
        execute(FakeDriver([el("x", "X")]), step, _Clock())


def test_the_verdict_ignores_records_the_caller_already_holds() -> None:
    with _serving(_gated({"/a": 201, "/b": 409})) as url:
        step = Step.model_validate(_race(url, "/a", "/b", statusCounts={201: 1, 409: 1}))
        assert step.parallel is not None
        earlier = [ParallelExchange(position=1, status=500)]
        assert _do_parallel(step.parallel, {}, _Clock(), not_cancelled, earlier) == ""


def test_start_offsets_leave_out_the_cost_of_starting_threads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Clock:
        t = 0.0

        def now(self) -> float:
            return self.t

        def sleep(self, seconds: float) -> None:
            self.t += seconds

    clock = Clock()
    start = Thread.start

    def slow_start(thread: Thread) -> None:
        if thread.name.startswith("bajutsu-parallel-http-"):
            clock.t += 1.0
        start(thread)

    with _serving(_gated({"/a": 200, "/b": 200})) as url:
        step = Step.model_validate(_race(url, "/a", "/b"))
        assert step.parallel is not None
        monkeypatch.setattr(Thread, "start", slow_start)
        records: list[ParallelExchange] = []
        _do_parallel(step.parallel, {}, clock, not_cancelled, records)
    assert [r.start_offset_s for r in records] == [0.0, 0.0]


def test_unsetting_skips_a_save_the_child_does_not_name() -> None:
    step = Step.model_validate(_parallel(_http(url="file:///x"), _http(url="file:///y")))
    assert step.parallel is not None
    bindings = {"vars.None": "kept"}
    _do_parallel(step.parallel, bindings, _Clock(), not_cancelled, [])
    assert bindings == {"vars.None": "kept"}


def test_body_steps_reads_group_and_context_bodies_only_on_request() -> None:
    from bajutsu.common.scenario.step_walk import body_steps

    tap = {"tap": {"id": "a.b"}}
    group = Step.model_validate({"group": {"name": "g", "steps": [tap]}})
    web = Step.model_validate({"web": {"within": {"id": "a.webview"}, "steps": [tap]}})
    assert len(list(body_steps(group, group=True, contexts=False))) == 1
    assert list(body_steps(group, group=False, contexts=True)) == []
    assert len(list(body_steps(web, group=False, contexts=True))) == 1
    assert list(body_steps(web, group=True, contexts=False)) == []
