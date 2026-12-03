"""Golden tests: both Maestro hierarchy forms map to the same `Element`s as the adb parser would."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bajutsu.common.drivers import base
from bajutsu.common.drivers.maestro import hierarchy

FIXTURES = Path(__file__).parent / "fixtures" / "maestro"


def _parse(name: str) -> list[base.Element]:
    return hierarchy.parse((FIXTURES / name).read_text(encoding="utf-8"))


def test_the_cli_and_mcp_forms_of_one_screen_map_to_the_same_elements() -> None:
    # Both fixtures are the showcase Log screen, captured by the two entry points in step 0.
    assert _parse("hierarchy.json") == _parse("inspect_screen.json")


def test_the_mapping_matches_the_adb_selector_rules() -> None:
    els = _parse("hierarchy.json")
    count = base.resolve_unique(els, {"id": "log.count.value"})
    assert (count["label"], count["value"]) == ("Count: 26", "26")
    # A clickable container with no text of its own takes its label from its children, and carries
    # the `button` trait, exactly as on the adb actuator (BE-0223).
    tab = base.resolve_unique(els, {"label": "Search", "traits": ["button"]})
    assert tab["identifier"] == "search"
    assert tab["frame"] == (221.0, 2127.0, 199.0, 210.0)


def test_status_bar_windows_are_dropped() -> None:
    els = _parse("hierarchy.json")
    assert not [e for e in els if e["label"] and "notification" in e["label"].lower()]
    assert all(e["frame"][1] >= 0 for e in els)


def test_a_screen_of_system_ui_alone_is_kept() -> None:
    # With the notification shade open, every window is System UI, and that is the screen in front.
    els = _parse("hierarchy_notification_shade.json")
    assert els
    assert base.find_all(els, {"label": "ShadeProbeTitle"})


def test_the_mcp_form_applies_its_stated_defaults() -> None:
    payload = {
        "ui_schema": {"abbreviations": {"b": "bounds", "c": "children"}, "defaults": {}},
        "elements": [
            {
                "b": "[0,0][100,100]",
                "c": [
                    {"b": "[0,0][50,50]", "txt": "Go", "clickable": True, "rid": "app:id/go"},
                    {"b": "[0,50][50,100]", "a11y": "desc", "enabled": False},
                ],
            }
        ],
    }
    els = hierarchy.parse(json.dumps(payload))
    go = base.resolve_unique(els, {"id": "go"})
    assert go["label"] == "Go"
    assert "button" in go["traits"]
    disabled = base.resolve_unique(els, {"value": "desc"})
    assert "notEnabled" in disabled["traits"]


@pytest.mark.parametrize("text", ["not json", "[]", '{"other": 1}'])
def test_unreadable_text_raises(text: str) -> None:
    with pytest.raises(hierarchy.HierarchyUnreadable):
        hierarchy.parse(text)
