"""`setOrientation` (BE-0585): load, preflight, the driver route, and the settle wait."""

from __future__ import annotations

from typing import Any

import pytest

from bajutsu.codegen.xcuitest import _emit_step
from bajutsu.common import backends
from bajutsu.common.capability.capability_preflight import requirements
from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.drivers.xcuitest import (
    XcuitestChannelError,
    XcuitestDriver,
    XcuitestRouteMissingError,
)
from bajutsu.common.drivers.xcuitest import _Reply as Reply
from bajutsu.common.orchestrator import run_scenario
from bajutsu.common.orchestrator.waits.orientation_settle import wait_orientation_settled
from bajutsu.common.platform_lifecycle.device_control import (
    android_device_control,
    device_control,
)
from bajutsu.common.scenario import Scenario, Step

_VALUES = ["portrait", "portraitUpsideDown", "landscapeLeft", "landscapeRight"]


@pytest.mark.parametrize("value", _VALUES)
def test_each_value_loads_and_generates_the_xcuitest_assignment(value: str) -> None:
    step = Step.model_validate({"setOrientation": value})
    assert step.set_orientation == value
    assert _emit_step(step) == [f"XCUIDevice.shared.orientation = .{value}"]


def test_an_unknown_value_fails_at_load() -> None:
    with pytest.raises(ValueError, match="setOrientation"):
        Step.model_validate({"setOrientation": "sideways"})


@pytest.mark.parametrize(
    ("route", "advertised"),
    [
        ("ios-simulator", True),
        ("ios-device", False),
        ("ios-live", False),
        ("ios-managed-simulator", False),
        ("android-emulator", False),
        ("android-device", False),
        ("web", False),
    ],
)
def test_only_the_local_simulator_advertises_it(route: str, advertised: bool) -> None:
    caps = backends.capabilities_for_route(route)
    assert (base.Capability.DC_ORIENTATION in caps) is advertised


def test_preflight_requires_the_token() -> None:
    scenario = Scenario.model_validate(
        {"name": "rotate", "steps": [{"setOrientation": "landscapeLeft"}]}
    )
    assert "deviceControl.orientation" in requirements(scenario)


class _Control:
    """Reports the readings in order, repeating the last."""

    def __init__(self, *readings: tuple[Any, ...]) -> None:
        self._readings = [base.OrientationReading(*r) for r in readings]

    def get_orientation(self) -> base.OrientationReading:
        return self._readings.pop(0) if len(self._readings) > 1 else self._readings[0]


class _Driver:
    def __init__(self, changing: bool = False) -> None:
        self._changing = changing
        self.reads = 0

    def query(self) -> list[dict[str, Any]]:
        self.reads += 1
        label = str(self.reads) if self._changing else "still"
        return [{"identifier": "row", "label": label, "frame": (0, 0, 10, 10), "traits": []}]


_PORTRAIT = base.OrientationReading("portrait", 390, 844)


def _settle(
    control: _Control,
    driver: _Driver,
    target: str,
    before: base.OrientationReading = _PORTRAIT,
) -> None:
    ticks = iter(range(1000))
    wait_orientation_settled(
        driver,  # type: ignore[arg-type]
        control,  # type: ignore[arg-type]
        target,
        before,
        timeout=20,
        now=lambda: float(next(ticks)),
        sleep=lambda _s: None,
    )


def test_it_waits_for_the_device_then_the_screen_then_a_still_tree() -> None:
    control = _Control(
        ("portrait", 390, 844), ("landscapeLeft", 390, 844), ("landscapeLeft", 844, 390)
    )
    driver = _Driver()
    _settle(control, driver, "landscapeLeft")
    assert driver.reads == 2


def test_a_half_turn_checks_the_device_and_the_tree_alone() -> None:
    _settle(_Control(("portraitUpsideDown", 844, 390)), _Driver(), "portraitUpsideDown")


@pytest.mark.parametrize(
    ("before", "after", "follows"),
    [
        # The open display is wide in portrait, and turns tall in landscape.
        ((951.0, 669.0), (669.0, 951.0), True),
        ((951.0, 669.0), (951.0, 669.0), False),
        # The closed display behaves as a phone does.
        ((466.0, 678.0), (678.0, 466.0), True),
    ],
)
def test_a_foldable_is_judged_by_the_change_of_shape(
    before: tuple[float, float], after: tuple[float, float], follows: bool
) -> None:
    control = _Control(("landscapeLeft", *after, True))
    start = base.OrientationReading("portrait", *before, True)
    if follows:
        _settle(control, _Driver(), "landscapeLeft", start)
    else:
        with pytest.raises(base.UnsupportedAction, match="did not follow"):
            _settle(control, _Driver(), "landscapeLeft", start)


@pytest.mark.parametrize(
    ("reading", "changing", "why"),
    [
        (("portrait", 390, 844), False, "the device never reached it"),
        (("landscapeLeft", 390, 844), False, "the app's screen did not follow"),
        (("landscapeLeft", 844, 390), True, "the layout kept changing"),
    ],
)
def test_each_timeout_names_its_cause(
    reading: tuple[str, float, float], changing: bool, why: str
) -> None:
    with pytest.raises(base.UnsupportedAction, match=why):
        _settle(_Control(reading), _Driver(changing), "landscapeLeft")


def test_a_foldable_skips_the_shape_check_after_a_half_turn() -> None:
    control = _Control(("portrait", 466.0, 678.0, True))
    before = base.OrientationReading("portraitUpsideDown", 678.0, 466.0, True)
    _settle(control, _Driver(), "portrait", before)


class _Runner:
    """A transport that answers every call with one reply."""

    def __init__(self, raw: bytes, status: str = "ok") -> None:
        self.reply = Reply(status=status, raw=raw)

    def __call__(self, method: str, path: str, body: Any) -> Reply:
        return self.reply


@pytest.mark.parametrize("call", ["get", "set"])
def test_the_driver_drops_its_screen_size_on_a_rotation_reply(call: str) -> None:
    raw = b'{"status":"ok","orientation":"portrait","width":390,"height":844}'
    driver = XcuitestDriver(transport=_Runner(raw))
    driver._screen = (390.0, 844.0)
    driver.get_orientation() if call == "get" else driver.set_orientation("portrait")
    assert driver._screen is None


def test_the_driver_parses_a_reading() -> None:
    raw = b'{"status":"ok","orientation":"portrait","width":390,"height":844}'
    reading = XcuitestDriver(transport=_Runner(raw)).get_orientation()
    assert reading == base.OrientationReading("portrait", 390.0, 844.0, False)


@pytest.mark.parametrize(
    ("raw", "status", "error", "message"),
    [
        (b'{"status":"ok"}', "ok", XcuitestChannelError, "malformed orientation"),
        (
            b'{"status":"error","message":"unknown endpoint"}',
            "error",
            XcuitestRouteMissingError,
            "make runner-build",
        ),
    ],
)
def test_the_driver_names_a_reply_it_cannot_use(
    raw: bytes, status: str, error: type[Exception], message: str
) -> None:
    with pytest.raises(error, match=message):
        XcuitestDriver(transport=_Runner(raw, status)).get_orientation()


_ROTATE = Scenario(name="s", steps=[Step(setOrientation="landscapeLeft")])


def test_the_step_rotates_through_the_injected_control() -> None:
    readings = [_PORTRAIT]

    def rotate(orientation: str) -> None:
        readings.append(base.OrientationReading(orientation, 844, 390))

    control = device_control(
        "U", "com.demo", set_orientation=rotate, get_orientation=lambda: readings[-1]
    )
    assert run_scenario(FakeDriver([]), _ROTATE, control=control).ok


@pytest.mark.parametrize(
    "control",
    [device_control("U", "com.demo"), android_device_control("S", "com.demo")],
)
def test_a_control_without_a_runner_refuses_both_halves(control: Any) -> None:
    for call in (lambda: control.set_orientation("portrait"), control.get_orientation):
        with pytest.raises(base.UnsupportedAction, match="setOrientation"):
            call()


def test_the_driver_reports_any_other_runner_error() -> None:
    driver = XcuitestDriver(transport=_Runner(b'{"status":"error"}', "error"))
    with pytest.raises(XcuitestChannelError, match="rotating the device"):
        driver.get_orientation()
