#!/usr/bin/env python3
"""Serve an Elephant Robotics ultraArm P340 over HTTP so a scenario can drive it with `http` steps.

The bridge drives the arm through the vendor's SDK, `pymycobot`, and owns the workspace limits and
the end-of-move check. Bajutsu knows none of it. Run it against hardware with `--port`, or with
`--fake` for an emulator that needs no SDK and no arm.

Endpoints (JSON):
    GET  /health                 -> 200 {"ok": true}
    POST /home                   -> 200 once the arm has homed
    POST /move {x,y,z,speed}     -> 202 once the move is queued; poll /status for the end
    GET  /status                 -> 200 {"state": "idle" | "moving", "pose": [x, y, z] | null}
    POST /stop                   -> 200 after the jog stop
A coordinate outside the workspace answers 400. A silent arm answers 504.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import sys
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Protocol

# Workspace in millimetres. The SDK also checks its own, slightly wider, range.
LIMITS = {"x": (-360.0, 365.55), "y": (-365.55, 365.55), "z": (-140.0, 130.0)}
SPEED_RANGE = (1, 200)  # mm/s
DEFAULT_SPEED = 50
STOP_LINE = b"M15\r"  # the arm's jog-stop line, as the SDK sends it


class ArmError(Exception):
    """The arm did not answer in time."""


class Arm(Protocol):
    """What the bridge asks of an arm."""

    def home(self) -> None:
        """Return to the zero position and wait until the arm reports it is there."""
        raise NotImplementedError

    def move(self, x: float, y: float, z: float, speed: int) -> None:
        """Queue a move to a point in millimetres at `speed` mm/s."""
        raise NotImplementedError

    def is_idle(self) -> bool:
        """Report whether the arm has finished its last move."""
        raise NotImplementedError

    def pose(self) -> list[float] | None:
        """Read the current x, y, z in millimetres, or None when the arm gave no reading."""
        raise NotImplementedError

    def stop(self) -> None:
        """Stop a jog in progress."""
        raise NotImplementedError


class SdkArm:
    """The real arm, through `pymycobot.ultraArmP340`.

    The SDK has no timeout: a silent arm leaves its call waiting for ever, and the call keeps the
    SDK's own lock. Each call therefore runs on one worker thread under a deadline. A call that
    misses the deadline answers 504 and stays blocked, so every later call also answers 504 until
    the bridge restarts.

    `stop` is the exception. It writes the stop line straight to the SDK's serial port, past the
    SDK and its lock, so it still reaches the arm while another call is stuck. The write then
    shares the port with that call: overlapping its read is harmless, but overlapping a command
    the SDK is still writing can interleave the two lines on the wire. That is the price of
    keeping the one endpoint that halts the arm open.
    """

    def __init__(self, port: str, timeout: float = 5.0, home_timeout: float = 60.0) -> None:
        from pymycobot import ultraArmP340  # pip install pymycobot
        from pymycobot.error import ultraArmP340DataException

        self._arm = ultraArmP340(port)
        self._data_error = ultraArmP340DataException
        self._pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        self._timeout = timeout
        self._home_timeout = home_timeout

    def _call(self, fn: Callable[..., Any], *args: Any, timeout: float) -> Any:
        future = self._pool.submit(fn, *args)
        try:
            return future.result(timeout)
        except concurrent.futures.TimeoutError:
            raise ArmError(f"{fn.__name__} did not finish in {timeout} s") from None

    def home(self) -> None:
        """Return to the zero position (SDK `go_zero`)."""
        self._call(self._arm.go_zero, timeout=self._home_timeout)

    def move(self, x: float, y: float, z: float, speed: int) -> None:
        """Queue a move (SDK `set_coords`); the SDK's own range error becomes a ValueError."""
        try:
            self._call(self._arm.set_coords, [x, y, z], speed, timeout=self._timeout)
        except self._data_error as exc:
            raise ValueError(str(exc)) from exc

    def is_idle(self) -> bool:
        """Ask whether the move ended (SDK `is_moving_end`)."""
        reply = self._call(self._arm.is_moving_end, timeout=self._timeout)
        if reply is None:
            raise ArmError("the arm gave no reply to the move check")
        return bool(reply == 1)

    def pose(self) -> list[float] | None:
        """Read the position (SDK `get_coords_info`)."""
        coords = self._call(self._arm.get_coords_info, timeout=self._timeout)
        return [float(v) for v in coords[:3]] if coords else None

    def stop(self) -> None:
        """Stop a jog in progress: write `M15` to the SDK's port, else call `set_jog_stop`."""
        port = getattr(self._arm, "_serial_port", None)
        if port is None:
            sys.stderr.write(
                "stop: the SDK exposes no _serial_port; falling back to set_jog_stop, "
                "which blocks behind a stuck call\n"
            )
            self._call(self._arm.set_jog_stop, timeout=self._timeout)
            return
        try:
            port.write(STOP_LINE)
            port.flush()
        except OSError as exc:  # pyserial's SerialException is an OSError
            raise ArmError(f"the stop line did not reach the port: {exc}") from exc


class FakeArm:
    """An emulator: a move keeps the arm busy for `move_seconds`, then it reports idle."""

    def __init__(self, move_seconds: float = 1.5) -> None:
        self._pose = [0.0, 0.0, 0.0]
        self._busy_until = 0.0
        self._move_seconds = move_seconds
        self._lock = threading.Lock()

    def home(self) -> None:
        """Return to the zero position at once."""
        with self._lock:
            self._pose = [0.0, 0.0, 0.0]

    def move(self, x: float, y: float, z: float, speed: int) -> None:  # noqa: ARG002
        """Take a target and stay busy for the configured time."""
        with self._lock:
            self._pose = [x, y, z]
            self._busy_until = time.monotonic() + self._move_seconds

    def is_idle(self) -> bool:
        """Report idle once the busy time has passed."""
        with self._lock:
            return time.monotonic() >= self._busy_until

    def pose(self) -> list[float] | None:
        """Report the last target."""
        with self._lock:
            return list(self._pose)

    def stop(self) -> None:
        """End the busy time at once."""
        with self._lock:
            self._busy_until = 0.0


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


def home(arm: Arm) -> tuple[int, dict[str, Any]]:
    """Home the arm and answer once it is there."""
    arm.home()
    return 200, {"ok": True}


def move(arm: Arm, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Queue one move; the arm is still travelling when this returns."""
    m = check_move(body)
    arm.move(float(m["x"]), float(m["y"]), float(m["z"]), int(m["speed"]))
    return 202, {"queued": True}


def stop(arm: Arm) -> tuple[int, dict[str, Any]]:
    """Stop a jog in progress."""
    arm.stop()
    return 200, {"ok": True}


def read_status(arm: Arm) -> tuple[int, dict[str, Any]]:
    """Ask the arm whether it is still moving and where it is."""
    return 200, {"state": "idle" if arm.is_idle() else "moving", "pose": arm.pose()}


def make_handler(arm: Arm) -> type[BaseHTTPRequestHandler]:
    """Build the request handler around one arm."""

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
            except ArmError as exc:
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
                    "/status": lambda: read_status(arm),
                }
            )

        def do_POST(self) -> None:
            self._dispatch(
                {
                    "/home": lambda: home(arm),
                    "/move": lambda: move(arm, self._json_body()),
                    "/stop": lambda: stop(arm),
                }
            )

    return Handler


def main() -> None:
    """Parse the flags, open the arm, and serve until killed."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--port", help="serial port, such as /dev/cu.usbserial-110")
    parser.add_argument("--fake", action="store_true", help="emulate the arm; no SDK, no hardware")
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
    arm: Arm = FakeArm() if args.fake else SdkArm(args.port)
    server = ThreadingHTTPServer((args.listen, args.http_port), make_handler(arm))
    sys.stderr.write(f"arm bridge on http://{args.listen}:{args.http_port}\n")
    server.serve_forever()


if __name__ == "__main__":
    main()
