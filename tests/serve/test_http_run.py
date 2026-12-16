"""Tests for the bajutsu serve run/job endpoints (real ThreadingHTTPServer)."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest
from _shared import (
    FakeProc,
    WorkerStandIn,
    _get_json,
    _post,
    _serve,
    fake_popen,
    project,
)

from bajutsu import serve as srv


def test_http_run_then_job_status(tmp_path: Path) -> None:
    scn_dir, cfg, runs = project(tmp_path)
    state = srv.ServeState(
        executor=WorkerStandIn(),
        scenarios_dir=scn_dir,
        config=cfg,
        runs_dir=runs,
        cwd=tmp_path,
        popen=fake_popen(["PASS  runs/done-1/manifest.json\n"]),
    )
    server, port = _serve(state)
    try:
        body = json.dumps({"scenario": "smoke.yaml", "target": "demo"}).encode()
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/run",
            data=body,
            headers={"Content-Type": "application/json"},
        )
        job_id = json.loads(urllib.request.urlopen(req).read())["jobId"]
        j: Any = None
        for _ in range(100):
            j = _get_json(port, "/api/jobs/" + job_id)
            if j["status"] == "done":
                break
            time.sleep(0.02)
        assert j["status"] == "done" and j["ok"] is True and j["runId"] == "done-1"
    finally:
        server.shutdown()
        server.server_close()


def test_a_machine_dispatched_run_audits_the_ci_job(tmp_path: Path) -> None:
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session

    from bajutsu.serve.operations.dispatch import start_run
    from bajutsu.serve.server.db import SqlRepository
    from bajutsu.serve.server.models import AuditLog, Base

    engine = create_engine(f"sqlite:///{tmp_path / 'serve.db'}")
    Base.metadata.create_all(engine)
    repository = SqlRepository(engine)
    repository.ensure_org("default", slug="default", name="default")
    scn_dir, cfg, runs = project(tmp_path)
    state = srv.ServeState(
        executor=WorkerStandIn(),
        scenarios_dir=scn_dir,
        config=cfg,
        runs_dir=runs,
        cwd=tmp_path,
        repository=repository,
        popen=fake_popen(["PASS  runs/done-1/manifest.json\n"]),
    )
    job = {"runId": "1", "checkRunId": "2"}
    _payload, status = start_run(
        state,
        {"scenario": "smoke.yaml", "target": "demo"},
        actor="repo:acme/app",
        machine_org="default",
        ci_job=job,
    )
    assert status == 200
    with Session(engine) as session:
        (row,) = session.scalars(select(AuditLog).where(AuditLog.action == "run"))
    assert row.detail["actor"] == job


def test_http_run_boots_pool_and_passes_workers(tmp_path: Path) -> None:
    """The UI's picked devices are booted, and the udid pool + workers reach the run command."""
    scn_dir, cfg, runs = project(tmp_path)
    captured: list[list[str]] = []
    boots: list[str] = []

    def popen(cmd: list[str], **_kw: Any) -> FakeProc:
        captured.append(cmd)
        return FakeProc(["PASS  runs/p/manifest.json\n"])

    def simctl(args: list[str], _e: object = None) -> str:
        boots.append(args[3])
        return ""

    server, port = _serve(
        srv.ServeState(
            executor=WorkerStandIn(),
            scenarios_dir=scn_dir,
            config=cfg,
            runs_dir=runs,
            cwd=tmp_path,
            popen=popen,
            simctl=simctl,
        )
    )
    try:
        body = json.dumps(
            {"scenario": "smoke.yaml", "target": "demo", "udid": "A,B", "workers": 2}
        ).encode()
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/run",
            data=body,
            headers={"Content-Type": "application/json"},
        )
        urllib.request.urlopen(req).read()
        for _ in range(100):  # the job runs on a background thread; wait for the spawn
            if captured:
                break
            time.sleep(0.02)
        cmd = captured[0]
        assert cmd[cmd.index("--udid") + 1] == "A,B"
        assert cmd[cmd.index("--workers") + 1] == "2"
        assert sorted(boots) == ["A", "B"]  # both picked devices booted before the run
    finally:
        server.shutdown()
        server.server_close()


def test_http_run_requires_scenario_and_app(tmp_path: Path) -> None:
    scn_dir, cfg, runs = project(tmp_path)
    server, port = _serve(
        srv.ServeState(
            executor=WorkerStandIn(), scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path
        )
    )
    try:
        body = json.dumps({"scenario": "s.yaml"}).encode()  # missing app
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/run",
            data=body,
            headers={"Content-Type": "application/json"},
        )
        with pytest.raises(urllib.error.HTTPError, match="400"):
            urllib.request.urlopen(req)
    finally:
        server.shutdown()
        server.server_close()


def test_http_run_requires_open_config(tmp_path: Path) -> None:
    _, _, runs = project(tmp_path)
    server, port = _serve(
        srv.ServeState(executor=WorkerStandIn(), runs_dir=runs, root=tmp_path, cwd=tmp_path)
    )  # no config
    try:
        status, resp = _post(port, "/api/run", {"scenario": "smoke.yaml", "target": "demo"})
        assert status == 400 and "open a config" in resp["error"]
    finally:
        server.shutdown()
        server.server_close()


def _run_server(tmp_path: Path) -> tuple[Any, int]:
    scn_dir, cfg, runs = project(tmp_path)
    return _serve(
        srv.ServeState(
            executor=WorkerStandIn(), scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path
        )
    )


def test_http_run_rejects_scenario_outside_dir(tmp_path: Path) -> None:
    # An absolute path outside the scenarios dir must not be runnable (arbitrary-path execution).
    secret = tmp_path / "secret.yaml"
    secret.write_text("- name: x\n  steps: []\n", encoding="utf-8")
    server, port = _run_server(tmp_path)
    try:
        status, resp = _post(port, "/api/run", {"scenario": str(secret), "target": "demo"})
        assert status == 400 and "inside the target's scenarios dir" in resp["error"]
    finally:
        server.shutdown()
        server.server_close()


def test_http_run_rejects_path_traversal(tmp_path: Path) -> None:
    server, port = _run_server(tmp_path)
    try:
        status, resp = _post(port, "/api/run", {"scenario": "../../etc/passwd", "target": "demo"})
        assert status == 400 and "scenarios dir" in resp["error"]
    finally:
        server.shutdown()
        server.server_close()


def test_http_run_rejects_nonexistent_scenario(tmp_path: Path) -> None:
    server, port = _run_server(tmp_path)
    try:
        status, resp = _post(port, "/api/run", {"scenario": "ghost.yaml", "target": "demo"})
        assert status == 400 and "existing .yaml" in resp["error"]
    finally:
        server.shutdown()
        server.server_close()


def test_http_run_rejects_unknown_backend(tmp_path: Path) -> None:
    server, port = _run_server(tmp_path)
    try:
        status, resp = _post(
            port, "/api/run", {"scenario": "smoke.yaml", "target": "demo", "backend": "rm -rf /"}
        )
        assert status == 400 and "unknown backend" in resp["error"]
    finally:
        server.shutdown()
        server.server_close()


def test_http_run_rejects_invalid_udid(tmp_path: Path) -> None:
    server, port = _run_server(tmp_path)
    try:
        status, resp = _post(
            port, "/api/run", {"scenario": "smoke.yaml", "target": "demo", "udid": "A;rm -rf /"}
        )
        assert status == 400 and "invalid udid" in resp["error"]
    finally:
        server.shutdown()
        server.server_close()


def test_run_cmd_always_points_runs_dir_at_the_store(tmp_path: Path) -> None:
    # The run must write where the store reads. serve passes `--runs-dir <store dir>` on every local
    # run (not only on a Git/upload bind): a subdir config runs the subprocess with cwd = the config's
    # dir (BE-0242), so the CLI's cwd-relative default would strand the report where the store can't
    # find it. Assert the store's own runs_dir reaches the command.
    scn_dir, cfg, runs = project(tmp_path)
    captured: list[list[str]] = []

    def popen(cmd: list[str], **_kw: Any) -> FakeProc:
        captured.append(cmd)
        return FakeProc(["PASS  runs/p/manifest.json\n"])

    state = srv.ServeState(
        executor=WorkerStandIn(),
        scenarios_dir=scn_dir,
        config=cfg,
        runs_dir=runs,
        cwd=tmp_path,
        popen=popen,
    )
    server, port = _serve(state)
    try:
        body = json.dumps({"scenario": "smoke.yaml", "target": "demo"}).encode()
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/run",
            data=body,
            headers={"Content-Type": "application/json"},
        )
        urllib.request.urlopen(req).read()
        for _ in range(100):  # the job spawns on a background thread
            if captured:
                break
            time.sleep(0.02)
        cmd = captured[0]
        assert "--runs-dir" in cmd
        assert cmd[cmd.index("--runs-dir") + 1] == str(state.runs_dir)
    finally:
        server.shutdown()
        server.server_close()
