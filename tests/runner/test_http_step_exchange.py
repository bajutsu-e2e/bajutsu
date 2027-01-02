"""The `http` step's exchange in the scenario's `network.json` (BE-0524)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from typing import Any

import pytest
from _fakes.elements import el
from _http_step_fakes import fake_http_send
from _runner import _eff, _lease

from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.evidence.network import NetworkExchange
from bajutsu.common.evidence.redaction import Redactor
from bajutsu.common.evidence.sink import STEP_BODY_LIMIT, RunArtifactWriter
from bajutsu.common.orchestrator import run_scenario
from bajutsu.common.orchestrator.actions.handlers import http as http_handler
from bajutsu.common.orchestrator.step_exchanges import (
    StepExchangeRecorder,
    current_recorder,
    recording,
)
from bajutsu.common.orchestrator.types import DerivedSecrets
from bajutsu.common.runner import run_and_report
from bajutsu.common.runner.options import RunOptions
from bajutsu.common.scenario import HttpRequest, Scenario


class FakeClock:
    def __init__(self) -> None:
        self._t = 0.0

    def now(self) -> float:
        return self._t

    def sleep(self, seconds: float) -> None:
        self._t += seconds


# --- Unit 1: the model ------------------------------------------------------------------------


def test_a_page_exchange_serializes_without_the_step_fields() -> None:
    ex = NetworkExchange(method="GET", url="https://a.test/x", path="/x", status=200)
    dumped = ex.model_dump(by_alias=True, exclude_none=True)
    for key in ("source", "stepIndex", "phase", "attempts", "error", "bodyTruncated"):
        assert key not in dumped


def test_a_step_exchange_carrying_an_error_round_trips() -> None:
    ex = NetworkExchange(
        method="POST",
        url="http://127.0.0.1:1/x",
        source="step",
        stepIndex=2,
        phase="setup",
        attempts=3,
        error="http: request failed: refused",
        responseBodyBytes=10,
    )
    dumped = ex.model_dump(by_alias=True, exclude_none=True)
    assert dumped["stepIndex"] == 2 and dumped["error"].endswith("refused")
    assert NetworkExchange.model_validate(dumped) == ex


# --- Unit 2: the recorder and the capture ------------------------------------------------------


def _handler_for(status: int, body: bytes, calls: list[int] | None = None) -> type:
    class Handler(BaseHTTPRequestHandler):
        def _answer(self) -> None:
            # Read the request body first: closing on unread bytes resets the connection.
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if calls is not None:
                calls.append(status)
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        do_GET = _answer  # noqa: N815
        do_POST = _answer  # noqa: N815

        def log_message(self, *args: object) -> None:
            pass

    return Handler


@contextmanager
def _serving(handler: type) -> Iterator[int]:
    server = HTTPServer(("127.0.0.1", 0), handler)
    thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()


def _run(steps: list[dict[str, object]], **scenario: object) -> StepExchangeRecorder:
    s = Scenario.model_validate({"name": "http", "steps": steps, **scenario})
    recorder = StepExchangeRecorder()
    with recording(recorder):
        run_scenario(FakeDriver([el("x", "X")]), s, clock=FakeClock())
    return recorder


def test_no_recorder_is_open_outside_a_run_loop() -> None:
    assert current_recorder() is None


def test_a_successful_step_records_the_request_and_the_response() -> None:
    with _serving(_handler_for(201, b'{"id":"1"}')) as port:
        url = f"http://127.0.0.1:{port}/v1/items?x=1"
        recorder = _run(
            [
                {"tap": {"id": "x"}},
                {
                    "http": {
                        "method": "POST",
                        "url": url,
                        "headers": {"Content-Type": "application/json"},
                        "body": '{"name":"a"}',
                        "status": 201,
                    }
                },
            ]
        )
    [(ex, completed)] = recorder.snapshot_timed()
    assert completed > 0
    assert (ex.source, ex.step_index, ex.phase) == ("step", 1, None)
    assert (ex.method, ex.url, ex.path, ex.status) == ("POST", url, "/v1/items", 201)
    assert ex.request_body == '{"name":"a"}'
    assert ex.response_body == '{"id":"1"}'
    assert ex.response_headers["Content-Type"] == "application/json"
    assert ex.attempts is None and ex.error is None


def test_a_wrong_status_is_recorded_with_the_status_it_got() -> None:
    with _serving(_handler_for(403, b"denied")) as port:
        recorder = _run([{"http": {"url": f"http://127.0.0.1:{port}/", "status": 200}}])
    [(ex, _)] = recorder.snapshot_timed()
    assert (ex.status, ex.response_body, ex.error) == (403, "denied", None)


def test_a_timeout_wait_keeps_the_last_response_and_the_attempt_count() -> None:
    calls: list[int] = []
    with _serving(_handler_for(503, b"busy", calls)) as port:
        recorder = _run(
            [{"http": {"url": f"http://127.0.0.1:{port}/", "status": 200, "timeout": 3}}]
        )
    [(ex, _)] = recorder.snapshot_timed()
    assert (ex.status, ex.attempts) == (503, len(calls))
    assert len(calls) == 3


def test_a_refused_connection_is_recorded_with_its_error_and_no_status() -> None:
    recorder = _run([{"http": {"url": "http://127.0.0.1:1/"}}])
    [(ex, _)] = recorder.snapshot_timed()
    assert ex.status is None
    assert ex.error is not None and "request failed" in ex.error


def test_setup_and_cleanup_steps_carry_their_phase() -> None:
    with _serving(_handler_for(200, b"ok")) as port:
        url = f"http://127.0.0.1:{port}/"
        recorder = _run(
            [{"http": {"url": url}}],
            setup=[{"tap": {"id": "x"}}, {"http": {"url": url}}],
            cleanup=[{"on": "always", "steps": [{"http": {"url": url}}]}],
        )
    stamps = [(ex.phase, ex.step_index) for ex, _ in recorder.snapshot_timed()]
    assert stamps == [("setup", 1), (None, 0), ("cleanup", 0)]


def test_a_body_that_is_not_utf8_keeps_only_its_length(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = b"\xff\xfe\x00binary"
    fake_http_send(monkeypatch, lambda _r, _t: http_handler._Response(200, {}, raw))
    http = HttpRequest.model_validate({"url": "https://example.test", "saveBody": "b"})
    recorder = StepExchangeRecorder()
    bindings: dict[str, str] = {}
    with recording(recorder):
        http_handler._do_http(http, bindings)
    [(ex, _)] = recorder.snapshot_timed()
    assert ex.response_body is None and ex.response_body_bytes == len(raw)
    # `saveBody` keeps the lenient decode it always had.
    assert bindings["vars.b"] == raw.decode("utf-8", errors="replace")


def test_a_url_urlsplit_rejects_keeps_the_steps_own_error() -> None:
    recorder = StepExchangeRecorder()
    with recording(recorder), pytest.raises(base.SelectorError, match="only http/https"):
        http_handler._do_http(HttpRequest.model_validate({"url": "ftp://[x"}), {})
    [(ex, _)] = recorder.snapshot_timed()
    assert ex.path == "" and ex.error is not None


def test_a_rejected_scheme_is_recorded_as_an_error() -> None:
    recorder = StepExchangeRecorder()
    with recording(recorder), pytest.raises(base.SelectorError):
        http_handler._do_http(HttpRequest.model_validate({"url": "ftp://x/p?token=s3cret"}), {})
    [(ex, _)] = recorder.snapshot_timed()
    assert ex.error is not None and "only http/https" in ex.error
    assert (ex.url, ex.path) == ("ftp://", "")


def test_a_refused_url_with_no_scheme_records_nothing_of_it() -> None:
    recorder = StepExchangeRecorder()
    with recording(recorder), pytest.raises(base.SelectorError):
        http_handler._do_http(HttpRequest.model_validate({"url": "user:s3cret@host/x"}), {})
    [(ex, _)] = recorder.snapshot_timed()
    assert (ex.url, ex.path) == ("", "")


def test_a_url_urlsplit_rejects_is_recorded_with_no_path() -> None:
    recorder = StepExchangeRecorder()
    with recording(recorder), pytest.raises(base.SelectorError):
        http_handler._do_http(HttpRequest.model_validate({"url": "http://[host/x"}), {})
    [(ex, _)] = recorder.snapshot_timed()
    assert (ex.url, ex.path) == ("http://[host/x", "")


# --- Unit 3: the sink and the pipeline ---------------------------------------------------------


def _write(
    tmp_path: Path, entry: dict[str, object], redactor: Redactor | None = None
) -> dict[str, Any]:
    RunArtifactWriter(tmp_path, redactor or Redactor(None)).write_exchanges("n.json", [entry])
    out: dict[str, Any] = json.loads((tmp_path / "n.json").read_text(encoding="utf-8"))[0]
    return out


def test_a_step_body_is_hashed_after_masking(tmp_path: Path) -> None:
    redactor = Redactor(None).with_values(["s3cret-value"])
    out = _write(
        tmp_path, {"source": "step", "responseBody": "token=s3cret-value"}, redactor=redactor
    )
    assert "s3cret-value" not in json.dumps(out)
    expected = hashlib.sha256(out["responseBody"].encode("utf-8")).hexdigest()
    assert out["responseBodySha256"] == expected
    assert "bodyTruncated" not in out


def test_a_long_step_body_is_cut_at_a_character_boundary(tmp_path: Path) -> None:
    body = "é" * STEP_BODY_LIMIT  # two bytes each, so the cut lands on a boundary or splits one
    out = _write(tmp_path, {"source": "step", "responseBody": body + "x"})
    assert out["bodyTruncated"] is True
    assert out["responseBodyBytes"] == len((body + "x").encode("utf-8"))
    assert len(out["responseBody"].encode("utf-8")) <= STEP_BODY_LIMIT
    assert set(out["responseBody"]) == {"é"}
    # The hash covers the masked text before the cut, not the stored prefix.
    assert out["responseBodySha256"] == hashlib.sha256((body + "x").encode()).hexdigest()


def test_the_app_traffic_is_left_unbounded_and_unhashed(tmp_path: Path) -> None:
    out = _write(tmp_path, {"responseBody": "x" * (STEP_BODY_LIMIT + 1)})
    assert "responseBodySha256" not in out and "bodyTruncated" not in out


def test_the_error_text_is_scrubbed(tmp_path: Path) -> None:
    redactor = Redactor(None).with_values(["k3y-value"])
    out = _write(tmp_path, {"source": "step", "error": "failed: /x?k=k3y-value"}, redactor)
    assert "k3y-value" not in out["error"]


def test_a_secret_bearing_request_registers_what_it_received() -> None:
    http = HttpRequest.model_validate(
        {"url": "https://a.test/token", "headers": {"X-Key": "${secrets.KEY}"}, "saveBody": "tok"}
    )
    derived = DerivedSecrets()
    ex = NetworkExchange(responseBody='{"access_token":"opaque"}')
    bindings = {"vars.tok": '{"access_token":"opaque"}'}
    http_handler.record_http_secret(http, ex, bindings, derived, completed=True)
    assert derived.values == ['{"access_token":"opaque"}']
    assert "tok" in derived.secret_vars
    # A later request with no secret input clears the mark on its own variable.
    plain = HttpRequest.model_validate({"url": "https://a.test/", "saveBody": "tok"})
    http_handler.record_http_secret(plain, None, bindings, derived, completed=True)
    assert "tok" not in derived.secret_vars


def test_a_secret_bearing_request_without_save_body_registers_the_body_alone() -> None:
    http = HttpRequest.model_validate({"url": "https://a.test/", "body": "${secrets.KEY}"})
    derived = DerivedSecrets()
    http_handler.record_http_secret(
        http, NetworkExchange(responseBody="echoed-body"), {}, derived, completed=True
    )
    assert derived.values == ["echoed-body"] and derived.secret_vars == set()


def test_a_short_body_is_not_masked_but_its_variable_stays_secret() -> None:
    http = HttpRequest.model_validate(
        {"url": "https://a.test/reset", "headers": {"X-Key": "${secrets.KEY}"}, "saveBody": "r"}
    )
    derived = DerivedSecrets()
    http_handler.record_http_secret(
        http, NetworkExchange(responseBody="ok"), {"vars.r": "ok"}, derived, completed=True
    )
    assert derived.values == []
    assert "r" in derived.secret_vars


def test_a_plain_request_registers_nothing() -> None:
    http = HttpRequest.model_validate({"url": "https://a.test/"})
    derived = DerivedSecrets()
    ex = NetworkExchange(responseBody="hello")
    http_handler.record_http_secret(http, ex, {}, derived, completed=True)
    assert derived.values == []


def test_a_run_without_network_capture_writes_the_step_exchange(tmp_path: Path) -> None:
    # Plain words, not key-shaped strings, so the repository's own secret scan stays quiet.
    credential, received = "fixture-credential-value", "fixture-received-value"
    body = json.dumps({"access_token": received}).encode()
    with _serving(_handler_for(200, body)) as port:
        scenario = Scenario.model_validate(
            {
                "name": "net",
                "steps": [
                    {
                        "http": {
                            "method": "POST",
                            "url": f"http://127.0.0.1:{port}/oauth/token?key=${{secrets.KEY}}",
                            "headers": {"X-Api-Key": "${secrets.KEY}"},
                            "saveBody": "tok",
                        }
                    },
                    {"tap": {"id": "ok"}},
                ],
            }
        )
        run_and_report(
            _eff(),
            [scenario],
            _lease,
            tmp_path / "runs",
            "run1",
            options=RunOptions(
                bindings={"secrets.KEY": credential},
                secret_values=[credential],
            ),
        )
    run_dir = tmp_path / "runs" / "run1"
    [entry] = json.loads((run_dir / "00-net" / "network.json").read_text(encoding="utf-8"))
    assert (entry["source"], entry["stepIndex"], entry["status"]) == ("step", 0, 200)
    assert entry["method"] == "POST" and isinstance(entry["startedAt"], float)
    for path in run_dir.rglob("*"):
        if path.is_file() and path.suffix in {".json", ".html", ".yaml", ".txt"}:
            text = path.read_text(encoding="utf-8", errors="replace")
            assert credential not in text, path
            assert received not in text, path


def test_step_and_collector_entries_share_one_started_at_order(tmp_path: Path) -> None:
    from bajutsu.common.orchestrator.types import RunResult
    from bajutsu.common.runner.pipeline import _record_target_evidence

    class _Collector:
        def snapshot_timed(self) -> list[tuple[NetworkExchange, float]]:
            return [
                (NetworkExchange(path="/early", durationMs=0.0), 1.0),
                (NetworkExchange(path="/late", durationMs=0.0), 5.0),
            ]

    lease = _lease(_eff(), Scenario.model_validate({"name": "s", "steps": []}))
    lease.collector = _Collector()  # type: ignore[assignment]
    step = NetworkExchange(path="/step", source="step", durationMs=1000.0)
    result = RunResult(scenario="s", ok=True, steps=[])
    _record_target_evidence(
        result,
        {"": lease},
        RunArtifactWriter(tmp_path, Redactor(None)),
        "00-s",
        multi=False,
        step_exchanges=[(step, 4.0)],
    )
    data = json.loads((tmp_path / "00-s" / "network.json").read_text(encoding="utf-8"))
    assert [d["path"] for d in data] == ["/early", "/step", "/late"]


# --- Unit 4: the readers and the step-row summary ----------------------------------------------


def _failed_http_run(tmp_path: Path) -> Path:
    body = b"first line\nsecond line\nthird line\nfourth line"
    with _serving(_handler_for(403, body)) as port:
        scenario = Scenario.model_validate(
            {
                "name": "net",
                "steps": [{"http": {"url": f"http://127.0.0.1:{port}/items", "status": 200}}],
            }
        )
        run_and_report(_eff(), [scenario], _lease, tmp_path / "runs", "run1")
    return tmp_path / "runs" / "run1"


def test_coverage_skips_step_entries(tmp_path: Path) -> None:
    from bajutsu.analysis.coverage import read_exchanges

    run_dir = _failed_http_run(tmp_path)
    assert (run_dir / "00-net" / "network.json").exists()
    assert read_exchanges(tmp_path / "runs") == []


def test_a_failed_step_row_shows_its_status_and_the_body_start(tmp_path: Path) -> None:
    html = (_failed_http_run(tmp_path) / "report.html").read_text(encoding="utf-8")
    # The jump button: only a step row emits it, unlike the CSS class or a Network entry's index.
    assert 'class="nxjump" type="button" data-nxpanel="net" data-nx="0"' in html
    assert "first line\nsecond line\nthird line…" in html
    # The Result table does not interleave the step's own exchange as an app request row.
    assert "nrow xrow" not in html


def test_the_trace_marks_step_traffic() -> None:
    from bajutsu.analysis.trace import _net_event

    _, desc = _net_event({"method": "GET", "path": "/x", "status": 200, "source": "step"}, 0.0)
    assert desc.endswith("[step]")
    _, app = _net_event({"method": "GET", "path": "/x", "status": 200}, 0.0)
    assert "[step]" not in app


def test_a_setup_exchange_lands_on_its_own_phase_row_in_the_report(tmp_path: Path) -> None:
    # Each phase numbers its outcomes from zero, so setup step 0 and main step 0 share an index.
    with (
        _serving(_handler_for(200, b"setup-body")) as setup_port,
        _serving(_handler_for(200, b"main-body")) as main_port,
    ):
        scenario = Scenario.model_validate(
            {
                "name": "net",
                "setup": [{"http": {"url": f"http://127.0.0.1:{setup_port}/"}}],
                "steps": [{"http": {"url": f"http://127.0.0.1:{main_port}/"}}],
            }
        )
        run_and_report(_eff(), [scenario], _lease, tmp_path / "runs", "run1")
    html = (tmp_path / "runs" / "run1" / "report.html").read_text(encoding="utf-8")
    setup_at, main_at = html.index("setup-body"), html.index("main-body")
    # The setup table renders before the main steps, and each row carries its own body.
    assert setup_at < main_at
    assert html.count("class='genrow httprow'") == 2


def test_a_multi_target_scenario_writes_step_entries_to_the_primary_target(
    tmp_path: Path,
) -> None:
    from bajutsu.common.orchestrator.types import RunResult
    from bajutsu.common.runner.pipeline import _record_target_evidence

    s = Scenario.model_validate({"name": "s", "steps": []})
    result = RunResult(scenario="s", ok=True, steps=[])
    _record_target_evidence(
        result,
        {"app": _lease(_eff(), s), "site": _lease(_eff(), s)},
        RunArtifactWriter(tmp_path, Redactor(None)),
        "00-s",
        multi=True,
        step_exchanges=[(NetworkExchange(path="/step", source="step"), 1.0)],
    )
    assert not (tmp_path / "00-s" / "network.json").exists()
    assert not (tmp_path / "00-s" / "site" / "network.json").exists()
    data = json.loads((tmp_path / "00-s" / "app" / "network.json").read_text(encoding="utf-8"))
    assert [d["path"] for d in data] == ["/step"]


@pytest.mark.parametrize(
    ("url", "got"),
    [
        ("ftp://host/x?token=s3cret", "got scheme 'ftp'"),
        ("host/x?token=s3cret", "got a URL with no `scheme://`"),
        ("user:s3cret@host", "got a URL with no `scheme://`"),
        ("s3cret x://host", "got a URL with no `scheme://`"),
    ],
)
def test_a_rejected_url_is_named_by_its_scheme_alone(url: str, got: str) -> None:
    with pytest.raises(base.SelectorError) as error:
        http_handler._do_http(HttpRequest.model_validate({"url": url}), {})
    message = str(error.value)
    assert message.endswith(got) and "s3cret" not in message
