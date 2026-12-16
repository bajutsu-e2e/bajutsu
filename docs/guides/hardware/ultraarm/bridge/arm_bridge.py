#!/usr/bin/env python3
"""Serve an Elephant Robotics ultraArm P340 over HTTP so a scenario can drive it with `http` steps.

Use at your own risk: this sample comes with no warranty, and it can move real hardware.

The bridge drives the arm through the vendor's SDK, `pymycobot`, and owns the joint limits and the
end-of-move check. Bajutsu knows none of it. Run it against hardware with `--port`, or with
`--fake` for an emulator that needs no SDK and no arm.

Endpoints (JSON):
    GET  /health                 -> 200 {"ok": true}
    POST /home                   -> 200 once the arm has homed
    POST /move_angles {j1,j2,j3,speed}
                                 -> 202 once the move is queued; poll /status for the end
    POST /move {x,y,z,speed}     -> 202 once the move is queued; poll /status for the end
    GET  /status                 -> 200 {"state": "idle" | "moving", "angles": [j1, j2, j3],
                                         "pose": [x, y, z]}
    POST /stop                   -> 200 after the jog stop
    POST /release                -> 200 once the servos are released (the arm goes limp)
The bridge releases the servos and closes the serial port when it ends on SIGTERM or SIGINT.
An angle or a point outside its range answers 400. A silent arm answers 504. A move that drives a
joint past its range, or that leaves the arm standing short of its target, answers 409 on /status
after the bridge stops the arm.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import signal
import sys
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Protocol

# Ranges from https://github.com/elephantrobotics/pymycobot/blob/main/docs/ultraArm_P340_en.md
# Joint angles are in degrees and the SDK checks them. The arm drives a joint into its stop when
# asked for more, so the bridge never queues a move outside them.
JOINT_LIMITS = {"j1": (-150.0, 170.0), "j2": (-20.0, 90.0), "j3": (-5.0, 110.0)}
# Coordinates are in millimetres. The reference gives only this box, and the arm reaches less than
# it: the firmware turns a point into angles and does not refuse one that needs a joint outside
# JOINT_LIMITS. `SdkArm.is_idle` watches the angles and stops the arm when that happens.
COORD_LIMITS = {"x": (-360.0, 365.55), "y": (-365.55, 365.55), "z": (-140.0, 130.0)}
# The SDK takes 0 to 200, but a real P340 made a grinding noise at 150. It stayed quiet up to 100,
# the fastest speed tried below that, so the bridge refuses more.
SPEED_RANGE = (1, 100)
DEFAULT_SPEED = 50
STALL_SECONDS = 3.0  # an arm that stands still this long short of its target is stalled
GUARD_DEG = 0.5  # how far past its range a joint may read before the bridge stops the arm
REACH_MM = 1.0  # a move to a point has ended once the pose is this close to it
REACH_DEG = 1.0  # a move has ended once every joint is this close to its target
SETTLE_DEG = 0.1  # and two reads in a row differ by no more than this
ABSOLUTE_MODE = 0  # SDK `set_mode`: absolute Cartesian coordinates
CONSTANT_SPEED_MODE = 0  # SDK `set_speed_mode`: no acceleration or deceleration
BAUDRATE = 115200  # the ultraArm P340's serial speed
PORT_DIR = Path("/dev")
PORT_GLOBS = ("cu.usbserial-*", "cu.wchusbserial*")  # the arm's USB serial on macOS


def find_port(directory: Path = PORT_DIR) -> str | None:
    """Return the one USB serial port that looks like the arm, or None when none does.

    Raises:
        ValueError: More than one port matched, so none of them is unambiguously the arm.
    """
    ports = sorted(str(p) for pattern in PORT_GLOBS for p in directory.glob(pattern))
    if len(ports) > 1:
        raise ValueError(f"--port auto matched more than one port: {', '.join(ports)}")
    return ports[0] if ports else None


def _near(a: list[float], b: list[float], tolerance: float) -> bool:
    """Report whether two joint readings differ by at most `tolerance` on every joint."""
    return all(abs(p - q) <= tolerance for p, q in zip(a, b, strict=True))


class ArmError(Exception):
    """The arm did not answer in time."""


class MoveError(Exception):
    """A move went wrong on the arm, and the bridge stopped the arm."""


class JointLimitError(MoveError):
    """A move drove a joint past its range."""


class StalledError(MoveError):
    """The arm stood still short of its target."""


class Arm(Protocol):
    """What the bridge asks of an arm."""

    def home(self) -> None:
        """Return to the zero position and wait until the arm reports it is there."""
        raise NotImplementedError

    def move_angles(self, j1: float, j2: float, j3: float, speed: int) -> None:
        """Queue a move to joint angles in degrees at `speed`."""
        raise NotImplementedError

    def move(self, x: float, y: float, z: float, speed: int) -> None:
        """Queue a move to a point in millimetres at `speed`."""
        raise NotImplementedError

    def is_idle(self) -> bool:
        """Report whether the arm has finished its last move."""
        raise NotImplementedError

    def pose(self) -> list[float] | None:
        """Read the current x, y, z in millimetres, or None when the arm gave no reading."""
        raise NotImplementedError

    def angles(self) -> list[float] | None:
        """Read the current j1, j2, j3 in degrees, or None when the arm gave no reading."""
        raise NotImplementedError

    def stop(self) -> None:
        """Stop a jog in progress."""
        raise NotImplementedError

    def release(self) -> None:
        """Release every servo so the arm goes limp."""
        raise NotImplementedError

    def close(self) -> None:
        """Close the serial port."""
        raise NotImplementedError


class SdkArm:
    """The real arm, through `pymycobot.ultraArmP340`.

    The SDK has no timeout: a silent arm leaves its call waiting for ever, and the call keeps the
    SDK's own lock. Each call therefore runs on one worker thread under a deadline. A call that
    misses the deadline answers 504 and stays blocked, so every later call also answers 504 until
    the bridge restarts.
    """

    def __init__(self, port: str, timeout: float = 5.0, home_timeout: float = 60.0) -> None:
        from pymycobot import ultraArmP340  # pip install pymycobot
        from pymycobot.error import ultraArmP340DataException

        self._arm = ultraArmP340(port, BAUDRATE)
        self._data_error = ultraArmP340DataException
        self._pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        self._timeout = timeout
        self._home_timeout = home_timeout
        self._lock = threading.Lock()
        self._target: list[float] | None = None  # joint angles
        self._target_pose: list[float] | None = None  # or a point
        self._last_angles: list[float] | None = None
        self._stalled_since: float | None = None
        self._fault: MoveError | None = None  # latched until the next move or home
        # The firmware keeps these two modes across sessions. Fix them, so that a point is absolute
        # and a move runs at one speed whatever an earlier program left behind.
        self._call(self._arm.set_mode, ABSOLUTE_MODE, timeout=timeout)
        self._call(self._arm.set_speed_mode, CONSTANT_SPEED_MODE, timeout=timeout)

    def _call(self, fn: Callable[..., Any], *args: Any, timeout: float) -> Any:
        future = self._pool.submit(fn, *args)
        try:
            return future.result(timeout)
        except concurrent.futures.TimeoutError:
            raise ArmError(f"{fn.__name__} did not finish in {timeout} s") from None

    def home(self) -> None:
        """Return to the zero position (SDK `go_zero`)."""
        self._call(self._arm.go_zero, timeout=self._home_timeout)
        self._forget_move(fault=None)

    def move_angles(self, j1: float, j2: float, j3: float, speed: int) -> None:
        """Queue a move (SDK `set_angles`); the SDK's own range error becomes a ValueError."""
        angles = [j1, j2, j3]
        self._send_move(self._arm.set_angles, angles, speed)
        with self._lock:
            self._target, self._target_pose, self._last_angles = angles, None, None
            self._fault = None

    def move(self, x: float, y: float, z: float, speed: int) -> None:
        """Queue a move to a point (SDK `set_coords`); a bad range becomes a ValueError."""
        pose = [x, y, z]
        self._send_move(self._arm.set_coords, pose, speed)
        with self._lock:
            self._target, self._target_pose, self._last_angles = None, pose, None
            self._fault = None

    def _send_move(self, fn: Callable[..., Any], target: list[float], speed: int) -> None:
        try:
            self._call(fn, target, speed, timeout=self._timeout)
        except self._data_error as exc:
            raise ValueError(str(exc)) from exc

    def _forget_move(self, fault: MoveError | None = None) -> None:
        """Drop the move state; `fault` stays latched so every later `/status` re-raises it."""
        with self._lock:
            self._target = self._target_pose = self._last_angles = self._stalled_since = None
            self._fault = fault

    def _guard(self, angles: list[float]) -> None:
        """Stop the arm and raise when a joint reads past its range."""
        for name, value, (lo, hi) in zip(JOINT_LIMITS, angles, JOINT_LIMITS.values(), strict=True):
            if not lo - GUARD_DEG <= value <= hi + GUARD_DEG:
                error = JointLimitError(
                    f"{name}={value} is outside {lo}..{hi}; the arm was stopped"
                )
                self._forget_move(fault=error)
                try:
                    self.stop()
                except ArmError as exc:
                    sys.stderr.write(f"guard: the stop did not reach the arm: {exc}\n")
                raise error

    def is_idle(self) -> bool:
        """Report whether the arm reached its target and stood still between two reads.

        The P340's `is_moving_end()` answers 0 whether the arm moves or rests, so the bridge reads
        the joint angles instead, as measured on a real arm. A joint past its range stops the arm.
        """
        with self._lock:
            fault = self._fault
        if fault is not None:
            raise fault
        angles = self.angles()
        if angles is None:
            raise ArmError("the arm gave no joint angles")
        self._guard(angles)
        with self._lock:
            last, self._last_angles = self._last_angles, angles
            target, target_pose = self._target, self._target_pose
            if last is None or not _near(angles, last, SETTLE_DEG):
                self._stalled_since = None
                return False
        if target is not None:
            reached = _near(angles, target, REACH_DEG)
        elif target_pose is not None:
            pose = self.pose()
            reached = pose is not None and _near(pose, target_pose, REACH_MM)
        else:
            return True
        if reached:
            with self._lock:
                self._stalled_since = None
        else:
            self._check_stall(angles)
        return reached

    def _check_stall(self, angles: list[float]) -> None:
        """Stop the arm and raise once it has stood still short of its target for too long."""
        now = time.monotonic()
        with self._lock:
            if self._stalled_since is None:
                self._stalled_since = now
            since = self._stalled_since
        if now - since < STALL_SECONDS:
            return
        shown = ", ".join(f"{v:g}" for v in angles)
        error = StalledError(
            f"the arm stopped at [{shown}] short of its target; the arm was stopped"
        )
        self._forget_move(fault=error)
        try:
            self.stop()
        except ArmError as exc:
            sys.stderr.write(f"stall: the stop did not reach the arm: {exc}\n")
        raise error

    def angles(self) -> list[float] | None:
        """Read the joint angles (SDK `get_angles_info`)."""
        angles = self._call(self._arm.get_angles_info, timeout=self._timeout)
        return [float(v) for v in angles[:3]] if angles else None

    def pose(self) -> list[float] | None:
        """Read the position (SDK `get_coords_info`)."""
        coords = self._call(self._arm.get_coords_info, timeout=self._timeout)
        return [float(v) for v in coords[:3]] if coords else None

    def stop(self) -> None:
        """Stop a jog in progress (SDK `set_jog_stop`)."""
        self._call(self._arm.set_jog_stop, timeout=self._timeout)

    def release(self) -> None:
        """Release the servos (SDK `release_all_servos`)."""
        self._call(self._arm.release_all_servos, timeout=self._timeout)

    def close(self) -> None:
        """Close the serial port (SDK `close`), past the worker thread so a stuck call cannot block it."""
        self._arm.close()


class FakeArm:
    """An emulator: a move keeps the arm busy for `move_seconds`, then it reports idle."""

    def __init__(self, move_seconds: float = 1.5) -> None:
        self._angles = [0.0, 0.0, 0.0]
        self._pose = [235.0, 0.0, 130.0]
        self._busy_until = 0.0
        self._move_seconds = move_seconds
        self._lock = threading.Lock()

    def home(self) -> None:
        """Return to the zero position at once."""
        with self._lock:
            self._angles = [0.0, 0.0, 0.0]
            self._pose = [235.0, 0.0, 130.0]

    def move(self, x: float, y: float, z: float, speed: int) -> None:  # noqa: ARG002
        """Take a target point and stay busy for the configured time."""
        with self._lock:
            self._pose = [x, y, z]
            self._busy_until = time.monotonic() + self._move_seconds

    def move_angles(self, j1: float, j2: float, j3: float, speed: int) -> None:  # noqa: ARG002
        """Take a target and stay busy for the configured time."""
        with self._lock:
            self._angles = [j1, j2, j3]
            self._busy_until = time.monotonic() + self._move_seconds

    def is_idle(self) -> bool:
        """Report idle once the busy time has passed."""
        with self._lock:
            return time.monotonic() >= self._busy_until

    def angles(self) -> list[float] | None:
        """Report the last target."""
        with self._lock:
            return list(self._angles)

    def pose(self) -> list[float] | None:
        """Report the last target point."""
        with self._lock:
            return list(self._pose)

    def stop(self) -> None:
        """End the busy time at once."""
        with self._lock:
            self._busy_until = 0.0

    def release(self) -> None:
        """Do nothing: the emulator has no servos."""

    def close(self) -> None:
        """Do nothing: the emulator has no port."""


def _check_speed(body: dict[str, Any]) -> int:
    speed = body.get("speed", DEFAULT_SPEED)
    if isinstance(speed, bool) or not isinstance(speed, int | float):
        raise TypeError("speed must be a number")
    if not SPEED_RANGE[0] <= speed <= SPEED_RANGE[1]:
        raise ValueError(f"speed must be {SPEED_RANGE[0]}..{SPEED_RANGE[1]}")
    return int(speed)


def _check_ranges(body: dict[str, Any], limits: dict[str, tuple[float, float]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, (lo, hi) in limits.items():
        value = body.get(name)
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise TypeError(f"{name} must be a number")
        if not lo <= value <= hi:
            raise ValueError(f"{name}={value} is outside {lo}..{hi}")
        out[name] = float(value)
    out["speed"] = _check_speed(body)
    return out


def check_move(body: dict[str, Any]) -> dict[str, float | int]:
    """Validate a /move_angles body against the joint ranges and return the numbers to send."""
    return _check_ranges(body, JOINT_LIMITS)


def check_point(body: dict[str, Any]) -> dict[str, float | int]:
    """Validate a /move body against the coordinate box and return the numbers to send."""
    return _check_ranges(body, COORD_LIMITS)


def home(arm: Arm) -> tuple[int, dict[str, Any]]:
    """Home the arm and answer once it is there."""
    arm.home()
    return 200, {"ok": True}


def move_angles(arm: Arm, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Queue one move; the arm is still travelling when this returns."""
    m = check_move(body)
    arm.move_angles(float(m["j1"]), float(m["j2"]), float(m["j3"]), int(m["speed"]))
    return 202, {"queued": True}


def move(arm: Arm, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Queue one move to a point; the arm is still travelling when this returns."""
    m = check_point(body)
    arm.move(float(m["x"]), float(m["y"]), float(m["z"]), int(m["speed"]))
    return 202, {"queued": True}


def stop(arm: Arm) -> tuple[int, dict[str, Any]]:
    """Stop a jog in progress."""
    arm.stop()
    return 200, {"ok": True}


def release(arm: Arm) -> tuple[int, dict[str, Any]]:
    """Release the servos; the arm sags under its own weight."""
    arm.release()
    return 200, {"ok": True}


def shutdown_arm(arm: Arm) -> None:
    """Release the servos and close the port, each on a best effort, so the arm never stays held."""
    for step in (arm.release, arm.close):
        try:
            step()
        except Exception as exc:  # noqa: BLE001  # the second step must run after the first fails
            sys.stderr.write(f"shutdown: {step.__name__} failed: {exc}\n")


def read_status(arm: Arm) -> tuple[int, dict[str, Any]]:
    """Ask the arm whether it is still moving and where its joints are."""
    return 200, {
        "state": "idle" if arm.is_idle() else "moving",
        "angles": arm.angles(),
        "pose": arm.pose(),
    }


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
            except MoveError as exc:
                code, payload = 409, {"error": str(exc)}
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
                    "/move_angles": lambda: move_angles(arm, self._json_body()),
                    "/move": lambda: move(arm, self._json_body()),
                    "/stop": lambda: stop(arm),
                    "/release": lambda: release(arm),
                }
            )

    return Handler


def main() -> None:
    """Parse the flags, open the arm, and serve until killed."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--port",
        help="serial port, such as /dev/cu.usbserial-110, or `auto` for the first USB serial port",
    )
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
    arm: Arm
    if args.fake:
        arm = FakeArm()
    else:
        try:
            port = find_port() if args.port == "auto" else args.port
        except ValueError as exc:
            parser.error(str(exc))
        if not port:
            parser.error("--port auto found no USB serial port; check the cable and the power")
        arm = SdkArm(port)
    server = ThreadingHTTPServer((args.listen, args.http_port), make_handler(arm))
    sys.stderr.write(f"arm bridge on http://{args.listen}:{args.http_port}\n")

    def end(_signum: int, _frame: object) -> None:
        # shutdown() waits for serve_forever(), which runs on this thread, so it needs its own.
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, end)
    signal.signal(signal.SIGINT, end)
    try:
        server.serve_forever()
    finally:
        shutdown_arm(arm)
        server.server_close()


if __name__ == "__main__":
    main()
