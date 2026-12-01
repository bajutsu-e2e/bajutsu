"""The web-only `css` point-action selector, in the fast suite (BE-0525).

The schema's allow-list and exclusivity, the matcher's refusal, the runner's routing, the preflight
gate, the audit grade, and the generated locators are pure, so they are pinned here. The driver's
poll is pinned against a scripted page; `test_css_selector_web.py` runs it in real Chromium.
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError
from test_playwright import _driver

from bajutsu.analysis import audit
from bajutsu.codegen import playwright as pw_codegen
from bajutsu.codegen import uiautomator as ua_codegen
from bajutsu.codegen import xcuitest as xc_codegen
from bajutsu.codegen.common import CodegenError
from bajutsu.common import backends
from bajutsu.common.capability import capability_preflight
from bajutsu.common.drivers import base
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
        ({"type": {"into": {"css": "input"}, "text": "x"}}, "into"),
        ({"scroll": {"to": {"css": "a"}}}, "to"),
        ({"wait": {"for": {"css": "a"}}}, "for"),
        ({"assert": [{"exists": {"css": "a"}}]}, "exists"),
        ({"tap": {"id": "list", "within": {"css": "a"}}}, "within"),
    ],
)
def test_css_is_refused_everywhere_else_at_load(raw: dict[str, Any], where: str) -> None:
    with pytest.raises(
        ValidationError, match="accepted only in a tap / doubleTap / longPress"
    ) as e:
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
    assert issubclass(base.CssSelectorUnsupported, base.SelectorError)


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
    gestures._do_tap(rec, _step({"tap": {"css": "a", "timeout": 4}}), None, None, None)
    gestures._do_double_tap(rec, _step({"doubleTap": {"css": "b"}}), None, None, None)
    gestures._do_long_press(
        rec,
        _step({"longPress": {"sel": {"css": "c", "timeout": 2}, "duration": 1}}),
        None,
        None,
        None,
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
        gestures._do_tap(rec, _step({"tap": {"css": "a"}}), None, None, None)
    assert len(rec.calls) == 1


# --- driver poll, against a scripted page ---


def _scripted(results: list[dict[str, Any]]) -> tuple[Any, Any]:
    drv, page = _driver([])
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
def test_native_codegen_raises_on_css(emit_step: Any, raw: dict[str, Any]) -> None:
    with pytest.raises(CodegenError, match="css selector"):
        emit_step(_step(raw))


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
    with pytest.raises(ValidationError, match="accepted only in a tap"):
        Exists(sel=PointSelector(css="a"))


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
