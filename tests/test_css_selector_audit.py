"""The `css-selector` audit finding and its wider walk (BE-0542).

The graded walk covers `steps`, `setup`, `cleanup`, interrupt recovery steps and `expect`; a css
selector can also sit in `web` / `app` blocks, an interrupt condition, and the remaining actions.
Those feed only the `css-selector` finding and the count, never the grade, the stability score, or
the coverage map.
"""

from __future__ import annotations

from typing import Any

import pytest

from bajutsu.analysis import audit
from bajutsu.common.scenario import Scenario

_CSS = {"css": ".x"}
_ID = {"id": "a.b"}


def _scenario(**fields: Any) -> Scenario:
    return Scenario.model_validate({"name": "s", "steps": [], **fields})


def test_a_css_selector_has_its_own_finding_kind() -> None:
    report = audit.audit_scenario(_scenario(steps=[{"tap": _CSS}]))
    assert [f.kind for f in report.findings] == ["css-selector"]
    assert report.css == 1
    assert report.fragile == 1


@pytest.mark.parametrize(
    "fields",
    [
        {"setup": [{"tap": _CSS}]},
        {"cleanup": [{"on": "always", "steps": [{"tap": _CSS}]}]},
        {"interrupts": [{"condition": {"exists": _CSS}, "steps": []}]},
        {"interrupts": [{"condition": {"exists": _ID}, "steps": [{"tap": _CSS}]}]},
        {"steps": [{"press": {"into": _CSS, "key": "Enter"}}]},
        {"steps": [{"delete": {"into": _CSS, "count": 1}}]},
        {"steps": [{"paste": {"into": _CSS}}]},
        {"steps": [{"select": {"into": _CSS}}]},
        {"steps": [{"selectOption": {"sel": _CSS, "option": "m"}}]},
        {"steps": [{"web": {"within": _ID, "steps": [{"tap": _CSS}]}}]},
        {
            "steps": [
                {
                    "if": {
                        "condition": {"exists": _ID},
                        "then": [{"press": {"into": _CSS, "key": "Tab"}}],
                    }
                }
            ]
        },
    ],
)
def test_css_in_the_wider_locations_is_found_and_counted_once(fields: dict[str, Any]) -> None:
    report = audit.audit_scenario(_scenario(**fields))
    assert report.css == 1
    assert [f.kind for f in report.findings if f.kind == "css-selector"] == ["css-selector"]
    assert "css selectors: 1" in audit.render(report)


def test_a_css_selector_reached_by_both_walks_counts_once() -> None:
    report = audit.audit_scenario(
        _scenario(steps=[{"tap": _CSS}], setup=[{"tap": _CSS}], expect=[{"exists": _CSS}])
    )
    assert report.css == 3
    assert sum(f.kind == "css-selector" for f in report.findings) == 3


def test_the_wider_walk_grades_setup_cleanup_and_interrupt_selectors() -> None:
    steps: list[dict[str, Any]] = [{"tap": _ID}]
    plain = audit.audit_scenario(_scenario(steps=steps))
    wide = audit.audit_scenario(
        _scenario(
            steps=steps,
            setup=[{"tap": _ID}],
            cleanup=[{"on": "always", "steps": [{"tap": _ID}]}],
            interrupts=[{"condition": {"exists": _ID}, "steps": [{"tap": _ID}]}],
        )
    )
    assert (wide.selectors, wide.stable, wide.moderate, wide.fragile) == (4, 4, 0, 0)
    assert (wide.stability, wide.grade, wide.css, wide.findings) == (
        plain.stability,
        plain.grade,
        0,
        [],
    )


def test_a_setup_css_selector_is_graded_fragile() -> None:
    report = audit.audit_scenario(_scenario(steps=[{"tap": _ID}], setup=[{"tap": _CSS}]))
    # The css selector in `setup` is graded like one in `steps`: a fragile tier, plus its css finding.
    assert (report.selectors, report.stable, report.fragile) == (2, 1, 1)
    assert report.css == 1
    assert report.grade == "Fragile"
