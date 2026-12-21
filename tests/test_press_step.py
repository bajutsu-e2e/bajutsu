"""The `press` step (BE-0527): model, preflight gating, dispatch, and the actuation record."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from bajutsu.common.capability import capability_preflight
from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.orchestrator import run_scenario
from bajutsu.common.scenario import PRESS_KEYS, Scenario, Step, load_scenarios

_BASE = {base.Capability.QUERY, base.Capability.ELEMENTS}
_ALL_KEYS = {base.press_key_capability(k) for k in PRESS_KEYS}


def _sc(**body: object) -> Scenario:
    return Scenario.model_validate({"name": "s", **body})


def test_shorthand_is_the_key_with_count_one() -> None:
    press = Step.model_validate({"press": "Enter"}).press
    assert press is not None
    assert (press.key, press.count, press.into) == ("Enter", 1, None)


def test_mapping_form_carries_count_and_into() -> None:
    press = Step.model_validate({"press": {"key": "Tab", "count": 2, "into": {"id": "f"}}}).press
    assert press is not None
    assert (press.key, press.count) == ("Tab", 2)


@pytest.mark.parametrize(
    "value",
    ["Return", {"key": "Enter", "count": 0}, {"key": "Enter", "count": 51}, {"count": 2}],
)
def test_out_of_vocabulary_or_out_of_range_fails_at_load(value: object) -> None:
    with pytest.raises(ValidationError):
        Step.model_validate({"press": value})


def test_preflight_names_the_missing_key_token() -> None:
    sc = _sc(steps=[{"press": "Escape"}])
    reasons = capability_preflight.unsupported(sc, _BASE)
    assert reasons == [
        "step 1: press Escape (key press; not supported by this backend) needs 'pressKey.Escape'"
    ]
    assert capability_preflight.unsupported(sc, _BASE | _ALL_KEYS) == []
    assert "pressKey.Escape" in capability_preflight.requirements(sc)


def test_preflight_gates_each_key_on_its_own_token() -> None:
    sc = _sc(steps=[{"press": "Enter"}, {"press": "Tab"}])
    reasons = capability_preflight.unsupported(sc, _BASE | {base.press_key_capability("Enter")})
    assert [r.split(":")[0] for r in reasons] == ["step 2"]


def test_preflight_walks_app_blocks_and_interrupts_by_token() -> None:
    sc = _sc(
        steps=[{"app": {"bundleId": "com.example.other", "steps": [{"press": "Enter"}]}}],
        interrupts=[{"condition": {"exists": {"id": "x"}}, "steps": [{"press": "Escape"}]}],
    )
    caps = _BASE | {base.Capability.APP_CONTEXT}
    paths = [r.split(":")[0] for r in capability_preflight.unsupported(sc, caps)]
    assert paths == ["step 1 > app[0]", "interrupts[0] [0]"]
    assert capability_preflight.unsupported(sc, caps | _ALL_KEYS) == []


def test_press_inside_web_block_is_refused_whatever_the_tokens() -> None:
    sc = _sc(steps=[{"web": {"within": {"id": "w"}, "steps": [{"press": "Enter"}]}}])
    caps = _BASE | {base.Capability.WEBVIEW} | _ALL_KEYS
    reasons = capability_preflight.unsupported(sc, caps)
    assert len(reasons) == 1
    assert reasons[0].startswith("step 1 > web[0]: press inside a web: block")


def test_web_refused_gestures_inside_web_block_are_refused_before_the_lease() -> None:
    # #3016: the web-view context raises UnsupportedAction for these, so preflight says so first.
    steps = [
        {"doubleTap": {"id": "a"}},
        {"longPress": {"sel": {"id": "a"}, "duration": 1}},
        {"swipe": {"on": {"id": "a"}, "direction": "up"}},
        {"scroll": {"to": {"id": "b"}, "direction": "down"}},
    ]
    sc = _sc(steps=[{"web": {"within": {"id": "w"}, "steps": steps}}])
    caps = _BASE | {base.Capability.WEBVIEW} | _ALL_KEYS
    reasons = capability_preflight.unsupported(sc, caps)
    assert [r.split(" inside")[0].split(": ")[1] for r in reasons] == [
        "doubleTap",
        "longPress",
        "swipe",
        "scroll",
    ]


def test_press_taps_into_then_sends_the_key() -> None:
    field: base.Element = {
        "identifier": "f",
        "label": None,
        "traits": [],
        "value": None,
        "frame": (0.0, 0.0, 100.0, 40.0),
        "nativeZ": None,
    }
    driver = FakeDriver(screen=[field])
    spec = "- name: s\n  steps:\n    - press: { key: Tab, count: 2, into: { id: f } }\n"
    result = run_scenario(driver, load_scenarios(spec)[0])
    assert result.ok, result.failure
    assert [a[0] for a in driver.actions] == ["tap", "press_key"]
    assert driver.actions[1] == ("press_key", ("Tab", 2))


def test_press_records_key_and_count_in_the_actuation() -> None:
    driver = FakeDriver(screen=[])
    driver.press_key("Escape", 3)
    (record,) = driver.drain_actuations().records
    assert (record.gesture, record.via, record.key, record.count) == (
        "pressKey",
        "key",
        "Escape",
        3,
    )


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ("Enter", [("str", "Enter")]),
        ({"key": "Escape", "count": 1}, [("str", "Escape")]),
        (
            {"key": "Tab", "count": 2, "into": {"id": "f"}},
            [("str", "Tab"), ("", " × "), ("num", "2"), ("", " into "), ("id", "#f")],
        ),
    ],
)
def test_report_renders_the_press_step(payload: object, expected: list[tuple[str, str]]) -> None:
    from bajutsu.common.report.richtext import _step_desc_parts

    assert _step_desc_parts("press", payload) == expected


def test_report_row_and_trace_show_the_key_and_count() -> None:
    from bajutsu.analysis.trace import _actuation_summary
    from bajutsu.common.report.load import _actuation
    from bajutsu.common.report.rows import _actuation_rows

    raw = {"gesture": "pressKey", "via": "key", "unit": "pt", "key": "Tab", "count": 2}
    record = _actuation(raw)
    assert record is not None
    assert (record.key, record.count) == ("Tab", 2)
    (row,) = _actuation_rows([record])
    assert "key Tab" in str(row) and "× 2" in str(row)
    assert _actuation_summary({"actuations": [raw]}) == "pressKey [key] Tab×2"
    once = {**raw, "count": 1}
    assert _actuation_summary({"actuations": [once]}) == "pressKey [key] Tab"


def test_backends_without_a_key_mapping_raise_unsupported() -> None:
    from bajutsu.common.drivers.webview.web_context_driver import WebContextDriver
    from bajutsu.common.drivers.xcuitest_live.xcuitest_live_driver import XcuitestLiveDriver

    classes: tuple[type[base.Driver], ...] = (
        XcuitestLiveDriver,
        WebContextDriver,
    )
    for cls in classes:
        # The stub touches no instance state, so it runs on a bare instance with no device.
        driver: base.Driver = object.__new__(cls)
        with pytest.raises(base.UnsupportedAction):
            driver.press_key("Enter", 1)
        assert not any(c.startswith("pressKey.") for c in getattr(cls, "CAPABILITIES", ()))


def test_press_without_into_sends_the_key_to_whatever_holds_focus() -> None:
    driver = FakeDriver(screen=[])
    result = run_scenario(driver, load_scenarios("- name: s\n  steps:\n    - press: Escape\n")[0])
    assert result.ok, result.failure
    assert driver.actions == [("press_key", ("Escape", 1))]


def test_a_boolean_count_in_a_manifest_degrades_to_none() -> None:
    from bajutsu.common.report.load import _actuation

    record = _actuation(
        {"gesture": "pressKey", "via": "focused", "unit": "pt", "key": "Tab", "count": True}
    )
    assert record is not None
    assert record.count is None


def test_the_drivers_share_one_press_token_set() -> None:
    from bajutsu.common.drivers.playwright.playwright_driver import PlaywrightDriver

    assert len(base.PRESS_KEY_CAPABILITIES) == len(PRESS_KEYS) == 14
    assert base.PRESS_KEY_CAPABILITIES <= PlaywrightDriver.CAPABILITIES
    assert base.PRESS_KEY_CAPABILITIES <= FakeDriver.CAPABILITIES


def test_android_maps_every_press_key_to_a_key_code() -> None:
    from bajutsu.common.backend_cli import adb
    from bajutsu.common.drivers.adb.adb_driver import AdbDriver

    assert set(adb.PRESS_KEYCODES) == set(PRESS_KEYS)
    assert len(set(adb.PRESS_KEYCODES.values())) == len(PRESS_KEYS)
    assert base.PRESS_KEY_CAPABILITIES <= AdbDriver.CAPABILITIES


def test_a_real_ios_device_and_the_live_route_declare_no_press_keys() -> None:
    from bajutsu.common.backends import capabilities_for_route

    for route in ("ios-device", "ios-live"):
        assert not capabilities_for_route(route) & base.PRESS_KEY_CAPABILITIES
    assert base.press_key_capability("Enter") in capabilities_for_route("ios-simulator")
    assert capabilities_for_route("android-emulator") >= base.PRESS_KEY_CAPABILITIES


@pytest.mark.parametrize(
    ("emit", "expected"),
    [
        (
            "playwright",
            [
                "await page.getByTestId('f').focus();",
                "await page.keyboard.press('Tab');",
                "await page.keyboard.press('Tab');",
            ],
        ),
        (
            "uiautomator",
            ['act(byId("f")).click()', "repeat(2) { device.pressKeyCode(KeyEvent.KEYCODE_TAB) }"],
        ),
    ],
)
def test_codegen_emits_the_native_key_press(emit: str, expected: list[str]) -> None:
    from bajutsu.codegen import playwright, uiautomator
    from bajutsu.common.scenario import Press

    press = Press.model_validate({"key": "Tab", "count": 2, "into": {"id": "f"}})
    module = playwright if emit == "playwright" else uiautomator
    assert module._press(press) == expected


def test_xcuitest_codegen_emits_a_declared_key_and_refuses_the_rest() -> None:
    from bajutsu.codegen.common.codegen_error import CodegenError
    from bajutsu.codegen.xcuitest import _press
    from bajutsu.common.scenario import Press

    assert _press(Press.model_validate("Enter")) == [
        "app.typeText(XCUIKeyboardKey.return.rawValue)"
    ]
    assert _press(Press.model_validate({"key": "Space", "count": 3, "into": {"id": "f"}})) == [
        'el("f").tap()',
        "app.typeText(String(repeating: XCUIKeyboardKey.space.rawValue, count: 3))",
    ]
    with pytest.raises(CodegenError, match="press Escape"):
        _press(Press.model_validate("Escape"))


def test_codegen_press_without_into_and_with_an_untranslatable_selector() -> None:
    from bajutsu.codegen import playwright, uiautomator
    from bajutsu.common.scenario import Press

    once = Press.model_validate("Escape")
    assert playwright._press(once) == ["await page.keyboard.press('Escape');"]
    assert uiautomator._press(once) == ["device.pressKeyCode(KeyEvent.KEYCODE_ESCAPE)"]
    # A `within` scope has no translation in either emitter, so each says so instead of guessing.
    scoped = Press.model_validate({"key": "Tab", "into": {"id": "f", "within": {"id": "w"}}})
    for module in (playwright, uiautomator):
        (line,) = module._press(scoped)
        assert line.startswith("// TODO")


def test_each_emitter_routes_a_press_step_to_its_key_press() -> None:
    from bajutsu.codegen import playwright, uiautomator, xcuitest

    step = Step.model_validate({"press": "Enter"})
    assert playwright._emit_step(step) == ["await page.keyboard.press('Enter');"]
    assert uiautomator._emit_step(step) == ["device.pressKeyCode(KeyEvent.KEYCODE_ENTER)"]
    assert xcuitest._emit_step(step) == ["app.typeText(XCUIKeyboardKey.return.rawValue)"]
