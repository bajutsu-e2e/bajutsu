"""The Android side of the luminance grid (BE-0547 unit 3): the channel client and the driver."""

from __future__ import annotations

import http.client
import http.server
import threading
from collections.abc import Iterator
from typing import ClassVar

import pytest

from bajutsu.common.backend_cli import adb_resident
from bajutsu.common.drivers import base, tracing
from bajutsu.common.drivers.adb import (
    AdbDriver,
    AdbResidentError,
    AdbResidentTimeout,
    RenderGridFn,
)


class _GridHandler(http.server.BaseHTTPRequestHandler):
    status: ClassVar[int] = 200
    headers_out: ClassVar[dict[str, str]] = {}
    payload: ClassVar[bytes] = b""
    last_path: ClassVar[str | None] = None

    def do_GET(self) -> None:
        type(self).last_path = self.path
        self.send_response(self.status)
        self.send_header("Content-Length", str(len(self.payload)))
        for name, value in self.headers_out.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(self.payload)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def grid_server() -> Iterator[int]:
    _GridHandler.status = 200
    _GridHandler.payload = bytes([1, 2, 3, 4, 5, 6])
    _GridHandler.headers_out = {
        "X-Bajutsu-Grid-Columns": "3",
        "X-Bajutsu-Grid-Rows": "2",
        "X-Bajutsu-Grid-Captured-At": "4242",
    }
    server = http.server.HTTPServer(("127.0.0.1", 0), _GridHandler)
    threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
    ).start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()


def test_fetch_render_grid_asks_in_pixels_and_records_dp(grid_server: int) -> None:
    grid = adb_resident.fetch_render_grid(grid_server, 11, 4)

    assert _GridHandler.last_path == "/render-grid?cell=11"
    assert grid == base.RenderGrid(
        cell_points=4, columns=3, rows=2, luma=bytes([1, 2, 3, 4, 5, 6]), captured_at=4242
    )


@pytest.mark.parametrize("status", [404, 500])
def test_fetch_render_grid_raises_on_a_non_200(grid_server: int, status: int) -> None:
    _GridHandler.status = status
    with pytest.raises(AdbResidentError, match=str(status)):
        adb_resident.fetch_render_grid(grid_server, 11, 4)


@pytest.mark.parametrize(
    "broken",
    [
        {"X-Bajutsu-Grid-Columns": "4"},  # the body no longer holds one byte per cell
        {"X-Bajutsu-Grid-Rows": "two"},
        {"X-Bajutsu-Grid-Captured-At": ""},
    ],
)
def test_fetch_render_grid_rejects_a_grid_that_disagrees_with_itself(
    grid_server: int, broken: dict[str, str]
) -> None:
    _GridHandler.headers_out = {**_GridHandler.headers_out, **broken}
    with pytest.raises(AdbResidentError, match="render grid failed"):
        adb_resident.fetch_render_grid(grid_server, 11, 4)


def test_fetch_render_grid_raises_when_nothing_is_listening() -> None:
    server = http.server.HTTPServer(("127.0.0.1", 0), _GridHandler)
    port = server.server_port
    server.server_close()
    with pytest.raises(AdbResidentError):
        adb_resident.fetch_render_grid(port, 11, 4)


def _driver(render_grid: RenderGridFn | None, **kw: object) -> AdbDriver:
    # `wm density` is the only subprocess `render_grid` needs: 420 / 160 = 2.625.
    return AdbDriver(
        "U",
        run=lambda _a: "Physical density: 420\n",
        render_grid_on_device=render_grid,
        **kw,  # type: ignore[arg-type]
    )


def _flat(cell_points: int) -> base.RenderGrid:
    return base.RenderGrid(cell_points=cell_points, columns=1, rows=1, luma=b"\x00", captured_at=0)


@pytest.mark.parametrize(("cell_points", "cell_px"), [(4, 10), (8, 21), (16, 42)])
def test_the_driver_converts_dp_to_device_pixels(cell_points: int, cell_px: int) -> None:
    asked: list[tuple[int, int]] = []

    def capture(px: int, points: int) -> base.RenderGrid:
        asked.append((px, points))
        return _flat(points)

    assert _driver(capture).render_grid(cell_points).cell_points == cell_points
    assert asked == [(cell_px, cell_points)]


def test_a_lease_without_the_resident_server_cannot_capture_a_grid() -> None:
    with pytest.raises(base.UnsupportedAction, match="resident server"):
        _driver(None).render_grid(4)


def test_a_channel_fault_fails_the_call_rather_than_reading_as_unchanged() -> None:
    def fault(_px: int, _points: int) -> base.RenderGrid:
        raise AdbResidentError("gone")

    with pytest.raises(base.UnsupportedAction, match="gone"):
        _driver(fault).render_grid(4)


def test_the_driver_reads_the_clock_the_grid_is_stamped_with() -> None:
    assert _driver(None, fetch_clock=lambda: 981.0).render_clock_ms() == 981
    assert _driver(None, fetch_clock=lambda: None).render_clock_ms() is None
    assert _driver(None).render_clock_ms() is None


def test_the_driver_declares_the_capability_and_the_protocol() -> None:
    assert base.Capability.RENDER_GRID in AdbDriver.CAPABILITIES
    assert isinstance(_driver(None), base.RenderGridProvider)


def test_the_resident_channel_serves_the_grid_through_the_leased_port() -> None:
    asked: list[tuple[int, int, int]] = []

    def probe(port: int, px: int, points: int) -> base.RenderGrid:
        asked.append((port, px, points))
        return _flat(points)

    server = adb_resident.ResidentServer("U", run=lambda _a: "", render_grid_probe=probe)
    server._launch = lambda: None  # type: ignore[method-assign]
    server._host_port = 4321
    channel = server.start()

    assert channel.render_grid is not None
    channel.render_grid(11, 4)
    assert asked == [(4321, 11, 4)]


def test_a_traced_driver_records_the_grid_round_trip_while_its_trace_is_open() -> None:
    with tracing.open_trace() as ctx:
        driver = _driver(lambda _px, points: _flat(points))
        driver.render_grid(4)
    # Once the trace closes the wrap passes straight through.
    assert driver.render_grid(4) == _flat(4)
    assert [r.name for r in ctx.records if r.name == "render_grid"] == ["render_grid"]


def test_a_timed_out_grid_is_reported_as_a_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Slow(http.client.HTTPConnection):
        def request(self, *args: object, **kwargs: object) -> None:
            raise TimeoutError("slow")

    monkeypatch.setattr("http.client.HTTPConnection", _Slow)
    with pytest.raises(AdbResidentTimeout):
        adb_resident.fetch_render_grid(1, 11, 4)
