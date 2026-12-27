"""Every `-noax` step that acts on a catalog row resolves to one element on either iOS toolkit."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from bajutsu.common import _yaml
from bajutsu.common.drivers import base

_SUITE = Path(__file__).parents[1] / "demos" / "showcase" / "ios" / "scenarios-noax"
# Where each acting step keeps its selector; `None` means the step body is the selector itself. The
# slots `_SELECTOR_SLOT` in `bajutsu/common/scenario/edit.py` names, plus the ones it omits: a new
# selector-bearing action belongs in both.
_ACTING = {
    "tap": None,
    "doubleTap": None,
    "longPress": "sel",
    "pinch": "sel",
    "rotate": "sel",
    "selectOption": "sel",
    "setPickerValue": "sel",
    "swipe": "on",
    "drag": "on",
    "scroll": "to",
    "type": "into",
    "press": "into",
    "select": "into",
    "clear": "into",
    "delete": "into",
    "paste": "into",
    "chooseFiles": "into",
}
# A numbered row, or one a data-driven scenario names through a `${...}` token.
_ROW_LABEL = r"Horse (?:\d+|\$\{[^}]+\})"


def _row_selectors(node: object) -> list[base.Selector]:
    # Walks every mapping, so steps nested in `setup`, `group`, `if` and the like are seen too.
    found: list[base.Selector] = []
    if isinstance(node, dict):
        for action, key in _ACTING.items():
            body = node.get(action)
            if not isinstance(body, dict):
                continue
            sel: Any = body if key is None else body.get(key)
            if sel and re.fullmatch(_ROW_LABEL, sel.get("label", "")):
                found.append(sel)
    children = node.values() if isinstance(node, dict) else node if isinstance(node, list) else []
    for child in children:
        found += _row_selectors(child)
    return found


def _row(title: str, trait: str) -> base.Element:
    return {
        "identifier": None,
        "label": title,
        "traits": [trait],
        "value": None,
        # A device insets the text in its row, so the pair stays distinct whatever the
        # duplicate-collapse key holds.
        "frame": (8.0, 8.0, 84.0, 28.0) if trait == "staticText" else (0.0, 0.0, 100.0, 44.0),
        "nativeZ": None,
    }


@pytest.mark.parametrize(
    "traits",
    [("button", "staticText"), ("cell", "staticText"), ("staticText",)],
    ids=["swiftui-row-button-and-text", "uikit-cell-and-text", "uikit-text-only"],
)
def test_the_noax_suite_acts_on_one_catalog_row_on_either_toolkit(traits: tuple[str, ...]) -> None:
    rows = {
        path.name: _row_selectors(_yaml.safe_load(path.read_text(encoding="utf-8")))
        for path in sorted(_SUITE.glob("*.yaml"))
    }
    # Guards against a vacuous pass if the walk above stops finding the taps.
    assert rows["firstlook.yaml"] and rows["navigation.yaml"]
    for name, selectors in rows.items():
        for sel in selectors:
            tree = [_row(sel["label"], trait) for trait in traits]
            assert base.resolve_unique(tree, sel) == tree[0], name


def test_the_walk_sees_nested_and_templated_row_actions() -> None:
    scenario = _yaml.safe_load("""
    - setup:
        - group: { name: g, steps: [ { tap: { label: "Horse ${row.n}" } } ] }
      steps:
        - if: { then: [ { drag: { on: { label: "Horse 1" }, direction: up } } ] }
    """)
    assert [sel["label"] for sel in _row_selectors(scenario)] == ["Horse ${row.n}", "Horse 1"]


def test_the_recorded_scenario_taps_the_segment_button_not_its_text() -> None:
    text = (_SUITE / "generated.yaml").read_text(encoding="utf-8")
    steps = [step for scenario in _yaml.safe_load(text) for step in scenario["steps"]]
    (sel,) = [s["tap"] for s in steps if s.get("tap", {}).get("label") == "Two"]
    tree = [_row("Two", "button"), _row("Two", "staticText")]
    assert base.resolve_unique(tree, sel) == tree[0]
