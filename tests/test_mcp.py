"""Tests for the MCP server tools and resources."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import threading
from pathlib import Path
from typing import Any

import pytest
from _fakes.elements import el
from typer.testing import CliRunner

from bajutsu.cli import app

runner = CliRunner()


def _run(coro: Any) -> Any:
    """Run an async coroutine synchronously."""
    return asyncio.run(coro)


# --- server factory ---


def test_create_server_returns_fastmcp(tmp_path: Path) -> None:
    config = tmp_path / "bajutsu.config.yaml"
    config.write_text(
        ("targets:\n  demo:\n    platform: ios\n    subject: {id: com.demo}\n"), encoding="utf-8"
    )
    from bajutsu.mcp import create_server

    server = create_server(config, tmp_path / "runs")
    assert server.name == "bajutsu"


# --- doctor tool ---


def test_doctor_tool_returns_score(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = tmp_path / "bajutsu.config.yaml"
    config.write_text(
        (
            "targets:\n"
            "  demo:\n"
            "    platform: ios\n"
            "    subject:\n"
            "      id: com.demo\n"
            "      idNamespaces: [home]\n"
        ),
        encoding="utf-8",
    )
    from bajutsu.mcp.tools import register_tools

    screen = [el("home.title", "Home", ["button"]), el("home.btn", "Go", ["button"])]

    from fastmcp import FastMCP

    mcp = FastMCP("test")
    register_tools(mcp, config)

    # The tool delegates to the shared `probe_screen` (BE-0199) rather than building a driver
    # itself, so this exercises the delegation, not `probe_screen`'s own runner-startup logic
    # (covered by test_doctor.py's xcuitest/playwright/adb probe tests).
    monkeypatch.setattr("bajutsu.mcp.tools.probe_screen", lambda actuator, udid, eff: screen)
    monkeypatch.setattr(
        "bajutsu.mcp.tools.select_actuator", lambda backends, available=None: "fake"
    )

    result = _run(mcp.call_tool("bajutsu_doctor", {"target": "demo"}))
    text = result.content[0].text
    assert "Ready" in text


def test_doctor_tool_reports_probe_config_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A DoctorProbeError (e.g. a web target with no baseUrl) is a fixable config error, not a
    # crash — the tool returns its message instead of raising through the MCP transport.
    config = tmp_path / "bajutsu.config.yaml"
    config.write_text(
        ("targets:\n  demo:\n    platform: ios\n    subject: {id: com.demo}\n"), encoding="utf-8"
    )
    from fastmcp import FastMCP

    from bajutsu.common.doctor import DoctorProbeError
    from bajutsu.mcp.tools import register_tools

    mcp = FastMCP("test")
    register_tools(mcp, config)

    def boom(actuator: str, udid: str, eff: object) -> list[object]:
        raise DoctorProbeError("web target needs baseUrl (set targets.<name>.subject.url)")

    monkeypatch.setattr("bajutsu.mcp.tools.probe_screen", boom)
    monkeypatch.setattr(
        "bajutsu.mcp.tools.select_actuator", lambda backends, available=None: "playwright"
    )

    result = _run(mcp.call_tool("bajutsu_doctor", {"target": "demo"}))
    assert "subject.url" in result.content[0].text


def test_doctor_tool_reports_device_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A runner that never comes up (no booted Simulator, a dead `/health`, ...) surfaces a
    # DeviceError from the probe; the tool reports it as a clean message, matching the CLI's UX,
    # rather than an unhandled exception.
    config = tmp_path / "bajutsu.config.yaml"
    config.write_text(
        ("targets:\n  demo:\n    platform: ios\n    subject: {id: com.demo}\n"), encoding="utf-8"
    )
    from fastmcp import FastMCP

    from bajutsu.common.devices import errors as device_errors
    from bajutsu.mcp.tools import register_tools

    mcp = FastMCP("test")
    register_tools(mcp, config)

    def boom(actuator: str, udid: str, eff: object) -> list[object]:
        raise device_errors.DeviceError("no booted Simulator")

    monkeypatch.setattr("bajutsu.mcp.tools.probe_screen", boom)
    monkeypatch.setattr(
        "bajutsu.mcp.tools.select_actuator", lambda backends, available=None: "xcuitest"
    )

    result = _run(mcp.call_tool("bajutsu_doctor", {"target": "demo"}))
    assert "could not read the screen to score" in result.content[0].text


# --- run tool ---


def test_parse_verdict_extracts_manifest_from_final_line() -> None:
    from bajutsu.mcp.tools import _parse_verdict

    # run's stdout may carry a leading note line (e.g. the alert-guard credential note);
    # the verdict is always the last non-empty line: "PASS|FAIL  <manifest path>".
    stdout = "note: alert-handling is on but ANTHROPIC_API_KEY is unset\nPASS  runs/20260101-000000/manifest.json\n"
    assert _parse_verdict(stdout) == "runs/20260101-000000/manifest.json"


def test_parse_verdict_handles_fail_and_spaced_path() -> None:
    from bajutsu.mcp.tools import _parse_verdict

    # The verdict separates the token from the path by two spaces; a path could itself
    # contain spaces, so only the leading PASS/FAIL token is stripped.
    assert _parse_verdict("FAIL  runs/has space/manifest.json\n") == "runs/has space/manifest.json"


def test_parse_verdict_empty_stdout_yields_empty_path() -> None:
    from bajutsu.mcp.tools import _parse_verdict

    assert _parse_verdict("") == ""
    assert _parse_verdict("\n\n") == ""


class _Child:
    """A `subprocess.Popen` double: one exit code and output, after *hangs* timed-out waits."""

    def __init__(self, returncode: int, stdout: str, stderr: str, hangs: int = 0) -> None:
        self.pid = 4242
        self.returncode = returncode
        self._output = (stdout, stderr)
        self._hangs = hangs
        self.signals: list[str] = []
        self.timeouts: list[float | None] = []

    def communicate(self, timeout: float | None = None) -> tuple[str, str]:
        self.timeouts.append(timeout)
        if self._hangs:
            self._hangs -= 1
            raise subprocess.TimeoutExpired([], timeout or 0)
        return self._output

    def terminate(self) -> None:
        self.signals.append("terminate")

    def kill(self) -> None:
        self.signals.append("kill")


def _fake_child(
    monkeypatch: pytest.MonkeyPatch, *, returncode: int, stdout: str, stderr: str, hangs: int = 0
) -> _Child:
    child = _Child(returncode, stdout, stderr, hangs)
    monkeypatch.setattr("bajutsu.mcp.tools.subprocess.Popen", lambda *_a, **_k: child)
    return child


def _demo_tools(tmp_path: Path) -> Any:
    from fastmcp import FastMCP

    from bajutsu.mcp.tools import register_tools

    config = tmp_path / "bajutsu.config.yaml"
    config.write_text(
        "targets:\n  demo:\n    platform: ios\n    subject: {id: com.demo}\n", encoding="utf-8"
    )
    mcp = FastMCP("test")
    register_tools(mcp, config)
    return mcp


def test_run_tool_reports_a_timeout_as_a_failure_after_a_graceful_cancel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The cancelled run still closes itself out, so its manifest path survives the timeout.
    child = _fake_child(
        monkeypatch,
        returncode=1,
        stdout="FAIL  runs/20260101-000000/manifest.json\n",
        stderr="cancelled\n",
        hangs=1,
    )
    monkeypatch.setenv("BAJUTSU_CANCEL_GRACE", "7")

    text = _run(_demo_tools(tmp_path).call_tool("bajutsu_run", {"target": "demo"})).content[0].text

    assert text.splitlines() == [
        "FAIL  runs/20260101-000000/manifest.json",
        "bajutsu_run timed out after 600 s; the run was cancelled",
        "cancelled",
    ]
    assert child.signals == ["terminate"]
    assert child.timeouts == [600.0, 7.0]


def test_run_tool_kills_a_run_that_outlasts_the_grace_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A run that exits 0 after the timeout is still a failure: it did not finish in time.
    child = _fake_child(monkeypatch, returncode=0, stdout="", stderr="", hangs=2)

    text = _run(_demo_tools(tmp_path).call_tool("bajutsu_run", {"target": "demo"})).content[0].text

    assert text.splitlines() == [
        "FAIL",
        "bajutsu_run timed out after 600 s; the run was cancelled",
    ]
    assert child.signals == ["terminate", "kill"]
    assert None not in child.timeouts


def test_run_tool_reports_a_killed_run_whose_pipes_stay_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A process the run started can hold the pipes after the run is dead. The tool still answers.
    child = _fake_child(monkeypatch, returncode=0, stdout="lost", stderr="lost", hangs=3)

    text = _run(_demo_tools(tmp_path).call_tool("bajutsu_run", {"target": "demo"})).content[0].text

    assert text.splitlines() == [
        "FAIL",
        "bajutsu_run timed out after 600 s; the run was cancelled",
    ]
    assert len(child.timeouts) == 3


def test_run_tool_ends_the_whole_process_tree_on_native_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `terminate` there ends the leader alone and at once, which orphans the browser or `adb`.
    child = _fake_child(monkeypatch, returncode=1, stdout="", stderr="", hangs=1)
    killed: list[int] = []
    monkeypatch.setattr("bajutsu.mcp.tools.is_native_windows", lambda: True)
    monkeypatch.setattr("bajutsu.mcp.tools.kill_process_tree", killed.append)

    text = _run(_demo_tools(tmp_path).call_tool("bajutsu_run", {"target": "demo"})).content[0].text

    assert "timed out after 600 s" in text
    assert killed == [child.pid]
    assert child.signals == []


def test_overlapping_probes_never_see_or_restore_each_others_lease_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from bajutsu.common.capability.worker_capability import parse_worker_capability
    from bajutsu.common.config import load_config, resolve
    from bajutsu.common.platform_lifecycle import ProvisionProfile
    from bajutsu.common.runner import device_provider
    from bajutsu.common.runner.device_provider import DeviceLease
    from bajutsu.mcp.tools import _probe_device

    eff = resolve(
        load_config("targets:\n  demo:\n    platform: ios\n    subject: {id: com.demo}\n"), "demo"
    )
    worker = parse_worker_capability("version: 1\ndrivers: [fake]\n")
    monkeypatch.setattr("bajutsu.mcp.tools.select_actuator", lambda *_a, **_k: "xcuitest")
    monkeypatch.setattr(
        "bajutsu.mcp.tools.first_run_device", lambda eff, _actuator, spec: (eff, spec)
    )
    monkeypatch.setattr(
        device_provider,
        "acquire_device",
        lambda _eff, udid: DeviceLease(udid, ProvisionProfile(), env={"STUB_PORT": udid}),
    )
    monkeypatch.delenv("STUB_PORT", raising=False)

    first_inside, second_started, second_inside = (threading.Event() for _ in range(3))
    seen: dict[str, str | None] = {}

    def second() -> None:
        second_started.set()
        with _probe_device(eff, "second", worker):
            second_inside.set()
            seen["second"] = os.environ.get("STUB_PORT")

    thread = threading.Thread(target=second)
    with _probe_device(eff, "first", worker):
        first_inside.set()
        thread.start()
        assert second_started.wait(10)
        # The second probe waits its turn instead of overwriting the first one's variable.
        assert not second_inside.wait(0.2)
        seen["first"] = os.environ.get("STUB_PORT")
    thread.join(10)

    assert seen == {"first": "first", "second": "second"}
    assert "STUB_PORT" not in os.environ


def test_a_run_never_starts_its_child_inside_a_probes_environment_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bajutsu.mcp import tools

    spawned = threading.Event()
    child = _Child(0, "PASS  m.json\n", "")

    def popen(*_a: object, **_k: object) -> _Child:
        spawned.set()
        return child

    monkeypatch.setattr("bajutsu.mcp.tools.subprocess.Popen", popen)
    mcp = _demo_tools(tmp_path)
    thread = threading.Thread(target=lambda: _run(mcp.call_tool("bajutsu_run", {"target": "demo"})))
    # The lock a probe holds for its whole block: the child would copy the probe's variables.
    with tools._ENVIRON_LOCK:
        thread.start()
        assert not spawned.wait(0.3)
    assert spawned.wait(10)
    thread.join(10)


def test_run_tool_reports_a_probe_that_held_it_off_for_the_whole_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bajutsu.mcp import tools

    def popen(*_a: object, **_k: object) -> _Child:
        raise AssertionError("the run must not start")

    monkeypatch.setattr("bajutsu.mcp.tools.subprocess.Popen", popen)
    monkeypatch.setattr(tools, "RUN_TIMEOUT_SECONDS", 0.05)
    mcp = _demo_tools(tmp_path)
    texts: list[str] = []
    thread = threading.Thread(
        target=lambda: texts.append(
            _run(mcp.call_tool("bajutsu_run", {"target": "demo"})).content[0].text
        )
    )
    with tools._ENVIRON_LOCK:
        thread.start()
        thread.join(10)

    assert texts == [
        "FAIL\nbajutsu_run waited 0.05 s for a bajutsu_doctor probe to finish; "
        "the run never started"
    ]


def test_run_tool_returns_pass(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = tmp_path / "bajutsu.config.yaml"
    config.write_text(
        ("targets:\n  demo:\n    platform: ios\n    subject: {id: com.demo}\n"), encoding="utf-8"
    )
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    scenario = tmp_path / "test.yaml"
    scenario.write_text("- name: a\n  steps:\n    - tap: { id: ok }\n", encoding="utf-8")

    _fake_child(
        monkeypatch, returncode=0, stdout="PASS  runs/20260101-000000/manifest.json\n", stderr=""
    )

    from fastmcp import FastMCP

    from bajutsu.mcp.tools import register_tools

    mcp = FastMCP("test")
    register_tools(mcp, config)

    result = _run(mcp.call_tool("bajutsu_run", {"target": "demo", "scenario": str(scenario)}))
    text = result.content[0].text
    assert "PASS" in text
    assert "runs/20260101-000000/manifest.json" in text


def test_run_tool_returns_fail(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = tmp_path / "bajutsu.config.yaml"
    config.write_text(
        ("targets:\n  demo:\n    platform: ios\n    subject: {id: com.demo}\n"), encoding="utf-8"
    )
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()

    _fake_child(
        monkeypatch,
        returncode=1,
        stdout="FAIL  runs/20260101-000000/manifest.json\n",
        stderr="step 0 failed\n",
    )

    from fastmcp import FastMCP

    from bajutsu.mcp.tools import register_tools

    mcp = FastMCP("test")
    register_tools(mcp, config)

    result = _run(mcp.call_tool("bajutsu_run", {"target": "demo"}))
    text = result.content[0].text
    assert "FAIL" in text
    assert "runs/20260101-000000/manifest.json" in text
    assert "step 0 failed" in text


def test_run_tool_no_manifest_keeps_stderr_off_the_verdict_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # When `run` crashes before emitting a verdict line, there is no manifest path. stderr must not
    # land in the manifest slot ("FAIL  <stderr>") — the first line stays the verdict, stderr goes
    # on its own line, so the `PASS|FAIL  <manifest>` first-line shape is never faked.
    config = tmp_path / "bajutsu.config.yaml"
    config.write_text(
        ("targets:\n  demo:\n    platform: ios\n    subject: {id: com.demo}\n"), encoding="utf-8"
    )
    (tmp_path / "runs").mkdir()

    _fake_child(
        monkeypatch, returncode=1, stdout="", stderr="Traceback (most recent call last): boom\n"
    )

    from fastmcp import FastMCP

    from bajutsu.mcp.tools import register_tools

    mcp = FastMCP("test")
    register_tools(mcp, config)

    text = _run(mcp.call_tool("bajutsu_run", {"target": "demo"})).content[0].text
    lines = text.splitlines()
    assert lines[0] == "FAIL"  # verdict only — stderr is not in the manifest slot
    assert any("boom" in line for line in lines[1:])  # stderr on its own line


# --- resources ---


def test_manifest_resource_reads_file(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    run_dir = runs_dir / "run1"
    run_dir.mkdir(parents=True)
    manifest = {"runId": "run1", "ok": True}
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    from fastmcp import FastMCP

    from bajutsu.mcp.resources import register_resources

    mcp = FastMCP("test")
    register_resources(mcp, runs_dir)

    result = _run(mcp.read_resource("bajutsu://runs/run1/manifest.json"))
    text = result.contents[0].content
    assert json.loads(text) == manifest


def test_manifest_resource_errors_on_missing_run(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()

    from fastmcp import FastMCP

    from bajutsu.mcp.resources import register_resources

    mcp = FastMCP("test")
    register_resources(mcp, runs_dir)

    with pytest.raises(Exception, match="no manifest"):
        _run(mcp.read_resource("bajutsu://runs/nonexistent/manifest.json"))


def test_safe_run_path_rejects_traversal(tmp_path: Path) -> None:
    from bajutsu.mcp.resources import _safe_run_path

    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    with pytest.raises(ValueError, match="invalid run_id"):
        _safe_run_path(runs_dir, "../secret", "manifest.json")


def test_safe_run_path_confines_to_the_run_directory(tmp_path: Path) -> None:
    # Symmetric with _safe_artifact_path: the resolved path must stay inside this run, so a
    # `..` in the filename can't reach a sibling run's manifest.
    from bajutsu.mcp.resources import _safe_run_path

    runs_dir = tmp_path / "runs"
    (runs_dir / "run1").mkdir(parents=True)
    (runs_dir / "run2").mkdir(parents=True)
    with pytest.raises(ValueError, match="invalid run_id"):
        _safe_run_path(runs_dir, "run1", "../run2/manifest.json")


def test_artifact_resource_reads_screenshot(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    step_dir = runs_dir / "run1" / "00-scenario" / "step0"
    step_dir.mkdir(parents=True)
    (step_dir / "after.png").write_bytes(b"\x89PNG fake")

    from fastmcp import FastMCP

    from bajutsu.mcp.resources import register_resources

    mcp = FastMCP("test")
    register_resources(mcp, runs_dir)

    result = _run(mcp.read_resource("bajutsu://runs/run1/artifact/00-scenario/step0/after.png"))
    assert result.contents[0].content is not None


def test_artifact_resource_reads_elements_json(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    step_dir = runs_dir / "run1" / "00-scenario" / "step0"
    step_dir.mkdir(parents=True)
    elements = [{"identifier": "ok", "label": "OK"}]
    (step_dir / "elements.json").write_text(json.dumps(elements), encoding="utf-8")

    from fastmcp import FastMCP

    from bajutsu.mcp.resources import register_resources

    mcp = FastMCP("test")
    register_resources(mcp, runs_dir)

    result = _run(mcp.read_resource("bajutsu://runs/run1/artifact/00-scenario/step0/elements.json"))
    text = result.contents[0].content
    assert json.loads(text) == elements


def test_artifact_resource_reads_network_json(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    sid_dir = runs_dir / "run1" / "00-scenario"
    sid_dir.mkdir(parents=True)
    (sid_dir / "network.json").write_text("[]", encoding="utf-8")

    from fastmcp import FastMCP

    from bajutsu.mcp.resources import register_resources

    mcp = FastMCP("test")
    register_resources(mcp, runs_dir)

    result = _run(mcp.read_resource("bajutsu://runs/run1/artifact/00-scenario/network.json"))
    assert result.contents[0].content == "[]"


def test_artifact_resource_rejects_traversal(tmp_path: Path) -> None:
    from bajutsu.mcp.resources import _safe_artifact_path

    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    with pytest.raises(ValueError, match="invalid artifact path"):
        _safe_artifact_path(runs_dir, "run1", "../../etc/passwd")


def test_safe_artifact_path_rejects_cross_run(tmp_path: Path) -> None:
    from bajutsu.mcp.resources import _safe_artifact_path

    runs_dir = tmp_path / "runs"
    (runs_dir / "run1").mkdir(parents=True)
    (runs_dir / "run2").mkdir(parents=True)
    (runs_dir / "run2" / "secret.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid artifact path"):
        _safe_artifact_path(runs_dir, "run1", "../run2/secret.json")


def test_safe_artifact_path_rejects_run_id_traversal(tmp_path: Path) -> None:
    # A `..` in the run_id itself must not escape runs_dir — the run_id has to name a directory
    # under runs_dir before the artifact path is even joined.
    from bajutsu.mcp.resources import _safe_artifact_path

    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    with pytest.raises(ValueError, match="invalid run_id"):
        _safe_artifact_path(runs_dir, "../secret", "x.json")


def test_artifact_resource_missing_file(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    (runs_dir / "run1").mkdir(parents=True)

    from fastmcp import FastMCP

    from bajutsu.mcp.resources import register_resources

    mcp = FastMCP("test")
    register_resources(mcp, runs_dir)

    with pytest.raises(Exception, match="not found"):
        _run(mcp.read_resource("bajutsu://runs/run1/artifact/nonexistent.json"))


def test_junit_resource_reads_file(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    run_dir = runs_dir / "run1"
    run_dir.mkdir(parents=True)
    (run_dir / "junit.xml").write_text("<testsuites/>", encoding="utf-8")

    from fastmcp import FastMCP

    from bajutsu.mcp.resources import register_resources

    mcp = FastMCP("test")
    register_resources(mcp, runs_dir)

    result = _run(mcp.read_resource("bajutsu://runs/run1/junit.xml"))
    assert "<testsuites/>" in result.contents[0].content


def test_latest_manifest_finds_newest(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    for name in ["20260101T000000", "20260616T120000"]:
        d = runs_dir / name
        d.mkdir(parents=True)
        (d / "manifest.json").write_text(json.dumps({"runId": name}), encoding="utf-8")

    from fastmcp import FastMCP

    from bajutsu.mcp.resources import register_resources

    mcp = FastMCP("test")
    register_resources(mcp, runs_dir)

    result = _run(mcp.read_resource("bajutsu://runs/latest/manifest.json"))
    data = json.loads(result.contents[0].content)
    assert data["runId"] == "20260616T120000"


# --- `bajutsu mcp` CLI command (BE-0117) ---


def test_cli_mcp_unsupported_transport() -> None:
    r = runner.invoke(app, ["mcp", "--transport", "carrier-pigeon"])
    assert r.exit_code == 2
    assert "unsupported transport" in r.output
    assert "stdio" in r.output and "sse" in r.output


def test_cli_mcp_fastmcp_not_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    # Simulate the optional `mcp` extra (fastmcp) being absent: the import guard exits 2 with a hint.
    import sys

    monkeypatch.setitem(sys.modules, "bajutsu.mcp", None)
    r = runner.invoke(app, ["mcp"])
    assert r.exit_code == 2
    assert "fastmcp is not installed" in r.output


@pytest.mark.parametrize("transport", ["stdio", "sse"])
def test_cli_mcp_starts_server(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, transport: str
) -> None:
    started: dict[str, Any] = {}

    class _FakeServer:
        def run(self, *, transport: str) -> None:
            started["transport"] = transport  # record instead of blocking on a real server

    monkeypatch.setattr("bajutsu.mcp.create_server", lambda _cfg, _runs, **_kw: _FakeServer())
    config = tmp_path / "bajutsu.config.yaml"
    config.write_text("defaults: {}\ntargets: {}\n", encoding="utf-8")
    r = runner.invoke(app, ["mcp", "--config", str(config), "--transport", transport])
    assert r.exit_code == 0
    assert started["transport"] == transport
