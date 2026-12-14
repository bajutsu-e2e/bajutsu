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
from bajutsu.common.orchestrator.types import DeviceControl
from bajutsu.common.orchestrator.waits.posture_settle import angle_tolerance, wait_posture_settled
from bajutsu.common.platform_lifecycle import posture_strategy
from bajutsu.common.platform_lifecycle.device_control import device_control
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
    assert token in capabilities_for_route("android-emulator")
    assert token not in capabilities_for_route("android-device")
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

    def posture_pending(self, angle: float) -> str | None:
        del angle
        return None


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


class _Committing(_Hinge):
    """A hinge already at its angle whose device reports the pose only after some reads."""

    def __init__(self, waits: int) -> None:
        super().__init__([0.0])
        self.waits = waits

    def posture_pending(self, angle: float) -> str | None:
        del angle
        self.waits -= 1
        return "the device state is OPENED" if self.waits >= 0 else None


def test_the_settle_waits_for_the_device_to_apply_the_pose() -> None:
    control = _Committing(waits=3)
    _wait(control, 0)
    # Three pending reads, then two matching element reads.
    assert control.reads == 5


def test_a_pose_the_device_never_applies_fails_with_its_reason() -> None:
    with pytest.raises(base.UnsupportedAction, match="the device state is OPENED within 1s"):
        _wait(_Committing(waits=1000), 0)


def test_a_control_without_the_pose_check_is_loud() -> None:
    with pytest.raises(NotImplementedError):
        DeviceControl.posture_pending(cast("Any", object()), 0)


# --- the runner-hid strategy (unit 4) ---


class _HidDriver:
    """A driver double that answers only the HID route, to tell it apart from the native one."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.angle = 0.0

    def set_posture_hid(self, angle: float) -> float:
        self.calls.append("set_posture_hid")
        self.angle = angle
        return angle

    def get_posture_hid(self) -> float:
        self.calls.append("get_posture_hid")
        return self.angle


def _os(label: str | None) -> Any:
    from bajutsu.common.devices import os as device_os

    return device_os.parse(label)


def test_the_hid_strategy_drives_only_the_hid_route(caplog: pytest.LogCaptureFixture) -> None:
    driver = _HidDriver()
    strategy = posture_strategy.select_posture_strategy(
        "runner-hid", driver=lambda: cast(Any, driver), device_os=lambda: _os("iOS 27.2")
    )
    with caplog.at_level("WARNING"):
        strategy.set(128)
    assert strategy.get() == 128
    assert driver.calls == ["set_posture_hid", "get_posture_hid"]
    assert caplog.records == []


@pytest.mark.parametrize("label", ["iOS 27.1", "iOS 27.3", None])
def test_the_hid_strategy_warns_once_outside_the_measured_runtimes(
    label: str | None, caplog: pytest.LogCaptureFixture
) -> None:
    driver = _HidDriver()
    strategy = posture_strategy.select_posture_strategy(
        "runner-hid", driver=lambda: cast(Any, driver), device_os=lambda: _os(label)
    )
    with caplog.at_level("WARNING"):
        strategy.set(0)
        strategy.set(180)
    assert len(caplog.records) == 1
    assert "iOS 27.2" in caplog.records[0].getMessage()
    assert driver.calls == ["set_posture_hid", "set_posture_hid"]


def test_the_hid_strategy_without_a_runner_driver_is_unsupported() -> None:
    strategy = posture_strategy.select_posture_strategy("runner-hid", driver=lambda: None)
    with pytest.raises(base.UnsupportedAction, match="XCUITest runner"):
        strategy.set(0)


def test_the_hid_strategy_is_named_in_config() -> None:
    assert Posture.model_validate({"strategy": "runner-hid"}).strategy == "runner-hid"


def test_the_driver_posts_the_hid_route_and_names_the_route_it_needs() -> None:
    runner = _Runner(raw=json.dumps({"status": "ok", "angle": 90.0}).encode())
    driver = XcuitestDriver(transport=runner)
    assert driver.set_posture_hid(90) == 90.0
    assert driver.get_posture_hid() == 90.0
    assert runner.calls == [("POST", "/posture/hid", {"angle": 90}), ("GET", "/posture/hid", None)]
    missing = XcuitestDriver(transport=_Runner(status="error", raw=b"unknown endpoint"))
    with pytest.raises(XcuitestRouteMissingError, match="/posture/hid"):
        missing.set_posture_hid(0)
    unsupported = XcuitestDriver(
        transport=_Runner(status="unsupported", reason="no CMAngleManager")
    )
    with pytest.raises(base.UnsupportedAction, match="no CMAngleManager"):
        unsupported.get_posture_hid()


def test_the_step_evidence_names_a_chosen_strategy_that_posed_the_device() -> None:
    strategy = _Recorder()
    control = device_control(
        "U",
        "com.demo",
        set_posture=strategy.set,
        get_posture=strategy.get,
        posture_strategy="runner-hid",
    )
    scn = Scenario(name="s", steps=[Step(setPosture=SetPosture(pose="open"))])
    result = run_scenario(FakeDriver(), scn, control=control)
    assert result.ok
    assert result.steps[0].warnings == ("setPosture posed through the runner-hid strategy",)


# --- the external-command strategy (unit 5) ---

import subprocess  # noqa: E402  (grouped with this section's tests)
from collections.abc import Sequence  # noqa: E402

from bajutsu.common.capability import command_gate  # noqa: E402
from bajutsu.common.capability.command_policy import (  # noqa: E402
    CommandExecution,
    CommandPolicy,
)

_EXTERNAL = {
    "strategy": "external-command",
    "command": "posture-tool -d {udid} hinge {angle}",
    "readback": "posture-tool -d {udid} state",
}


class _Spawner:
    """A command runner double: records each argv and answers readback calls with one text."""

    def __init__(self, state: str = "128.0", code: int = 0, err: str = "") -> None:
        self.calls: list[list[str]] = []
        self.state = state
        self.code = code
        self.err = err

    def __call__(
        self, argv: Sequence[str], timeout: float, cwd: Any = None
    ) -> subprocess.CompletedProcess[str]:
        del timeout, cwd
        self.calls.append(list(argv))
        out = self.state if argv[-1] == "state" else ""
        return subprocess.CompletedProcess(list(argv), self.code, out, self.err)


def _external(spawner: _Spawner, **overrides: Any) -> posture_strategy.PostureStrategy:
    cfg = Posture.model_validate({**_EXTERNAL, **overrides})
    return posture_strategy.select_posture_strategy(
        "external-command", driver=lambda: None, config=cfg, udid="UDID-1", run=spawner
    )


@pytest.fixture(autouse=True)
def _fresh_gate() -> Any:
    command_gate.install(command_gate.CommandGate())
    yield
    command_gate.install(command_gate.CommandGate())


@pytest.mark.parametrize(
    "body",
    [
        {"strategy": "external-command"},
        {"strategy": "external-command", "command": "a"},
        {"command": "posture-tool hinge {angle}"},
        {**_EXTERNAL, "readbackPattern": "angle"},
        {**_EXTERNAL, "readbackPattern": "(["},
        {**_EXTERNAL, "settleTimeoutS": 0},
        {**_EXTERNAL, "settleTimeoutS": 1e9},
    ],
)
def test_a_bad_external_command_block_fails_at_config_load(body: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Posture.model_validate(body)


def test_the_command_is_split_before_the_values_go_in() -> None:
    spawner = _Spawner()
    strategy = _external(spawner)
    strategy.set(128)
    assert spawner.calls == [["posture-tool", "-d", "UDID-1", "hinge", "128"]]


def test_a_value_with_shell_metacharacters_stays_one_argument() -> None:
    spawner = _Spawner()
    cfg = Posture.model_validate(_EXTERNAL)
    strategy = posture_strategy.select_posture_strategy(
        "external-command",
        driver=lambda: None,
        config=cfg,
        udid="a b; rm -rf /",
        run=spawner,
    )
    strategy.set(90.5)
    assert spawner.calls == [["posture-tool", "-d", "a b; rm -rf /", "hinge", "90.5"]]


def test_the_readback_is_the_whole_output_unless_a_pattern_says_otherwise() -> None:
    assert _external(_Spawner("60.0\n")).get() == 60.0
    pattern = r"angle=(\d+)"
    assert _external(_Spawner("pid 7 angle=135"), readbackPattern=pattern).get() == 135.0


def test_a_json_state_needs_a_pattern_so_a_udid_digit_is_never_the_angle() -> None:
    state = '{"udid": "AB12CD34", "hingeAngle": 128.5}'
    with pytest.raises(base.UnsupportedAction, match="readbackPattern"):
        _external(_Spawner(state)).get()
    pattern = r'"hingeAngle":\s*(-?\d+(?:\.\d+)?)'
    assert _external(_Spawner(state), readbackPattern=pattern).get() == 128.5


def test_a_pattern_group_that_did_not_take_part_is_no_angle() -> None:
    with pytest.raises(base.UnsupportedAction, match="printed no angle"):
        _external(_Spawner("angle="), readbackPattern=r"angle=(\d+)?").get()


def test_the_default_route_adds_no_note_and_a_chosen_one_does() -> None:
    scn = Scenario(name="s", steps=[Step(setPosture=SetPosture(pose="open"))])
    for name, notes in (
        ("xcuitest-hinge", ()),
        ("runner-hid", ("setPosture posed through the runner-hid strategy",)),
    ):
        rec = _Recorder()
        control = device_control(
            "U", "com.demo", set_posture=rec.set, get_posture=rec.get, posture_strategy=name
        )
        assert run_scenario(FakeDriver(), scn, control=control).steps[0].warnings == notes


def test_a_command_that_leaves_a_helper_running_still_ends_at_its_bound() -> None:
    import time

    started = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        posture_strategy._run_argv(["sh", "-c", "sleep 30 & sleep 30"], 0.5, None)
    assert time.monotonic() - started < 5


def test_a_helper_in_its_own_session_cannot_outlive_the_bound() -> None:
    import sys
    import time

    helper = "import subprocess,time;subprocess.Popen(['sleep','30'],start_new_session=True);time.sleep(30)"
    started = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        posture_strategy._run_argv([sys.executable, "-c", helper], 0.5, None)
    assert time.monotonic() - started < 8


def test_a_command_runs_in_the_configs_directory(tmp_path: Any) -> None:
    done = posture_strategy._run_argv(["pwd"], 5, tmp_path)
    assert done.stdout.strip() == str(tmp_path.resolve())


def test_a_readback_without_a_number_is_refused_in_words() -> None:
    with pytest.raises(base.UnsupportedAction, match="printed no angle"):
        _external(_Spawner("no hinge here")).get()


def test_a_failing_command_names_its_exit_and_last_line() -> None:
    with pytest.raises(base.UnsupportedAction, match=r"exited 3: boom"):
        _external(_Spawner(code=3, err="warming up\nboom")).set(0)


def test_a_missing_executable_fails_the_step_not_the_run() -> None:
    def gone(argv: Sequence[str], timeout: float, cwd: Any = None) -> Any:
        raise FileNotFoundError(2, "No such file", argv[0])

    cfg = Posture.model_validate(_EXTERNAL)
    strategy = posture_strategy.select_posture_strategy(
        "external-command", driver=lambda: None, config=cfg, udid="U", run=gone
    )
    with pytest.raises(base.UnsupportedAction, match="cannot run"):
        strategy.set(0)


def test_a_command_that_runs_past_its_bound_fails_the_step() -> None:
    def slow(argv: Sequence[str], timeout: float, cwd: Any = None) -> Any:
        raise subprocess.TimeoutExpired(list(argv), timeout)

    cfg = Posture.model_validate(_EXTERNAL)
    strategy = posture_strategy.select_posture_strategy(
        "external-command", driver=lambda: None, config=cfg, udid="U", run=slow
    )
    gate = command_gate.install(command_gate.CommandGate())
    with pytest.raises(base.UnsupportedAction, match="ran past"):
        strategy.get()
    assert [r["field"] for r in gate.records] == ["posture.readback"]


def test_the_external_strategy_without_its_config_is_a_value_error() -> None:
    with pytest.raises(ValueError, match="posture config"):
        posture_strategy.select_posture_strategy("external-command", driver=lambda: None)


@pytest.mark.parametrize("source_mode", ["deny", "named", "sandbox"])
def test_a_policy_that_does_not_run_commands_blocks_the_strategy(source_mode: str) -> None:
    gate = command_gate.CommandGate(
        policy=CommandPolicy(
            source="uploaded",
            execution=CommandExecution(uploaded=source_mode),  # type: ignore[arg-type]
        )
    )
    command_gate.install(gate)
    spawner = _Spawner()
    with pytest.raises(base.UnsupportedAction, match="does not run"):
        _external(spawner).set(0)
    assert spawner.calls == []
    assert gate.records[-1]["decision"] == "refused"


def test_an_allowed_command_is_recorded_once_per_phase() -> None:
    gate = command_gate.install(command_gate.CommandGate())
    strategy = _external(_Spawner())
    strategy.set(128)
    strategy.get()
    strategy.get()
    assert [r["field"] for r in gate.records] == ["posture.command", "posture.readback"]
    assert all(r["decision"] == "ran" for r in gate.records)


def test_a_failed_step_still_names_the_route_it_tried() -> None:
    class _Stuck(_Recorder):
        def get(self) -> float:
            return 0.0

    strategy = _Stuck()
    control = device_control(
        "U",
        "com.demo",
        set_posture=strategy.set,
        get_posture=strategy.get,
        posture_strategy="runner-hid",
        posture_settle_timeout_s=0.2,
    )
    scn = Scenario(name="s", steps=[Step(setPosture=SetPosture(pose="open"))])
    step = run_scenario(FakeDriver(), scn, control=control).steps[0]
    assert not step.ok
    assert "setPosture posed through the runner-hid strategy" in step.warnings


def test_a_whole_number_bound_still_reaches_the_wait() -> None:
    control = device_control(
        "U",
        "com.demo",
        set_posture=_Recorder().set,
        get_posture=lambda: 0.0,
        posture_settle_timeout_s=1,
    )
    scn = Scenario(name="s", steps=[Step(setPosture=SetPosture(pose="open"))])
    result = run_scenario(FakeDriver(), scn, control=control)
    assert "within 1s" in result.steps[0].reason


def test_a_target_bound_on_the_settle_reaches_the_wait() -> None:
    class _Stuck(_Recorder):
        def get(self) -> float:
            return 0.0

    strategy = _Stuck()
    control = device_control(
        "U",
        "com.demo",
        set_posture=strategy.set,
        get_posture=strategy.get,
        posture_settle_timeout_s=0.3,
    )
    scn = Scenario(name="s", steps=[Step(setPosture=SetPosture(pose="open"))])
    result = run_scenario(FakeDriver(), scn, control=control)
    assert not result.ok
    assert "within 0.3s" in result.steps[0].reason
