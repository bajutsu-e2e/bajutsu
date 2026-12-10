"""The ultraArm bridge in docs/guides/hardware/ultraarm-bridge answers its HTTP contract."""

import importlib.util
import json
import sys
import threading
import time
import types
import urllib.error
import urllib.request
from collections.abc import Iterator
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import ModuleType
from typing import Any, ClassVar

import pytest

BRIDGE = Path(__file__).resolve().parents[1] / "docs/guides/hardware/ultraarm-bridge/arm_bridge.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("arm_bridge", BRIDGE)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


arm = _load()


@pytest.fixture
def url() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), arm.make_handler(arm.FakeArm(0.3)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def _call(url: str, path: str, body: object = None) -> tuple[int, dict[str, object]]:
    data = None if body is None else json.dumps(body).encode()
    method = "GET" if body is None and path in ("/health", "/status") else "POST"
    request = urllib.request.Request(url + path, data=data, method=method)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


def test_check_move_accepts_a_point_in_the_workspace() -> None:
    assert arm.check_move({"x": 150, "y": 0, "z": 60, "speed": 80}) == {
        "x": 150.0,
        "y": 0.0,
        "z": 60.0,
        "speed": 80,
    }


@pytest.mark.parametrize(
    "body",
    [
        {"x": 999, "y": 0, "z": 60},
        {"x": 0, "y": 0, "z": -141},
        {"x": 0, "y": 0, "z": 0, "speed": 0},
        {"x": 0, "y": 0, "z": 0, "speed": 201},
    ],
)
def test_check_move_refuses_a_value_outside_the_limits(body: dict[str, object]) -> None:
    with pytest.raises(ValueError, match=r"outside|must be"):
        arm.check_move(body)


@pytest.mark.parametrize("body", [{"x": "1", "y": 0, "z": 0}, {"x": True, "y": 0, "z": 0}, {}])
def test_check_move_refuses_a_non_number(body: dict[str, object]) -> None:
    with pytest.raises(TypeError):
        arm.check_move(body)


def test_move_is_queued_then_status_goes_idle(url: str) -> None:
    assert _call(url, "/health") == (200, {"ok": True})
    assert _call(url, "/home") == (200, {"ok": True})
    assert _call(url, "/move", {"x": 150, "y": 0, "z": 60}) == (202, {"queued": True})
    code, status = _call(url, "/status")
    assert (code, status["state"], status["pose"]) == (200, "moving", [150.0, 0.0, 60.0])
    deadline = time.monotonic() + 3
    while status["state"] != "idle" and time.monotonic() < deadline:
        time.sleep(0.05)
        _, status = _call(url, "/status")
    assert status["state"] == "idle"


def test_a_target_outside_the_workspace_answers_400(url: str) -> None:
    code, body = _call(url, "/move", {"x": 999, "y": 0, "z": 60})
    assert code == 400
    assert "outside" in str(body["error"])


def test_stop_ends_a_move_and_an_unknown_path_answers_404(url: str) -> None:
    _call(url, "/move", {"x": 10, "y": 0, "z": 0})
    assert _call(url, "/stop") == (200, {"ok": True})
    assert _call(url, "/status")[1]["state"] == "idle"
    assert _call(url, "/nowhere", {})[0] == 404


class _SdkData(Exception):
    """Stands in for pymycobot.error.ultraArmP340DataException."""


class _StubSdk:
    """Stands in for pymycobot.ultraArmP340 and records what the bridge calls."""

    calls: ClassVar[list[tuple[str, tuple[Any, ...]]]] = []
    moving_end: object = 1
    coords: object = (1.0, 2.0, 3.0, 0.0)
    hang = threading.Event()

    def __init__(self, port: str) -> None:
        _StubSdk.calls.append(("open", (port,)))

    def go_zero(self) -> None:
        _StubSdk.calls.append(("go_zero", ()))
        if _StubSdk.hang.is_set():
            threading.Event().wait(5)

    def set_coords(self, coords: list[float], speed: int) -> None:
        _StubSdk.calls.append(("set_coords", (coords, speed)))
        if speed == 7:
            raise _SdkData("Speed out of range")

    def is_moving_end(self) -> object:
        return _StubSdk.moving_end

    def get_coords_info(self) -> object:
        return _StubSdk.coords

    def set_jog_stop(self) -> None:
        _StubSdk.calls.append(("set_jog_stop", ()))


class _StubPort:
    """Stands in for the serial port the SDK holds."""

    def __init__(self) -> None:
        self.written: list[bytes] = []

    def write(self, data: bytes) -> None:
        self.written.append(data)

    def flush(self) -> None:
        pass


class _ClosedPort(_StubPort):
    def write(self, data: bytes) -> None:
        raise OSError("port is closed")


class _StubSdkWithPort(_StubSdk):
    def __init__(self, port: str) -> None:
        super().__init__(port)
        self._serial_port = _StubPort()


@pytest.fixture
def sdk_arm(monkeypatch: pytest.MonkeyPatch) -> Any:
    package = types.ModuleType("pymycobot")
    package.ultraArmP340 = _StubSdk  # type: ignore[attr-defined]
    errors = types.ModuleType("pymycobot.error")
    errors.ultraArmP340DataException = _SdkData  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "pymycobot", package)
    monkeypatch.setitem(sys.modules, "pymycobot.error", errors)
    _StubSdk.moving_end, _StubSdk.coords = 1, (1.0, 2.0, 3.0, 0.0)
    _StubSdk.hang.clear()
    _StubSdk.calls.clear()
    return arm.SdkArm("/dev/ttyUSB0", timeout=0.3, home_timeout=0.3)


def test_the_sdk_arm_maps_each_bridge_call_to_one_sdk_call(sdk_arm: Any) -> None:
    sdk_arm.home()
    sdk_arm.move(150.0, 0.0, 60.0, 80)
    sdk_arm.stop()  # the stub exposes no serial port, so stop goes through the SDK
    assert _StubSdk.calls == [
        ("open", ("/dev/ttyUSB0",)),
        ("go_zero", ()),
        ("set_coords", ([150.0, 0.0, 60.0], 80)),
        ("set_jog_stop", ()),
    ]


def test_stop_writes_the_stop_line_to_the_port_past_a_stuck_sdk_call(
    sdk_arm: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys.modules["pymycobot"], "ultraArmP340", _StubSdkWithPort)
    stuck = arm.SdkArm("/dev/ttyUSB0", timeout=0.2, home_timeout=0.2)
    _StubSdk.hang.set()
    with pytest.raises(arm.ArmError):
        stuck.home()
    stuck.stop()
    assert stuck._arm._serial_port.written == [b"M15\r"]
    assert ("set_jog_stop", ()) not in _StubSdk.calls


def test_the_sdk_arm_reads_state_and_pose(sdk_arm: Any) -> None:
    assert sdk_arm.is_idle() is True
    _StubSdk.moving_end = 0
    assert sdk_arm.is_idle() is False
    assert sdk_arm.pose() == [1.0, 2.0, 3.0]
    _StubSdk.coords = None
    assert sdk_arm.pose() is None


def test_the_sdk_arm_turns_a_silent_move_check_into_an_arm_error(sdk_arm: Any) -> None:
    _StubSdk.moving_end = None
    with pytest.raises(arm.ArmError, match="no reply"):
        sdk_arm.is_idle()


def test_the_sdk_arm_turns_an_sdk_range_error_into_a_value_error(sdk_arm: Any) -> None:
    with pytest.raises(ValueError, match="Speed out of range"):
        sdk_arm.move(0.0, 0.0, 0.0, 7)


def test_a_call_that_misses_its_deadline_is_an_arm_error(sdk_arm: Any) -> None:
    _StubSdk.hang.set()
    with pytest.raises(arm.ArmError, match="go_zero did not finish"):
        sdk_arm.home()


def test_a_port_that_refuses_the_stop_line_is_an_arm_error(
    sdk_arm: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys.modules["pymycobot"], "ultraArmP340", _StubSdkWithPort)
    closed = arm.SdkArm("/dev/ttyUSB0")
    closed._arm._serial_port = _ClosedPort()
    with pytest.raises(arm.ArmError, match="did not reach the port"):
        closed.stop()
