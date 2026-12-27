"""`css` in the seven places with a rule of their own (BE-0542), driven through `run_scenario`."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pytest
from conftest import el

from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.orchestrator import run_scenario
from bajutsu.common.scenario import Scenario


def _run(driver: FakeDriver, steps: list[dict[str, Any]], **extra: Any) -> Any:
    sc = Scenario.model_validate({"name": "n", "steps": steps, **extra})
    return run_scenario(driver, sc)


def _driver(*seeded: tuple[str, list[base.Element]]) -> FakeDriver:
    d = FakeDriver([el("anchor", "A", frame=(0.0, 0.0, 300.0, 800.0))])
    for css, matches in seeded:
        d.css_matches[css] = matches
    return d


def _frame(x: float, y: float, w: float = 100.0, h: float = 40.0) -> base.Element:
    return el(None, None, frame=(x, y, w, h))


# --- swipe / drag ---


@pytest.mark.parametrize(
    ("step", "gesture"),
    [
        ({"swipe": {"on": {"css": "#map"}, "direction": "up"}}, "scroll"),
        ({"drag": {"on": {"css": "#map"}, "direction": "right"}}, "swipe"),
    ],
)
def test_directional_gestures_take_their_endpoints_from_the_css_match(
    step: dict[str, Any], gesture: str
) -> None:
    d = _driver(("#map", [_frame(100, 200, 80, 80)]))
    assert _run(d, [step]).ok
    arg: Any = next(a for kind, a in d.actions if kind == gesture)
    frm = arg[0]
    assert frm[0] == 140.0  # the match's horizontal center, not the whole screen's


@pytest.mark.parametrize("matches", [[], [_frame(0, 0), _frame(0, 100)]])
def test_a_directional_gesture_needs_exactly_one_css_match(matches: list[base.Element]) -> None:
    d = _driver(("#map", matches))
    result = _run(d, [{"drag": {"on": {"css": "#map"}, "direction": "down"}}])
    assert not result.ok
    assert "css '#map'" in (result.failure or "")
    assert not any(kind == "swipe" for kind, _ in d.actions)


# --- wait until gone ---


def test_wait_until_gone_passes_once_nothing_matches_the_css() -> None:
    d = _driver(("#spinner", []))
    assert _run(d, [{"wait": {"until": {"gone": {"css": "#spinner"}}, "timeout": 1}}]).ok


def test_wait_until_gone_times_out_while_the_css_still_matches() -> None:
    d = _driver(("#spinner", [_frame(0, 0)]))
    result = _run(d, [{"wait": {"until": {"gone": {"css": "#spinner"}}, "timeout": 0.2}}])
    assert not result.ok


# --- forEach ---


def test_for_each_visits_every_css_match_by_identifier() -> None:
    d = _driver(("li.row", [el("row.1", "a"), el("row.2", "b")]))
    d.screen = [*d.screen, el("row.1", "a"), el("row.2", "b")]
    steps = [
        {"forEach": {"sel": {"css": "li.row"}, "as": "r", "steps": [{"tap": {"id": "${vars.r}"}}]}}
    ]
    assert _run(d, steps).ok
    taps: list[Any] = [a for kind, a in d.actions if kind == "tap"]
    assert [t["id"] for t in taps] == ["row.1", "row.2"]


def test_for_each_with_no_css_match_runs_no_iteration() -> None:
    d = _driver(("li.row", []))
    steps = [{"forEach": {"sel": {"css": "li.row"}, "as": "r", "steps": [{"tap": {"id": "x"}}]}}]
    assert _run(d, steps).ok
    assert not any(kind == "tap" for kind, _ in d.actions)


def test_for_each_fails_on_a_css_match_without_an_identifier() -> None:
    d = _driver(("li.row", [_frame(0, 0)]))
    steps = [{"forEach": {"sel": {"css": "li.row"}, "as": "r", "steps": [{"tap": {"id": "x"}}]}}]
    result = _run(d, steps)
    assert not result.ok
    assert "no identifier" in (result.failure or "")


# --- extract ---


def test_extract_reads_the_property_of_the_one_css_match() -> None:
    d = _driver(("#total", [el(None, "42", frame=(0, 0, 5, 5))]))
    steps: list[dict[str, Any]] = [
        {"tap": {"id": "anchor"}, "extract": {"n": {"sel": {"css": "#total"}, "prop": "label"}}},
        {"assert": [{"exists": {"id": "anchor"}}]},
    ]
    assert _run(d, steps).ok


def test_extract_fails_when_the_css_matches_twice() -> None:
    d = _driver(("#total", [_frame(0, 0), _frame(0, 50)]))
    steps: list[dict[str, Any]] = [
        {"tap": {"id": "anchor"}, "extract": {"n": {"sel": {"css": "#total"}, "prop": "label"}}}
    ]
    result = _run(d, steps)
    assert not result.ok
    assert "css '#total'" in (result.failure or "")


# --- scroll ---


def test_scroll_to_a_css_target_stops_once_it_is_on_screen() -> None:
    d = _driver(("#end", [el(None, None, frame=(10, 10, 20, 20))]))
    assert _run(d, [{"scroll": {"to": {"css": "#end"}, "direction": "down"}}]).ok
    assert not any(kind == "scroll" for kind, _ in d.actions)


def test_scroll_to_two_css_matches_fails_instead_of_picking_one() -> None:
    d = _driver(("#end", [_frame(10, 10), _frame(10, 100)]))
    result = _run(d, [{"scroll": {"to": {"css": "#end"}, "direction": "down"}}])
    assert not result.ok


# --- attribute ---


def test_attribute_reads_the_one_css_match() -> None:
    target = el(None, None, frame=(0, 0, 5, 5))
    d = _driver(("#chart", [target]))
    d.attributes[id(target)] = {"aria-busy": "false"}
    steps = [
        {
            "assert": [
                {"attribute": {"sel": {"css": "#chart"}, "name": "aria-busy", "equals": "false"}}
            ]
        }
    ]
    assert _run(d, steps).ok


def test_attribute_fails_on_an_ambiguous_css() -> None:
    d = _driver(("#chart", [_frame(0, 0), _frame(0, 50)]))
    steps = [{"assert": [{"attribute": {"sel": {"css": "#chart"}, "name": "x", "equals": "y"}}]}]
    assert not _run(d, steps).ok


# --- visual mask ---


def test_a_css_mask_with_two_matches_fails_the_assertion() -> None:
    from bajutsu.common.assertions.visual._functions import _resolve_mask
    from bajutsu.common.scenario import ElementSelector

    sel = ElementSelector.model_validate({"css": ".ad"})
    css = {".ad": [_frame(0, 0), _frame(0, 50)]}
    found, err = _resolve_mask([], sel, css)
    assert found is None and "css '.ad'" in err


def test_a_css_mask_with_no_match_hides_nothing() -> None:
    from bajutsu.common.assertions.visual._functions import _resolve_mask
    from bajutsu.common.scenario import ElementSelector

    sel = ElementSelector.model_validate({"css": ".ad"})
    assert _resolve_mask([], sel, {".ad": []}) == (None, "")


def test_a_css_mask_with_a_bad_string_fails_the_assertion() -> None:
    from bajutsu.common.assertions.visual._functions import _resolve_mask
    from bajutsu.common.scenario import ElementSelector

    sel = ElementSelector.model_validate({"css": "["})
    found, err = _resolve_mask([], sel, {"[": base.SelectorError("invalid css selector '['")})
    assert found is None and "invalid css" in err


def test_the_runner_collects_a_visual_masks_css_string() -> None:
    from bajutsu.common.orchestrator.loop._shared import css_strings
    from bajutsu.common.scenario import Assertion

    a = Assertion.model_validate(
        {"visual": {"baseline": "home", "exclude": [{"selector": {"css": ".ad"}}]}}
    )
    assert css_strings([a]) == [".ad"]


# --- clear ---


class _CssTextFake(FakeDriver):
    """A fake whose text actuation does not touch the snapshot, as the web driver's css path does."""

    def tap(self, sel: base.Selector, *, timeout: float | None = None) -> None:
        self.actions.append(("tap", sel))

    def select_all(self, sel: base.Selector) -> None:
        self.actions.append(("select_all", sel))


def test_clear_confirms_a_css_field_through_the_page_not_the_snapshot() -> None:
    # `clear` of a non-empty field selects all, then re-reads the value to finish with a counted
    # backspace run; that re-read must resolve `css` like the first one.
    field = el(None, None, value="abc", frame=(0, 0, 50, 20))
    d = _CssTextFake([el("anchor", "A", frame=(0.0, 0.0, 300.0, 800.0))])
    d.css_matches["input.date"] = [field]
    assert _run(d, [{"clear": {"into": {"css": "input.date"}}}]).ok
    assert [kind for kind, _ in d.actions if kind == "select_all"] == ["select_all"]


# --- audit ---


def test_audit_counts_a_css_extract_in_setup_and_a_repeat_across_sections() -> None:
    from bajutsu.analysis.audit import audit_scenario

    sc = Scenario.model_validate(
        {
            "name": "n",
            "setup": [
                {"tap": {"id": "x"}, "extract": {"v": {"sel": {"css": ".p"}, "prop": "label"}}}
            ],
            "steps": [{"tap": {"css": ".p"}}],
        }
    )
    report = audit_scenario(sc)
    assert report.css == 2
    wheres = [f.where for f in report.findings if f.kind == "css-selector"]
    assert any(w.startswith("setup") for w in wheres)


def test_audit_reports_each_css_occurrence_once_inside_steps() -> None:
    # `clear` is a position the graded walk skips, `tap` one it reads: a same-string pair must not
    # let the tap hide the clear, nor report the tap twice.
    from bajutsu.analysis.audit import audit_scenario

    sc = Scenario.model_validate(
        {
            "name": "n",
            "steps": [{"clear": {"into": {"css": ".p"}}}, {"tap": {"css": ".p"}}],
        }
    )
    report = audit_scenario(sc)
    assert report.css == 2
    assert sorted(f.where for f in report.findings if f.kind == "css-selector") == [
        "steps.clear.into",
        "steps.tap",
    ]


def test_extract_binds_the_settled_css_read_not_a_later_one() -> None:
    from bajutsu.common.orchestrator.evidence_rules import _run_extract
    from bajutsu.common.scenario import Extract

    ext = {"n": Extract.model_validate({"sel": {"css": "#total"}, "prop": "label"})}
    d = _driver(("#total", [el(None, "later", frame=(0, 0, 5, 5))]))
    settled = el(None, "settled", frame=(0, 0, 5, 5))
    bindings: dict[str, str] = {}
    ok, _ = _run_extract([], ext, bindings, d, {"#total": [settled]})
    assert ok and bindings == {"vars.n": "settled"}
    ok, msg = _run_extract([], ext, {}, d, {"#total": base.SelectorError("invalid css selector")})
    assert not ok and "invalid css" in msg


class _TickClock:
    def __init__(self) -> None:
        self.t = 0.0

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += max(seconds, 0.05)


class _CountingCss(FakeDriver):
    """A fake whose css read changes on every call until `settle_after` calls have passed."""

    settle_after = 10**9
    calls = 0

    def query_css(self, css: Sequence[str]) -> list[list[base.Element] | base.SelectorError]:
        self.calls += 1
        label = f"v{min(self.calls, self.settle_after)}"
        return [[el(None, label, frame=(0, 0, 5, 5))] for _ in css]


@pytest.mark.parametrize(("settle_after", "want"), [(3, "v3"), (10**9, None)])
def test_the_extract_settle_hands_back_the_css_read_it_settled_on(
    monkeypatch: pytest.MonkeyPatch, settle_after: int, want: str | None
) -> None:
    from bajutsu.common.orchestrator.loop import _functions
    from bajutsu.common.scenario import Extract

    monkeypatch.setattr(_functions, "_timeout_floor", lambda: 1.0)
    d = _CountingCss([el("anchor", "A", frame=(0.0, 0.0, 300.0, 800.0))])
    d.settle_after = settle_after
    ext = {"n": Extract.model_validate({"sel": {"css": "#t"}, "prop": "label"})}
    reads: dict[str, Any] = {}
    _functions._settle_extract_read(d, ext, _TickClock(), css_into=reads)
    (got,) = reads["#t"]
    # settled: the agreeing read; never settled: the latest read at the deadline
    assert got["label"] == (want or f"v{d.calls}")


@pytest.mark.parametrize("settle_after", [3, 10**9])
def test_the_extract_settle_reads_without_an_out_parameter(
    monkeypatch: pytest.MonkeyPatch, settle_after: int
) -> None:
    from bajutsu.common.orchestrator.loop import _functions
    from bajutsu.common.scenario import Extract

    monkeypatch.setattr(_functions, "_timeout_floor", lambda: 1.0)
    d = _CountingCss([el("anchor", "A", frame=(0.0, 0.0, 300.0, 800.0))])
    d.settle_after = settle_after
    ext = {"n": Extract.model_validate({"sel": {"css": "#t"}, "prop": "label"})}
    assert _functions._settle_extract_read(d, ext, _TickClock())


class _MovingCss(FakeDriver):
    """A page whose value moves on after the settle poll has read it."""

    reads = 0

    def query_css(self, css: Sequence[str]) -> list[list[base.Element] | base.SelectorError]:
        self.reads += 1
        label = "settled" if self.reads == 1 else "later"
        return [[el(None, label, frame=(0, 0, 5, 5))] for _ in css]


def test_a_run_binds_the_css_value_the_settle_read() -> None:
    d = _MovingCss([el("anchor", "A", frame=(0.0, 0.0, 300.0, 800.0))])
    extract = {"n": {"sel": {"css": "#total"}, "prop": "label"}}
    steps: list[dict[str, Any]] = [
        {"tap": {"id": "anchor"}, "extract": extract},
        {"type": {"text": "${vars.n}"}},
    ]
    assert _run(d, steps).ok
    assert ("type", "settled") in d.actions
    assert d.reads == 1
