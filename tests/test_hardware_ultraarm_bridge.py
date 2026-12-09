"""The ultraArm bridge in docs/guides/hardware/ultraarm-bridge answers its HTTP contract."""

import importlib.util
import json
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import ModuleType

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
    server = ThreadingHTTPServer(("127.0.0.1", 0), arm.make_handler(arm.FakeLink(0.3)))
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
