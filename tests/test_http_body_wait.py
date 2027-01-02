"""Tests for the `http` step's body wait: `until`, `failOn`, `interval`, `requestTimeout` (BE-0534)."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from _fakes.elements import el
from _http_step_fakes import fake_http_send

from bajutsu.common.cancellation import RunCancelled
from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.orchestrator import run_scenario
from bajutsu.common.orchestrator.actions._registry import ActionContext
from bajutsu.common.orchestrator.actions.handlers import http as http_handler
from bajutsu.common.scenario import HttpRequest, Scenario, Step
from bajutsu.common.scenario.json_path import MAX_CHARS


class FakeClock:
    def __init__(self) -> None:
        self._t = 0.0

    def now(self) -> float:
        return self._t

    def sleep(self, seconds: float) -> None:
        self._t += seconds


@contextmanager
def _serving(handler: type[BaseHTTPRequestHandler]) -> Iterator[int]:
    server = HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
    ).start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()


def _bodies(bodies: list[str], calls: list[int], status: int = 200) -> type[BaseHTTPRequestHandler]:
    """Answer each GET with the next body (the last repeats)."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            body = bodies[min(len(calls), len(bodies) - 1)]
            calls.append(len(calls))
            self.send_response(status)
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *args: object) -> None:
            pass

    return Handler


def _http(port: int, **fields: object) -> HttpRequest:
    return HttpRequest.model_validate(
        {"url": f"http://127.0.0.1:{port}/job", "timeout": 30, **fields}
    )


def _state(value: str) -> str:
    return f'{{"state": "{value}", "n": 3, "ok": true, "none": null}}'


def _run(
    http: HttpRequest, clock: FakeClock, bindings: dict[str, str] | None = None
) -> dict[str, str]:
    out = {} if bindings is None else bindings
    http_handler._do_http(http, out, clock)
    return out


# --- load checks ---


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"until": {"bodyMatches": "x"}}, "until requires timeout"),
        ({"failOn": {"bodyMatches": "x"}}, "failOn requires timeout"),
        ({"interval": 2}, "interval requires timeout"),
        ({"timeout": 5}, "timeout requires status or until"),
        ({"timeout": 5, "status": 200, "interval": 0.4}, "greater than or equal to 0.5"),
        ({"timeout": 5, "status": 200, "interval": 61}, "less than or equal to 60"),
        ({"requestTimeout": 0.5}, "greater than or equal to 1"),
        ({"requestTimeout": 301}, "less than or equal to 300"),
        ({"timeout": 5, "until": {"bodyMatches": "x"}, "method": "HEAD"}, "require method GET"),
        ({"timeout": 5, "until": {"bodyMatches": "x"}, "method": "POST"}, "GET or HEAD"),
        ({"timeout": 5, "until": {}}, "exactly one of bodyMatches, json"),
        (
            {"timeout": 5, "until": {"bodyMatches": "x", "json": {"path": "a", "equals": 1}}},
            "exactly one of bodyMatches, json",
        ),
        ({"timeout": 5, "until": {"json": {"path": "a"}}}, "exactly one of equals, in, matches"),
        (
            {"timeout": 5, "until": {"json": {"path": "a", "equals": 1, "in": [1]}}},
            "exactly one of equals, in, matches",
        ),
        ({"timeout": 5, "until": {"json": {"path": "a.", "equals": 1}}}, "malformed"),
        ({"timeout": 5, "until": {"bodyMatches": "("}}, "does not compile"),
        ({"timeout": 5, "failOn": {"json": {"path": "a", "matches": "["}}}, "does not compile"),
    ],
)
def test_body_wait_load_errors(fields: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        Step.model_validate({"http": {"url": "https://example.com", **fields}})


def test_body_wait_loads_with_until_alone_tokens_and_a_null_operand() -> None:
    step = Step.model_validate(
        {
            "http": {
                "url": "https://example.com",
                "timeout": 600,
                "interval": 10,
                "requestTimeout": 120,
                "until": {"json": {"path": "items[${vars.i}].s", "equals": None}},
                "failOn": {"bodyMatches": "${vars.pattern}"},
            }
        }
    )
    assert step.http is not None
    assert step.http.until is not None
    assert step.http.until.json_ is not None
    assert step.http.until.json_.has_equals


def test_request_timeout_is_a_load_error_in_a_parallel_child() -> None:
    child = {"http": {"url": "https://example.com", "requestTimeout": 60}}
    plain = {"http": {"url": "https://example.com"}}
    with pytest.raises(ValueError, match="requestTimeout is not supported inside parallel"):
        Step.model_validate({"parallel": {"steps": [child, plain]}})


# --- the wait ---


def test_wait_ends_when_the_body_reaches_the_state_and_saves_that_body() -> None:
    calls: list[int] = []
    clock = FakeClock()
    with _serving(_bodies([_state("running"), _state("running"), _state("done")], calls)) as port:
        http = _http(port, until={"json": {"path": "state", "equals": "done"}}, saveBody="job")
        out = _run(http, clock)
    assert len(calls) == 3
    assert '"done"' in out["vars.job"]
    assert clock.now() == 2.0


def test_interval_sets_the_pause_between_attempts() -> None:
    calls: list[int] = []
    clock = FakeClock()
    with _serving(_bodies([_state("running"), _state("done")], calls)) as port:
        _run(_http(port, interval=7, until={"json": {"path": "state", "equals": "done"}}), clock)
    assert clock.now() == 7.0


def test_fail_on_stops_within_one_interval_and_names_the_condition() -> None:
    calls: list[int] = []
    clock = FakeClock()
    with _serving(_bodies([_state("running"), _state("failed"), _state("done")], calls)) as port:
        http = _http(
            port,
            until={"json": {"path": "state", "equals": "done"}},
            failOn={"json": {"path": "state", "in": ["failed", "cancelled"]}},
        )
        with pytest.raises(base.SelectorError) as caught:
            _run(http, clock)
    message = str(caught.value)
    assert len(calls) == 2
    assert clock.now() == 1.0
    assert "failOn held on attempt 2 (last status was 200)" in message
    assert '"in":["failed","cancelled"]' in message
    assert "running" not in message
    assert 'failed",' not in message.split('in":')[0]


def test_fail_on_wins_over_a_matching_status() -> None:
    calls: list[int] = []
    with _serving(_bodies([_state("failed")], calls)) as port:
        http = _http(port, status=200, failOn={"bodyMatches": "failed"})
        with pytest.raises(base.SelectorError, match="failOn held on attempt 1"):
            _run(http, FakeClock())


def test_status_and_until_must_both_hold() -> None:
    calls: list[int] = []
    with _serving(_bodies([_state("done")], calls, status=202)) as port:
        http = _http(port, timeout=2, status=200, until={"bodyMatches": "done"})
        with pytest.raises(base.SelectorError, match="last status was 202"):
            _run(http, FakeClock())


@pytest.mark.parametrize(
    ("body", "until", "reason"),
    [
        ("<html>bad gateway</html>", {"json": {"path": "state", "equals": "done"}}, "was not JSON"),
        ('{"other": 1}', {"json": {"path": "state", "equals": "done"}}, "lacked the path"),
        (_state("running"), {"json": {"path": "state", "equals": "done"}}, "held another value"),
        (_state("running"), {"json": {"path": "state", "matches": "^do"}}, "held another value"),
        ("running", {"bodyMatches": "done"}, "found no match"),
        ("x" * (MAX_CHARS + 1), {"bodyMatches": "x"}, "exceeded the 1048576-byte cap"),
        ("x" * (MAX_CHARS + 1), {"json": {"path": "a", "equals": 1}}, "exceeded"),
    ],
)
def test_deadline_report_names_why_the_last_body_missed_until(
    body: str, until: dict[str, object], reason: str
) -> None:
    calls: list[int] = []
    clock = FakeClock()
    with _serving(_bodies([body], calls)) as port, pytest.raises(base.SelectorError) as caught:
        _run(_http(port, timeout=3, until=until), clock)
    message = str(caught.value)
    assert reason in message
    assert "last status was 200" in message
    assert f"{len(calls)} attempts" in message
    assert "bad gateway" not in message


@pytest.mark.parametrize(
    ("operator", "body"),
    [
        ({"equals": 3}, _state("x")),
        ({"equals": "3"}, _state("x")),
        ({"equals": True}, _state("x")),
        ({"equals": None}, _state("x")),
        ({"in": [1, 3]}, _state("x")),
        ({"matches": "^3$"}, _state("x")),
    ],
)
def test_json_operands_compare_as_json_text(operator: dict[str, object], body: str) -> None:
    path = {"equals": "n"}
    key = (
        "none" if operator == {"equals": None} else ("ok" if operator == {"equals": True} else "n")
    )
    del path
    calls: list[int] = []
    with _serving(_bodies([body], calls)) as port:
        _run(_http(port, until={"json": {"path": key, **operator}}), FakeClock())
    assert len(calls) == 1


def test_a_substituted_value_matches_as_literal_text() -> None:
    calls: list[int] = []
    with _serving(_bodies(["ready"], calls)) as port:
        http = _http(port, timeout=2, until={"bodyMatches": "${vars.p}"})
        with pytest.raises(base.SelectorError, match="found no match"):
            _run(http, FakeClock(), {"vars.p": "r.*y"})
        calls.clear()
        _run(_http(port, until={"bodyMatches": "^${vars.p}$"}), FakeClock(), {"vars.p": "ready"})


def test_a_substituted_path_segment_picks_the_value() -> None:
    calls: list[int] = []
    with _serving(_bodies(['{"items": [{"s": "x"}, {"s": "done"}]}'], calls)) as port:
        http = _http(port, until={"json": {"path": "items[${vars.i}].s", "equals": "${vars.want}"}})
        _run(http, FakeClock(), {"vars.i": "1", "vars.want": "done"})


def test_condition_errors_quote_no_substituted_value() -> None:
    calls: list[int] = []
    with _serving(_bodies(["x"], calls)) as port:
        unbound = _http(port, until={"bodyMatches": "${vars.missing}"})
        with pytest.raises(base.SelectorError, match=r"no value is bound for \$\{vars.missing\}"):
            _run(unbound, FakeClock())
        broken = _http(port, until={"json": {"path": "a.${vars.k}", "equals": 1}})
        with pytest.raises(base.SelectorError) as caught:
            _run(broken, FakeClock(), {"vars.k": "sec.ret"})
        assert "sec.ret" not in str(caught.value)
        bad_pattern = _http(port, until={"bodyMatches": "(${vars.k}"})
        with pytest.raises(base.SelectorError) as caught2:
            _run(bad_pattern, FakeClock(), {"vars.k": "topsecret"})
        assert "topsecret" not in str(caught2.value)
    assert calls == []


def test_a_scenario_run_substitutes_conditions_without_revalidating_them() -> None:
    calls: list[int] = []
    with _serving(_bodies([_state("done")], calls)) as port:
        scenario = Scenario.model_validate(
            {
                "name": "wait",
                "steps": [
                    {
                        "parseJson": {
                            "from": '{"s": "done"}',
                            "extract": [{"var": "s", "path": "s"}],
                        }
                    },
                    {
                        "http": {
                            "url": f"http://127.0.0.1:{port}/job",
                            "timeout": 5,
                            "until": {"json": {"path": "state", "equals": "${vars.s}"}},
                        }
                    },
                ],
            }
        )
        result = run_scenario(FakeDriver([el("x", "X")]), scenario, clock=FakeClock())
    assert result.ok, result.failure
    assert len(calls) == 1


# --- time limits and cancellation ---


def test_request_timeout_replaces_the_thirty_second_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    limits: list[float] = []

    def send(_request: object, timeout: float) -> http_handler._Response:
        limits.append(timeout)
        return http_handler._Response(200, {}, b"ok")

    fake_http_send(monkeypatch, send)
    _run(HttpRequest.model_validate({"url": "https://x", "requestTimeout": 90}), FakeClock())
    _run(HttpRequest.model_validate({"url": "https://x"}), FakeClock())
    _run(
        HttpRequest.model_validate(
            {"url": "https://x", "status": 200, "timeout": 500, "requestTimeout": 120}
        ),
        FakeClock(),
    )
    assert limits == [90.0, 30.0, 120.0]


def test_request_timeout_bounds_the_whole_request_not_each_socket_read() -> None:
    done = threading.Event()

    class Trickle(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Length", "100")
            self.end_headers()
            try:
                for _ in range(100):
                    if done.is_set():
                        return
                    self.wfile.write(b"x")
                    self.wfile.flush()
                    time.sleep(0.25)
            except OSError:
                return

        def log_message(self, *args: object) -> None:
            pass

    with _serving(Trickle) as port:
        started = time.monotonic()
        with pytest.raises(base.SelectorError, match=r"timed out|no answer"):
            http_handler._do_http(
                HttpRequest.model_validate(
                    {"url": f"http://127.0.0.1:{port}/", "requestTimeout": 1}
                ),
                {},
            )
        elapsed = time.monotonic() - started
        done.set()
    assert elapsed < 5


@pytest.mark.parametrize("wait", [False, True])
def test_a_cancel_during_a_request_ends_the_step_at_once(wait: bool) -> None:
    release = threading.Event()
    seen: list[int] = []

    class Hang(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen.append(1)
            release.wait(10)

        def log_message(self, *args: object) -> None:
            pass

    fields: dict[str, object] = {"requestTimeout": 250}
    if wait:
        fields.update(timeout=600, status=200)
    with _serving(Hang) as port:
        http = HttpRequest.model_validate({"url": f"http://127.0.0.1:{port}/", **fields})
        started = time.monotonic()
        with pytest.raises(RunCancelled):
            http_handler._do_http(http, {}, FakeClock(), lambda: bool(seen))
        release.set()
    assert time.monotonic() - started < 5


def test_a_cancel_during_the_pause_ends_the_wait() -> None:
    calls: list[int] = []
    with _serving(_bodies([_state("running")], calls)) as port:
        http = _http(port, timeout=600, interval=60, until={"bodyMatches": "done"})
        with pytest.raises(RunCancelled):
            http_handler._do_http(http, {}, FakeClock(), lambda: bool(calls))
    assert calls == [0]


def test_a_http_step_without_timeout_runs_through_the_clocked_path_and_obeys_cancel() -> None:
    calls: list[int] = []
    release = threading.Event()

    class Hang(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            calls.append(1)
            release.wait(10)

        def log_message(self, *args: object) -> None:
            pass

    with _serving(Hang) as port:
        scenario = Scenario.model_validate(
            {"name": "w", "steps": [{"http": {"url": f"http://127.0.0.1:{port}/"}}]}
        )
        result = run_scenario(
            FakeDriver([el("x", "X")]), scenario, clock=FakeClock(), cancelled=lambda: bool(calls)
        )
        release.set()
    assert result.failure == "cancelled"


# --- schema and generators ---


def test_the_scenario_schema_lists_the_wait_fields() -> None:
    props = Scenario.model_json_schema(by_alias=True)["$defs"]["HttpRequest"]["properties"]
    assert {"until", "failOn", "interval", "requestTimeout"} <= props.keys()


@pytest.mark.parametrize("target", ["playwright", "xcuitest", "uiautomator"])
def test_generators_treat_a_body_wait_like_any_http_step(target: str) -> None:
    from bajutsu.codegen.playwright import to_playwright
    from bajutsu.codegen.uiautomator import to_uiautomator
    from bajutsu.codegen.xcuitest import to_xcuitest

    scenario = Scenario.model_validate(
        {
            "name": "wait",
            "steps": [
                {
                    "http": {
                        "url": "https://api.example.com/jobs",
                        "timeout": 60,
                        "until": {"json": {"path": "state", "equals": "done"}},
                        "interval": 5,
                        "requestTimeout": 90,
                    }
                }
            ],
        }
    )
    plain = Scenario.model_validate(
        {
            "name": "wait",
            "steps": [
                {"http": {"url": "https://api.example.com/jobs", "timeout": 60, "status": 200}}
            ],
        }
    )
    emitters: dict[str, Callable[[Scenario], str]] = {
        "playwright": lambda s: to_playwright([s], "demo", "http://localhost"),
        "xcuitest": lambda s: to_xcuitest([s], "DemoUITests"),
        "uiautomator": lambda s: to_uiautomator([s], "DemoTest", "com.example"),
    }
    emit = emitters[target]
    assert emit(scenario) == emit(plain)


# --- remaining branches ---


def test_a_non_json_constant_in_the_body_is_not_json() -> None:
    calls: list[int] = []
    with _serving(_bodies(['{"state": NaN}'], calls)) as port:
        http = _http(port, timeout=2, until={"json": {"path": "state", "equals": "x"}})
        with pytest.raises(base.SelectorError, match="was not JSON"):
            _run(http, FakeClock())


def test_a_value_too_deep_to_render_is_a_miss(monkeypatch: pytest.MonkeyPatch) -> None:
    def too_deep(_value: object) -> str:
        raise RecursionError

    monkeypatch.setattr(http_handler, "json_text", too_deep)
    calls: list[int] = []
    with _serving(_bodies(['{"state": [1]}'], calls)) as port:
        http = _http(port, timeout=2, until={"json": {"path": "state", "equals": "x"}})
        with pytest.raises(base.SelectorError, match="nested too deeply"):
            _run(http, FakeClock())


@pytest.mark.parametrize(("interval", "cancel_at"), [(2, 0.25), (0.5, 0.5)])
def test_a_cancel_inside_or_just_after_the_pause_ends_the_wait(
    interval: float, cancel_at: float
) -> None:
    clock = FakeClock()
    calls: list[int] = []
    with _serving(_bodies([_state("running")], calls)) as port:
        http = _http(port, interval=interval, until={"bodyMatches": "done"})
        with pytest.raises(RunCancelled):
            http_handler._do_http(http, {}, clock, lambda: clock.now() >= cancel_at)
    assert calls == [0]


def test_the_registered_handler_sends_one_request() -> None:
    calls: list[int] = []
    bindings: dict[str, str] = {}
    with _serving(_bodies(["hello"], calls)) as port:
        step = Step.model_validate({"http": {"url": f"http://127.0.0.1:{port}/", "saveBody": "b"}})
        http_handler._do_http_action(
            ActionContext(FakeDriver([]), step, bindings=bindings, relaunch=None, control=None)
        )
    assert bindings == {"vars.b": "hello"}


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_a_request_thread_that_leaves_no_result_fails_the_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def interrupted(_request: object, _timeout: float) -> http_handler._Response:
        raise SystemExit

    fake_http_send(monkeypatch, interrupted)
    with pytest.raises(base.SelectorError, match="thread ended early"):
        http_handler._do_http(HttpRequest.model_validate({"url": "https://x"}), {})


def test_a_null_operand_survives_the_substitution_round_trip() -> None:
    from bajutsu.common.orchestrator.substitution import _interp_step

    step = Step.model_validate(
        {
            "http": {
                "url": "https://example.com/${vars.id}",
                "timeout": 5,
                "until": {"json": {"path": "state", "equals": None}},
            }
        }
    )
    rebuilt = _interp_step(step, {"vars.id": "1"})
    assert rebuilt.http is not None
    assert rebuilt.http.until is not None
    assert rebuilt.http.until.json_ is not None
    assert rebuilt.http.until.json_.has_equals
    assert rebuilt.http.until.json_.equals == "null"


def test_a_null_operand_matches_a_null_value() -> None:
    calls: list[int] = []
    with _serving(_bodies(['{"state": null}'], calls)) as port:
        http = _http(port, until={"json": {"path": "state", "equals": None}})
        _run(http, FakeClock())
    assert len(calls) == 1
