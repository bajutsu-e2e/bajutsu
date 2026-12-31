"""`bajutsu run` binds `${secrets.X}` only from the names its config's source may read.

A job a worker spawns shares the worker's environment, so a config from a source the worker does
not trust with it binds the job's own secrets alone (`secret_scope`). An `http` step against a
local listener shows what the run actually sent. The fake backend stands in for every device.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from run_cli import invoke
from typer.testing import CliRunner

from bajutsu.cli import app
from bajutsu.common.capability.secret_scope import JOB_SECRET_NAMES_ENV, job_secret_names_value

runner = CliRunner()

_WORKER_VALUE = "worker-own-value"
_JOB_VALUE = "job-own-value"


@pytest.fixture
def listener() -> Iterator[tuple[str, list[str]]]:
    """A local HTTP listener and the request paths it received."""
    seen: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen.append(self.path)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", seen
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def _run(tmp_path: Path, base: str, name: str, source: str, modes: str = "{}") -> tuple[int, str]:
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        "targets:\n"
        "  site:\n"
        "    platform: web\n"
        f"    subject: {{url: '{base}/'}}\n"
        f"    evidence: {{secrets: [{name}]}}\n",
        encoding="utf-8",
    )
    scenario = tmp_path / "smoke.yaml"
    scenario.write_text(
        "scenarios:\n"
        "  - name: smoke\n"
        "    steps:\n"
        f"      - http: {{url: '{base}/x?k=${{secrets.{name}}}'}}\n",
        encoding="utf-8",
    )
    worker = tmp_path / "worker.yaml"
    worker.write_text(
        f"version: 1\ndrivers: [playwright, fake]\ncommandExecution: {modes}\n", encoding="utf-8"
    )
    result = invoke(
        runner,
        app,
        [
            *("run", "--target", "site", "--scenario", str(scenario), "--backend", "fake"),
            *("--config", str(cfg), "--worker-config", str(worker)),
            *("--config-source", source, "--runs-dir", str(tmp_path / "runs")),
        ],
    )
    return result.exit_code, result.output


def _manifest_text(tmp_path: Path) -> str:
    [manifest] = (tmp_path / "runs").glob("*/manifest.json")
    return manifest.read_text(encoding="utf-8")


def _sent(seen: list[str], value: str) -> bool:
    return any(value in path for path in seen)


@pytest.mark.parametrize("source", ["uploaded", "remote"])
def test_a_config_from_another_source_does_not_read_the_workers_own_variable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, listener: tuple[str, list[str]], source: str
) -> None:
    base, seen = listener
    monkeypatch.setenv("WORKER_OWN", _WORKER_VALUE)
    monkeypatch.setenv(JOB_SECRET_NAMES_ENV, job_secret_names_value(["APP_PASSWORD"]))
    _, output = _run(tmp_path, base, "WORKER_OWN", source)
    assert "note: secrets left unbound: WORKER_OWN: " in output and f"the {source} source" in output
    # As for any name absent from the environment, the step that reads it fails before sending.
    assert "no value is bound for ${secrets.WORKER_OWN}" in _manifest_text(tmp_path)
    assert seen == [] and _WORKER_VALUE not in output + _manifest_text(tmp_path)
    # The stored run keeps the same fact, names only: no value, nothing about the worker's env.
    [manifest] = (tmp_path / "runs").glob("*/manifest.json")
    provenance = json.loads(manifest.read_text(encoding="utf-8"))["provenance"]
    assert provenance["unboundSecrets"] == [{"name": "WORKER_OWN", "source": source}]
    assert _WORKER_VALUE not in manifest.read_text(encoding="utf-8")


def test_a_config_from_another_source_reads_the_jobs_own_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, listener: tuple[str, list[str]]
) -> None:
    base, seen = listener
    monkeypatch.setenv("APP_PASSWORD", _JOB_VALUE)
    monkeypatch.setenv(JOB_SECRET_NAMES_ENV, job_secret_names_value(["APP_PASSWORD"]))
    code, output = _run(tmp_path, base, "APP_PASSWORD", "uploaded")
    assert code == 0, output
    assert "left unbound" not in output
    [manifest] = (tmp_path / "runs").glob("*/manifest.json")
    assert "unboundSecrets" not in json.loads(manifest.read_text(encoding="utf-8"))["provenance"]
    assert _sent(seen, _JOB_VALUE)


def test_a_job_with_no_listed_secrets_reads_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, listener: tuple[str, list[str]]
) -> None:
    base, seen = listener
    monkeypatch.setenv("WORKER_OWN", _WORKER_VALUE)
    monkeypatch.delenv(JOB_SECRET_NAMES_ENV, raising=False)
    code, _ = _run(tmp_path, base, "WORKER_OWN", "uploaded")
    assert code == 1 and "no value is bound for ${secrets.WORKER_OWN}" in _manifest_text(tmp_path)
    assert seen == []


def test_the_operators_own_config_reads_the_environment_as_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, listener: tuple[str, list[str]]
) -> None:
    base, seen = listener
    monkeypatch.setenv("WORKER_OWN", _WORKER_VALUE)
    monkeypatch.delenv(JOB_SECRET_NAMES_ENV, raising=False)
    code, output = _run(tmp_path, base, "WORKER_OWN", "operator")
    assert code == 0, output
    assert _sent(seen, _WORKER_VALUE)


def test_a_source_the_worker_allows_commands_for_reads_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, listener: tuple[str, list[str]]
) -> None:
    # `allow` already runs that source's commands in the worker's environment.
    base, seen = listener
    monkeypatch.setenv("WORKER_OWN", _WORKER_VALUE)
    code, output = _run(tmp_path, base, "WORKER_OWN", "uploaded", "{uploaded: allow}")
    assert code == 0, output
    assert _sent(seen, _WORKER_VALUE)


def test_record_refuses_a_withheld_key_variable_before_any_device_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The credential check runs under the installed policy, so it fails closed at the start, not
    # at the first model call after a device is held.
    monkeypatch.setattr("bajutsu.cli.load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("BAJUTSU_AI_PROVIDER", raising=False)
    monkeypatch.setenv("WORKER_OWN", _WORKER_VALUE)
    monkeypatch.delenv(JOB_SECRET_NAMES_ENV, raising=False)
    monkeypatch.setattr(
        "anthropic.Anthropic", lambda *a, **k: pytest.fail("client constructed with a withheld key")
    )
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        "defaults:\n"
        "  ai: {keyEnv: WORKER_OWN}\n"
        "targets:\n"
        "  demo:\n"
        "    platform: ios\n"
        "    subject: {id: com.example.demo, idNamespaces: [home]}\n",
        encoding="utf-8",
    )
    argv = ["record", "--out", str(tmp_path / "rec.yaml"), "--target", "demo", "--goal", "x"]
    argv += ["--no-system-alert-handling", "--config", str(cfg)]
    result = invoke(runner, app, [*argv, "--config-source", "uploaded"])
    assert result.exit_code == 2, result.output
    assert "no AI credential: WORKER_OWN: not among this job's stored secrets" in result.output
    assert "uploaded source" in result.output and "set $WORKER_OWN" not in result.output
    assert _WORKER_VALUE not in result.output
