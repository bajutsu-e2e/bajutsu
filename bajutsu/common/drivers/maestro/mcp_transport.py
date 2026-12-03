"""The MCP transport: one long-lived `maestro mcp` server, spoken to over JSON-RPC on stdio.

Step 0 measured a screen read at a median of 0.09 seconds and a tap at 0.89 on this transport,
against four to eight seconds per CLI call, because the JVM and the on-device driver start once.

Only two of the server's tools are used: `inspect_screen` to read and `run` to act. Each reply also
carries a text part addressed to a language model (a pointer to the server's web viewer); the
transport keeps the part that holds the JSON payload and drops the rest. The server opens that
viewer at port 9999 on every start, so one machine runs one MCP transport at a time.

Closing the server's input lets it stop Maestro's on-device driver itself. A server that ends any
other way leaves that driver running, so every abnormal end also force-stops it.
"""

from __future__ import annotations

import json
import logging
import queue
import subprocess
import threading
import time
from collections.abc import Callable, Mapping
from typing import Any

from .errors import MaestroActUncertain, MaestroFlowFailed, MaestroTransportError
from .shell import ShellChannel
from .transport import maestro_env

logger = logging.getLogger("bajutsu.common.drivers.maestro")

PROTOCOL_VERSION = "2025-06-18"
# The first call starts the on-device driver: 2.6 seconds in step 0. Later reads take a tenth of one.
INITIALIZE_TIMEOUT_S = 60.0
HIERARCHY_TIMEOUT_S = 30.0
_CLOSE_TIMEOUT_S = 15.0

Popen = Callable[..., subprocess.Popen[str]]
_EOF = object()


class McpTransport:
    """`inspect_screen` to read and `run` to act, on one `maestro mcp` server started on first use."""

    def __init__(
        self,
        executable: str,
        serial: str,
        shell: ShellChannel,
        *,
        popen: Popen = subprocess.Popen,
        env: Mapping[str, str] | None = None,
    ) -> None:
        self._executable = executable
        self._serial = serial
        self._shell = shell
        self._popen = popen
        self._env = maestro_env(env)
        self._proc: subprocess.Popen[str] | None = None
        self._lines: queue.Queue[object] = queue.Queue()
        self._next_id = 0
        self._version = "unknown"

    def hierarchy(self) -> str:
        try:
            result = self._call("inspect_screen", {"device_id": self._serial}, HIERARCHY_TIMEOUT_S)
        except (MaestroActUncertain, MaestroFlowFailed) as exc:
            # A read changes nothing on the device, so any failed read is safe to repeat.
            raise MaestroTransportError(str(exc)) from exc
        if result.get("isError"):
            raise MaestroTransportError(f"inspect_screen failed: {_text(result)}")
        payload = _json_part(result)
        if payload is None:
            raise MaestroTransportError("inspect_screen replied with no JSON payload")
        return payload

    def run_flow(self, yaml: str, timeout: float) -> None:
        result = self._call("run", {"device_id": self._serial, "yaml": yaml}, timeout)
        if result.get("isError"):
            raise MaestroFlowFailed(f"maestro flow failed: {_text(result)}")

    def describe(self) -> str:
        return self._version

    def close(self) -> None:
        proc, self._proc = self._proc, None
        if proc is not None and proc.poll() is None:
            # Closing the input is the server's own shutdown path, which stops the device driver too.
            try:
                if proc.stdin is not None:
                    proc.stdin.close()
                proc.wait(timeout=_CLOSE_TIMEOUT_S)
            except (OSError, subprocess.TimeoutExpired):
                proc.kill()
                proc.wait()
        self._stop_driver()

    # -- JSON-RPC ----------------------------------------------------------------------------------

    def _ensure_started(self) -> subprocess.Popen[str]:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        if self._proc is not None:
            # The server ended between calls; its device driver may still hold UI automation.
            self._abandon()
        try:
            proc = self._popen(
                [self._executable, "mcp"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=self._env,
            )
        except OSError as exc:
            raise MaestroTransportError(f"could not start maestro mcp: {exc}") from exc
        self._proc = proc
        self._lines = queue.Queue()
        threading.Thread(target=_pump, args=(proc, self._lines), daemon=True).start()
        try:
            reply = self._request(
                "initialize",
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "bajutsu", "version": "0"},
                },
                INITIALIZE_TIMEOUT_S,
            )
            self._notify("notifications/initialized")
        except MaestroActUncertain as exc:
            # Nothing has acted yet, so a server that never finished its handshake is a plain
            # transport failure, safe to retry.
            self._abandon()
            raise MaestroTransportError(f"maestro mcp did not start: {exc}") from exc
        info = reply.get("result", {}).get("serverInfo", {})
        self._version = str(info.get("version") or "unknown")
        return proc

    def _call(self, tool: str, arguments: dict[str, Any], timeout: float) -> dict[str, Any]:
        self._ensure_started()
        reply = self._request("tools/call", {"name": tool, "arguments": arguments}, timeout)
        if "error" in reply:
            raise MaestroFlowFailed(f"maestro mcp {tool} error: {reply['error']}")
        result = reply.get("result")
        if not isinstance(result, dict):
            raise MaestroFlowFailed(f"maestro mcp {tool} replied without a result")
        return result

    def _notify(self, method: str) -> None:
        self._write({"jsonrpc": "2.0", "method": method, "params": {}})

    def _request(self, method: str, params: dict[str, Any], timeout: float) -> dict[str, Any]:
        self._next_id += 1
        rid = self._next_id
        self._write({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        # From here the request has left: a missing reply no longer proves nothing happened.
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            try:
                line = self._lines.get(timeout=max(remaining, 0.0)) if remaining > 0 else None
            except queue.Empty:
                line = None
            if line is None:
                self._abandon()
                raise MaestroActUncertain(f"maestro mcp {method} got no reply within {timeout:g}s")
            if line is _EOF:
                self._abandon()
                raise MaestroActUncertain(f"maestro mcp ended before replying to {method}")
            reply = _parse(line)
            if reply is not None and reply.get("id") == rid:
                return reply

    def _write(self, message: dict[str, Any]) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None:
            raise MaestroTransportError("maestro mcp is not running")
        try:
            proc.stdin.write(json.dumps(message) + "\n")
            proc.stdin.flush()
        except (OSError, ValueError) as exc:
            # The write itself failed, so the request never left.
            self._abandon()
            raise MaestroTransportError(f"could not write to maestro mcp: {exc}") from exc

    def _abandon(self) -> None:
        proc, self._proc = self._proc, None
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()
        self._stop_driver()

    def _stop_driver(self) -> None:
        try:
            self._shell.stop_maestro_driver()
        except (OSError, subprocess.CalledProcessError) as exc:
            logger.warning("could not force-stop Maestro's on-device driver: %s", exc)


def _pump(proc: subprocess.Popen[str], lines: queue.Queue[object]) -> None:
    """Move the server's output lines onto `lines`, then mark the end of the stream."""
    assert proc.stdout is not None  # started with stdout=PIPE
    try:
        for line in proc.stdout:
            lines.put(line)
    except (OSError, ValueError):
        pass  # the stream broke; the end marker below tells the waiting request at once
    finally:
        lines.put(_EOF)


def _parse(line: object) -> dict[str, Any] | None:
    try:
        reply = json.loads(str(line))
    except json.JSONDecodeError:
        return None  # a log line on stdout; not a reply
    return reply if isinstance(reply, dict) else None


def _parts(result: Mapping[str, Any]) -> list[str]:
    return [
        str(part.get("text") or "")
        for part in result.get("content") or []
        if isinstance(part, dict) and part.get("type") == "text"
    ]


def _json_part(result: Mapping[str, Any]) -> str | None:
    return next((t for t in _parts(result) if t.lstrip().startswith("{")), None)


def _text(result: Mapping[str, Any]) -> str:
    # The error text, without the part addressed to a language model about the viewer.
    texts = [t for t in _parts(result) if "Maestro Viewer" not in t]
    return " ".join(texts) or "(no message)"
