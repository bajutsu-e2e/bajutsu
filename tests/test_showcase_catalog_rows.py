"""Every `-noax` step that acts on a catalog row resolves to one element on either iOS toolkit."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from bajutsu.common.drivers import base

_SUITE = Path(__file__).parents[1] / "demos" / "showcase" / "ios" / "scenarios-noax"
# Where each acting step keeps its selector; `None` means the step body is the selector itself.
_ACTING = {
    "tap": None,
    "doubleTap": None,
    "longPress": "sel",
    "pinch": "sel",
    "rotate": "sel",
    "swipe": "on",
    "scroll": "to",
    "type": "into",
}


def _row_selectors(path: Path) -> list[base.Selector]:
    found = []
    for scenario in yaml.safe_load(path.read_text(encoding="utf-8")):
        for step in scenario["steps"]:
            for action, key in _ACTING.items():
                if action not in step:
                    continue
                body = step[action]
                sel = body if key is None else body.get(key)
                if sel and re.fullmatch(r"Horse \d+", sel.get("label", "")):
                    found.append(sel)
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
    rows = {path.name: _row_selectors(path) for path in sorted(_SUITE.glob("*.yaml"))}
    # Guards against a vacuous pass if the walk above stops finding the taps.
    assert rows["firstlook.yaml"] and rows["navigation.yaml"]
    for name, selectors in rows.items():
        for sel in selectors:
            tree = [_row(sel["label"], trait) for trait in traits]
            assert base.resolve_unique(tree, sel) == tree[0], name


def test_the_recorded_scenario_taps_the_segment_button_not_its_text() -> None:
    text = (_SUITE / "generated.yaml").read_text(encoding="utf-8")
    steps = [step for scenario in yaml.safe_load(text) for step in scenario["steps"]]
    (sel,) = [s["tap"] for s in steps if s.get("tap", {}).get("label") == "Two"]
    tree = [_row("Two", "button"), _row("Two", "staticText")]
    assert base.resolve_unique(tree, sel) == tree[0]
