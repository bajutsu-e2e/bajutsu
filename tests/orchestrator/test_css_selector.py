"""The web-only `css` point-action selector, in the fast suite (BE-0525).

The schema's allow-list and exclusivity, the matcher's refusal, the runner's routing, the preflight
gate, the audit grade, and the generated locators are pure, so they are pinned here. The driver's
poll is pinned against a scripted page; `test_css_selector_web.py` runs it in real Chromium.
"""

from __future__ import annotations

from typing import Any

import pytest
from _playwright_fakes import fake_page_driver
from pydantic import ValidationError

from bajutsu.analysis import audit
from bajutsu.codegen import playwright as pw_codegen
from bajutsu.codegen import uiautomator as ua_codegen
from bajutsu.codegen import xcuitest as xc_codegen
from bajutsu.common import backends
from bajutsu.common.capability import capability_preflight
from bajutsu.common.drivers import base
from bajutsu.common.orchestrator.actions._registry import ActionContext
from bajutsu.common.orchestrator.actions.handlers import gestures
from bajutsu.common.scenario import Exists, PointSelector, Scenario, Selector, Step

_HIT = {"count": 1, "frame": [0, 0, 10, 10], "ok": True, "cover": None, "rect": None}


def _step(raw: dict[str, Any]) -> Step:
    return Step.model_validate(raw)


# --- schema: accepted positions, exclusivity, timeout ---


@pytest.mark.parametrize(
    "raw",
    [
        {"tap": {"css": ".day[aria-label='15']"}},
        {"doubleTap": {"css": "button.icon", "timeout": 5}},
        {"longPress": {"sel": {"css": "#map canvas"}, "duration": 1}},
    ],
)
def test_css_is_accepted_in_the_three_point_actions(raw: dict[str, Any]) -> None:
    _step(raw)


@pytest.mark.parametrize(
    ("raw", "where"),
    [
        ({"tap": {"id": "list", "within": {"css": "a"}}}, "within"),
        ({"assert": [{"exists": {"id": "a", "within": {"css": "b"}}}]}, "within"),
    ],
)
def test_css_is_refused_everywhere_else_at_load(raw: dict[str, Any], where: str) -> None:
    with pytest.raises(ValidationError, match="accepted only where a selector may carry it") as e:
        _step(raw)
    assert any(where in map(str, err["loc"]) for err in e.value.errors())


def test_timeout_is_refused_outside_the_point_actions() -> None:
    with pytest.raises(ValidationError, match="`timeout` is accepted only"):
        _step({"swipe": {"on": {"id": "a", "timeout": 3}, "direction": "up"}})


@pytest.mark.parametrize(
    "other", [{"id": "a"}, {"label": "A"}, {"traits": ["button"]}, {"index": 0}]
)
def test_css_stands_alone(other: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="stands alone"):
        _step({"tap": {"css": "a", **other}})


@pytest.mark.parametrize(
    "css", ["text=Save", "xpath=//a", "//a", "a >> b", "button:has-text('Go')", "li:visible"]
)
def test_playwright_selector_syntax_is_refused_at_load(css: str) -> None:
    with pytest.raises(ValidationError, match="Playwright selector syntax"):
        _step({"tap": {"css": css}})


def test_blank_css_is_refused() -> None:
    with pytest.raises(ValidationError, match="non-empty"):
        _step({"tap": {"css": "  "}})


def test_timeout_alone_is_not_a_condition() -> None:
    with pytest.raises(ValidationError, match="at least one condition"):
        _step({"tap": {"timeout": 5}})


def test_timeout_needs_css() -> None:
    with pytest.raises(ValidationError, match="only alongside `css`"):
        _step({"tap": {"id": "a", "timeout": 5}})


@pytest.mark.parametrize("timeout", [0, -1, 60.5])
def test_timeout_is_bounded(timeout: float) -> None:
    with pytest.raises(ValidationError):
        _step({"tap": {"css": "a", "timeout": timeout}})


def test_as_selector_drops_the_timeout() -> None:
    step = _step({"tap": {"css": "a", "timeout": 5}})
    assert step.tap is not None
    assert step.tap.as_selector() == {"css": "a"}
    assert step.tap.timeout == 5


def test_matcher_refuses_a_css_selector() -> None:
    el = base.Element(
        identifier="a", label=None, traits=[], value=None, frame=(0, 0, 1, 1), nativeZ=None
    )
    with pytest.raises(base.CssSelectorUnsupported):
        base.matches(el, {"css": "a"})
    assert not issubclass(base.CssSelectorUnsupported, (base.SelectorError, ValueError))


# --- runner routing ---


class _Recorder:
    def __init__(self, fail: Exception | None = None) -> None:
        self.calls: list[tuple[str, base.Selector, float | None]] = []
        self._fail = fail

    def tap(self, sel: base.Selector, *, timeout: float | None = None) -> None:
        self.calls.append(("tap", sel, timeout))
        if self._fail is not None:
            raise self._fail

    def double_tap(self, sel: base.Selector, *, timeout: float | None = None) -> None:
        self.calls.append(("doubleTap", sel, timeout))

    def long_press(
        self, sel: base.Selector, duration: float, *, timeout: float | None = None
    ) -> None:
        self.calls.append(("longPress", sel, timeout))


def test_handlers_pass_the_timeout_and_the_css_selector() -> None:
    rec: Any = _Recorder()
    gestures._do_tap(
        ActionContext(
            rec,
            _step({"tap": {"css": "a", "timeout": 4}}),
            relaunch=None,
            control=None,
            bindings=None,
        )
    )
    gestures._do_double_tap(
        ActionContext(
            rec, _step({"doubleTap": {"css": "b"}}), relaunch=None, control=None, bindings=None
        )
    )
    gestures._do_long_press(
        ActionContext(
            rec,
            _step({"longPress": {"sel": {"css": "c", "timeout": 2}, "duration": 1}}),
            relaunch=None,
            control=None,
            bindings=None,
        )
    )
    assert rec.calls == [
        ("tap", {"css": "a"}, 4),
        ("doubleTap", {"css": "b"}, None),
        ("longPress", {"css": "c"}, 2),
    ]


def test_a_covered_css_tap_skips_the_snapshot_scroll_recovery() -> None:
    # The recovery re-resolves through the snapshot, which cannot evaluate css; the driver's own
    # bounded poll already waited, so the failure surfaces as-is after one actuation.
    rec: Any = _Recorder(fail=base.ElementNotTappable("covered"))
    with pytest.raises(base.ElementNotTappable, match=r"^covered$"):
        gestures._do_tap(
            ActionContext(
                rec, _step({"tap": {"css": "a"}}), relaunch=None, control=None, bindings=None
            )
        )
    assert len(rec.calls) == 1


# --- driver poll, against a scripted page ---


def _scripted(results: list[dict[str, Any]]) -> tuple[Any, Any]:
    drv, page = fake_page_driver([])
    queue = list(results)
    scripted: Any = page  # the fake page's evaluate is replaced wholesale for these tests
    scripted.evaluate = lambda _expr: queue.pop(0) if len(queue) > 1 else queue[0]
    return drv, page


def test_css_tap_waits_for_the_target_to_render() -> None:
    drv, page = _scripted([{"count": 0}, {"count": 0}, _HIT])
    drv.tap({"css": "a"}, timeout=5)
    assert page.mouse.calls == [("click", 5.0, 5.0)]


def test_css_tap_waits_for_a_cover_to_clear() -> None:
    covered = {**_HIT, "ok": False, "cover": "toast", "rect": [0, 0, 10, 10]}
    drv, page = _scripted([covered, _HIT])
    drv.double_tap({"css": "a"}, timeout=5)
    assert page.mouse.calls == [("dblclick", 5.0, 5.0)]


def test_css_tap_fails_at_once_on_two_visible_matches() -> None:
    drv, page = _scripted([{"count": 2}])
    with pytest.raises(base.AmbiguousSelector, match=rf"2 {base.AMBIGUOUS_MATCH_MARKER} css 'a'"):
        drv.tap({"css": "a"}, timeout=30)
    assert page.mouse.calls == []


def test_css_tap_reports_zero_matches_at_the_timeout() -> None:
    drv, page = _scripted([{"count": 0}])
    with pytest.raises(base.ElementNotFound, match=r"0 visible elements matched css '\.x'"):
        drv.tap({"css": ".x"}, timeout=0.1)
    assert page.mouse.calls == []


def test_css_tap_names_the_last_cover_at_the_timeout() -> None:
    covered = {**_HIT, "ok": False, "cover": "div#overlay", "rect": [0, 0, 50, 50]}
    drv, page = _scripted([covered])
    with pytest.raises(base.ElementNotTappable, match="'div#overlay'"):
        drv.long_press({"css": "a"}, 0.0, timeout=0.1)
    assert page.mouse.calls == []


def test_css_tap_surfaces_an_invalid_selector_with_the_browser_reason() -> None:
    drv, _ = _scripted([{"error": "'a[' is not a valid selector."}])
    with pytest.raises(base.SelectorError, match="not a valid selector"):
        drv.tap({"css": "a["}, timeout=5)


# --- capability and preflight ---


def _scenario(steps: list[dict[str, Any]]) -> Scenario:
    return Scenario.model_validate({"name": "s", "steps": steps})


def test_only_the_web_backend_advertises_css_selector() -> None:
    for actuator in backends.IMPLEMENTED:
        advertised = base.Capability.CSS_SELECTOR in backends.capabilities_for(actuator)
        assert advertised == (actuator == "playwright"), actuator


def test_preflight_rejects_css_without_the_capability() -> None:
    sc = _scenario(
        [
            {"tap": {"id": "a"}},
            {"tap": {"css": "a"}},
            {"if": {"condition": {"exists": {"id": "a"}}, "then": [{"doubleTap": {"css": "b"}}]}},
        ]
    )
    reasons = capability_preflight.unsupported(
        sc, {base.Capability.QUERY, base.Capability.ELEMENTS}
    )
    css = [r for r in reasons if "cssSelector" in r]
    assert len(css) == 2
    assert css[0].startswith("step 2:")
    assert (
        capability_preflight.unsupported(
            sc, {base.Capability.QUERY, base.Capability.ELEMENTS, base.Capability.CSS_SELECTOR}
        )
        == []
    )


# --- audit ---


def test_audit_grades_css_fragile_and_counts_each_use() -> None:
    sc = _scenario(
        [
            {"tap": {"id": "a"}},
            {"tap": {"css": "a"}},
            {"longPress": {"sel": {"css": "b"}, "duration": 1}},
        ]
    )
    report = audit.audit_scenario(sc)
    assert report.css == 2
    assert report.fragile == 2
    assert report.grade == "Fragile"
    assert any("css selector" in f.detail for f in report.findings)
    assert "css selectors: 2" in audit.render(report)


def test_audit_reports_no_css_line_without_css() -> None:
    report = audit.audit_scenario(_scenario([{"tap": {"id": "a"}}]))
    assert report.css == 0
    assert "css selectors" not in audit.render(report)


# --- code generation ---


def test_playwright_codegen_emits_an_escaped_visible_locator() -> None:
    step = _step({"tap": {"css": "td[aria-label='15']"}})
    assert pw_codegen._emit_step(step) == [
        "await page.locator('td[aria-label=\\'15\\']').filter({ visible: true }).click();"
    ]


@pytest.mark.parametrize("emit_step", [xc_codegen._emit_step, ua_codegen._emit_step])
@pytest.mark.parametrize(
    "raw",
    [
        {"tap": {"css": "a"}},
        {"doubleTap": {"css": "a"}},
        {"longPress": {"sel": {"css": "a"}, "duration": 1}},
    ],
)
def test_native_codegen_writes_a_web_only_todo_on_css(emit_step: Any, raw: dict[str, Any]) -> None:
    [line] = emit_step(_step(raw))
    assert line == '// TODO: css(selector: "a") — web-only; not generated'


def test_preflight_follows_long_press_blocks_and_interrupts() -> None:
    sc = Scenario.model_validate(
        {
            "name": "s",
            "interrupts": [
                {"condition": {"exists": {"id": "promo"}}, "steps": [{"tap": {"css": "x"}}]}
            ],
            "steps": [
                {"longPress": {"sel": {"css": "a"}, "duration": 1}},
                {"web": {"within": {"id": "wv"}, "steps": [{"tap": {"css": "b"}}]}},
                {"app": {"bundleId": "com.example.other", "steps": [{"tap": {"css": "c"}}]}},
            ],
        }
    )
    caps = {base.Capability.QUERY, base.Capability.ELEMENTS}
    css = [r for r in capability_preflight.unsupported(sc, caps) if "cssSelector" in r]
    assert len(css) == 4
    assert any(r.startswith("step 1:") for r in css)
    assert any("> web" in r for r in css)
    assert any("> app" in r for r in css)
    assert any(r.startswith("interrupts[0]") for r in css)


def test_point_selector_from_a_plain_selector_is_lossless() -> None:
    plain = Selector(id=["a.b", "a_b"], label="L", index=1)
    point = PointSelector.model_validate(plain)
    assert point.as_selector() == plain.as_selector()
    assert Step(tap=point).tap == point


def test_a_point_selector_instance_cannot_smuggle_css_into_a_plain_position() -> None:
    with pytest.raises(ValidationError, match="accepted only where a selector may carry it"):
        Step.model_validate({"setPickerValue": {"sel": PointSelector(css="a"), "value": "x"}})


@pytest.mark.parametrize(
    ("raw", "call"),
    [
        ({"doubleTap": {"css": "a"}}, "dblclick()"),
        ({"longPress": {"sel": {"css": "a"}, "duration": 0.5}}, "click({ delay: 500 })"),
    ],
)
def test_playwright_codegen_emits_the_css_locator_for_every_point_action(
    raw: dict[str, Any], call: str
) -> None:
    assert pw_codegen._emit_step(_step(raw)) == [
        f"await page.locator('a').filter({{ visible: true }}).{call};"
    ]


def test_css_quoted_values_are_data_not_playwright_syntax() -> None:
    _step({"tap": {"css": "[title=':visible'][data-x=\">>\"]"}})


def test_css_tap_defaults_to_a_ten_second_bound(monkeypatch: pytest.MonkeyPatch) -> None:
    bounds: list[float] = []
    real = base.deadline_ticks

    def spy(timeout: float, *args: Any) -> Any:
        bounds.append(timeout)
        return real(timeout, *args)

    monkeypatch.setattr(base, "deadline_ticks", spy)
    drv, _ = _scripted([_HIT])
    drv.tap({"css": "a"})
    assert bounds == [10.0]


def test_css_tap_names_an_off_viewport_center() -> None:
    far = {**_HIT, "frame": [0, 5000, 10, 10], "ok": False, "reason": "offscreen"}
    drv, page = _scripted([far])
    with pytest.raises(base.ElementNotTappable, match=r"center \(5, 5005\) stayed outside"):
        drv.tap({"css": "a"}, timeout=0.1)
    assert page.mouse.calls == []


def test_css_tap_names_pointer_events_none() -> None:
    inert = {**_HIT, "ok": False, "reason": "pointerEvents"}
    drv, _ = _scripted([inert])
    with pytest.raises(base.ElementNotTappable, match="pointer-events: none"):
        drv.tap({"css": "a"}, timeout=0.1)


def test_css_tap_keeps_a_covered_match_that_vanished_on_the_last_poll() -> None:
    covered = {**_HIT, "ok": False, "reason": "covered", "cover": "toast", "rect": [0, 0, 1, 1]}
    drv, _ = _scripted([covered, {"count": 0}])
    with pytest.raises(base.ElementNotTappable, match="'toast'"):
        drv.tap({"css": "a"}, timeout=0.1)


def test_a_point_selector_without_css_still_fits_a_plain_position() -> None:
    assert Exists(sel=PointSelector(id="a")).sel.as_selector() == {"id": "a"}


def test_a_non_mapping_selector_fails_as_a_type_error_not_a_crash() -> None:
    # The allow-list check passes anything but a mapping through, so pydantic reports the bad shape.
    with pytest.raises(ValidationError, match="valid dictionary"):
        _step({"type": {"into": "search", "text": "x"}})


# --- BE-0542: css beyond the point actions ---


@pytest.mark.parametrize(
    "raw",
    [
        {"type": {"into": {"css": "input.date"}, "text": "x"}},
        {"press": {"into": {"css": "input"}, "key": "Enter"}},
        {"delete": {"into": {"css": "input"}, "count": 1}},
        {"clear": {"into": {"css": "input"}}},
        {"select": {"into": {"css": "input"}}},
        {"paste": {"into": {"css": "input"}}},
        {"selectOption": {"sel": {"css": "select.size"}, "option": "m"}},
        {"pinch": {"sel": {"css": "#map"}, "scale": 2}},
        {"rotate": {"sel": {"css": "#map"}, "radians": 1}},
        {"wait": {"for": {"css": "#chart canvas"}, "timeout": 5}},
        {"assert": [{"exists": {"css": "#chart canvas"}}]},
        {"assert": [{"exists": {"sel": {"css": "#chart canvas"}, "negate": True}}]},
        {"assert": [{"value": {"sel": {"css": "input"}, "equals": "x"}}]},
        {"assert": [{"count": {"sel": {"css": "li"}, "equals": 3}}]},
        {"assert": [{"enabled": {"css": "button"}}]},
    ],
)
def test_css_is_accepted_beyond_the_point_actions(raw: dict[str, Any]) -> None:
    _step(raw)


def test_timeout_is_still_a_point_action_field() -> None:
    with pytest.raises(ValidationError):
        _step({"type": {"into": {"css": "input", "timeout": 3}, "text": "x"}})


def test_css_still_stands_alone_in_an_assertion() -> None:
    with pytest.raises(ValidationError, match="stands alone"):
        _step({"assert": [{"exists": {"css": "a", "id": "b"}}]})


def _el(label: str | None = None, *, traits: list[str] | None = None) -> base.Element:
    return base.Element(
        identifier=None,
        label=label,
        traits=traits or [],
        value="v",
        frame=(0, 0, 1, 1),
        nativeZ=None,
    )


def _eval(raw: dict[str, Any], css: dict[str, Any]) -> list[Any]:
    from bajutsu.common import assertions
    from bajutsu.common.assertions import EvalContext
    from bajutsu.common.scenario import Assertion

    return assertions.evaluate([], [Assertion.model_validate(raw)], ctx=EvalContext(css=css))


def test_exists_reads_the_page_matches_not_the_snapshot() -> None:
    (r,) = _eval({"exists": {"css": "canvas"}}, {"canvas": [_el()]})
    assert r.ok
    (r,) = _eval({"exists": {"css": "canvas"}}, {"canvas": []})
    assert not r.ok


def test_negated_exists_passes_on_no_match_and_fails_on_a_bad_selector() -> None:
    raw = {"exists": {"sel": {"css": "canvas"}, "negate": True}}
    (r,) = _eval(raw, {"canvas": []})
    assert r.ok
    (r,) = _eval(raw, {"canvas": base.SelectorError("invalid css selector 'canvas'")})
    assert not r.ok
    assert "invalid css selector" in r.reason


def test_count_reads_any_number_of_matches() -> None:
    (r,) = _eval({"count": {"sel": {"css": "li"}, "equals": 2}}, {"li": [_el(), _el()]})
    assert r.ok


def test_single_element_assertion_needs_exactly_one_match() -> None:
    raw = {"value": {"sel": {"css": "input"}, "equals": "v"}}
    (r,) = _eval(raw, {"input": [_el()]})
    assert r.ok
    (r,) = _eval(raw, {"input": [_el(), _el()]})
    assert not r.ok
    assert "css 'input'" in r.reason
    (r,) = _eval(raw, {"input": []})
    assert not r.ok


def test_state_assertion_reads_the_matched_traits() -> None:
    raw = {"disabled": {"css": "button"}}
    (r,) = _eval(raw, {"button": [_el(traits=[base.Trait.NOT_ENABLED])]})
    assert r.ok


def test_a_css_selector_the_runner_never_read_is_a_programming_error() -> None:
    with pytest.raises(RuntimeError, match="without a page read"):
        _eval({"exists": {"css": "canvas"}}, {})


def test_runner_collects_each_distinct_css_string_once() -> None:
    from bajutsu.common.orchestrator.loop._shared import css_strings
    from bajutsu.common.scenario import Assertion

    block = [
        Assertion.model_validate(a)
        for a in (
            {"exists": {"css": "a"}},
            {"count": {"sel": {"css": "a"}, "equals": 1}},
            {"exists": {"id": "plain"}},
            {"enabled": {"css": "b"}},
        )
    ]
    assert css_strings(block) == ["a", "b"]


def test_fake_driver_serves_seeded_css_matches() -> None:
    from bajutsu.common.drivers.fake import FakeDriver

    d = FakeDriver([])
    d.css_matches["x"] = [_el()]
    d.invalid_css.add("::bad")
    ok, bad, none = d.query_css(["x", "::bad", "y"])
    assert ok == [_el()]
    assert isinstance(bad, base.SelectorError)
    assert none == []


@pytest.mark.parametrize(
    "raw",
    [
        {"type": {"into": {"css": "input"}, "text": "x"}},
        {"assert": [{"exists": {"css": "canvas"}}]},
        {"wait": {"for": {"css": "canvas"}, "timeout": 3}},
    ],
)
def test_preflight_refuses_css_off_web_in_every_position(raw: dict[str, Any]) -> None:
    sc = Scenario.model_validate({"name": "n", "steps": [raw]})
    assert capability_preflight._css_selector_locations(sc)


def test_preflight_reaches_expect_and_interrupt_conditions() -> None:
    sc = Scenario.model_validate(
        {
            "name": "n",
            "steps": [{"tap": {"id": "a"}}],
            "expect": [{"exists": {"css": "canvas"}}],
            "interrupts": [{"condition": {"exists": {"css": ".cookie"}}, "steps": []}],
        }
    )
    assert capability_preflight._css_selector_locations(sc) == ["expect", "interrupts[0] condition"]


@pytest.mark.parametrize("emit", [xc_codegen, ua_codegen])
@pytest.mark.parametrize(
    ("raw", "css"),
    [
        pytest.param({"type": {"into": {"css": "input"}, "text": "x"}}, "input", id="type-into"),
        pytest.param({"assert": [{"exists": {"css": "canvas"}}]}, "canvas", id="assert-exists"),
    ],
)
def test_native_codegen_writes_a_todo_for_css_in_any_position(
    raw: dict[str, Any], css: str, emit: Any
) -> None:
    [line] = emit._emit_step(_step(raw))
    assert line == f'// TODO: css(selector: "{css}") — web-only; not generated'


# --- BE-0542: coverage of the routing seams ---


def test_parse_css_matches_maps_records_errors_and_junk() -> None:
    from bajutsu.common.drivers.dom import parse_css_matches

    rec = {"identifier": "x", "role": "button", "label": "L", "value": None, "frame": [1, 2, 3, 4]}
    ok, bad, junk = parse_css_matches(
        [{"elements": [rec]}, {"error": "SyntaxError: nope"}, "garbage"], ["a", "b", "c"]
    )
    assert isinstance(ok, list) and ok[0]["identifier"] == "x"
    assert isinstance(bad, base.SelectorError) and "invalid css selector 'b'" in str(bad)
    assert isinstance(junk, base.SelectorError)
    assert "web browser fault: css read for 'c' returned str" in str(junk)


def test_with_attributes_also_reads_the_blocks_css_matches() -> None:
    from bajutsu.common.assertions import EvalContext
    from bajutsu.common.drivers.fake import FakeDriver
    from bajutsu.common.orchestrator.loop._shared import _css_for, _with_attributes
    from bajutsu.common.scenario import Assertion

    d = FakeDriver([])
    d.css_matches["canvas"] = [_el()]
    block = [Assertion.model_validate({"exists": {"css": "canvas"}})]
    ctx = _with_attributes(EvalContext(), d, block)
    assert ctx.css == {"canvas": [_el()]}
    plain = [Assertion.model_validate({"exists": {"id": "a"}})]
    assert _css_for(d, plain) is None
    assert _with_attributes(EvalContext(), d, plain).css is None


def test_wait_for_css_reads_the_page_and_raises_on_an_invalid_string() -> None:
    from bajutsu.common.drivers.fake import FakeDriver
    from bajutsu.common.orchestrator.waits._functions import _css_exists

    d = FakeDriver([])
    d.css_matches["a"] = [_el()]
    d.invalid_css.add("::bad")
    assert _css_exists(d, {"css": "a"})
    assert not _css_exists(d, {"css": "missing"})
    with pytest.raises(base.SelectorError, match="invalid css selector"):
        _css_exists(d, {"css": "::bad"})


def test_a_css_text_target_skips_the_snapshot_scroll_recovery() -> None:
    rec: Any = _Recorder(fail=base.ElementNotTappable("covered"))
    with pytest.raises(base.ElementNotTappable, match=r"^covered$"):
        gestures._do_type(
            ActionContext(
                rec,
                _step({"type": {"into": {"css": "input"}, "text": "x"}}),
                relaunch=None,
                control=None,
                bindings=None,
            )
        )
    assert len(rec.calls) == 1


def test_count_with_an_invalid_css_string_fails_with_the_reason() -> None:
    (r,) = _eval(
        {"count": {"sel": {"css": "li"}, "equals": 1}}, {"li": base.SelectorError("invalid css")}
    )
    assert not r.ok and r.reason == "invalid css"


def test_a_native_backend_refuses_query_css() -> None:
    from bajutsu.common.drivers.webview import web_context_driver
    from bajutsu.common.drivers.xcuitest_live import xcuitest_live_driver

    for cls in (
        xcuitest_live_driver.XcuitestLiveDriver,
        web_context_driver.WebContextDriver,
    ):
        with pytest.raises(base.UnsupportedAction):
            cls.query_css(object.__new__(cls), ["a"])  # the refusal reads no state


def test_playwright_query_css_with_nothing_to_read_asks_the_page_nothing() -> None:
    drv, page = _scripted([_HIT])
    assert drv.query_css([]) == []
    scripted: Any = page
    scripted.evaluate = lambda _expr: "not a list"
    with pytest.raises(Exception, match="css read returned str"):
        drv.query_css(["a"])


def test_a_css_gesture_anchor_comes_from_the_polled_target() -> None:
    drv, _ = _scripted([_HIT])
    (_cx, _cy, r), el = drv._gesture_anchor({"css": "a"})
    assert el["frame"] == (0, 0, 10, 10) and r > 0


def test_select_option_resolves_a_css_select_through_the_poll() -> None:
    drv, page = _scripted([_HIT])
    queue: list[Any] = [_HIT, "ok"]
    scripted: Any = page
    scripted.evaluate = lambda _expr: queue.pop(0)
    drv.select_option({"css": "select.size"}, "m")


def test_a_css_text_target_that_taps_cleanly_types_once() -> None:
    class _Typing(_Recorder):
        def type_text(self, text: str) -> None:
            self.calls.append(("type", {"id": text}, None))

    rec: Any = _Typing()
    gestures._do_type(
        ActionContext(
            rec,
            _step({"type": {"into": {"css": "input"}, "text": "x"}}),
            relaunch=None,
            control=None,
            bindings=None,
        )
    )
    assert [c[0] for c in rec.calls] == ["tap", "type"]


def _render_native(gen_name: str, sc: Scenario) -> str:
    if gen_name == "xcuitest":
        return xc_codegen.to_xcuitest([sc], "T")
    return ua_codegen.to_uiautomator([sc], "T", "com.example")


@pytest.mark.parametrize("gen_name", ["xcuitest", "uiautomator"])
def test_native_codegen_writes_a_todo_for_css_in_a_scenario_level_expect(gen_name: str) -> None:
    sc = Scenario.model_validate(
        {
            "name": "n",
            "steps": [{"tap": {"id": "a"}}],
            "expect": [{"count": {"sel": {"css": ".row"}, "equals": 0}}],
        }
    )
    out = _render_native(gen_name, sc)
    assert '// TODO: css(selector: ".row") — web-only; not generated' in out


def test_an_interrupt_condition_with_an_invalid_css_string_fails_the_run() -> None:
    from _fakes.elements import el

    from bajutsu.common.drivers.fake import FakeDriver
    from bajutsu.common.orchestrator import run_scenario

    d = FakeDriver([el("a", "A")])
    d.invalid_css.add("div[")
    sc = Scenario.model_validate(
        {
            "name": "n",
            "interrupts": [{"condition": {"exists": {"css": "div["}}, "steps": []}],
            "steps": [{"tap": {"id": "a"}}],
        }
    )
    result = run_scenario(d, sc, interrupts=list(sc.interrupts))  # type: ignore[arg-type]
    assert result.ok is False
    assert result.failure is not None
    assert "invalid css selector" in result.failure


# --- a `css` key in free-form data is not a selector ---


_THEME_BODY = {"request": {"path": "/api/theme", "body": {"css": "dark"}}}


def test_preflight_ignores_a_css_key_inside_a_request_matcher_body() -> None:
    sc = Scenario.model_validate(
        {"name": "n", "steps": [{"assert": [_THEME_BODY]}], "expect": [_THEME_BODY]}
    )
    assert capability_preflight._css_selector_locations(sc) == []


def test_native_codegen_ignores_a_css_key_inside_a_request_matcher_body() -> None:
    from bajutsu.codegen.common import css_todo

    assert css_todo(_step({"assert": [_THEME_BODY]}), str) is None
    assert (
        css_todo(
            Scenario.model_validate({"name": "n", "steps": [], "expect": [_THEME_BODY]}).expect[0],
            str,
        )
        is None
    )


def test_native_codegen_writes_a_todo_for_a_css_selector_inside_an_extract() -> None:
    from bajutsu.codegen.common import css_todo

    extract = {"n": {"sel": {"css": "#total"}, "prop": "label"}}
    todo = css_todo(_step({"tap": {"id": "a"}, "extract": extract}), str)
    assert todo is not None and "web-only" in todo


def test_preflight_sees_a_css_selector_inside_a_step_extract() -> None:
    sc = Scenario.model_validate(
        {
            "name": "n",
            "steps": [
                {
                    "tap": {"id": "a"},
                    "extract": {"n": {"sel": {"css": "#total"}, "prop": "label"}},
                }
            ],
        }
    )
    assert capability_preflight._css_selector_locations(sc) != []
