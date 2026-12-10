#!/usr/bin/env python3
"""Serve an Elephant Robotics ultraArm P340 over HTTP so a scenario can drive it with `http` steps.

The bridge owns the serial port, the G-code, the workspace limits, and the end-of-move check.
Bajutsu knows none of it. Run it against hardware with `--port`, or with `--fake` for an emulator.

Endpoints (JSON):
    GET  /health                 -> 200 {"ok": true}
    POST /home                   -> 200 once the arm has homed (G28)
    POST /move {x,y,z,speed}     -> 202 once the move is queued (G0); poll /status for the end
    GET  /status                 -> 200 {"state": "idle" | "moving", "pose": [x, y, z] | null}
    POST /stop                   -> 200 after the jog stop (M15)
A coordinate outside the workspace answers 400. A silent serial line answers 504.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Protocol

# Workspace in millimetres, from the `ultraArm` docstrings in pymycobot.
LIMITS = {"x": (-360.0, 365.55), "y": (-365.55, 365.55), "z": (-140.0, 130.0)}
SPEED_RANGE = (1, 200)  # mm/s
DEFAULT_SPEED = 50


class LinkError(Exception):
    """The arm did not answer in time."""


class Link(Protocol):
    """One text line out, the reply text back."""

    def command(self, line: str, until: str = "", timeout: float = 5.0) -> str:
        """Send `line`, then return the reply once `until` matches or `timeout` passes."""
        raise NotImplementedError


class SerialLink:
    """The real arm: 115200 baud, one carriage-return-terminated line per command."""

    def __init__(self, port: str, baud: int = 115200) -> None:
        import serial  # pip install pyserial

        self._ser = serial.Serial()
        self._ser.port, self._ser.baudrate, self._ser.timeout = port, baud, 0.1
        self._ser.dtr = self._ser.rts = True
        self._ser.open()
        self._lock = threading.Lock()
        self._read("", 3.0)  # drop the boot banner, bounded

    def _read(self, until: str, timeout: float) -> str:
        buf, end = "", time.monotonic() + timeout
        while time.monotonic() < end:
            buf += str(self._ser.read(256).decode(errors="replace"))
            if until and re.search(until, buf):
                return buf
        if until:
            raise LinkError(f"no reply matching {until!r}: {buf!r}")
        return buf

    def command(self, line: str, until: str = "", timeout: float = 5.0) -> str:
        """Send `line`, then read until the `until` pattern appears or `timeout` passes."""
        with self._lock:
            self._ser.reset_input_buffer()
            self._ser.write((line + "\r").encode())
            self._ser.flush()
            return self._read(until, timeout)


class FakeLink:
    """An emulator that answers like the arm: G0 returns ok at once, M9 waits out the move."""

    def __init__(self, move_seconds: float = 1.5) -> None:
        self._pose = [0.0, 0.0, 0.0]
        self._busy_until = 0.0
        self._move_seconds = move_seconds
        self._lock = threading.Lock()

    def command(self, line: str, until: str = "", timeout: float = 5.0) -> str:  # noqa: ARG002
        """Answer one G-code line the way the arm does."""
        with self._lock:
            if line.startswith("G28"):
                self._pose = [0.0, 0.0, 0.0]
                return "ok\n"
            if line.startswith("G0"):
                axes = dict(re.findall(r"([XYZ])(-?\d+(?:\.\d+)?)", line))
                self._pose = [float(axes.get(a, 0)) for a in "XYZ"]
                self._busy_until = time.monotonic() + self._move_seconds
                return "ok\n"
            if line.startswith("M9"):
                return "Moving end\n" if time.monotonic() >= self._busy_until else "\n"
            if line.startswith("M114"):
                return "COORDS[" + ",".join(str(v) for v in self._pose) + "]\n"
            if line.startswith("M15"):
                self._busy_until = 0.0
                return "ok\n"
            return "ERROR: COMMAND NOT RECOGNIZED\n"


def check_move(body: dict[str, Any]) -> dict[str, float | int]:
    """Validate a /move body against the workspace and return the numbers to send."""
    out: dict[str, float | int] = {}
    for axis, (lo, hi) in LIMITS.items():
        value = body.get(axis)
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise TypeError(f"{axis} must be a number")
        if not lo <= value <= hi:
            raise ValueError(f"{axis}={value} is outside {lo}..{hi}")
        out[axis] = float(value)
    speed = body.get("speed", DEFAULT_SPEED)
    if isinstance(speed, bool) or not isinstance(speed, int | float):
        raise TypeError("speed must be a number")
    if not SPEED_RANGE[0] <= speed <= SPEED_RANGE[1]:
        raise ValueError(f"speed must be {SPEED_RANGE[0]}..{SPEED_RANGE[1]}")
    out["speed"] = int(speed)
    return out


def read_status(link: Link) -> dict[str, Any]:
    """Ask the arm whether it is still moving and where it is."""
    idle = "Moving end" in link.command("M9", r"Moving end|\n", 2.0)
    coords = re.search(r"COORDS\[([^\]]*)\]", link.command("M114", r"COORDS\[[^\]]*\]", 2.0))
    pose = [float(v) for v in coords.group(1).split(",")[:3]] if coords else None
    return {"state": "idle" if idle else "moving", "pose": pose}


def home(link: Link) -> tuple[int, dict[str, Any]]:
    """Home the arm and answer once G28 reports ok."""
    link.command("G28", "ok", 60.0)
    return 200, {"ok": True}


def move(link: Link, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Queue one move; the arm is still travelling when this returns."""
    m = check_move(body)
    link.command(f"G0 X{m['x']} Y{m['y']} Z{m['z']} F{m['speed']}", "ok", 5.0)
    return 202, {"queued": True}


def stop(link: Link) -> tuple[int, dict[str, Any]]:
    """Stop a jog in progress."""
    link.command("M15", "ok", 2.0)
    return 200, {"ok": True}


def make_handler(link: Link) -> type[BaseHTTPRequestHandler]:
    """Build the request handler around one arm link."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            sys.stderr.write(f"{self.address_string()} {format % args}\n")

        def _send(self, code: int, payload: dict[str, Any]) -> None:
            data = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _dispatch(self, routes: dict[str, Any]) -> None:
            route = routes.get(self.path)
            if route is None:
                self._send(404, {"error": "not found"})
                return
            try:
                code, payload = route()
            except (TypeError, ValueError) as exc:
                code, payload = 400, {"error": str(exc)}
            except LinkError as exc:
                code, payload = 504, {"error": str(exc)}
            self._send(code, payload)

        def _json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise TypeError("body must be a JSON object")
            return body

        def do_GET(self) -> None:
            self._dispatch(
                {
                    "/health": lambda: (200, {"ok": True}),
                    "/status": lambda: (200, read_status(link)),
                }
            )

        def do_POST(self) -> None:
            self._dispatch(
                {
                    "/home": lambda: home(link),
                    "/move": lambda: move(link, self._json_body()),
                    "/stop": lambda: stop(link),
                }
            )

    return Handler


def main() -> None:
    """Parse the flags, open the link, and serve until killed."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--port", help="serial port, such as /dev/cu.usbserial-110")
    parser.add_argument("--fake", action="store_true", help="emulate the arm; no hardware")
    parser.add_argument(
        "--listen",
        default="127.0.0.1",
        choices=("127.0.0.1",),
        help="bind address; loopback only, because the endpoints have no authentication",
    )
    parser.add_argument("--http-port", type=int, default=8790)
    args = parser.parse_args()
    if not args.fake and not args.port:
        parser.error("--port or --fake is required")
    link: Link = FakeLink() if args.fake else SerialLink(args.port)
    server = ThreadingHTTPServer((args.listen, args.http_port), make_handler(link))
    sys.stderr.write(f"arm bridge on http://{args.listen}:{args.http_port}\n")
    server.serve_forever()


if __name__ == "__main__":
    main()
