"""`kind: any` picks one kind from the scenario's needs and the free devices (BE-0518 unit 3).

Every check runs on the config, a scenario, and recorded device facts: no device.
"""

from __future__ import annotations

import pytest

from bajutsu.common.capability.kind_candidates import kind_candidates
from bajutsu.common.config import Effective, load_config, resolve
from bajutsu.common.devices.facts import DeviceFacts
from bajutsu.common.devices.runs import first_run, form_target_runs
from bajutsu.common.scenario import Scenario
from bajutsu.run.device_matrix import first_run_device

_EMULATOR = DeviceFacts("emulator-5554", "android", "Pixel", "34", avd="Pixel")
_PHONE = DeviceFacts("R5CT", "android", "SM-S911B", "34", physical=True)
_SIM = DeviceFacts("sim1", "ios", "iPhone 15", "17.5", family="iPhone")
_IPHONE = DeviceFacts("dev1", "ios", "iPhone 15", "17.5", family="iPhone", physical=True)


def _eff(platform: str, extra: str = "") -> Effective:
    kind = "{android: {kind: any}}" if platform == "android" else "{ios: {kind: any}}"
    cfg = f"targets:\n  t: {{ platform: {platform}, subject: {{ id: com.x }}, runsOn: {kind}{extra} }}\n"
    return resolve(load_config(cfg), "t")


def _sc(**body: object) -> Scenario:
    return Scenario.model_validate({"name": "s", **body})


def test_both_kinds_can_run_a_plain_scenario_virtual_first() -> None:
    found = kind_candidates(_eff("ios"), _sc(steps=[{"tap": {"id": "ok"}}]))
    assert found.kinds == ("simulator", "device")
    assert found.reason("ios") == ""


def test_a_device_control_step_leaves_the_simulator_alone() -> None:
    found = kind_candidates(_eff("ios"), _sc(steps=[{"push": {"payload": {"aps": {}}}}]))
    assert found.kinds == ("simulator",)
    assert "push" in " ".join(found.lacking["device"])


def test_a_lifecycle_step_counts_like_any_other() -> None:
    found = kind_candidates(_eff("ios"), _sc(setup=[{"push": {"payload": {"aps": {}}}}], steps=[]))
    assert found.kinds == ("simulator",)


def test_no_scenario_judges_the_target_settings_alone() -> None:
    assert kind_candidates(_eff("ios")).kinds == ("simulator", "device")


def test_a_setting_the_target_ignores_does_not_count_against_a_route() -> None:
    cfg = (
        "targets:\n  t: { platform: ios, subject: { id: com.x, path: build/App.app }, "
        "runsOn: { ios: { kind: any }, ignoredSettings: { install: out of band } } }\n"
    )
    found = kind_candidates(resolve(load_config(cfg), "t"), _sc(steps=[]))
    assert found.kinds == ("simulator", "device")
    bare = cfg.replace(", ignoredSettings: { install: out of band }", "")
    assert kind_candidates(resolve(load_config(bare), "t"), _sc(steps=[])).kinds == ("simulator",)


def test_a_group_keeps_the_kinds_every_member_accepts() -> None:
    both = kind_candidates(_eff("ios"), _sc(steps=[]))
    only_sim = kind_candidates(_eff("ios"), _sc(steps=[{"push": {"payload": {"aps": {}}}}]))
    assert both.intersect(only_sim).kinds == ("simulator",)


def test_a_pool_with_both_kinds_takes_the_virtual_one() -> None:
    [run] = form_target_runs("t", "android", {"kind": "any"}, [_PHONE, _EMULATOR])
    assert (run.outcome, run.kind) == ("run", "emulator")
    # The chosen kind joins the coordinates, so the two environments keep two histories.
    assert run.coordinates == (("kind", "emulator"),)


def test_a_pool_with_one_candidate_kind_takes_it() -> None:
    [run] = form_target_runs(
        "t", "android", {"kind": "any"}, [_PHONE, _EMULATOR], any_kinds=["device"]
    )
    assert (run.outcome, run.kind) == ("run", "device")


def test_a_pool_without_a_candidate_kind_fails() -> None:
    [run] = form_target_runs("t", "android", {"kind": "any"}, [_EMULATOR], any_kinds=["device"])
    assert run.outcome == "failed"
    assert "candidates: device" in run.reason


def test_no_candidate_kind_fails_with_what_each_route_lacks() -> None:
    reason = 'runsOn.ios.kind  "any"  no kind can run this: simulator: x | device: y'
    [run] = form_target_runs("t", "ios", {"kind": "any"}, [_SIM], any_kinds=[], any_reason=reason)
    assert run.outcome == "failed"
    assert run.reason == reason


def test_the_first_run_of_a_command_with_no_scenario_prefers_the_virtual_kind() -> None:
    run, device = first_run("t", "ios", {"kind": "any"}, [_IPHONE, _SIM])
    assert (run.kind, device and device.udid) == ("simulator", "sim1")


def test_the_first_run_falls_to_the_device_when_no_simulator_is_free() -> None:
    run, device = first_run("t", "ios", {"kind": "any"}, [_IPHONE])
    assert (run.kind, device and device.udid) == ("device", "dev1")


def test_the_first_run_fails_when_no_kind_fits() -> None:
    with pytest.raises(LookupError, match="candidates"):
        first_run("t", "android", {"kind": "any"}, [_EMULATOR], any_kinds=["device"])


def test_first_run_device_drives_the_chosen_android_kind() -> None:
    eff, udid = first_run_device(
        _eff("android"),
        "adb",
        "emulator-5554,R5CT",
        read_android=lambda _udids: [_PHONE, _EMULATOR],
    )
    assert udid == "emulator-5554"
    assert eff.platform_config.device_kind == "emulator"  # type: ignore[union-attr]
    assert "kind" not in eff.conditions


# --- a stale `ignoredSettings` declaration reads the target's whole kind set ---------------------


def test_a_listed_kind_ignoring_erase_is_not_stale_on_its_simulator_run() -> None:
    from bajutsu.common.capability.settings_support import check_settings
    from bajutsu.common.config.preconditions import resolve_preconditions
    from bajutsu.run.device_matrix import apply_kind

    cfg = (
        "targets:\n  t: { platform: ios, subject: { id: com.x }, runsOn: { ios: "
        "{ kind: [simulator, device] }, ignoredSettings: { erase: no simctl on a phone } } }\n"
    )
    eff = apply_kind(resolve(load_config(cfg), "t"), "simulator")
    check = check_settings("xcuitest", eff, resolve_preconditions(eff, None))
    assert check.route == "ios-simulator"
    assert check.stale == []


def test_a_single_kind_still_reads_its_own_declaration_as_stale() -> None:
    from bajutsu.common.capability.settings_support import check_settings
    from bajutsu.common.config.preconditions import resolve_preconditions

    cfg = (
        "targets:\n  t: { platform: ios, subject: { id: com.x }, runsOn: "
        "{ ignoredSettings: { erase: stale } } }\n"
    )
    eff = resolve(load_config(cfg), "t")
    check = check_settings("xcuitest", eff, resolve_preconditions(eff, None))
    assert check.stale == ["erase"]


# --- the paths a plain pool never reaches --------------------------------------------------------


def test_the_kinds_and_routes_of_a_platform() -> None:
    from bajutsu.common.capability.kind_candidates import platform_kinds, route_for_kind

    assert platform_kinds("android") == ("emulator", "device")
    assert platform_kinds("web") == ()
    assert route_for_kind("android", "device") == "android-device"


def test_no_candidate_names_what_every_route_lacks() -> None:
    from bajutsu.common.capability.kind_candidates import KindCandidates

    none = KindCandidates((), {"simulator": ["a"], "device": ["b", "c"]})
    assert none.reason("ios") == (
        'runsOn.ios.kind  "any"  no kind can run this: simulator: a | device: b; c'
    )


def test_a_scenario_with_declared_targets_is_judged_on_its_own_steps() -> None:
    sc = _sc(
        targets=["t"],
        steps=[{"push": {"payload": {"aps": {}}}}],
    )
    assert kind_candidates(_eff("ios"), sc).kinds == ("simulator",)


def test_a_candidate_with_no_free_device_is_skipped() -> None:
    [run] = form_target_runs(
        "t", "android", {"kind": "any"}, [_PHONE], any_kinds=["emulator", "device"]
    )
    assert (run.outcome, run.kind) == ("run", "device")


def test_a_kind_whose_runs_fail_still_reports_them_when_no_other_fits() -> None:
    runs = form_target_runs("t", "android", {"kind": "any", "avd": "Nope"}, [_EMULATOR])
    assert [r.outcome for r in runs] == ["failed"]
    assert "avd" in runs[0].reason


def test_the_first_run_with_no_candidate_kind_names_why() -> None:
    with pytest.raises(LookupError, match="no kind can run"):
        first_run("t", "ios", {"kind": "any"}, [_SIM], any_kinds=[], any_reason="no kind can run")


def test_the_first_run_keeps_the_other_conditions_of_a_candidate_kind() -> None:
    run, device = first_run("t", "android", {"kind": "any", "apiLevel": "34"}, [_PHONE, _EMULATOR])
    assert (run.kind, device and device.udid) == ("emulator", "emulator-5554")
    with pytest.raises(LookupError, match="candidates: emulator, device"):
        first_run("t", "android", {"kind": "any", "apiLevel": "36"}, [_PHONE, _EMULATOR])


def test_a_device_group_keeps_the_kinds_every_member_accepts() -> None:
    from bajutsu.run.device_matrix import TargetLanes, _any_candidates

    eff = _eff("ios")
    lanes = {"a": TargetLanes("a", eff, "xcuitest", ()), "b": TargetLanes("b", eff, "xcuitest", ())}
    sc = _sc(steps=[{"push": {"payload": {"aps": {}}}}])
    conditions: dict[str, dict[str, str | list[str]]] = {"a": {"kind": "any"}, "b": {"kind": "any"}}
    found = _any_candidates(sc, ("a", "b"), lanes, conditions)
    assert found is not None
    assert found.kinds == ("simulator",)
    assert _any_candidates(sc, ("a",), lanes, {"a": {}}) is None


def test_a_grid_target_has_no_kind_condition() -> None:
    from dataclasses import replace

    from bajutsu.common.config.preconditions import effective_conditions
    from bajutsu.common.config.schema import DeviceProvider

    eff = _eff("ios")
    assert effective_conditions(eff) == {"kind": "any"}
    grid = replace(eff, device_provider=DeviceProvider(kind="appium", endpoint="http://grid"))
    assert effective_conditions(grid) == {}


def test_record_style_commands_skip_the_kind_of_a_grid_target() -> None:
    from dataclasses import replace

    from bajutsu.common.config.schema import DeviceProvider

    grid = replace(
        _eff("ios"), device_provider=DeviceProvider(kind="appium", endpoint="http://grid")
    )
    eff, udid = first_run_device(grid, "xcuitest", "booted")
    assert (eff, udid) == (grid, "booted")


def test_doctor_lists_only_the_candidate_kinds_of_an_any_target() -> None:
    from bajutsu.run.device_matrix import list_runs

    cfg = (
        "targets:\n  t: { platform: ios, subject: { id: com.x, path: App.app }, "
        "runsOn: { ios: { kind: any } } }\n"
    )
    eff = resolve(load_config(cfg), "t")
    # `install` is not supported on a real device, so a pool of one holds no candidate kind.
    [only_phone] = list_runs(eff, {"kind": "any"}, [_IPHONE])
    assert only_phone.outcome == "failed"
    [with_sim] = list_runs(eff, {"kind": "any"}, [_IPHONE, _SIM])
    assert with_sim.outcome == "run"


def test_intersecting_three_members_notes_a_missing_kind_once_and_mutates_nothing() -> None:
    from bajutsu.common.capability.kind_candidates import KindCandidates

    a = KindCandidates(("simulator",), {"device": ["push needs 'push'"]})
    b = KindCandidates(("simulator", "device"))
    c = KindCandidates(("simulator", "device"))
    merged = a.intersect(b).intersect(c)
    assert merged.lacking["device"] == [
        "push needs 'push'",
        "another target of its device group lacks it",
    ]
    assert a.lacking == {"device": ["push needs 'push'"]}


def test_a_leased_target_keeps_its_any_kind_so_the_remote_check_still_refuses_it() -> None:
    from dataclasses import replace

    from bajutsu.common.config.preconditions import effective_conditions
    from bajutsu.common.config.schema import DeviceProvider

    leased = replace(_eff("ios"), device_provider=DeviceProvider(kind="leased"))
    assert effective_conditions(leased) == {"kind": "any"}
