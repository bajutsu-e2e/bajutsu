"""Preflight and the acquired-device check against the floor table (BE-0583)."""

from __future__ import annotations

from dataclasses import replace

from _runner import _eff, _fake_driver, _ios_eff, _lease, _web_eff

from bajutsu.common.backends import capabilities_for_run, capabilities_for_run_report
from bajutsu.common.config import AndroidConfig, Effective, XcuitestConfig
from bajutsu.common.devices.toolchain import ToolchainFacts
from bajutsu.common.devices.version import Version
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.evidence import NullSink
from bajutsu.common.runner import Lease, run_all
from bajutsu.common.runner.options import RunOptions
from bajutsu.common.scenario import Scenario

_LOCATION = Scenario.model_validate(
    {"name": "loc", "steps": [{"setLocation": {"lat": 1.0, "lon": 2.0}}]}
)
_OPEN_URL = Scenario.model_validate({"name": "url", "steps": [{"openUrl": "app://x"}]})


def _host(xcode: str) -> object:
    return lambda: ToolchainFacts(xcode=Version.parse(xcode))


def _device_eff(**conditions: str) -> Effective:
    # A device runner is built from source by the Mac's Xcode, so the Mac's version is the runner's.
    eff = _ios_eff(xcuitest=XcuitestConfig(testRunner=None, deviceType="device"))
    return replace(eff, conditions=dict(conditions))


def test_an_old_xcode_fails_a_set_location_scenario_before_any_lease() -> None:
    def lease_must_not_run(eff: Effective, s: Scenario) -> Lease:
        raise AssertionError("the toolchain floor must fail the scenario before the lease")

    results = run_all(
        _device_eff(),
        [_LOCATION],
        lease_must_not_run,
        options=RunOptions(
            actuator="xcuitest",
            host_toolchain=_host("16.2"),  # type: ignore[arg-type]
        ),
    )
    assert not results[0].ok
    failure = results[0].failure or ""
    assert "setLocation" in failure
    assert "needs Xcode 16.3 or later; the runner was built with Xcode 16.2" in failure


def test_a_new_enough_xcode_leases_the_device() -> None:
    leased: list[str] = []

    def lease(eff: Effective, s: Scenario) -> Lease:
        leased.append(s.name)
        return _lease(eff, s)

    run_all(
        _device_eff(),
        [_LOCATION],
        lease,
        options=RunOptions(
            actuator="xcuitest",
            host_toolchain=_host("16.3"),  # type: ignore[arg-type]
        ),
    )
    assert leased == ["loc"]


def test_an_explicit_test_runner_has_no_record_so_nothing_narrows() -> None:
    eff = _ios_eff(xcuitest=XcuitestConfig(testRunner="Runner.xctestrun", deviceType="simulator"))
    report = capabilities_for_run_report("xcuitest", eff, host=_host("16.2"))  # type: ignore[arg-type]
    assert report.dropped == {}
    assert report.capabilities == capabilities_for_run("xcuitest", eff)


def test_lint_and_record_read_the_set_no_toolchain_narrowed() -> None:
    # Neither passes a host, so they stay pure and agree with the route's own set.
    assert capabilities_for_run("xcuitest", _device_eff()) == capabilities_for_run(
        "xcuitest", _device_eff(), "booted", host=None
    )


def test_a_declared_range_below_the_floor_fails_before_any_lease() -> None:
    def lease_must_not_run(eff: Effective, s: Scenario) -> Lease:
        raise AssertionError("the declared range must fail the scenario before the lease")

    results = run_all(
        _device_eff(os=">=15"),
        [_OPEN_URL],
        lease_must_not_run,
        options=RunOptions(
            actuator="xcuitest",
            host_toolchain=lambda: None,
        ),
    )
    failure = results[0].failure or ""
    assert "openUrl" in failure
    assert "needs iOS 16.4 or later" in failure
    assert "runsOn.ios.os" in failure


def _lease_on(runtime: str) -> object:
    def lease(eff: Effective, s: Scenario) -> Lease:
        return Lease(
            driver=_fake_driver(),
            sink=NullSink(),
            relaunch=None,
            control=None,
            collector=None,
            release=lambda: None,
            device_runtime=runtime,
        )

    return lease


def test_the_acquired_device_is_checked_before_the_first_step() -> None:
    results = run_all(
        _device_eff(),
        [_OPEN_URL],
        _lease_on("iOS 15.4"),  # type: ignore[arg-type]
        options=RunOptions(
            actuator="xcuitest",
            host_toolchain=lambda: None,
        ),
    )
    assert not results[0].ok
    assert results[0].steps == []
    failure = results[0].failure or ""
    assert "openUrl" in failure
    assert "needs iOS 16.4 or later; the device runs iOS 15.4" in failure


def test_a_device_at_the_floor_runs_the_scenario() -> None:
    results = run_all(
        _device_eff(),
        [_OPEN_URL],
        _lease_on("iOS 16.4"),  # type: ignore[arg-type]
        options=RunOptions(
            actuator="xcuitest",
            host_toolchain=lambda: None,
        ),
    )
    assert "needs iOS" not in (results[0].failure or "")


def test_a_device_with_no_known_version_is_left_to_the_step() -> None:
    results = run_all(
        _device_eff(),
        [_OPEN_URL],
        _lease_on(""),  # type: ignore[arg-type]
        options=RunOptions(
            actuator="xcuitest",
            host_toolchain=lambda: None,
        ),
    )
    assert "needs iOS" not in (results[0].failure or "")


def test_an_unrelated_eff_is_untouched() -> None:
    assert (
        run_all(
            _eff(),
            [],
            _lease,
            options=RunOptions(
                actuator="fake",
                host_toolchain=lambda: None,
            ),
        )
        == []
    )


def test_a_simulator_below_the_set_location_floors_still_runs_the_step() -> None:
    sim = _ios_eff(xcuitest=XcuitestConfig(testRunner=None, deviceType="simulator"))
    results = run_all(
        sim,
        [_LOCATION],
        _lease_on("iOS 16.2"),  # type: ignore[arg-type]
        options=RunOptions(
            actuator="xcuitest",
            host_toolchain=_host("16.2"),  # type: ignore[arg-type]
        ),
    )
    assert "needs" not in (results[0].failure or "")


def test_an_android_device_below_the_photo_picker_floor_fails_before_its_first_step() -> None:
    class _Level(FakeDriver):
        api_level = 32

    scenario = Scenario.model_validate(
        {"name": "pick", "steps": [{"selectPhotos": {"indices": [0], "timeout": 5}}]}
    )

    def lease(eff: Effective, s: Scenario) -> Lease:
        return Lease(
            driver=_Level([]),
            sink=NullSink(),
            relaunch=None,
            control=None,
            collector=None,
            release=lambda: None,
        )

    eff = replace(_eff(), platform_config=AndroidConfig(package="com.x"), backend=["adb"])
    results = run_all(
        eff,
        [scenario],
        lease,
        options=RunOptions(
            actuator="adb",
            host_toolchain=lambda: None,
        ),
    )
    assert results[0].steps == []
    assert "needs API level 33 or later; the device is API level 32" in (results[0].failure or "")


def test_a_webdriver_endpoint_is_not_narrowed_by_the_macs_xcode() -> None:
    # The device is remote, so the Mac's Xcode says nothing about it.
    eff = _device_eff()
    report = capabilities_for_run_report(
        "xcuitest",
        eff,
        "https://grid.example.com/wd/hub",
        host=_host("1.0"),  # type: ignore[arg-type]
    )
    assert report.dropped == {}


def test_a_driver_built_with_an_api_level_reports_it() -> None:
    from bajutsu.common.drivers.adb import AdbDriver

    assert AdbDriver("emulator-5554", api_level=34).api_level == 34
    assert AdbDriver("emulator-5554").api_level is None


def _runtime_lease(runtime: str) -> object:
    def lease(eff: Effective, s: Scenario) -> Lease:
        return Lease(
            driver=_fake_driver(),
            sink=NullSink(),
            relaunch=None,
            control=None,
            collector=None,
            release=lambda: None,
            device_runtime=runtime,
        )

    return lease


def test_a_second_targets_old_device_fails_the_scenario_naming_its_step() -> None:
    from bajutsu.common.runner.types import TargetPool

    scenario = Scenario.model_validate(
        {
            "name": "two",
            "targets": ["a", "b"],
            "primaryTarget": "a",
            "steps": [
                {"tap": {"id": "ok"}},
                {"target": "b", "openUrl": "app://x"},
            ],
        }
    )
    targets = {
        "a": TargetPool(_ios_eff(), _runtime_lease("iOS 17.0"), "fake"),  # type: ignore[arg-type]
        "b": TargetPool(_ios_eff(), _runtime_lease("iOS 15.4"), "fake"),  # type: ignore[arg-type]
    }
    results = run_all(
        _ios_eff(),
        [scenario],
        _runtime_lease("iOS 17.0"),  # type: ignore[arg-type]
        options=RunOptions(
            targets=targets,
            host_toolchain=lambda: None,
        ),
    )
    assert not results[0].ok
    failure = results[0].failure or ""
    assert "openUrl" in failure
    assert "the device runs iOS 15.4" in failure


def test_a_step_on_another_target_is_not_charged_to_the_old_device() -> None:
    from bajutsu.common.runner.types import TargetPool

    scenario = Scenario.model_validate(
        {
            "name": "two",
            "targets": ["a", "b"],
            "primaryTarget": "a",
            "steps": [{"target": "a", "openUrl": "app://x"}, {"target": "b", "tap": {"id": "ok"}}],
        }
    )
    targets = {
        "a": TargetPool(_ios_eff(), _runtime_lease("iOS 17.0"), "fake"),  # type: ignore[arg-type]
        "b": TargetPool(_ios_eff(), _runtime_lease("iOS 15.4"), "fake"),  # type: ignore[arg-type]
    }
    results = run_all(
        _ios_eff(),
        [scenario],
        _runtime_lease("iOS 17.0"),  # type: ignore[arg-type]
        options=RunOptions(
            targets=targets,
            host_toolchain=lambda: None,
        ),
    )
    assert "needs iOS" not in (results[0].failure or "")


def test_a_simulator_below_the_simctl_floor_loses_set_location() -> None:
    # `simctl location` is the Simulator's fallback, so its Xcode 14 floor binds a Simulator target.
    eff = _ios_eff(xcuitest=XcuitestConfig(testRunner="Runner.xctestrun", deviceType="simulator"))
    report = capabilities_for_run_report("xcuitest", eff, host=_host("13.4"))  # type: ignore[arg-type]
    assert "deviceControl.setLocation" in report.dropped


def test_a_non_ios_target_is_left_alone_by_the_toolchain() -> None:
    report = capabilities_for_run_report("xcuitest", _web_eff(), host=_host("1.0"))  # type: ignore[arg-type]
    assert report.dropped == {}
