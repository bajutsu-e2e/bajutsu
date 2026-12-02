"""The iOS side of the luminance grid (BE-0547 unit 4): the driver over a fake runner transport."""

from __future__ import annotations

import base64
import json
from collections.abc import Mapping
from typing import Any

import pytest

from bajutsu.common import backends
from bajutsu.common.drivers import base
from bajutsu.common.drivers.xcuitest import (
    XcuitestChannelError,
    XcuitestDriver,
    XcuitestRouteMissingError,
)
from bajutsu.common.drivers.xcuitest._reply import _Reply


def _driver(reply: _Reply | Exception, asked: list[str] | None = None) -> XcuitestDriver:
    def transport(method: str, path: str, _body: Mapping[str, Any] | None) -> _Reply:
        assert method == "GET"
        if asked is not None:
            asked.append(path)
        if isinstance(reply, Exception):
            raise reply
        return reply

    return XcuitestDriver(transport=transport)


def _json(payload: object, status: str = "ok") -> _Reply:
    return _Reply(status=status, raw=json.dumps(payload).encode())


def _grid_payload(**overrides: object) -> dict[str, object]:
    luma = base64.b64encode(bytes([9, 8])).decode()
    return {"columns": 2, "rows": 1, "capturedAt": 77, "luma": luma, **overrides}


def test_render_grid_asks_in_points_and_decodes_the_reply() -> None:
    asked: list[str] = []
    grid = _driver(_json(_grid_payload()), asked).render_grid(4)

    assert asked == ["/render-grid?cell=4"]
    assert grid == base.RenderGrid(
        cell_points=4, columns=2, rows=1, luma=bytes([9, 8]), captured_at=77
    )


@pytest.mark.parametrize(
    "payload",
    [
        {},
        _grid_payload(columns=3),  # the bytes no longer hold one per cell
        _grid_payload(luma="not base64!"),
        _grid_payload(capturedAt=None),
    ],
)
def test_render_grid_rejects_a_malformed_reply(payload: dict[str, object]) -> None:
    with pytest.raises(XcuitestChannelError, match="malformed render grid"):
        _driver(_json(payload)).render_grid(4)


def test_render_grid_names_a_runner_that_predates_the_route() -> None:
    reply = _Reply(status="error", raw=b'{"status":"error","message":"unknown endpoint"}')
    with pytest.raises(XcuitestRouteMissingError, match="make runner-build"):
        _driver(reply).render_grid(4)


def test_render_grid_raises_when_the_capture_failed() -> None:
    with pytest.raises(XcuitestChannelError, match="status=error"):
        _driver(_json({"status": "error"}, status="error")).render_grid(4)


def test_render_clock_reads_the_runners_clock() -> None:
    asked: list[str] = []
    assert _driver(_json({"ms": 4321}), asked).render_clock_ms() == 4321
    assert asked == ["/clock"]


@pytest.mark.parametrize(
    "reply",
    [_json({}), _Reply(status="error"), XcuitestChannelError("gone")],
)
def test_render_clock_answers_none_rather_than_raising(reply: _Reply | Exception) -> None:
    assert _driver(reply).render_clock_ms() is None


def test_the_capability_covers_the_simulator_and_not_a_real_device() -> None:
    assert base.Capability.RENDER_GRID in backends.capabilities_for_route("ios-simulator")
    assert base.Capability.RENDER_GRID not in backends.capabilities_for_route("ios-device")
    assert base.Capability.RENDER_GRID not in backends.capabilities_for_route("ios-live")
    assert isinstance(_driver(_json({})), base.RenderGridProvider)


def test_a_real_device_driver_does_not_offer_the_grid() -> None:
    driver = XcuitestDriver(transport=lambda _m, _p, _b: _Reply(status="ok"), is_real_device=True)

    assert base.Capability.RENDER_GRID not in driver.capabilities()
