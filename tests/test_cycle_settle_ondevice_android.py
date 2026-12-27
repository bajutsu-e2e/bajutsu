"""BE-0562's on-device check on an Android emulator (never in the fast gate)."""

from __future__ import annotations

import contextlib
import os
import subprocess
import time
from collections.abc import Iterator

import cycle_settle_ondevice_cases as cases
import pytest
from android_api_levels import device_sdk, without_ungrantable_notifications

from bajutsu.common.backend_cli import adb

pytestmark = [pytest.mark.ondevice]

_serial = os.environ.get("BAJUTSU_CONFORMANCE_SERIAL")
if not _serial:
    pytest.skip(
        "needs BAJUTSU_CONFORMANCE_SERIAL (a booted emulator, showcase and resident server built)",
        allow_module_level=True,
    )
# `booted` (the Makefile's default) names whichever emulator is ready, so resolve it to a concrete
# serial the way the conformance module does; the environment layer takes a literal serial.
SERIAL: str = adb.resolve_serial(_serial)


# The lines a stalled renderer or main thread leaves behind (#3334).
_STALL_TAGS = ("Choreographer:I", "HWUI:W", "OpenGLRenderer:I", "ActivityManager:W", "*:S")


def _adb_text(*args: str) -> str:
    try:
        done = subprocess.run(
            ["adb", "-s", SERIAL, *args], capture_output=True, text=True, timeout=60, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"unavailable: {exc}"
    return done.stdout[:3000] if args[1:3] == ("dumpsys", "gfxinfo") else done.stdout[-6000:]


@contextlib.contextmanager
def _device_state_on_failure(screen: cases.CycleScreen) -> Iterator[None]:
    """Print what the device was doing when a case failed, into the CI log.

    The second reading tells a stall that ends (the value moves on) from a screen that stopped.
    """
    _adb_text("logcat", "-c")
    try:
        yield
    except AssertionError:
        for label in ("at the failure", "three seconds later"):
            elements = screen.driver.query()
            seen = [(e["identifier"], e["value"]) for e in elements if e["identifier"]]
            print(f"{label}: {seen}")
            time.sleep(3)
        print(_adb_text("logcat", "-d", "-v", "time", *_STALL_TAGS))
        print(_adb_text("shell", "dumpsys", "gfxinfo", "com.bajutsu.showcase.android.compose"))
        print(_adb_text("shell", "dumpsys", "cpuinfo"))
        raise


@pytest.fixture
def app(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[cases.CycleScreen]:
    # The suite's autouse fixture pins a fresh clone with no resident server (BE-0245); the grid
    # comes from that server, so ask for it here.
    monkeypatch.setenv("BAJUTSU_ADB_RESIDENT", "1")
    screen = cases.CycleScreen(
        "adb",
        SERIAL,
        "showcase-compose",
        request.param,
        adjust=lambda eff: without_ungrantable_notifications(eff, device_sdk(SERIAL)),
    )
    try:
        yield screen
    finally:
        screen.close()


@pytest.mark.parametrize("app", ["blink"], indirect=True)
def test_render_settled_passes_on_a_blink_it_used_to_fail(app: cases.CycleScreen) -> None:
    with _device_state_on_failure(app):
        cases.check_render_settled_passes_on_a_blink_it_used_to_fail(app)


@pytest.mark.parametrize("app", ["blink"], indirect=True)
def test_settled_returns_about_one_window_into_a_blink(app: cases.CycleScreen) -> None:
    with _device_state_on_failure(app):
        cases.check_settled_returns_about_one_window_into_a_blink(app)


@pytest.mark.parametrize("app", ["pulse"], indirect=True)
def test_render_settled_passes_on_a_stepped_pulse(app: cases.CycleScreen) -> None:
    with _device_state_on_failure(app):
        cases.check_render_settled_passes_on_a_stepped_pulse(app)


@pytest.mark.parametrize("app", ["progress"], indirect=True)
def test_neither_wait_returns_before_a_bar_stops_filling(app: cases.CycleScreen) -> None:
    with _device_state_on_failure(app):
        cases.check_neither_wait_returns_before_a_bar_stops_filling(app)
