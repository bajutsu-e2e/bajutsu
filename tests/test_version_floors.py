"""The floor table and its pure checks (BE-0583)."""

from __future__ import annotations

import pytest

from bajutsu.common.backends import capabilities_for
from bajutsu.common.capability import capability_preflight
from bajutsu.common.capability.version_floors import (
    APP_LOCALE,
    APP_LOCALE_MIN_API,
    FLOORS,
    PHOTO_PICKER_MIN_API,
    Axis,
    ToolchainEnv,
    declared_range_problems,
    device_floor_problems,
    format_version,
    narrow_by_toolchain,
)
from bajutsu.common.devices.version import Version
from bajutsu.common.drivers import base
from bajutsu.common.scenario import Scenario

_C = base.Capability


def test_every_floor_row_is_a_capability_or_a_named_feature() -> None:
    known = {v for k, v in vars(_C).items() if not k.startswith("_") and isinstance(v, str)}
    assert set(FLOORS) <= known | {APP_LOCALE}


def test_the_table_carries_the_floors_the_code_used_to_hold() -> None:
    # The floors that lived in comments, constants, and literals before the table existed.
    assert FLOORS[_C.OPEN_URL][Axis.IOS] == Version(16, 4)
    assert FLOORS[_C.DC_SET_LOCATION][Axis.IOS] == Version(16, 4)
    assert FLOORS[_C.DC_SET_LOCATION][Axis.RUNNER_XCODE] == Version(16, 3)
    assert FLOORS[_C.SELECT_PHOTOS][Axis.ANDROID_API] == Version(33)
    assert APP_LOCALE_MIN_API == 33
    assert PHOTO_PICKER_MIN_API == 33


def test_the_adb_layer_reads_the_table_instead_of_its_own_copy() -> None:
    from bajutsu.common.backend_cli import adb
    from bajutsu.common.config import preconditions
    from bajutsu.common.drivers.adb import adb_driver

    assert adb.APP_LOCALES_MIN_API == APP_LOCALE_MIN_API
    assert preconditions._APP_LOCALES_MIN_API == APP_LOCALE_MIN_API
    assert adb_driver._PHOTO_PICKER_MIN_API == PHOTO_PICKER_MIN_API


@pytest.mark.parametrize(
    ("version", "text"),
    [(Version(16, 4), "16.4"), (Version(33), "33"), (Version(16, 3, 1), "16.3.1")],
)
def test_a_version_is_written_the_way_a_person_writes_it(version: Version, text: str) -> None:
    assert format_version(version) == text


def test_an_old_runner_build_drops_set_location_and_says_why() -> None:
    caps = frozenset({_C.DC_SET_LOCATION, _C.OPEN_URL})
    env = ToolchainEnv(host_xcode=Version(16, 2), runner_xcode=Version(16, 2))
    narrowed, dropped = narrow_by_toolchain(caps, env, real_device=True)
    assert narrowed == {_C.OPEN_URL}
    assert dropped[_C.DC_SET_LOCATION].reason == (
        "Xcode 16.3 or later; the runner was built with Xcode 16.2"
    )


def test_a_new_enough_toolchain_drops_nothing() -> None:
    caps = frozenset({_C.DC_SET_LOCATION, _C.DC_PUSH})
    env = ToolchainEnv(host_xcode=Version(27, 2), runner_xcode=Version(27, 2))
    assert narrow_by_toolchain(caps, env) == (caps, {})


def test_a_version_nobody_read_never_narrows() -> None:
    # A `testRunner` has no record of its toolchain: refusing on a guess would break directive 2.
    caps = frozenset({_C.DC_SET_LOCATION})
    assert narrow_by_toolchain(caps, ToolchainEnv(None, None)) == (caps, {})


def test_the_mac_xcode_floor_judges_a_simctl_feature_not_the_runner_build() -> None:
    caps = frozenset({_C.DC_PUSH})
    env = ToolchainEnv(host_xcode=Version(11, 3), runner_xcode=Version(27))
    narrowed, dropped = narrow_by_toolchain(caps, env, real_device=True)
    assert narrowed == frozenset()
    assert "the Mac has Xcode 11.3" in dropped[_C.DC_PUSH].reason


def test_the_device_axis_names_the_floor_and_the_version_found() -> None:
    needs = {_C.OPEN_URL: ["steps[0]: openUrl"], _C.DC_PUSH: ["steps[1]: push"]}
    assert device_floor_problems(needs, Axis.IOS, Version(15, 4)) == [
        "steps[0]: openUrl needs iOS 16.4 or later; the device runs iOS 15.4"
    ]
    assert device_floor_problems(needs, Axis.IOS, Version(16, 4)) == []


def test_the_android_axis_judges_the_api_level() -> None:
    needs = {_C.SELECT_PHOTOS: ["steps[2]: selectPhotos"]}
    assert device_floor_problems(needs, Axis.ANDROID_API, Version(31)) == [
        "steps[2]: selectPhotos needs API level 33 or later; the device is API level 31"
    ]
    # An iOS floor never judges an Android device.
    assert device_floor_problems({_C.OPEN_URL: ["x"]}, Axis.ANDROID_API, Version(1)) == []


@pytest.mark.parametrize(
    ("declared", "admits_below"),
    [(">=16", True), (">=16.4", False), ("17", False), ("15 - 17", True), ("16.0 - 16.3", True)],
)
def test_a_declared_ios_range_is_judged_against_the_floor(
    declared: str, admits_below: bool
) -> None:
    problems = declared_range_problems(
        {_C.DC_SET_LOCATION: ["steps[0]: setLocation"]},
        Axis.IOS,
        declared,
        field="runsOn.ios.os",
        real_device=True,
    )
    assert bool(problems) is admits_below


def test_a_declared_range_problem_tells_the_user_what_to_narrow() -> None:
    (problem,) = declared_range_problems(
        {_C.SELECT_PHOTOS: ["steps[0]: selectPhotos"]},
        Axis.ANDROID_API,
        ">=31",
        field="runsOn.android.apiLevel",
    )
    assert "runsOn.android.apiLevel" in problem
    assert '">=33"' in problem


def test_an_undeclared_range_has_nothing_to_judge() -> None:
    assert (
        declared_range_problems({_C.OPEN_URL: ["x"]}, Axis.IOS, None, field="runsOn.ios.os") == []
    )


def test_preflight_words_a_dropped_capability_with_its_floor() -> None:
    scenario = Scenario.model_validate(
        {"name": "loc", "steps": [{"setLocation": {"lat": 1.0, "lon": 2.0}}]}
    )
    env = ToolchainEnv(host_xcode=Version(16, 2), runner_xcode=Version(16, 2))
    caps, dropped = narrow_by_toolchain(capabilities_for("xcuitest"), env, real_device=True)
    (reason,) = capability_preflight.unsupported(scenario, caps, dropped)
    assert reason.endswith("needs Xcode 16.3 or later; the runner was built with Xcode 16.2")
    # Without the report the reason keeps its token form, as for any other missing capability.
    (plain,) = capability_preflight.unsupported(scenario, caps)
    assert "'deviceControl.setLocation'" in plain


@pytest.mark.parametrize("declared", ["16.3.1", "~16.3.1", ">16.3.0", "16.3.1 - 16.3.5"])
def test_a_range_between_patch_releases_below_the_floor_is_still_below(declared: str) -> None:
    needs = {_C.DC_SET_LOCATION: ["steps[0]: setLocation"]}
    assert declared_range_problems(
        needs, Axis.IOS, declared, field="runsOn.ios.os", real_device=True
    )


def test_set_location_floors_bind_a_real_device_only() -> None:
    # A Simulator below the floors falls back to `simctl location set`, so it still runs the step.
    needs = {_C.DC_SET_LOCATION: ["steps[0]: setLocation"]}
    assert (
        declared_range_problems(needs, Axis.IOS, ">=15", field="runsOn.ios.os", real_device=False)
        == []
    )
    assert device_floor_problems(needs, Axis.IOS, Version(16, 2)) == []
    assert device_floor_problems(needs, Axis.IOS, Version(16, 2), real_device=True)
    env = ToolchainEnv(host_xcode=Version(16, 2), runner_xcode=Version(16, 2))
    caps = frozenset({_C.DC_SET_LOCATION})
    assert narrow_by_toolchain(caps, env) == (caps, {})
    assert narrow_by_toolchain(caps, env, real_device=True)[0] == frozenset()


def test_a_toolchain_env_knows_only_its_own_axes() -> None:
    env = ToolchainEnv(Version(16), Version(15))
    assert env.found(Axis.IOS) is None
    assert env.found(Axis.RUNNER_XCODE) == Version(15)


@pytest.mark.parametrize(
    ("declared", "admits_below"), [("<17", True), ("<=15 || >=17", True), ("<16.4", True)]
)
def test_an_open_lower_bound_admits_below_the_floor(declared: str, admits_below: bool) -> None:
    problems = declared_range_problems(
        {_C.OPEN_URL: ["steps[0]: openUrl"]}, Axis.IOS, declared, field="runsOn.ios.os"
    )
    assert bool(problems) is admits_below
