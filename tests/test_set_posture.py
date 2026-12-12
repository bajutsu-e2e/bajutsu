"""`setPosture` and its `xcuitest-hinge` strategy (BE-0582 units 2 and 3).

Covers the scenario model, the capability routes, the control that backs the step, the strategy
selection, and the driver's mapping of the runner's `/posture` replies.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, cast

import pytest
from pydantic import ValidationError

from bajutsu.common.backends import capabilities_for_route
from bajutsu.common.config.schema import TargetConfig
from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.drivers.xcuitest import (
    XcuitestChannelError,
    XcuitestDriver,
    XcuitestRouteMissingError,
    _Reply,
)
from bajutsu.common.orchestrator import run_scenario
from bajutsu.common.orchestrator.waits.posture_settle import angle_tolerance, wait_posture_settled
from bajutsu.common.platform_lifecycle import posture_strategy
from bajutsu.common.platform_lifecycle.device_control import (
    android_device_control,
    device_control,
)
from bajutsu.common.scenario import Posture, Scenario, SetPosture, Step

# --- scenario model ---


@pytest.mark.parametrize(
    ("pose", "angle"), [("closed", 0.0), ("partiallyOpen", 128.0), ("open", 180.0)]
)
def test_a_pose_maps_to_its_angle(pose: str, angle: float) -> None:
    assert SetPosture.model_validate({"pose": pose}).target_angle == angle


def test_an_angle_is_used_as_written() -> None:
    assert SetPosture(angle=135).target_angle == 135


@pytest.mark.parametrize(
    "body",
    [{}, {"pose": "open", "angle": 90}, {"pose": "ajar"}, {"angle": -1}, {"angle": 180.5}],
)
def test_a_bad_posture_fails_when_the_scenario_loads(body: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        SetPosture.model_validate(body)


def test_the_step_parses_from_yaml_keys() -> None:
    sc = Scenario.model_validate({"name": "s", "steps": [{"setPosture": {"pose": "open"}}]})
    assert sc.steps[0].set_posture == SetPosture(pose="open")


# --- capability routes ---


def test_the_simulator_route_advertises_posture_and_the_others_do_not() -> None:
    token = base.Capability.DC_POSTURE
    assert token in capabilities_for_route("ios-simulator")
    assert token not in capabilities_for_route("ios-device")
    assert token not in capabilities_for_route("ios-live")
    assert token not in capabilities_for_route("android-emulator")
    assert token not in capabilities_for_route("web")


def test_posture_is_outside_the_whole_family_set() -> None:
    assert base.Capability.DC_POSTURE not in base.DEVICE_CONTROL_ALL


# --- step dispatch and the controls behind it ---


class _Recorder:
    def __init__(self) -> None:
        self.set_calls: list[float] = []

    def set(self, angle: float) -> None:
        self.set_calls.append(angle)

    def get(self) -> float:
        return self.set_calls[-1]


def test_the_step_hands_its_angle_to_the_strategy() -> None:
    strategy = _Recorder()
    control = device_control("U", "com.demo", set_posture=strategy.set, get_posture=strategy.get)
    scn = Scenario(name="s", steps=[Step(setPosture=SetPosture(pose="partiallyOpen"))])
    assert run_scenario(FakeDriver(), scn, control=control).ok
    assert strategy.set_calls == [128.0]
    assert control.get_posture() == 128.0


class _LaggingRecorder(_Recorder):
    """A hinge whose read-back trails the request, as the runner's does."""

    def __init__(self) -> None:
        super().__init__()
        self.reads = 0

    def get(self) -> float:
        self.reads += 1
        return 0.0 if self.reads < 3 else self.set_calls[-1]


def test_the_step_does_not_return_until_the_read_back_arrives() -> None:
    strategy = _LaggingRecorder()
    control = device_control("U", "com.demo", set_posture=strategy.set, get_posture=strategy.get)
    scn = Scenario(name="s", steps=[Step(setPosture=SetPosture(pose="partiallyOpen"))])
    assert run_scenario(FakeDriver(), scn, control=control).ok
    assert strategy.reads >= 3


def test_an_ios_control_without_a_strategy_reports_the_runner_it_needs() -> None:
    control = device_control("U", "com.demo")
    with pytest.raises(base.UnsupportedAction, match="XCUITest runner"):
        control.set_posture(90)
    with pytest.raises(base.UnsupportedAction, match="XCUITest runner"):
        control.get_posture()


def test_an_android_control_backs_no_posture() -> None:
    control = android_device_control("emulator-5554", "com.demo")
    with pytest.raises(base.UnsupportedAction, match="setPosture is not supported on Android"):
        control.set_posture(90)


# --- target config ---


def test_a_target_without_a_posture_block_uses_the_native_strategy() -> None:
    assert Posture().strategy == "xcuitest-hinge"
    assert "posture" in TargetConfig.model_fields


def test_an_unknown_strategy_is_refused_at_config_load() -> None:
    with pytest.raises(ValidationError):
        Posture.model_validate({"strategy": "device-hub"})


# --- strategy ---


class _HingeDriver:
    def __init__(self) -> None:
        self.angle = 0.0

    def set_posture(self, angle: float) -> float:
        self.angle = angle
        return angle

    def get_posture(self) -> float:
        return self.angle


def test_the_native_strategy_drives_the_lease_driver_read_at_call_time() -> None:
    holder: list[Any] = [None]
    strategy = posture_strategy.select_posture_strategy("xcuitest-hinge", driver=lambda: holder[0])
    holder[0] = _HingeDriver()
    strategy.set(128)
    assert strategy.get() == 128


def test_the_native_strategy_without_a_runner_driver_is_unsupported() -> None:
    strategy = posture_strategy.select_posture_strategy("xcuitest-hinge", driver=lambda: None)
    with pytest.raises(base.UnsupportedAction, match="XCUITest runner"):
        strategy.set(0)


def test_an_unknown_strategy_name_is_a_value_error() -> None:
    with pytest.raises(ValueError, match="unknown posture strategy"):
        posture_strategy.select_posture_strategy(
            "nope",  # type: ignore[arg-type]
            driver=lambda: None,
        )


# --- driver ---


class _Runner:
    """A fake transport that records every call and answers each with one fixed reply."""

    def __init__(self, status: str = "ok", raw: bytes = b"", reason: str | None = None) -> None:
        self.status = status
        self.raw = raw
        self.reason = reason
        self.calls: list[tuple[str, str, Mapping[str, Any] | None]] = []

    def __call__(self, method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        self.calls.append((method, path, body))
        return _Reply(status=self.status, raw=self.raw, reason=self.reason)


def _angle(value: float) -> bytes:
    return json.dumps({"status": "ok", "angle": value}).encode()


def test_set_posture_posts_the_angle_and_returns_the_read_back() -> None:
    runner = _Runner(raw=_angle(128.0))
    assert XcuitestDriver(transport=runner).set_posture(128.0) == 128.0
    assert runner.calls == [("POST", "/posture", {"angle": 128.0})]


def test_get_posture_reads_without_a_body() -> None:
    runner = _Runner(raw=_angle(180.0))
    assert XcuitestDriver(transport=runner).get_posture() == 180.0
    assert runner.calls == [("GET", "/posture", None)]


def test_unsupported_names_the_runtime_floor_and_the_runners_reason() -> None:
    driver = XcuitestDriver(transport=_Runner("unsupported", reason="the device has no hinge"))
    with pytest.raises(base.UnsupportedAction, match=r"iOS 27\.3.*the device has no hinge"):
        driver.set_posture(0)


def test_a_runner_predating_the_route_is_a_route_missing_error() -> None:
    raw = b'{"status":"error","message":"unknown endpoint"}'
    with pytest.raises(XcuitestRouteMissingError, match="make runner-build"):
        XcuitestDriver(transport=_Runner("error", raw)).get_posture()


def test_a_raised_call_is_a_channel_error_carrying_its_reason() -> None:
    driver = XcuitestDriver(transport=_Runner("error", b'{"status":"error"}', reason="boom"))
    with pytest.raises(XcuitestChannelError, match=r"posing the hinge \(boom\)") as exc:
        driver.set_posture(0)
    assert not isinstance(exc.value, XcuitestRouteMissingError)


def test_a_reply_without_the_angle_is_a_malformed_posture() -> None:
    with pytest.raises(XcuitestChannelError, match="malformed posture"):
        XcuitestDriver(transport=_Runner(raw=b'{"status":"ok"}')).get_posture()


# --- the deterministic settle (BE-0582 unit 6) ---


class _Hinge:
    """A control whose read-back lags the request by a number of reads."""

    def __init__(self, readings: list[float]) -> None:
        self.readings = readings
        self.reads = 0

    def get_posture(self) -> float:
        value = self.readings[min(self.reads, len(self.readings) - 1)]
        self.reads += 1
        return value


class _Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def now(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


def _wait(control: _Hinge, target: float, timeout: float = 1.0) -> None:
    clock = _Clock()
    wait_posture_settled(
        FakeDriver(),
        cast("Any", control),
        target,
        timeout=timeout,
        now=clock.now,
        sleep=clock.sleep,
    )


def test_the_settle_waits_for_a_lagging_read_back() -> None:
    hinge = _Hinge([0, 40, 90, 128])
    _wait(hinge, 128)
    assert hinge.reads >= 4


def test_the_ends_of_travel_accept_no_slack() -> None:
    assert angle_tolerance(0) < 1e-3
    assert angle_tolerance(180) < 1e-3
    with pytest.raises(base.UnsupportedAction, match="last read-back angle 179"):
        _wait(_Hinge([179.0]), 180)


def test_an_intermediate_angle_accepts_ten_degrees() -> None:
    _wait(_Hinge([138.0]), 135)
    with pytest.raises(base.UnsupportedAction, match="never reached"):
        _wait(_Hinge([100.0]), 135)


def test_a_layout_that_keeps_changing_fails_the_step() -> None:
    class _Churn(FakeDriver):
        n = 0

        def query(self, *a: object, **k: object) -> list[base.Element]:
            self.n += 1
            return [cast("base.Element", {"identifier": f"e{self.n}"})]

    clock = _Clock()
    with pytest.raises(base.UnsupportedAction, match="layout kept changing"):
        wait_posture_settled(
            _Churn(),
            cast("Any", _Hinge([90.0])),
            90,
            timeout=1.0,
            now=clock.now,
            sleep=clock.sleep,
        )
