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
from bajutsu.common.platform_lifecycle.device_control import device_control
from bajutsu.common.scenario import RenderSettle, Scenario, Step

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
        ("android-emulator", True),
        ("android-device", False),
        ("web", False),
    ],
)
def test_only_a_local_simulator_or_emulator_advertises_it(route: str, advertised: bool) -> None:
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


class _Screen(_Driver):
    """A driver that also captures the screen: one shade per capture, repeating the last."""

    def __init__(self, *shades: int) -> None:
        super().__init__()
        self._shades = list(shades)
        self.captures = 0

    def render_grid(self, cell_points: int) -> base.RenderGrid:
        self.captures += 1
        shade = self._shades.pop(0) if len(self._shades) > 1 else self._shades[0]
        return base.RenderGrid(cell_points, 2, 2, bytes([shade] * 4), self.captures)

    def render_clock_ms(self) -> int | None:
        return None


def _pad(
    orientation: str, interface: str, *, turns: bool = True
) -> tuple[str, float, float, bool, str, bool]:
    return (orientation, 834.0, 1210.0, False, interface, turns)


def test_a_half_turn_waits_for_the_ui_to_turn_and_the_screen_to_stop() -> None:
    control = _Control(
        _pad("portraitUpsideDown", "portrait"),
        _pad("portraitUpsideDown", "portrait"),
        _pad("portraitUpsideDown", "portraitUpsideDown"),
    )
    driver = _Screen(0, 100, 200, 200)
    _settle(control, driver, "portraitUpsideDown")
    assert driver.captures == 4
    assert driver.reads == 4


def test_the_half_turn_back_to_portrait_waits_the_same_way() -> None:
    before = base.OrientationReading(
        "portraitUpsideDown", 834.0, 1210.0, False, "portraitUpsideDown", True
    )
    control = _Control(_pad("portrait", "portraitUpsideDown"), _pad("portrait", "portrait"))
    driver = _Screen(0)
    _settle(control, driver, "portrait", before)
    assert driver.captures == 2


def test_a_half_turn_the_ui_never_takes_fails() -> None:
    control = _Control(_pad("portraitUpsideDown", "portrait"))
    with pytest.raises(base.UnsupportedAction, match="did not follow"):
        _settle(control, _Screen(0), "portraitUpsideDown")


def test_a_screen_still_turning_at_the_timeout_fails() -> None:
    control = _Control(_pad("portraitUpsideDown", "portraitUpsideDown"))
    with pytest.raises(base.UnsupportedAction, match="the screen kept changing"):
        _settle(control, _Screen(*[0, 100] * 50), "portraitUpsideDown")


def test_a_device_that_keeps_its_ui_upright_is_not_held_to_the_half_turn() -> None:
    control = _Control(_pad("portraitUpsideDown", "portrait", turns=False))
    driver = _Screen(0)
    _settle(control, driver, "portraitUpsideDown")
    assert driver.captures == 0


def test_a_switch_between_landscapes_waits_for_the_ui_to_change() -> None:
    before = base.OrientationReading("landscapeLeft", 1210.0, 834.0, False, "landscapeRight", True)
    old = ("landscapeRight", 1210.0, 834.0, False, "landscapeRight", True)
    new = ("landscapeRight", 1210.0, 834.0, False, "landscapeLeft", True)
    driver = _Screen(0)
    _settle(_Control(old, old, new), driver, "landscapeRight", before)
    assert driver.captures == 2


def test_a_one_landscape_app_fails_the_switch_between_landscapes() -> None:
    before = base.OrientationReading("landscapeLeft", 1210.0, 834.0, False, "landscapeRight", True)
    held = ("landscapeRight", 1210.0, 834.0, False, "landscapeRight", True)
    with pytest.raises(base.UnsupportedAction, match="did not follow"):
        _settle(_Control(held), _Screen(0), "landscapeRight", before)


def test_a_switch_between_landscapes_without_an_earlier_interface_skips_the_check() -> None:
    before = base.OrientationReading("landscapeLeft", 1210.0, 834.0, False, None, True)
    driver = _Screen(0)
    control = _Control(("landscapeRight", 1210.0, 834.0, False, "landscapeRight", True))
    _settle(control, driver, "landscapeRight", before)
    assert driver.captures == 0


def test_the_targets_thresholds_judge_the_captures() -> None:
    control = _Control(_pad("portraitUpsideDown", "portraitUpsideDown"))
    ticks = iter(range(1000))
    wait_orientation_settled(
        _Screen(*[0, 100] * 50),  # type: ignore[arg-type]
        control,  # type: ignore[arg-type]
        "portraitUpsideDown",
        _PORTRAIT,
        timeout=20,
        render_settle=RenderSettle(tolerance=200),
        now=lambda: float(next(ticks)),
        sleep=lambda _s: None,
    )


def test_a_quarter_turn_reads_no_pixels() -> None:
    driver = _Screen(0)
    control = _Control(("landscapeLeft", 1210.0, 834.0, False, "landscapeRight", True))
    _settle(control, driver, "landscapeLeft")
    assert driver.captures == 0


def test_the_driver_parses_the_interface_orientation() -> None:
    raw = (
        b'{"status":"ok","orientation":"portraitUpsideDown","width":834,"height":1210,'
        b'"interfaceOrientation":"portraitUpsideDown","turnsUpsideDown":true}'
    )
    reading = XcuitestDriver(transport=_Runner(raw)).get_orientation()
    assert (reading.interface, reading.turns_upside_down) == ("portraitUpsideDown", True)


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


def test_a_control_without_a_runner_refuses_both_halves() -> None:
    control = device_control("U", "com.demo")
    for call in (lambda: control.set_orientation("portrait"), control.get_orientation):
        with pytest.raises(base.UnsupportedAction, match="setOrientation"):
            call()


def test_the_driver_reports_any_other_runner_error() -> None:
    driver = XcuitestDriver(transport=_Runner(b'{"status":"error"}', "error"))
    with pytest.raises(XcuitestChannelError, match="rotating the device"):
        driver.get_orientation()
