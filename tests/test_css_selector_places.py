"""`css` in the seven places with a rule of their own (BE-0542), driven through `run_scenario`."""

from __future__ import annotations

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
