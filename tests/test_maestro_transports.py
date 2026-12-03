"""Both Maestro transports, driven through a stub `maestro` executable rather than the real CLI.

The stub is a small Python script standing in for the `maestro` binary. It answers `--version`,
`hierarchy`, `test`, and `mcp` the way step 0 recorded the real one answering, and it can fail, stall,
or end mid-call on request, so each of the three outcomes a call can have is exercised end to end
through a real child process and real pipes.
"""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest

from bajutsu.common.drivers.maestro import flows
from bajutsu.common.drivers.maestro.cli_transport import CliTransport
from bajutsu.common.drivers.maestro.errors import (
    MaestroActUncertain,
    MaestroFlowFailed,
    MaestroTransportError,
)
from bajutsu.common.drivers.maestro.mcp_transport import McpTransport
from bajutsu.common.drivers.maestro.shell import ShellChannel

SERIAL = "emulator-5554"
FIXTURES = Path(__file__).parent / "fixtures" / "maestro"

_STUB = r"""
import json, os, sys, time

log = os.environ["STUB_LOG"]
def note(what):
    with open(log, "a", encoding="utf-8") as f:
        f.write(what + "\n")

args = sys.argv[1:]
note(" ".join(args))
if args == ["--version"]:
    print("2.13.0")
    sys.exit(0)
if args[-1:] == ["hierarchy"]:
    if os.environ.get("STUB_HIERARCHY_FAIL"):
        print("Not enough devices connected")
        sys.exit(1)
    print(open(os.environ["STUB_CLI_HIERARCHY"], encoding="utf-8").read())
    sys.exit(0)
if "test" in args:
    flow = open(args[-1], encoding="utf-8").read()
    if "HANGME" in flow:
        time.sleep(30)
    if "DIEME" in flow:
        os.kill(os.getpid(), 9)
    if "FAILME" in flow:
        print("Assertion is false")
        sys.exit(1)
    print("Tap on point... COMPLETED")
    sys.exit(0)
if args == ["mcp"]:
    inspect = open(os.environ["STUB_MCP_HIERARCHY"], encoding="utf-8").read()
    viewer = {"type": "text", "text": "Important: Maestro Viewer is available at http://127.0.0.1:9999/."}
    for line in sys.stdin:
        msg = json.loads(line)
        if "id" not in msg:
            continue
        method, rid = msg["method"], msg["id"]
        if method == "initialize":
            result = {"serverInfo": {"name": "maestro", "version": "2.13.0"}}
        else:
            tool, arguments = msg["params"]["name"], msg["params"]["arguments"]
            note("call " + tool)
            if tool == "inspect_screen":
                result = {"content": [viewer, {"type": "text", "text": inspect}]}
            else:
                flow = arguments["yaml"]
                if "HANGME" in flow:
                    time.sleep(30)
                if "DIEME" in flow:
                    sys.exit(0)
                if "FAILME" in flow:
                    result = {"content": [viewer, {"type": "text", "text": "Failed to run flow"}], "isError": True}
                else:
                    result = {"content": [{"type": "text", "text": "Flow ran"}]}
        print("a log line on stdout", flush=True)
        print(json.dumps({"jsonrpc": "2.0", "id": rid, "result": result}), flush=True)
    note("mcp closed")
    sys.exit(0)
sys.exit(2)
"""


class _Shell(ShellChannel):
    """A side channel that records the force-stops instead of running adb."""

    def __init__(self) -> None:
        super().__init__(SERIAL, run=lambda argv: "")
        self.stops = 0

    def stop_maestro_driver(self) -> None:
        self.stops += 1


@pytest.fixture
def stub(tmp_path: Path) -> tuple[str, dict[str, str], Path]:
    exe = tmp_path / "maestro"
    exe.write_text(f"#!{sys.executable}\n{_STUB}", encoding="utf-8")
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    log = tmp_path / "calls.log"
    env = {
        **os.environ,
        "STUB_LOG": str(log),
        "STUB_CLI_HIERARCHY": str(FIXTURES / "hierarchy.json"),
        "STUB_MCP_HIERARCHY": str(FIXTURES / "inspect_screen.json"),
    }
    return str(exe), env, log


def _calls(log: Path) -> list[str]:
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def _flow(marker: str = "") -> str:
    return flows.input_text("com.p", marker or "hello")


# -- CLI ------------------------------------------------------------------------------------------


def test_cli_reads_the_hierarchy_and_runs_a_flow(stub: tuple[str, dict[str, str], Path]) -> None:
    exe, env, log = stub
    shell = _Shell()
    transport = CliTransport(exe, SERIAL, shell, env=env)
    assert transport.hierarchy().startswith("{")
    transport.run_flow(_flow(), timeout=20)
    assert transport.describe() == "2.13.0"
    calls = _calls(log)
    assert calls[0] == f"--device {SERIAL} hierarchy"
    assert calls[1].startswith(f"--device {SERIAL} test ")
    transport.close()
    assert shell.stops == 1


def test_cli_starts_maestro_with_both_switches_off(stub: tuple[str, dict[str, str], Path]) -> None:
    exe, env, _log = stub
    transport = CliTransport(exe, SERIAL, _Shell(), env=env)
    assert transport._env["MAESTRO_CLI_NO_ANALYTICS"] == "1"
    assert transport._env["MAESTRO_DISABLE_UPDATE_CHECK"] == "true"


def test_cli_reports_a_failed_flow(stub: tuple[str, dict[str, str], Path]) -> None:
    exe, env, _log = stub
    with pytest.raises(MaestroFlowFailed, match="Assertion is false"):
        CliTransport(exe, SERIAL, _Shell(), env=env).run_flow(_flow("FAILME"), timeout=20)


def test_cli_process_ended_by_a_signal_is_uncertain_and_cleans_up(
    stub: tuple[str, dict[str, str], Path],
) -> None:
    exe, env, _log = stub
    shell = _Shell()
    with pytest.raises(MaestroActUncertain, match="signal"):
        CliTransport(exe, SERIAL, shell, env=env).run_flow(_flow("DIEME"), timeout=20)
    assert shell.stops == 1


def test_cli_flow_past_its_timeout_is_uncertain(stub: tuple[str, dict[str, str], Path]) -> None:
    exe, env, _log = stub
    shell = _Shell()
    with pytest.raises(MaestroActUncertain, match="did not finish"):
        CliTransport(exe, SERIAL, shell, env=env).run_flow(_flow("HANGME"), timeout=0.5)
    assert shell.stops == 1


def test_cli_hierarchy_failure_is_a_retryable_transport_error(
    stub: tuple[str, dict[str, str], Path],
) -> None:
    exe, env, _log = stub
    shell = _Shell()
    with pytest.raises(MaestroTransportError, match="Not enough devices"):
        CliTransport(exe, SERIAL, shell, env={**env, "STUB_HIERARCHY_FAIL": "1"}).hierarchy()
    assert shell.stops == 1


def test_cli_missing_executable_is_a_transport_error(tmp_path: Path) -> None:
    transport = CliTransport(str(tmp_path / "absent"), SERIAL, _Shell())
    with pytest.raises(MaestroTransportError, match="could not start"):
        transport.hierarchy()


# -- MCP ------------------------------------------------------------------------------------------


def test_mcp_reads_and_acts_on_one_server(stub: tuple[str, dict[str, str], Path]) -> None:
    exe, env, log = stub
    shell = _Shell()
    transport = McpTransport(exe, SERIAL, shell, env=env)
    try:
        payload = transport.hierarchy()
        assert payload.lstrip().startswith("{")
        transport.run_flow(_flow(), timeout=20)
        transport.run_flow(_flow(), timeout=20)
        assert transport.describe() == "2.13.0"
    finally:
        transport.close()
    calls = _calls(log)
    assert calls.count("mcp") == 1
    assert calls.count("call run") == 2
    assert calls[-1] == "mcp closed"
    assert shell.stops == 1


def test_mcp_reports_a_failed_flow_without_the_viewer_notice(
    stub: tuple[str, dict[str, str], Path],
) -> None:
    exe, env, _log = stub
    transport = McpTransport(exe, SERIAL, _Shell(), env=env)
    try:
        with pytest.raises(MaestroFlowFailed) as info:
            transport.run_flow(_flow("FAILME"), timeout=20)
        assert "Failed to run flow" in str(info.value)
        assert "Viewer" not in str(info.value)
    finally:
        transport.close()


def test_mcp_server_that_ends_mid_call_is_uncertain_and_cleans_up(
    stub: tuple[str, dict[str, str], Path],
) -> None:
    exe, env, log = stub
    shell = _Shell()
    transport = McpTransport(exe, SERIAL, shell, env=env)
    with pytest.raises(MaestroActUncertain, match="ended before replying"):
        transport.run_flow(_flow("DIEME"), timeout=20)
    assert shell.stops == 1
    assert _calls(log).count("call run") == 1
    # The next call starts a fresh server.
    transport.run_flow(_flow(), timeout=20)
    transport.close()
    assert _calls(log).count("mcp") == 2


def test_mcp_server_that_ended_between_calls_is_cleaned_up_before_a_fresh_start(
    stub: tuple[str, dict[str, str], Path],
) -> None:
    exe, env, log = stub
    shell = _Shell()
    transport = McpTransport(exe, SERIAL, shell, env=env)
    transport.run_flow(_flow(), timeout=20)
    proc = transport._proc
    assert proc is not None
    proc.kill()
    proc.wait()
    transport.run_flow(_flow(), timeout=20)
    assert shell.stops == 1
    transport.close()
    assert _calls(log).count("mcp") == 2


def test_mcp_flow_past_its_timeout_is_uncertain(stub: tuple[str, dict[str, str], Path]) -> None:
    exe, env, _log = stub
    shell = _Shell()
    transport = McpTransport(exe, SERIAL, shell, env=env)
    with pytest.raises(MaestroActUncertain, match="no reply"):
        transport.run_flow(_flow("HANGME"), timeout=0.5)
    assert shell.stops == 1


def test_mcp_missing_executable_is_a_transport_error(tmp_path: Path) -> None:
    transport = McpTransport(str(tmp_path / "absent"), SERIAL, _Shell())
    with pytest.raises(MaestroTransportError, match="could not start"):
        transport.hierarchy()


def test_mcp_close_without_a_server_still_stops_the_device_driver() -> None:
    shell = _Shell()
    McpTransport("maestro", SERIAL, shell).close()
    assert shell.stops == 1
