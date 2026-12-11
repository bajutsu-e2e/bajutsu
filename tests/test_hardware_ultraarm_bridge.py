"""The ultraArm bridge in docs/guides/hardware/ultraarm/bridge answers its HTTP contract."""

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

BRIDGE = Path(__file__).resolve().parents[1] / "docs/guides/hardware/ultraarm/bridge/arm_bridge.py"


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


def test_check_move_accepts_angles_inside_the_joint_ranges() -> None:
    assert arm.check_move({"j1": 0, "j2": -14, "j3": 10, "speed": 80}) == {
        "j1": 0.0,
        "j2": -14.0,
        "j3": 10.0,
        "speed": 80,
    }


@pytest.mark.parametrize(
    "body",
    [
        {"j1": -151, "j2": 0, "j3": 0},
        {"j1": 171, "j2": 0, "j3": 0},
        {"j1": 0, "j2": -36.8, "j3": 18.4},  # the pose that made a real arm rattle
        {"j1": 0, "j2": 91, "j3": 0},
        {"j1": 0, "j2": 0, "j3": -6},
        {"j1": 0, "j2": 0, "j3": 111},
        {"j1": 0, "j2": 0, "j3": 0, "speed": 0},
        {"j1": 0, "j2": 0, "j3": 0, "speed": 101},
    ],
)
def test_check_move_refuses_a_value_outside_the_limits(body: dict[str, object]) -> None:
    with pytest.raises(ValueError, match=r"outside|must be"):
        arm.check_move(body)


@pytest.mark.parametrize(
    "body", [{"j1": "1", "j2": 0, "j3": 0}, {"j1": True, "j2": 0, "j3": 0}, {}]
)
def test_check_move_refuses_a_non_number(body: dict[str, object]) -> None:
    with pytest.raises(TypeError):
        arm.check_move(body)


def test_the_joint_ranges_are_the_ones_the_guide_documents() -> None:
    # A change here must also land in docs/guides/hardware/ultraarm/README.md's Bridge API list.
    assert arm.JOINT_LIMITS == {"j1": (-150.0, 170.0), "j2": (-20.0, 90.0), "j3": (-5.0, 110.0)}


def test_move_is_queued_then_status_goes_idle(url: str) -> None:
    assert _call(url, "/health") == (200, {"ok": True})
    assert _call(url, "/home") == (200, {"ok": True})
    assert _call(url, "/move_angles", {"j1": 10, "j2": -14, "j3": 10}) == (202, {"queued": True})
    code, status = _call(url, "/status")
    assert (code, status["state"], status["angles"]) == (200, "moving", [10.0, -14.0, 10.0])
    deadline = time.monotonic() + 3
    while status["state"] != "idle" and time.monotonic() < deadline:
        time.sleep(0.05)
        _, status = _call(url, "/status")
    assert status["state"] == "idle"


def test_an_angle_outside_a_joint_range_answers_400(url: str) -> None:
    code, body = _call(url, "/move_angles", {"j1": 0, "j2": -36.8, "j3": 18.4})
    assert code == 400
    assert "j2" in str(body["error"])
    assert _call(url, "/status")[1]["state"] == "idle"  # nothing was queued


def test_a_move_to_a_point_is_queued_then_status_goes_idle(url: str) -> None:
    assert _call(url, "/move", {"x": 200, "y": 0, "z": 100}) == (202, {"queued": True})
    code, status = _call(url, "/status")
    assert (code, status["state"], status["pose"]) == (200, "moving", [200.0, 0.0, 100.0])
    deadline = time.monotonic() + 3
    while status["state"] != "idle" and time.monotonic() < deadline:
        time.sleep(0.05)
        _, status = _call(url, "/status")
    assert status["state"] == "idle"


def test_a_point_outside_the_coordinate_box_answers_400(url: str) -> None:
    code, body = _call(url, "/move", {"x": 999, "y": 0, "z": 60})
    assert code == 400
    assert "x=999" in str(body["error"])


@pytest.mark.parametrize(
    "body",
    [
        {"x": 366, "y": 0, "z": 0},
        {"x": -361, "y": 0, "z": 0},
        {"x": 0, "y": 366, "z": 0},
        {"x": 0, "y": 0, "z": 131},
        {"x": 0, "y": 0, "z": -141},
        {"x": 0, "y": 0, "z": 0, "speed": 101},
    ],
)
def test_check_point_refuses_a_value_outside_the_limits(body: dict[str, object]) -> None:
    with pytest.raises(ValueError, match=r"outside|must be"):
        arm.check_point(body)


def test_check_point_accepts_a_point_in_the_box() -> None:
    assert arm.check_point({"x": 200, "y": 0, "z": 100, "speed": 80}) == {
        "x": 200.0,
        "y": 0.0,
        "z": 100.0,
        "speed": 80,
    }


def test_stop_ends_a_move_and_an_unknown_path_answers_404(url: str) -> None:
    _call(url, "/move_angles", {"j1": 10, "j2": 0, "j3": 0})
    assert _call(url, "/stop") == (200, {"ok": True})
    assert _call(url, "/status")[1]["state"] == "idle"
    assert _call(url, "/nowhere", {})[0] == 404


class _SdkData(Exception):
    """Stands in for pymycobot.error.ultraArmP340DataException."""


class _StubSdk:
    """Stands in for pymycobot.ultraArmP340 and records what the bridge calls."""

    calls: ClassVar[list[tuple[str, tuple[Any, ...]]]] = []
    angles: object = (1.0, 2.0, 3.0, 0.0)
    coords: object = (4.0, 5.0, 6.0, 0.0)
    hang = threading.Event()

    def __init__(self, port: str, baudrate: int = 9600) -> None:
        _StubSdk.calls.append(("open", (port, baudrate)))

    def go_zero(self) -> None:
        _StubSdk.calls.append(("go_zero", ()))
        if _StubSdk.hang.is_set():
            threading.Event().wait(5)

    def set_angles(self, angles: list[float], speed: int) -> None:
        _StubSdk.calls.append(("set_angles", (angles, speed)))
        if speed == 7:
            raise _SdkData("Speed out of range")

    def set_coords(self, coords: list[float], speed: int) -> None:
        _StubSdk.calls.append(("set_coords", (coords, speed)))

    def get_angles_info(self) -> object:
        return _StubSdk.angles

    def get_coords_info(self) -> object:
        return _StubSdk.coords

    def set_mode(self, mode: int) -> None:
        _StubSdk.calls.append(("set_mode", (mode,)))

    def set_speed_mode(self, mode: int) -> None:
        _StubSdk.calls.append(("set_speed_mode", (mode,)))

    def set_jog_stop(self) -> None:
        _StubSdk.calls.append(("set_jog_stop", ()))

    def release_all_servos(self) -> None:
        _StubSdk.calls.append(("release_all_servos", ()))

    def close(self) -> None:
        _StubSdk.calls.append(("close", ()))


@pytest.fixture
def sdk_arm(monkeypatch: pytest.MonkeyPatch) -> Any:
    package = types.ModuleType("pymycobot")
    package.ultraArmP340 = _StubSdk  # type: ignore[attr-defined]
    errors = types.ModuleType("pymycobot.error")
    errors.ultraArmP340DataException = _SdkData  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "pymycobot", package)
    monkeypatch.setitem(sys.modules, "pymycobot.error", errors)
    _StubSdk.angles = (1.0, 2.0, 3.0, 0.0)
    _StubSdk.coords = (4.0, 5.0, 6.0, 0.0)
    _StubSdk.hang.clear()
    _StubSdk.calls.clear()
    return arm.SdkArm("/dev/ttyUSB0", timeout=0.3, home_timeout=0.3)


def test_the_sdk_arm_maps_each_bridge_call_to_one_sdk_call(sdk_arm: Any) -> None:
    sdk_arm.home()
    sdk_arm.move_angles(0.0, -14.0, 10.0, 80)
    sdk_arm.stop()
    assert _StubSdk.calls == [
        ("open", ("/dev/ttyUSB0", 115200)),
        ("set_mode", (0,)),
        ("set_speed_mode", (0,)),
        ("go_zero", ()),
        ("set_angles", ([0.0, -14.0, 10.0], 80)),
        ("set_jog_stop", ()),
    ]


def test_stop_goes_through_the_sdk_and_waits_behind_a_stuck_call(sdk_arm: Any) -> None:
    _StubSdk.hang.set()
    stuck = arm.SdkArm("/dev/ttyUSB0", timeout=0.2, home_timeout=0.2)
    with pytest.raises(arm.ArmError):
        stuck.home()
    with pytest.raises(arm.ArmError, match="set_jog_stop did not finish"):
        stuck.stop()


def test_the_sdk_arm_reads_the_joint_angles(sdk_arm: Any) -> None:
    assert sdk_arm.angles() == [1.0, 2.0, 3.0]
    _StubSdk.angles = None
    assert sdk_arm.angles() is None


def test_the_arm_is_idle_once_two_reads_agree_and_it_reached_its_target(sdk_arm: Any) -> None:
    sdk_arm.move_angles(0.0, -14.0, 10.0, 80)
    _StubSdk.angles = (0.0, -2.0, 2.0, 0.0)
    assert sdk_arm.is_idle() is False  # the first read has nothing to compare with
    _StubSdk.angles = (0.0, -9.0, 6.0, 0.0)
    assert sdk_arm.is_idle() is False  # still travelling
    _StubSdk.angles = (0.0, -14.0, 10.0, 0.0)
    assert sdk_arm.is_idle() is False  # arrived, but the last read differed
    assert sdk_arm.is_idle() is True


def test_an_arm_that_stands_still_short_of_its_target_is_not_idle(sdk_arm: Any) -> None:
    sdk_arm.move_angles(0.0, -14.0, 10.0, 80)
    _StubSdk.angles = (1.0, 2.0, 3.0, 0.0)
    assert sdk_arm.is_idle() is False
    assert sdk_arm.is_idle() is False


def test_the_arm_is_idle_after_homing_once_the_angles_hold(sdk_arm: Any) -> None:
    sdk_arm.home()
    assert sdk_arm.is_idle() is False
    assert sdk_arm.is_idle() is True


def test_a_move_to_a_point_goes_through_set_coords(sdk_arm: Any) -> None:
    sdk_arm.move(200.0, 0.0, 100.0, 80)
    assert _StubSdk.calls[-1] == ("set_coords", ([200.0, 0.0, 100.0], 80))


def test_a_move_to_a_point_is_idle_once_the_pose_reaches_it_and_holds(sdk_arm: Any) -> None:
    sdk_arm.move(200.0, 0.0, 100.0, 80)
    _StubSdk.coords = (150.0, 0.0, 60.0, 0.0)
    assert sdk_arm.is_idle() is False
    assert sdk_arm.is_idle() is False  # still, but short of the point
    _StubSdk.coords = (200.0, 0.0, 100.0, 0.0)
    assert sdk_arm.is_idle() is True


def test_a_joint_read_past_its_range_stops_the_arm_and_raises(sdk_arm: Any) -> None:
    sdk_arm.move(150.0, 0.0, 60.0, 80)
    _StubSdk.angles = (0.0, -36.8, 18.4, 0.0)  # what the firmware read for that point
    with pytest.raises(arm.JointLimitError, match=r"j2=-36\.8"):
        sdk_arm.is_idle()
    assert _StubSdk.calls[-1] == ("set_jog_stop", ())


def test_an_arm_standing_short_of_its_target_is_stopped_after_a_while(
    sdk_arm: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = [100.0]
    monkeypatch.setattr(arm.time, "monotonic", lambda: clock[0])
    sdk_arm.move_angles(0.0, -14.0, 10.0, 80)
    _StubSdk.angles = (68.0, 6.5, 57.5, 0.0)  # where a real arm halted
    assert sdk_arm.is_idle() is False  # the first read has nothing to compare with
    assert sdk_arm.is_idle() is False  # still short, the timer starts
    clock[0] += arm.STALL_SECONDS - 0.5
    assert sdk_arm.is_idle() is False
    clock[0] += 1.0
    with pytest.raises(arm.StalledError, match=r"stopped at \[68, 6\.5, 57\.5\]"):
        sdk_arm.is_idle()
    assert _StubSdk.calls[-1] == ("set_jog_stop", ())


def test_a_stall_stays_latched_until_the_next_move(
    sdk_arm: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = [100.0]
    monkeypatch.setattr(arm.time, "monotonic", lambda: clock[0])
    sdk_arm.move_angles(0.0, -14.0, 10.0, 80)
    _StubSdk.angles = (68.0, 6.5, 57.5, 0.0)
    sdk_arm.is_idle()
    sdk_arm.is_idle()
    clock[0] += arm.STALL_SECONDS + 1.0
    with pytest.raises(arm.StalledError):
        sdk_arm.is_idle()
    for _ in range(3):  # a standing arm must not read as a finished move
        with pytest.raises(arm.StalledError):
            sdk_arm.is_idle()
    sdk_arm.move_angles(0.0, 0.0, 0.0, 80)  # a new move clears the fault
    assert sdk_arm.is_idle() is False


def test_a_joint_limit_stays_latched_after_the_joint_reads_in_range_again(sdk_arm: Any) -> None:
    sdk_arm.move(150.0, 0.0, 60.0, 80)
    _StubSdk.angles = (0.0, -36.8, 18.4, 0.0)
    with pytest.raises(arm.JointLimitError):
        sdk_arm.is_idle()
    _StubSdk.angles = (0.0, 0.0, 0.0, 0.0)
    with pytest.raises(arm.JointLimitError):
        sdk_arm.is_idle()


def test_a_slow_arm_that_keeps_moving_is_never_called_stalled(
    sdk_arm: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = [100.0]
    monkeypatch.setattr(arm.time, "monotonic", lambda: clock[0])
    sdk_arm.move_angles(0.0, -14.0, 10.0, 80)
    for step in range(20):
        _StubSdk.angles = (step * 0.5, 0.0, 0.0, 0.0)
        clock[0] += 1.0
        assert sdk_arm.is_idle() is False
    assert ("set_jog_stop", ()) not in _StubSdk.calls


def test_the_stall_timer_restarts_when_the_arm_moves_again(
    sdk_arm: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = [100.0]
    monkeypatch.setattr(arm.time, "monotonic", lambda: clock[0])
    sdk_arm.move_angles(0.0, -14.0, 10.0, 80)
    _StubSdk.angles = (68.0, 6.5, 57.5, 0.0)
    sdk_arm.is_idle()
    sdk_arm.is_idle()
    clock[0] += arm.STALL_SECONDS - 0.5
    _StubSdk.angles = (70.0, 6.5, 57.5, 0.0)  # it moved again
    assert sdk_arm.is_idle() is False
    clock[0] += 2.0
    assert sdk_arm.is_idle() is False  # the timer started over, so this is not a stall yet


def test_a_joint_just_inside_the_guard_margin_does_not_stop_the_arm(sdk_arm: Any) -> None:
    _StubSdk.angles = (0.0, -20.4, 0.0, 0.0)
    sdk_arm.is_idle()
    assert ("set_jog_stop", ()) not in _StubSdk.calls


def test_a_stall_answers_409_on_status() -> None:
    def stalled() -> bool:
        raise arm.StalledError("the arm stopped short")

    fake = arm.FakeArm()
    fake.is_idle = stalled
    server = ThreadingHTTPServer(("127.0.0.1", 0), arm.make_handler(fake))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        code, body = _call(f"http://127.0.0.1:{server.server_address[1]}", "/status")
    finally:
        server.shutdown()
        server.server_close()
    assert (code, body) == (409, {"error": "the arm stopped short"})


def test_a_silent_angle_read_is_an_arm_error(sdk_arm: Any) -> None:
    _StubSdk.angles = None
    with pytest.raises(arm.ArmError, match="no joint angles"):
        sdk_arm.is_idle()


def test_the_sdk_arm_turns_an_sdk_range_error_into_a_value_error(sdk_arm: Any) -> None:
    with pytest.raises(ValueError, match="Speed out of range"):
        sdk_arm.move_angles(0.0, 0.0, 0.0, 7)


def test_a_call_that_misses_its_deadline_is_an_arm_error(sdk_arm: Any) -> None:
    _StubSdk.hang.set()
    with pytest.raises(arm.ArmError, match="go_zero did not finish"):
        sdk_arm.home()


def test_release_answers_200_on_the_emulator(url: str) -> None:
    assert _call(url, "/release", {}) == (200, {"ok": True})


def test_the_sdk_arm_releases_the_servos_and_closes_the_port(sdk_arm: Any) -> None:
    sdk_arm.release()
    sdk_arm.close()
    assert _StubSdk.calls[-2:] == [("release_all_servos", ()), ("close", ())]


def test_shutdown_closes_the_port_even_when_the_release_fails(sdk_arm: Any) -> None:
    _StubSdk.hang.set()
    stuck = arm.SdkArm("/dev/ttyUSB0", timeout=0.2, home_timeout=0.2)
    with pytest.raises(arm.ArmError):
        stuck.home()  # the worker thread is now busy, so release misses its deadline
    arm.shutdown_arm(stuck)
    assert _StubSdk.calls[-1] == ("close", ())


def test_find_port_returns_the_one_usb_serial_port(tmp_path: Path) -> None:
    for name in ("cu.wchusbserial9", "cu.Bluetooth"):
        (tmp_path / name).touch()
    assert arm.find_port(tmp_path) == str(tmp_path / "cu.wchusbserial9")


def test_find_port_refuses_when_more_than_one_port_matches(tmp_path: Path) -> None:
    for name in ("cu.usbserial-2130", "cu.usbserial-1"):
        (tmp_path / name).touch()
    with pytest.raises(ValueError, match="more than one port"):
        arm.find_port(tmp_path)


def test_find_port_returns_none_without_a_port(tmp_path: Path) -> None:
    (tmp_path / "cu.Bluetooth").touch()
    assert arm.find_port(tmp_path) is None
