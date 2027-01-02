"""Tests for `bajutsu worker`'s helpers and its polling loop (BE-0117, BE-0106).

`post_json` is driven against a real loopback HTTP server rather than a mocked `urlopen`, so the
actual urllib request/response path is exercised. The `worker()` loop test substitutes only the
orchestration boundaries the checklist names (`post_json` and `_run_with_heartbeat`) — the HTTP
client and the job executor — so one iteration runs without a live control plane or a real job.
"""

from __future__ import annotations

import json
import logging
import socketserver
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError

import pytest
import typer

from bajutsu.serve import InMemoryLogBus
from bajutsu.serve.capabilities import WORKER_CAPABILITIES_ENV
from bajutsu.serve.cli import worker as worker_mod
from bajutsu.serve.cli import (
    worker_capabilities,
    worker_execution,
    worker_http,
    worker_lease,
    worker_log,
    worker_upload,
    worker_workspace,
)
from bajutsu.serve.cli.worker import worker
from bajutsu.serve.cli.worker_capabilities import _advertised_capabilities
from bajutsu.serve.cli.worker_http import _without_query, get_file, post_json, put_file
from bajutsu.serve.cli.worker_log import _write_console_log
from bajutsu.serve.cli.worker_upload import (
    PresignedWorkerIO,
    _evidence_files,
    _put_tree_files,
    _sign_evidence,
    _upload_evidence,
)
from bajutsu.serve.cli.worker_workspace import _download_baselines
from bajutsu.serve.server import worker_job
from bajutsu.serve.server.db import cancelled_job_result
from bajutsu.serve.state import Job


def _port(server: socketserver.BaseServer) -> int:
    """The bound port of a loopback test server. `server_address` is typed for every address family,
    so the read asserts the (host, port) pair these servers actually bind (BE-0388)."""
    address = server.server_address
    assert isinstance(address, tuple) and len(address) >= 2
    port = address[1]
    assert isinstance(port, int)
    return port


@pytest.fixture(autouse=True)
def _stub_advertised_capabilities(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the worker's startup capability derivation hermetic (BE-0166): stub it to a fixed set so
    no test shells out to real `simctl` or `devicectl` (BE-0468). The derivation itself is covered by
    test_capabilities.py; a test that cares about flag wiring overrides this with its own recorder."""
    monkeypatch.setattr(worker_mod, "_advertised_capabilities", lambda *a, **k: ["platform:ios"])
    monkeypatch.setattr(worker_capabilities, "devicectl_capabilities", lambda **k: set())
    # The per-lease adb read (BE-0518) must not see whatever emulator this machine has running.
    monkeypatch.setattr(worker_mod, "_route_reader", lambda devices, *_a: devices)
    # The command-policy tokens (BE-0492) are covered by test_command_policy.py; stubbing them keeps
    # a lease body independent of whether this machine has Docker.
    monkeypatch.setattr(worker_mod, "_command_policy_tokens_or_exit", lambda *a, **k: [])


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # BaseHTTPRequestHandler's required method name
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length)
        self.server.last_request = {  # type: ignore[attr-defined]
            "path": self.path,
            "authorization": self.headers.get("Authorization"),
            "user_agent": self.headers.get("User-Agent"),
            "body": json.loads(raw) if raw else None,
        }
        status, payload = self.server.routes[self.path]  # type: ignore[attr-defined]
        self.send_response(status)
        if payload is None:
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        # A bytes payload is written verbatim, so a route can answer with a proxy's non-JSON body.
        data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args: Any) -> None:  # silence the default stderr access log
        pass


@contextmanager
def _serving(httpd: ThreadingHTTPServer) -> Iterator[str]:
    thread = threading.Thread(
        target=httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
    )
    thread.start()
    try:
        yield f"http://127.0.0.1:{_port(httpd)}"
    finally:
        httpd.shutdown()
        thread.join()
        httpd.server_close()


@contextmanager
def _server(routes: dict[str, tuple[int, Any]]) -> Iterator[tuple[ThreadingHTTPServer, str]]:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    httpd.routes = routes  # type: ignore[attr-defined]
    httpd.last_request = None  # type: ignore[attr-defined]
    with _serving(httpd) as base:
        yield httpd, base


# --- post_json ---------------------------------------------------------------------------------


def test_post_json_success_with_body() -> None:
    with _server({"/x": (200, {"hello": "world"})}) as (httpd, base):
        code, body = post_json(f"{base}/x", {"a": 1})
        assert code == 200
        assert body == {"hello": "world"}
        assert httpd.last_request["body"] == {"a": 1}  # type: ignore[attr-defined]


def test_post_json_success_empty_body() -> None:
    with _server({"/x": (200, None)}) as (_httpd, base):
        code, body = post_json(f"{base}/x", {})
        assert code == 200
        assert body == {}


def test_post_json_non_json_success_raises_transport_error() -> None:
    """A 2xx carrying a proxy interstitial is a transport error, not a body: every caller already
    handles `URLError`, whereas a `JSONDecodeError` killed the poll loop and a returned string would
    reach code that reads the body as a mapping."""
    with (
        _server({"/x": (200, b"<html>login</html>")}) as (_httpd, base),
        pytest.raises(URLError, match="non-JSON response"),
    ):
        post_json(f"{base}/x", {})


def test_post_json_sends_bearer_token() -> None:
    with _server({"/x": (200, {})}) as (httpd, base):
        post_json(f"{base}/x", {}, token="secret")
        assert httpd.last_request["authorization"] == "Bearer secret"  # type: ignore[attr-defined]


class _RecordingHandler(BaseHTTPRequestHandler):
    """Records every request it receives, whatever the method a redirect turned it into."""

    def _record(self) -> None:
        self.server.seen.append(  # type: ignore[attr-defined]
            (self.command, self.headers.get("Authorization"))
        )
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    def do_GET(self) -> None:  # BaseHTTPRequestHandler's required method name
        self._record()

    def do_POST(self) -> None:  # BaseHTTPRequestHandler's required method name
        self._record()

    def do_PUT(self) -> None:  # BaseHTTPRequestHandler's required method name
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self._record()

    def log_message(self, *args: Any) -> None:
        pass


class _RedirectHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # BaseHTTPRequestHandler's required method name
        self.do_POST()

    def do_PUT(self) -> None:  # BaseHTTPRequestHandler's required method name
        self.do_POST()

    def do_POST(self) -> None:  # BaseHTTPRequestHandler's required method name
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.send_response(self.server.redirect_status)  # type: ignore[attr-defined]
        self.send_header("Location", self.server.redirect_to)  # type: ignore[attr-defined]
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args: Any) -> None:
        pass


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_post_json_refuses_a_redirect_and_keeps_the_token(status: int) -> None:
    """A proxy that redirects the control-plane POST to another host must never be followed: the
    stdlib would replay `Authorization` there. The error names the target, minus its query."""
    other = ThreadingHTTPServer(("127.0.0.1", 0), _RecordingHandler)
    other.seen = []  # type: ignore[attr-defined]
    front = ThreadingHTTPServer(("127.0.0.1", 0), _RedirectHandler)
    front.redirect_status = status  # type: ignore[attr-defined]
    with _serving(other) as other_base, _serving(front) as front_base:
        front.redirect_to = f"{other_base}/login?state=opaque"  # type: ignore[attr-defined]
        with pytest.raises(URLError) as excinfo:
            post_json(f"{front_base}/x", {}, token="secret")
    assert other.seen == []  # type: ignore[attr-defined]
    message = str(excinfo.value)
    assert f"redirect ({status}) to {other_base}/login;" in message
    assert "opaque" not in message
    assert "secret" not in message


def test_get_file_still_follows_a_redirect(tmp_path: Path) -> None:
    """`get_file` keeps following redirects: an S3-compatible store answers a presigned GET with a
    region or bucket redirect, and it carries no `Authorization` to leak, so the reason `post_json`
    refuses does not apply to it."""
    other = ThreadingHTTPServer(("127.0.0.1", 0), _RecordingHandler)
    other.seen = []  # type: ignore[attr-defined]
    front = ThreadingHTTPServer(("127.0.0.1", 0), _RedirectHandler)
    front.redirect_status = 302  # type: ignore[attr-defined]
    dest = tmp_path / "part"
    with _serving(other) as other_base, _serving(front) as front_base:
        front.redirect_to = f"{other_base}/object?X-Amz-Signature=s"  # type: ignore[attr-defined]
        get_file(f"{front_base}/object", dest)
    assert dest.read_bytes() == b"{}"
    assert other.seen == [("GET", None)]  # type: ignore[attr-defined]


def test_without_query_drops_the_query_and_userinfo() -> None:
    """A redirect message quotes URLs, so the parts that can carry a secret never reach it."""
    assert _without_query("https://u:p@s3.example:9000/b/k?X-Amz-Signature=s#f") == (
        "https://s3.example:9000/b/k"
    )


@contextmanager
def _redirecting_store(status: int) -> Iterator[tuple[ThreadingHTTPServer, str, str]]:
    """A store front that redirects every request to a second server, which records what it gets."""
    other = ThreadingHTTPServer(("127.0.0.1", 0), _RecordingHandler)
    other.seen = []  # type: ignore[attr-defined]
    front = ThreadingHTTPServer(("127.0.0.1", 0), _RedirectHandler)
    front.redirect_status = status  # type: ignore[attr-defined]
    with _serving(other) as other_base, _serving(front) as front_base:
        front.redirect_to = f"{other_base}/bucket/key?X-Amz-Signature=target"  # type: ignore[attr-defined]
        yield other, other_base, front_base


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_put_file_reports_a_redirect_with_its_target(status: int, tmp_path: Path) -> None:
    """A presigned PUT the store redirects fails with an error naming the cause and both ends, never
    a bare `HTTPError` with the redirect's status. Neither URL's query (the signature) is quoted."""
    src = tmp_path / "shot.png"
    src.write_bytes(b"png")
    with (
        _redirecting_store(status) as (other, other_base, front_base),
        pytest.raises(URLError) as excinfo,
    ):
        put_file(f"{front_base}/key?X-Amz-Signature=source", src, "image/png")
    assert other.seen == []  # type: ignore[attr-defined]
    assert not isinstance(excinfo.value, HTTPError)
    message = str(excinfo.value)
    assert f"upload to {front_base}/key with a redirect ({status}) to {other_base}/bucket/key;" in (
        message
    )
    assert "X-Amz-Signature" not in message


def test_put_tree_files_logs_the_redirect_target_when_best_effort(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The best-effort evidence copy only logs a failed PUT, so the log line carries the redirect's
    cause; the artifact upload raises the same error and ends the job with it."""
    run = tmp_path / "run"
    run.mkdir()
    (run / "shot.png").write_bytes(b"png")
    with _redirecting_store(307) as (_other, other_base, front_base):
        urls = {"shot.png": f"{front_base}/key?X-Amz-Signature=source"}
        with caplog.at_level("WARNING"):
            assert _put_tree_files(run, urls, best_effort=True) == 0
        assert f"redirect (307) to {other_base}/bucket/key;" in caplog.text
        assert "X-Amz-Signature" not in caplog.text
        with pytest.raises(URLError, match=r"redirect \(307\)"):
            _put_tree_files(run, urls, best_effort=False)


def test_post_json_http_error_non_json_body() -> None:
    """A proxy's error page comes back as text with its status, not a decode error hiding it."""
    with _server({"/x": (403, b"error code: 1010")}) as (_httpd, base):
        code, body = post_json(f"{base}/x", {})
        assert code == 403
        assert body == "error code: 1010"


def test_post_json_names_the_client_in_its_user_agent() -> None:
    """Never urllib's default UA: a Cloudflare-fronted control plane answers `Python-urllib/*` with a
    403 (`error code: 1010`) before the auth gate, so a correctly-tokened worker leases nothing."""
    with _server({"/x": (200, {})}) as (httpd, base):
        post_json(f"{base}/x", {})
        assert httpd.last_request["user_agent"] == "bajutsu-worker"  # type: ignore[attr-defined]


def test_post_json_http_error_with_body() -> None:
    with _server({"/x": (400, {"error": "bad request"})}) as (_httpd, base):
        code, body = post_json(f"{base}/x", {})
        assert code == 400
        assert body == {"error": "bad request"}


def test_post_json_http_error_empty_body() -> None:
    with _server({"/x": (503, None)}) as (_httpd, base):
        code, body = post_json(f"{base}/x", {})
        assert code == 503
        assert body == {}


# --- _write_console_log -------------------------------------------------------------------------


def test_write_console_log_no_run_dir(tmp_path: Path) -> None:
    bus = InMemoryLogBus()
    bus.publish("j1", "line\n")
    bus.close("j1")
    _write_console_log(tmp_path, "missing-run", bus, "j1")  # run dir absent → no-op
    assert not (tmp_path / "runs" / "missing-run" / "console.log").exists()


def test_write_console_log_empty_lines(tmp_path: Path) -> None:
    run_dir = tmp_path / "runs" / "run1"
    run_dir.mkdir(parents=True)
    bus = InMemoryLogBus()
    bus.close("j1")  # closed with no buffered lines → no file written
    _write_console_log(tmp_path, "run1", bus, "j1")
    assert not (run_dir / "console.log").exists()


def test_write_console_log_writes_joined_lines(tmp_path: Path) -> None:
    run_dir = tmp_path / "runs" / "run1"
    run_dir.mkdir(parents=True)
    bus = InMemoryLogBus()
    bus.publish("j1", "first\n")
    bus.publish("j1", "second\n")
    bus.close("j1")  # close so stream() terminates
    _write_console_log(tmp_path, "run1", bus, "j1")
    assert (run_dir / "console.log").read_text(encoding="utf-8") == "first\nsecond\n"


def test_write_console_log_restores_the_newline_the_bus_strips(tmp_path: Path) -> None:
    # `jobs.py` publishes each stdout line with its newline stripped; the replay of console.log
    # splits on newlines, so a joined file with none would come back as one line.
    run_dir = tmp_path / "runs" / "run1"
    run_dir.mkdir(parents=True)
    bus = InMemoryLogBus()
    bus.publish("j1", "step ok")
    bus.publish("j1", "PASS  runs/run1/manifest.json")
    bus.close("j1")
    _write_console_log(tmp_path, "run1", bus, "j1")
    text = (run_dir / "console.log").read_text(encoding="utf-8")
    assert text == "step ok\nPASS  runs/run1/manifest.json\n"


# --- worker() polling loop ----------------------------------------------------------------------


class _StopLoop(Exception):
    """Sentinel raised to break out of worker()'s `while True` after the asserted step."""


class _FakeJob:
    """Stand-in for execute_job_spec's return: view() carries the result the worker posts back."""

    def view(self) -> dict[str, Any]:
        return {"ok": True, "runId": "r1", "lines": ["log\n"]}


def test_worker_rejects_non_positive_intervals() -> None:
    with pytest.raises(typer.BadParameter):
        worker(server_url="http://cp", poll_interval=0, heartbeat_interval=1)
    with pytest.raises(typer.BadParameter):
        worker(server_url="http://cp", poll_interval=1, heartbeat_interval=0)


def test_worker_runs_one_iteration(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # execute_job_spec is mocked (per the BE-0117 design), so _run_with_heartbeat runs for real;
    # the fast fake job finishes before the first heartbeat, so no heartbeat is sent.
    monkeypatch.chdir(tmp_path)  # worker uses cwd for the run tree; keep runs/ isolated
    calls: list[tuple[str, dict[str, Any]]] = []
    leases = 0

    def fake_post(
        url: str, body: dict[str, Any], *, token: str | None = None, timeout: float | None = None
    ) -> tuple[int, Any]:
        nonlocal leases
        calls.append((url, body))
        if url.endswith("/lease"):
            leases += 1
            if leases == 1:
                return 200, {"job_id": "j1", "spec": {"cmd": "run"}}
            raise _StopLoop  # completed one job, polled again — stop
        return 200, {}

    monkeypatch.setattr(worker_http, "post_json", fake_post)
    monkeypatch.setattr(worker_execution, "execute_job_spec", lambda *a, **k: _FakeJob())

    with pytest.raises(_StopLoop):
        worker(server_url="http://cp", poll_interval=1, heartbeat_interval=5, worker_id="w1")

    lease = [c for c in calls if c[0].endswith("/lease")]
    result = [c for c in calls if c[0].endswith("/result")]
    assert lease[0][1] == {
        "worker_id": "w1",
        "capabilities": ["platform:ios"],
        "environment": "local",
    }
    assert leases == 2
    # The result posted back is the job view with its bulky `lines` stripped.
    assert result and result[0][1] == {
        "job_id": "j1",
        "result": {"ok": True, "runId": "r1"},
        "worker_id": "w1",
    }


def test_worker_runs_a_bundle_job_from_the_bundles_own_tree(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A job off an uploaded bundle runs from the bundle's tree, not the worker's bare directory.

    The loop hands that one workspace to the run, the console log, and the evidence upload alike.
    Leaving any of the three on the worker's own directory would upload an empty tree and lose every
    artifact for uploaded-bundle runs, with nothing else in the suite noticing.
    """
    monkeypatch.chdir(tmp_path)
    tree = tmp_path / "extracted"
    tree.mkdir()
    seen: dict[str, Any] = {}
    leases = 0

    def fake_post(
        url: str, body: dict[str, Any], *, token: str | None = None, timeout: float | None = None
    ) -> tuple[int, Any]:
        nonlocal leases
        if url.endswith("/lease"):
            leases += 1
            if leases == 1:
                return 200, {
                    "job_id": "j1",
                    "spec": {"cmd": "run", "bundle": {"id": "a" * 64}},
                    "bundle_urls": {"bundle": "https://signed/bundle"},
                }
            raise _StopLoop
        return 200, {}

    monkeypatch.setattr(worker_http, "post_json", fake_post)
    monkeypatch.setattr(worker_workspace, "_bundle_workspace", lambda *_a, **_k: tree)
    # The console log lands in the runs dir the run wrote: the bundle tree's own (BE-0449).
    monkeypatch.setattr(
        worker_log,
        "_write_run_console_log",
        lambda run_dir, *_a: seen.setdefault("log", run_dir.parent.parent),
    )
    monkeypatch.setattr(
        worker_lease, "_upload_evidence", lambda work, *_a, **_k: seen.setdefault("evidence", work)
    )

    def fake_execute(spec: dict[str, Any], **kwargs: Any) -> _FakeJob:
        seen["run"] = kwargs["cwd"]
        kwargs["before_upload"](Job(id="j1", run_id="r1"))  # the console log, ahead of the upload
        return _FakeJob()

    monkeypatch.setattr(worker_execution, "execute_job_spec", fake_execute)

    with pytest.raises(_StopLoop):
        worker(server_url="http://cp", poll_interval=1, heartbeat_interval=5, worker_id="w1")

    assert seen == {"run": tree, "log": tree, "evidence": tree}


def test_advertised_capabilities_splits_platforms_and_falls_back_to_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # BE-0166: the helper splits --platform into axes and, when --capabilities is empty, reads the
    # override from the env. worker_capabilities is patched so the test never shells out to simctl.
    seen: dict[str, Any] = {}

    def record(
        platforms: Any, *, override: Any = None, run: Any = None, routes: Any = ()
    ) -> set[str]:
        seen["platforms"] = list(platforms)
        seen["override"] = override
        return {"platform:ios", "platform:web"}

    monkeypatch.setattr(worker_capabilities, "worker_capabilities", record)
    monkeypatch.setenv(WORKER_CAPABILITIES_ENV, "ios18")
    caps = _advertised_capabilities("ios, web", "", None, "darwin")  # empty flag → env applies
    assert seen == {"platforms": ["ios", "web"], "override": "ios18"}
    # Sorted, with the host (BE-0450), the run-intent token (BE-0484), and the build token of each
    # platform it runs whose app the default worker.yaml builds added.
    assert caps == [
        "build:ios",
        "host:darwin",
        "job:run-intent",
        "platform:ios",
        "platform:web",
    ]


def test_advertised_capabilities_rejects_an_unknown_platform() -> None:
    # BE-0166: a typo'd --platform fails loudly rather than silently advertising a token no job
    # requires (which would leave the worker leasing nothing forever).
    with pytest.raises(typer.BadParameter):
        _advertised_capabilities("iso", "")


def test_worker_advertises_capabilities_on_every_lease(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # BE-0166: the advertised set (computed once at startup) is sent on every lease so the control
    # plane routes only servable jobs to this worker. The recorder overrides the autouse stub.
    monkeypatch.chdir(tmp_path)
    seen: dict[str, Any] = {}

    def record_caps(platform: str, capabilities: str, _environment: str) -> list[str]:
        seen["platform"] = platform
        seen["capabilities"] = capabilities
        return ["beta", "platform:web"]

    monkeypatch.setattr(worker_mod, "_advertised_capabilities", record_caps)

    lease_body: dict[str, Any] = {}

    def fake_post(
        url: str, body: dict[str, Any], *, token: str | None = None, timeout: float | None = None
    ) -> tuple[int, Any]:
        if url.endswith("/lease"):
            lease_body.update(body)
            raise _StopLoop  # asserted the first poll's body — stop
        return 200, {}

    monkeypatch.setattr(worker_http, "post_json", fake_post)
    with pytest.raises(_StopLoop):
        worker(
            server_url="http://cp",
            poll_interval=1,
            heartbeat_interval=5,
            worker_id="w1",
            platform="web",
            capabilities="beta",
        )

    assert seen == {"platform": "web", "capabilities": "beta"}  # flags flow into the derivation
    assert lease_body == {
        "worker_id": "w1",
        "capabilities": ["beta", "platform:web"],
        "environment": "local",
    }


def test_worker_logs_result_post_failure(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(worker_lease, "_RESULT_RETRY_SECONDS", 0.0)
    leases = 0

    def fake_post(
        url: str, body: dict[str, Any], *, token: str | None = None, timeout: float | None = None
    ) -> tuple[int, Any]:
        nonlocal leases
        if url.endswith("/lease"):
            leases += 1
            if leases == 1:
                return 200, {"job_id": "j1", "spec": {"cmd": "run"}}
            raise _StopLoop
        if url.endswith("/result"):
            raise URLError("control plane down")  # swallowed; the worker keeps going
        return 200, {}

    monkeypatch.setattr(worker_http, "post_json", fake_post)
    monkeypatch.setattr(worker_execution, "execute_job_spec", lambda *a, **k: _FakeJob())

    with pytest.raises(_StopLoop):
        worker(server_url="http://cp", poll_interval=1, heartbeat_interval=5, worker_id="w1")
    assert leases == 2


def test_worker_idle_polls_when_no_job(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(worker_http, "post_json", lambda *a, **k: (204, {}))

    def stop_sleep(_seconds: float) -> None:
        raise _StopLoop

    monkeypatch.setattr(time, "sleep", stop_sleep)
    with pytest.raises(_StopLoop):
        worker(server_url="http://cp", poll_interval=1, heartbeat_interval=1)


def test_worker_reports_a_refused_lease(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A refused lease says so — a blocked or unauthenticated worker must not read as an idle queue."""
    monkeypatch.setattr(worker_http, "post_json", lambda *a, **k: (403, "error code: 1010\n"))
    sleeps = 0

    def stop_sleep(_seconds: float) -> None:
        nonlocal sleeps
        sleeps += 1
        if sleeps > 1:  # let the first refusal poll on, so the loop is shown to keep going
            raise _StopLoop

    monkeypatch.setattr(time, "sleep", stop_sleep)
    with caplog.at_level(logging.WARNING, logger="bajutsu.worker"), pytest.raises(_StopLoop):
        worker(server_url="http://cp", poll_interval=1, heartbeat_interval=1)
    assert "403" in caplog.text
    assert "1010" in caplog.text


def test_worker_retries_after_lease_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def failing_post(*a: Any, **k: Any) -> tuple[int, Any]:
        raise URLError("connection refused")

    monkeypatch.setattr(worker_http, "post_json", failing_post)

    def stop_sleep(_seconds: float) -> None:
        raise _StopLoop

    monkeypatch.setattr(time, "sleep", stop_sleep)
    with pytest.raises(_StopLoop):
        worker(server_url="http://cp", poll_interval=1, heartbeat_interval=1)


def test_worker_abandons_reclaimed_job(monkeypatch: pytest.MonkeyPatch) -> None:
    leases = 0

    def fake_post(
        url: str, body: dict[str, Any], *, token: str | None = None, timeout: float | None = None
    ) -> tuple[int, Any]:
        nonlocal leases
        if url.endswith("/lease"):
            leases += 1
            if leases == 1:
                return 200, {"job_id": "j1", "spec": {"cmd": "run"}}
            raise _StopLoop  # second poll — stop after the abandon path ran once
        return 200, {}

    monkeypatch.setattr(worker_http, "post_json", fake_post)
    # abandoned=True → worker drops the result and continues to the next lease poll.
    monkeypatch.setattr(worker_mod, "_run_with_heartbeat", lambda *a, **k: ({}, True, Path()))

    with pytest.raises(_StopLoop):
        worker(server_url="http://cp", poll_interval=1, heartbeat_interval=1)
    assert leases == 2


def test_worker_leaves_a_transient_bundle_fetch_to_lapse(monkeypatch: pytest.MonkeyPatch) -> None:
    # A `None` result means the bundle fetch failed transiently: nothing is posted, and the worker
    # moves straight to its next lease poll rather than reporting a permanent failure.
    leases = 0
    posted = []

    def fake_post(
        url: str, body: dict[str, Any], *, token: str | None = None, timeout: float | None = None
    ) -> tuple[int, Any]:
        nonlocal leases
        if url.endswith("/lease"):
            leases += 1
            if leases == 1:
                return 200, {"job_id": "j1", "spec": {"cmd": "run"}}
            raise _StopLoop
        posted.append((url, body))
        return 200, {}

    monkeypatch.setattr(worker_http, "post_json", fake_post)
    monkeypatch.setattr(worker_mod, "_run_with_heartbeat", lambda *a, **k: (None, False, Path()))

    with pytest.raises(_StopLoop):
        worker(server_url="http://cp", poll_interval=1, heartbeat_interval=1)
    assert leases == 2
    assert posted == []  # no /result call for a transient failure


def test_worker_hands_the_leases_override_urls_to_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    # The lease signs `binary_url` / `scenarios_url` for a job naming overrides (BE-0431); dropping
    # them here would fail every such job with "the lease signed no url".
    leases = 0
    seen: dict[str, Any] = {}

    def fake_post(
        url: str, body: dict[str, Any], *, token: str | None = None, timeout: float | None = None
    ) -> tuple[int, Any]:
        nonlocal leases
        if url.endswith("/lease"):
            leases += 1
            if leases == 1:
                return 200, {
                    "job_id": "j1",
                    "spec": {"cmd": "run"},
                    "binary_url": "https://signed/binary",
                    "scenarios_url": "https://signed/scenarios",
                }
            raise _StopLoop
        return 200, {}

    def fake_run(*_a: Any, **kwargs: Any) -> tuple[dict[str, Any], bool, Path]:
        seen.update(kwargs)
        return {}, True, Path()

    monkeypatch.setattr(worker_http, "post_json", fake_post)
    monkeypatch.setattr(worker_mod, "_run_with_heartbeat", fake_run)

    with pytest.raises(_StopLoop):
        worker(server_url="http://cp", poll_interval=1, heartbeat_interval=1)
    assert seen["override_urls"] == {
        "binary": "https://signed/binary",
        "scenarios": "https://signed/scenarios",
    }


# --- _run_with_heartbeat ------------------------------------------------------------------------


def _run_hb(
    tmp_path: Path, *, bundle_urls: Any = None, spec: dict[str, Any] | None = None
) -> tuple[dict[str, Any] | None, bool, Path]:
    return worker_execution._run_with_heartbeat(
        spec if spec is not None else {"cmd": "run"},
        job_id="j1",
        work=tmp_path,
        bundle_urls=bundle_urls,
        bus=InMemoryLogBus(),
        url="http://cp",
        worker_id="w1",
        auth_token=None,
        heartbeat_interval=0.02,
        io=None,
    )


def test_run_with_heartbeat_normal_completion(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Stub post_json so that if the fast job somehow outlives the short join timeout, the stray
    # heartbeat stays in-process rather than reaching out to http://cp/… — keeps the test hermetic.
    monkeypatch.setattr(worker_http, "post_json", lambda *a, **k: (200, {}))
    monkeypatch.setattr(worker_execution, "execute_job_spec", lambda *a, **k: _FakeJob())
    result, abandoned, job_work = _run_hb(tmp_path)
    assert abandoned is False
    assert result == {"ok": True, "runId": "r1"}  # `lines` popped before return
    assert job_work == tmp_path  # a job with no bundle runs from the worker's own directory


def test_run_with_heartbeat_job_exception(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(worker_http, "post_json", lambda *a, **k: (200, {}))  # keep hermetic

    def boom(*a: Any, **k: Any) -> Any:
        raise RuntimeError("job blew up")

    monkeypatch.setattr(worker_execution, "execute_job_spec", boom)
    result, abandoned, _job_work = _run_hb(tmp_path)
    assert abandoned is False
    assert result is not None
    assert result["ok"] is False
    assert "job blew up" in result["error"]


def test_run_with_heartbeat_reclaimed_on_409(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    release = threading.Event()

    def slow_exec(*a: Any, **k: Any) -> _FakeJob:
        release.wait(2.0)  # stay alive until the heartbeat fires
        return _FakeJob()

    monkeypatch.setattr(worker_execution, "execute_job_spec", slow_exec)

    def hb_409(
        url: str, body: dict[str, Any], *, token: str | None = None, timeout: float | None = None
    ) -> tuple[int, Any]:
        release.set()  # let the job finish so the follow-up join() returns
        # Asserted, not merely accepted: deleting the kwarg would otherwise leave the suite green
        # (`_run_with_heartbeat`'s heartbeat POST carries why it is bounded). `_run_hb` passes 0.02.
        assert timeout == 0.02
        return 409, {}  # the control plane reclaimed the lease

    monkeypatch.setattr(worker_http, "post_json", hb_409)
    _result, abandoned, _job_work = _run_hb(tmp_path)
    assert abandoned is True


def test_run_with_heartbeat_survives_heartbeat_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    release = threading.Event()

    def slow_exec(*a: Any, **k: Any) -> _FakeJob:
        release.wait(2.0)
        return _FakeJob()

    monkeypatch.setattr(worker_execution, "execute_job_spec", slow_exec)

    def hb_error(
        url: str, body: dict[str, Any], *, token: str | None = None, timeout: float | None = None
    ) -> tuple[int, Any]:
        release.set()
        raise URLError("heartbeat dropped")  # logged and retried, not fatal

    monkeypatch.setattr(worker_http, "post_json", hb_error)
    _result, abandoned, _job_work = _run_hb(tmp_path)
    assert abandoned is False


def test_run_with_heartbeat_covers_the_bundle_fetch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # The bundle fetch used to run before this function was ever called, so nothing renewed the
    # lease while it downloaded. It now runs on the same background thread as the job itself, so a
    # slow fetch heartbeats exactly like a slow run — proven here by a reclaim (409) arriving while
    # `_bundle_workspace` is still the thread's only work.
    release = threading.Event()

    def slow_workspace(work: Path, spec: dict[str, Any], urls: Any) -> Path:
        release.wait(2.0)  # stay alive until the heartbeat fires
        return work

    monkeypatch.setattr(worker_workspace, "_bundle_workspace", slow_workspace)
    # Keep the real executor out of reach: if `release.wait` ever times out on a slow runner, the
    # thread would otherwise fall into `subprocess.Popen` with a spec that carries no `cmd`.
    monkeypatch.setattr(worker_execution, "execute_job_spec", lambda *a, **k: _FakeJob())

    def hb_409(
        url: str, body: dict[str, Any], *, token: str | None = None, timeout: float | None = None
    ) -> tuple[int, Any]:
        release.set()
        return 409, {}

    monkeypatch.setattr(worker_http, "post_json", hb_409)
    _result, abandoned, _job_work = _run_hb(
        tmp_path, bundle_urls={"bundle": "https://signed/bundle"}, spec={"bundle": {"id": "a" * 64}}
    )
    assert abandoned is True


def test_run_with_heartbeat_never_starts_the_run_once_the_lease_is_lost_mid_fetch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A reclaim seen while the fetch is still running must stop the run from starting at all.

    Moving the fetch under the heartbeat (the test above) makes a 409 observable before the run
    ever begins — but observing it is not enough on its own: without the `lost` event, this thread
    would walk from the finished fetch straight into `execute_job_spec`, installing the app and
    driving the device beside whichever worker won the re-lease, and only discard the result
    afterward. Pinned here by asserting `execute_job_spec` is never called at all.
    """
    started = threading.Event()

    def slow_workspace(work: Path, spec: dict[str, Any], urls: Any) -> Path:
        # Deliberately *not* keyed off the heartbeat: it would fire before the main thread
        # runs `lost.set()`, so waking on it would leave this thread racing that assignment. No
        # signal exists after `lost.set()` either — the only hook is inside `post_json`, which
        # returns first — so bound the fetch by a wait nothing ever sets, long enough (25 times
        # `_run_hb`'s 0.02 interval) that the 409 and the `lost.set()` behind it have both landed.
        threading.Event().wait(0.5)
        return work

    def recording_execute(spec: dict[str, Any], **kwargs: Any) -> _FakeJob:
        started.set()  # would prove the bug if this ever fires
        return _FakeJob()

    monkeypatch.setattr(worker_workspace, "_bundle_workspace", slow_workspace)
    monkeypatch.setattr(worker_execution, "execute_job_spec", recording_execute)

    def hb_409(
        url: str, body: dict[str, Any], *, token: str | None = None, timeout: float | None = None
    ) -> tuple[int, Any]:
        return 409, {}

    monkeypatch.setattr(worker_http, "post_json", hb_409)
    _result, abandoned, _job_work = _run_hb(
        tmp_path, bundle_urls={"bundle": "https://signed/bundle"}, spec={"bundle": {"id": "a" * 64}}
    )
    assert abandoned is True
    assert not started.is_set()


def test_run_with_heartbeat_cancels_the_job_on_a_heartbeat_cancel(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A heartbeat answering ``cancel: true`` makes the worker cancel its own `Job` (BE-0449).

    The flag repeats on every beat while the row stays leased, so the cancel must be delivered once:
    a second graceful stop would restart the run's grace window.
    """
    job = Job(id="j1", cmd=["bajutsu", "run"])
    cancelled: list[Job] = []
    # Set on the second beat: by then the first beat's cancel has been relayed, and a repeat of the
    # flag has reached the worker while the run is still going.
    repeated = threading.Event()

    def fake_cancel(target: Job) -> bool:
        cancelled.append(target)
        target.cancelled = True
        return True

    def running_execute(spec: dict[str, Any], **kwargs: Any) -> Job:
        kwargs["on_job"](job)  # hand the job over before it runs, as execute_job_spec does
        assert repeated.wait(2.0)  # stay alive until the flag has come back more than once
        job.status = "done"
        return job

    beats = 0

    def hb_cancel(
        url: str, body: dict[str, Any], *, token: str | None = None, timeout: float | None = None
    ) -> tuple[int, Any]:
        nonlocal beats
        beats += 1
        if beats == 2:
            repeated.set()
        return 200, {"ok": True, "cancel": True}

    monkeypatch.setattr(worker_job, "cancel_job", fake_cancel)
    monkeypatch.setattr(worker_execution, "execute_job_spec", running_execute)
    monkeypatch.setattr(worker_http, "post_json", hb_cancel)
    result, abandoned, _job_work = _run_hb(tmp_path)
    assert abandoned is False
    assert repeated.is_set()
    assert cancelled == [job]
    assert result is not None and result["cancelled"] is True and result["ok"] is False


def test_run_with_heartbeat_skips_the_run_when_cancelled_during_the_fetch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # A cancel that lands while the bundle downloads stops the run before it touches the device,
    # and the worker reports the same cancelled result the server records for a queued cancel.
    started = threading.Event()
    relayed = threading.Event()
    beats = 0

    def slow_workspace(work: Path, spec: dict[str, Any], urls: Any) -> Path:
        assert relayed.wait(2.0)  # the fetch outlasts the beat that carried the cancel
        return work

    def recording_execute(spec: dict[str, Any], **kwargs: Any) -> _FakeJob:
        started.set()
        return _FakeJob()

    def hb_cancel(
        url: str, body: dict[str, Any], *, token: str | None = None, timeout: float | None = None
    ) -> tuple[int, Any]:
        nonlocal beats
        beats += 1
        if beats == 2:  # the first beat's cancel has been relayed by the time a second is sent
            relayed.set()
        return 200, {"ok": True, "cancel": True}

    monkeypatch.setattr(worker_workspace, "_bundle_workspace", slow_workspace)
    monkeypatch.setattr(worker_execution, "execute_job_spec", recording_execute)
    monkeypatch.setattr(worker_http, "post_json", hb_cancel)
    result, abandoned, _job_work = _run_hb(
        tmp_path, bundle_urls={"bundle": "https://signed/bundle"}, spec={"bundle": {"id": "a" * 64}}
    )
    assert abandoned is False
    assert result == cancelled_job_result("j1")
    assert not started.is_set()


def test_cancel_relay_delivers_a_cancel_that_arrived_before_the_job() -> None:
    relay = worker_job.CancelRelay()
    relay.request()
    relay.request()  # repeated beats are idempotent
    job = Job(id="j1", cmd=["bajutsu", "run"])
    relay.bind(job)
    assert job.cancelled is True
    assert job.lines == ["cancelled"]


def test_run_with_heartbeat_leaves_a_transient_fetch_failure_to_lapse(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # A reset connection partway through the fetch is transient: another worker (or this one, a
    # minute later) would likely succeed, so nothing is posted and the lease is left to lapse.
    def failing_workspace(work: Path, spec: dict[str, Any], urls: Any) -> Path:
        raise worker_workspace._TransientFetch("could not fetch bundle: connection reset")

    monkeypatch.setattr(worker_workspace, "_bundle_workspace", failing_workspace)
    monkeypatch.setattr(worker_http, "post_json", lambda *a, **k: (200, {}))
    result, abandoned, _job_work = _run_hb(
        tmp_path, bundle_urls={"bundle": "https://signed/bundle"}, spec={"bundle": {"id": "a" * 64}}
    )
    assert result is None
    assert abandoned is False


def test_run_with_heartbeat_reports_a_permanent_fetch_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # An invalid bundle id is permanent: no worker could ever start this job, so it is reported
    # failed rather than left for the queue to keep re-leasing forever.
    monkeypatch.setattr(worker_http, "post_json", lambda *a, **k: (200, {}))
    result, abandoned, _job_work = _run_hb(
        tmp_path, bundle_urls={}, spec={"bundle": {"id": "not-a-digest"}}
    )
    assert abandoned is False
    assert result is not None
    assert result["ok"] is False
    assert "invalid bundle id" in result["error"]


# --- evidence upload (presigned PUT) ------------------------------------------------------------


class _EvidenceHandler(BaseHTTPRequestHandler):
    """A control plane + object store in one: POST upload-urls signs URLs pointing back here, and
    PUT stores the body. `put_fail` keys respond 500 so the best-effort path is exercised."""

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        self.server.url_requests.append(body)  # type: ignore[attr-defined]
        base = f"http://127.0.0.1:{_port(self.server)}"
        override = self.server.url_override  # type: ignore[attr-defined]
        urls_response = self.server.urls_response  # type: ignore[attr-defined]
        if urls_response is not None:  # return a caller-fixed (possibly malformed) `urls` value
            urls: Any = urls_response
        else:
            urls = {rel: (override or f"{base}/put/{rel}") for rel in body.get("files", [])}
        data = json.dumps({"urls": urls}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_PUT(self) -> None:
        length = int(self.headers.get("Content-Length", 0))
        data = self.rfile.read(length)
        key = self.path[len("/put/") :]
        if key in self.server.put_fail:  # type: ignore[attr-defined]
            self.send_response(500)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.server.puts[key] = {  # type: ignore[attr-defined]
            "body": data,
            "content_type": self.headers.get("Content-Type"),
        }
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args: Any) -> None:
        pass


@contextmanager
def _evidence_server(
    put_fail: set[str] | None = None,
    url_override: str | None = None,
    urls_response: Any = None,
) -> Iterator[tuple[Any, str]]:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _EvidenceHandler)
    httpd.puts = {}  # type: ignore[attr-defined]
    httpd.url_requests = []  # type: ignore[attr-defined]
    httpd.put_fail = put_fail or set()  # type: ignore[attr-defined]
    httpd.url_override = url_override  # type: ignore[attr-defined]
    httpd.urls_response = urls_response  # type: ignore[attr-defined]
    thread = threading.Thread(
        target=httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
    )
    thread.start()
    try:
        yield httpd, f"http://127.0.0.1:{_port(httpd)}"
    finally:
        httpd.shutdown()
        httpd.server_close()  # close the listening socket so tests don't leak file descriptors
        thread.join()


def _run_tree(work: Path, run_id: str) -> Path:
    run = work / "runs" / run_id
    (run / "00-login").mkdir(parents=True)
    (run / "00-login" / "after.png").write_bytes(b"\x89PNG")
    (run / "manifest.json").write_text("{}", encoding="utf-8")
    return run


def test_evidence_files_lists_relative_paths_and_skips_symlinks(tmp_path: Path) -> None:
    run = _run_tree(tmp_path, "r1")
    secret = tmp_path / "secret.txt"
    secret.write_text("nope")
    (run / "link.txt").symlink_to(secret)
    assert _evidence_files(run) == ["00-login/after.png", "manifest.json"]


def _sign_and_upload(work: Path, run_id: str, *, url: str, evidence_prefix: str = "") -> None:
    urls = _sign_evidence(
        work,
        run_id,
        url=url,
        auth_token=None,
        job_id="j1",
        worker_id="w1",
        evidence_prefix=evidence_prefix,
    )
    _upload_evidence(work, run_id, urls=urls)


def test_upload_evidence_puts_each_file_with_its_content_type(tmp_path: Path) -> None:
    _run_tree(tmp_path, "r1")
    with _evidence_server() as (httpd, base):
        _sign_and_upload(tmp_path, "r1", url=base, evidence_prefix="main/")
    puts = httpd.puts
    assert set(puts) == {"00-login/after.png", "manifest.json"}
    assert puts["00-login/after.png"]["body"] == b"\x89PNG"
    assert puts["00-login/after.png"]["content_type"] == "image/png"
    assert puts["manifest.json"]["content_type"] == "application/json"
    # The worker names its lease, and relays the run's file list and the per-run prefix.
    req = httpd.url_requests[0]
    assert (req["job_id"], req["worker_id"]) == ("j1", "w1")
    assert req["evidence_prefix"] == "main/"
    assert sorted(req["files"]) == ["00-login/after.png", "manifest.json"]


def test_upload_evidence_is_a_noop_without_a_run_dir(tmp_path: Path) -> None:
    with _evidence_server() as (httpd, base):
        _sign_and_upload(tmp_path, "missing", url=base)
    assert httpd.url_requests == []


def test_upload_evidence_survives_a_per_file_put_failure(tmp_path: Path) -> None:
    # A failed PUT must warn and move on — the run's verdict is already final (BE-0110).
    _run_tree(tmp_path, "r1")
    with _evidence_server(put_fail={"00-login/after.png"}) as (httpd, base):
        _sign_and_upload(tmp_path, "r1", url=base)
    puts = httpd.puts
    assert set(puts) == {"manifest.json"}  # the good file still uploaded


def test_upload_evidence_does_not_raise_on_a_malformed_signed_url(tmp_path: Path) -> None:
    # A malformed URL from the endpoint raises ValueError in urlopen; it must be caught, not crash
    # the worker (BE-0110 best-effort).
    _run_tree(tmp_path, "r1")
    with _evidence_server(url_override="not a url") as (_httpd, base):
        _sign_and_upload(tmp_path, "r1", url=base)  # no raise


def test_upload_evidence_ignores_a_non_dict_urls_response(tmp_path: Path) -> None:
    # A malformed `urls` (not a dict) must not crash the worker on `.items()`.
    _run_tree(tmp_path, "r1")
    with _evidence_server(urls_response=["nope"]) as (httpd, base):
        _sign_and_upload(tmp_path, "r1", url=base)
    assert httpd.puts == {}


def test_upload_evidence_skips_a_key_that_escapes_the_run_dir(tmp_path: Path) -> None:
    # A returned key that resolves outside the run dir must be skipped, never PUT.
    _run_tree(tmp_path, "r1")
    with _evidence_server() as (httpd, base):
        httpd.urls_response = {
            "../../escape.txt": f"{base}/put/escape",
            "manifest.json": f"{base}/put/manifest.json",
        }
        _sign_and_upload(tmp_path, "r1", url=base)
    puts = httpd.puts
    assert set(puts) == {"manifest.json"}  # the escaping key was skipped


def test_a_finished_job_signs_evidence_before_it_posts_the_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The endpoint signs only under a lease, which the result post ends.
    _run_tree(tmp_path, "r1")
    posted: list[str] = []

    def post(url: str, body: dict[str, Any], **_kwargs: Any) -> tuple[int, Any]:
        posted.append(url)
        return 200, {"urls": {}}

    monkeypatch.setattr(worker_http, "post_json", post)
    worker_lease._finish_job(
        url="http://cp",
        auth_token=None,
        worker_id="w1",
        job_id="j1",
        spec={},
        outcome=({"ok": True, "runId": "r1"}, False, tmp_path),
    )
    assert posted == ["http://cp/api/runs/r1/upload-urls", "http://cp/api/worker/result"]


def test_signing_evidence_leaves_the_result_post_inside_the_lease() -> None:
    # Heartbeats have stopped by then, so everything up to the last result try shares the lease.
    backoff = sum(
        worker_lease._RESULT_RETRY_SECONDS * 2**n for n in range(worker_lease._RESULT_ATTEMPTS - 1)
    )
    worst = (
        worker_log._LOG_FINAL_FLUSH_BUDGET
        + worker_upload._EVIDENCE_SIGN_TIMEOUT
        + worker_lease._RESULT_ATTEMPTS * worker_lease._RESULT_TIMEOUT_SECONDS
        + backoff
    )
    assert worst < 90  # the 120 s lease less a heartbeat interval


# --- PresignedWorkerIO: artifact / scenario upload + baseline download (BE-0160) ----------------


class _WorkerIOHandler(BaseHTTPRequestHandler):
    """A control plane + object store in one for the worker-I/O paths: POST artifact-urls/scenario-url
    signs URLs pointing back here, PUT stores the body, GET serves a seeded baseline. `put_fail` keys
    respond 500 so the fail-loud artifact path is exercised."""

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        self.server.requests.append((self.path, body))  # type: ignore[attr-defined]
        status = self.server.post_status  # type: ignore[attr-defined]  # forces a non-200, to test fail-loud
        if status != 200:
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        base = f"http://127.0.0.1:{_port(self.server)}"
        if self.path.endswith("/scenario-url"):
            # `scenario_url` None models a 200 response missing its `url` (a malformed control plane).
            payload: Any = {"url": self.server.scenario_url}  # type: ignore[attr-defined]
            if payload["url"] == "@self":
                payload["url"] = f"{base}/put/{body['app']}/{body['ref']}"
        else:  # artifact-urls
            payload = {"urls": {rel: f"{base}/put/{rel}" for rel in body.get("files", [])}}
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_PUT(self) -> None:
        length = int(self.headers.get("Content-Length", 0))
        data = self.rfile.read(length)
        key = self.path[len("/put/") :]
        if key in self.server.put_fail:  # type: ignore[attr-defined]
            self.send_response(500)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.server.puts[key] = data  # type: ignore[attr-defined]
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        key = self.path[len("/get/") :]
        data = self.server.gets.get(key)  # type: ignore[attr-defined]
        if data is None:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args: Any) -> None:
        pass


@contextmanager
def _worker_io_server(
    put_fail: set[str] | None = None, *, post_status: int = 200, scenario_url: Any = "@self"
) -> Iterator[tuple[Any, str]]:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _WorkerIOHandler)
    httpd.requests = []  # type: ignore[attr-defined]
    httpd.puts = {}  # type: ignore[attr-defined]
    httpd.gets = {}  # type: ignore[attr-defined]
    httpd.put_fail = put_fail or set()  # type: ignore[attr-defined]
    httpd.post_status = post_status  # type: ignore[attr-defined]
    httpd.scenario_url = scenario_url  # type: ignore[attr-defined]  # "@self" = a live PUT URL
    thread = threading.Thread(
        target=httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
    )
    thread.start()
    try:
        yield httpd, f"http://127.0.0.1:{_port(httpd)}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join()


def _io(base: str, *, baseline_urls: Any = None) -> PresignedWorkerIO:
    return PresignedWorkerIO(
        url=base, auth_token=None, job_id="j1", worker_id="w1", baseline_urls=baseline_urls
    )


def test_presigned_io_uploads_the_run_tree_over_signed_urls(tmp_path: Path) -> None:
    # The worker asks the control plane for artifact PUT URLs (relaying only its job + run ids and
    # relative file list) and uploads each file — with no cloud credentials of its own (BE-0160).
    _run_tree(tmp_path, "r1")
    with _worker_io_server() as (httpd, base):
        _io(base).upload_run(tmp_path, "r1")
    assert set(httpd.puts) == {"00-login/after.png", "manifest.json"}
    path, body = httpd.requests[0]
    assert path == "/api/worker/artifact-urls"
    assert body["job_id"] == "j1" and body["run_id"] == "r1"
    assert sorted(body["files"]) == ["00-login/after.png", "manifest.json"]


def test_presigned_io_upload_run_raises_on_a_put_failure(tmp_path: Path) -> None:
    # Artifact upload feeds the report, so a failed PUT must fail the job loudly, not be swallowed
    # (unlike the best-effort post-verdict evidence upload) — determinism-first (BE-0160). The failed
    # PUT surfaces as the underlying HTTP error, not a swallowed no-op.
    _run_tree(tmp_path, "r1")
    with _worker_io_server(put_fail={"manifest.json"}) as (_httpd, base), pytest.raises(HTTPError):
        _io(base).upload_run(tmp_path, "r1")


def test_presigned_io_upload_run_is_a_noop_without_a_run_dir(tmp_path: Path) -> None:
    with _worker_io_server() as (httpd, base):
        _io(base).upload_run(tmp_path, "missing")
    assert httpd.requests == []


def test_presigned_io_upload_run_raises_on_a_non_200_urls_response(tmp_path: Path) -> None:
    # A non-200 from the artifact-urls endpoint means the report can't be stored: fail loud.
    _run_tree(tmp_path, "r1")
    with _worker_io_server(post_status=500) as (_httpd, base), pytest.raises(RuntimeError):
        _io(base).upload_run(tmp_path, "r1")


def test_presigned_io_saves_the_authored_scenario(tmp_path: Path) -> None:
    out = tmp_path / "scenarios" / "login.yaml"
    out.parent.mkdir(parents=True)
    out.write_text("- name: login\n  steps: []\n", encoding="utf-8")
    with _worker_io_server() as (httpd, base):
        _io(base).save_scenario(tmp_path, "scenarios/login.yaml", "demo", "login.yaml")
    assert httpd.puts["demo/login.yaml"] == b"- name: login\n  steps: []\n"
    path, body = httpd.requests[0]
    assert path == "/api/worker/scenario-url"
    assert body == {"job_id": "j1", "worker_id": "w1", "app": "demo", "ref": "login.yaml"}


def test_presigned_io_save_scenario_confines_to_the_workspace(tmp_path: Path) -> None:
    # A crafted out_path escaping the workspace must not read & upload a host file (defensive).
    secret = tmp_path / "secret.yaml"
    secret.write_text("secret", encoding="utf-8")
    ws = tmp_path / "ws"
    ws.mkdir()
    with _worker_io_server() as (httpd, base):
        _io(base).save_scenario(ws, "../secret.yaml", "demo", "stolen.yaml")
    assert httpd.requests == []  # nothing requested or uploaded


def test_presigned_io_save_scenario_raises_when_the_authored_file_is_missing(
    tmp_path: Path,
) -> None:
    # A `record` that reached save with no output file must fail loudly, not report a phantom success.
    with (
        _worker_io_server() as (httpd, base),
        pytest.raises(RuntimeError, match="authored no scenario"),
    ):
        _io(base).save_scenario(tmp_path, "scenarios/login.yaml", "demo", "login.yaml")
    assert httpd.requests == []  # no URL requested for a phantom file


def test_presigned_io_save_scenario_raises_on_a_non_200(tmp_path: Path) -> None:
    out = tmp_path / "scenarios" / "login.yaml"
    out.parent.mkdir(parents=True)
    out.write_text("- name: login\n", encoding="utf-8")
    with _worker_io_server(post_status=500) as (_httpd, base), pytest.raises(RuntimeError):
        _io(base).save_scenario(tmp_path, "scenarios/login.yaml", "demo", "login.yaml")


def test_presigned_io_save_scenario_raises_when_no_url_returned(tmp_path: Path) -> None:
    # A 200 that omits the signed URL is a malformed control plane: fail loud, don't skip the save.
    out = tmp_path / "scenarios" / "login.yaml"
    out.parent.mkdir(parents=True)
    out.write_text("- name: login\n", encoding="utf-8")
    with _worker_io_server(scenario_url=None) as (_httpd, base), pytest.raises(RuntimeError):
        _io(base).save_scenario(tmp_path, "scenarios/login.yaml", "demo", "login.yaml")


def test_presigned_io_downloads_baselines_and_clears_stale(tmp_path: Path) -> None:
    with _worker_io_server() as (httpd, base):
        httpd.gets["home.png"] = b"\x89PNG"
        # A stale baseline from a previous job in the reused workspace must be cleared first.
        (tmp_path / "baselines").mkdir()
        (tmp_path / "baselines" / "stale.png").write_bytes(b"old")
        _io(base, baseline_urls={"home.png": f"{base}/get/home.png"}).download_baselines(tmp_path)
    assert (tmp_path / "baselines" / "home.png").read_bytes() == b"\x89PNG"
    assert not (tmp_path / "baselines" / "stale.png").exists()  # cleared before re-materialize


def test_download_baselines_raises_on_a_name_that_escapes_the_dir(tmp_path: Path) -> None:
    # A hostile baseline name resolving outside work/baselines is a broken/hostile lease: fail loud
    # and never write outside the dir (the control plane only ever signs safe names).
    with _worker_io_server() as (httpd, base):
        httpd.gets["escape"] = b"nope"
        with pytest.raises(RuntimeError, match="escapes"):
            _download_baselines(tmp_path, {"../../escape.png": f"{base}/get/escape"})
    assert not (tmp_path.parent / "escape.png").exists()  # confinement held


def test_download_baselines_raises_on_a_non_string_url(tmp_path: Path) -> None:
    # A non-string URL for a named baseline is a malformed lease: fail loud rather than silently drop
    # a baseline and leave the run comparing against nothing (BE-0160 / determinism-first).
    with pytest.raises(RuntimeError, match="non-string"):
        _download_baselines(tmp_path, {"home.png": None})


def test_download_baselines_raises_on_a_non_string_name(tmp_path: Path) -> None:
    # A non-string baseline name must raise the fail-loud RuntimeError, not a TypeError on the join.
    with pytest.raises(RuntimeError, match="non-string"):
        _download_baselines(tmp_path, {123: "https://signed.example/get/x"})  # type: ignore[dict-item]


def test_download_baselines_raises_on_a_failed_get(tmp_path: Path) -> None:
    # A baseline whose signed GET fails must surface, not be swallowed into an empty baselines dir.
    with _worker_io_server() as (_httpd, base), pytest.raises(HTTPError):  # unseeded → 404
        _download_baselines(tmp_path, {"home.png": f"{base}/get/home.png"})


def test_put_tree_files_skips_a_non_string_key_when_best_effort(tmp_path: Path) -> None:
    # A malformed urls mapping with a non-string key must be skipped (best-effort), never crash the
    # loop on the path-join (evidence uploads past the verdict must not die on a bad response).
    run = _run_tree(tmp_path, "r1")
    assert _put_tree_files(run, {123: "https://x/put"}, best_effort=True) == 0  # type: ignore[dict-item]


def test_put_tree_files_raises_on_a_non_string_key_when_not_best_effort(tmp_path: Path) -> None:
    run = _run_tree(tmp_path, "r1")
    with pytest.raises(RuntimeError, match="unexpected upload entry"):
        _put_tree_files(run, {123: "https://x/put"}, best_effort=False)  # type: ignore[dict-item]


def test_run_with_heartbeat_reports_a_failure_raised_after_the_download(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A failure while *building* the tree is permanent, even though its type is an `OSError`.

    This is the half that pins the classification boundary. The transient test above passes under a
    catch keyed on `(URLError, OSError)` just as happily as under the phase-scoped `_TransientFetch`;
    only this one fails if the catch widens back to the type, since `FileExistsError` is an
    `OSError` and extracting is not something a retry fixes.
    """

    def bad_tree(work: Path, spec: dict[str, Any], urls: Any) -> Path:
        raise FileExistsError("appPath collides with a file the scenarios zip placed")

    monkeypatch.setattr(worker_workspace, "_bundle_workspace", bad_tree)
    monkeypatch.setattr(worker_http, "post_json", lambda *a, **k: (200, {}))
    result, abandoned, _job_work = _run_hb(
        tmp_path, bundle_urls={"bundle": "https://signed/bundle"}, spec={"bundle": {"id": "a" * 64}}
    )
    assert abandoned is False
    assert result is not None
    assert result["ok"] is False
    assert "appPath collides" in result["error"]
