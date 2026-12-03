"""The `maestro` actuator's comparison harness, against a booted emulator and the Compose showcase.

Three measurements, on the showcase Log screen, whose `log.count` button increments a counter:

* **Latency.** `query()` and `tap_point` 30 times each, on both transports and on the adb actuator,
  printed as p50 and p95. No threshold applies: adoption is a maintainer's call, not a verdict.
* **Read purity.** 20 `query()` calls in a row on a still screen return equal element lists.
* **Act at most once.** 50 taps raise the counter by 50. Then one tap whose transport is ended right
  after the request leaves raises it by 0 or 1, the transport raises `MaestroActUncertain`, and the
  driver does not resend.

Never part of `make check`: the `ondevice` marker deselects it, and a module-level skip drops it
unless `BAJUTSU_MAESTRO_SERIAL` names a device. That device must be on the adb server at port 5037,
the one Maestro reads, with the showcase Compose APK installed and `maestro` on PATH. Run it serially
(`-n0`): every case drives the one device.
"""

from __future__ import annotations

import os
import statistics
import time
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from bajutsu.common import backends
from bajutsu.common.drivers import base
from bajutsu.common.drivers.maestro import MaestroDriver
from bajutsu.common.drivers.maestro.errors import MaestroActUncertain
from bajutsu.common.drivers.maestro.mcp_transport import McpTransport
from bajutsu.common.drivers.maestro.readiness import require_ready
from bajutsu.common.drivers.maestro.shell import ShellChannel, default_server_run
from bajutsu.common.drivers.maestro.transport import MaestroTransport

pytestmark = pytest.mark.ondevice

_serial = os.environ.get("BAJUTSU_MAESTRO_SERIAL")
if not _serial:
    pytest.skip(
        "the maestro harness needs BAJUTSU_MAESTRO_SERIAL (an emulator on the port 5037 adb server "
        "with the showcase Compose APK installed and maestro on PATH)",
        allow_module_level=True,
    )
SERIAL: str = _serial
PACKAGE = "com.bajutsu.showcase.android.compose"
_COUNT: base.Selector = {"id": "log.count.value"}
_BUTTON: base.Selector = {"id": "log.count"}
_LOG_TAB: base.Selector = {"id": "log"}
_LATENCY_RUNS = 30
_PURITY_READS = 20
_TAPS = 50


class _KillAfterRun(McpTransport):
    """An MCP transport that ends its server right after the next `run` request leaves."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.armed = False
        self.raised: list[Exception] = []

    def _write(self, message: dict[str, Any]) -> None:
        super()._write(message)
        is_run = message.get("params", {}).get("name") == "run"
        if self.armed and is_run and self._proc is not None:
            self.armed = False
            self._proc.kill()

    def run_flow(self, yaml: str, timeout: float) -> None:
        try:
            super().run_flow(yaml, timeout)
        except MaestroActUncertain as exc:
            self.raised.append(exc)
            raise


def _shell() -> ShellChannel:
    return ShellChannel(SERIAL, run=default_server_run)


def _driver(transport: MaestroTransport, shell: ShellChannel) -> MaestroDriver:
    return MaestroDriver(SERIAL, transport, shell, package=PACKAGE)


def _transport(kind: str, shell: ShellChannel) -> MaestroTransport:
    from bajutsu.common.drivers.maestro.cli_transport import CliTransport

    executable = require_ready(SERIAL)
    if kind == "mcp":
        return _KillAfterRun(executable, SERIAL, shell)
    return CliTransport(executable, SERIAL, shell)


def _count(driver: base.Driver) -> int:
    value = base.resolve_unique(driver.query(), _COUNT)["value"]
    assert value is not None
    return int(value)


def _open_log_screen(driver: MaestroDriver) -> None:
    # The counter stops at 99, so every case starts it from 0 on fresh app data.
    default_server_run(["adb", "-s", SERIAL, "shell", "pm", "clear", PACKAGE])
    shell = _shell()
    component = shell.launcher_component(PACKAGE)
    assert component, f"{PACKAGE} is not installed on {SERIAL}"
    shell.launch(component)
    deadline = time.monotonic() + 30
    while not base.find_all(driver.query(), _LOG_TAB):
        assert time.monotonic() < deadline, "the showcase never showed its Log tab"
    driver.tap(_LOG_TAB)
    deadline = time.monotonic() + 30
    while not base.find_all(driver.query(), _COUNT):
        assert time.monotonic() < deadline, "the Log screen never showed its counter"


@pytest.fixture
def mcp() -> Iterator[tuple[MaestroDriver, _KillAfterRun]]:
    shell = _shell()
    transport = _transport("mcp", shell)
    assert isinstance(transport, _KillAfterRun)
    driver = _driver(transport, shell)
    try:
        _open_log_screen(driver)
        yield driver, transport
    finally:
        driver.close()


def _wait_for_count(driver: base.Driver, want: Callable[[int], bool], timeout: float = 10) -> int:
    deadline = time.monotonic() + timeout
    while True:
        got = _count(driver)
        if want(got) or time.monotonic() >= deadline:
            return got
        time.sleep(0.1)


def _p(samples: list[float], q: float) -> float:
    ordered = sorted(samples)
    return ordered[min(len(ordered) - 1, round(q * (len(ordered) - 1)))]


def _measure(driver: base.Driver, runs: int) -> tuple[list[float], list[float]]:
    reads: list[float] = []
    taps: list[float] = []
    el = base.resolve_unique(driver.query(), _BUTTON)
    point = base.frame_center(el["frame"])
    for _ in range(runs):
        start = time.monotonic()
        driver.query()
        reads.append(time.monotonic() - start)
        start = time.monotonic()
        driver.tap_point(point)
        taps.append(time.monotonic() - start)
    return reads, taps


def test_read_purity(mcp: tuple[MaestroDriver, _KillAfterRun]) -> None:
    driver, _ = mcp
    first = driver.query()
    for _ in range(_PURITY_READS - 1):
        assert driver.query() == first


def test_fifty_taps_raise_the_counter_by_fifty(mcp: tuple[MaestroDriver, _KillAfterRun]) -> None:
    driver, _ = mcp
    before = _count(driver)
    el = base.resolve_unique(driver.query(), _BUTTON)
    point = base.frame_center(el["frame"])
    for _ in range(_TAPS):
        driver.tap_point(point)
    assert _wait_for_count(driver, lambda c: c >= before + _TAPS) == before + _TAPS


def test_a_tap_cut_off_mid_request_lands_at_most_once(
    mcp: tuple[MaestroDriver, _KillAfterRun],
) -> None:
    driver, transport = mcp
    before = _count(driver)
    transport.armed = True
    driver.tap(_BUTTON)
    assert len(transport.raised) == 1
    # Give a tap that did land time to show, then check it landed no more than once.
    after = _wait_for_count(driver, lambda c: c >= before + 2, timeout=5)
    assert after - before in (0, 1)
    print(f"\ncut-off tap: the counter rose by {after - before}")  # the measurement


def test_every_allowlisted_command_runs(mcp: tuple[MaestroDriver, _KillAfterRun]) -> None:
    """Each flow command the builders emit runs on the installed Maestro, not only `tapOn`."""
    driver, _ = mcp
    driver.long_press({"id": "log.longpress"}, 1.0)
    deadline = time.monotonic() + 10
    while base.resolve_unique(driver.query(), {"id": "log.longpress.value"})["value"] != "pressed":
        assert time.monotonic() < deadline, "longPressOn never reached the long-press handler"
    driver.double_tap({"id": "log.doubletap"})
    driver.tap({"id": "log.note"})
    driver.type_text("abc日本")
    driver.delete_text(2)
    deadline = time.monotonic() + 10
    while base.resolve_unique(driver.query(), {"id": "log.note"})["value"] != "abc":
        assert time.monotonic() < deadline, "inputText then eraseText did not leave 'abc'"
    width, height = driver.viewport()
    driver.scroll((width / 2, height * 0.7), (width / 2, height * 0.4))
    driver.swipe((width / 2, height * 0.4), (width / 2, height * 0.7))
    driver.back()


def test_latency_table(capsys: pytest.CaptureFixture[str]) -> None:
    rows: list[tuple[str, list[float], list[float]]] = []
    for kind, runs in (("mcp", _LATENCY_RUNS), ("cli", 5)):
        shell = _shell()
        driver = _driver(_transport(kind, shell), shell)
        try:
            _open_log_screen(driver)
            rows.append((f"maestro/{kind}", *_measure(driver, runs)))
        finally:
            driver.close()
    adb_driver = backends.make_driver("adb", SERIAL, package=PACKAGE)
    rows.append(("adb (dump path)", *_measure(adb_driver, _LATENCY_RUNS)))
    with capsys.disabled():
        print("\n| actuator | runs | read p50 | read p95 | tap p50 | tap p95 |")
        print("|---|---|---|---|---|---|")
        for name, reads, taps in rows:
            print(
                f"| {name} | {len(reads)} | {statistics.median(reads):.2f} | {_p(reads, 0.95):.2f} "
                f"| {statistics.median(taps):.2f} | {_p(taps, 0.95):.2f} |"
            )
