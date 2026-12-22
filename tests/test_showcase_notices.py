"""The showcase Notices list, which five apps seed and two scenario suites scroll."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from bajutsu.common.drivers import base

_SHOWCASE = Path(__file__).parents[1] / "demos" / "showcase"
# Past what a 13-inch iPad or a large Android tablet shows at once, so "the last row is
# off-screen" holds on every device.
_ROWS = 50
_ANDROID = "android/{0}/src/main/java/com/bajutsu/showcase/{0}/AppModel.kt"


@pytest.mark.parametrize(
    ("model", "seed"),
    [
        ("ios/swiftui/Sources/AppModel.swift", f"(1 ... {_ROWS}).map"),
        ("ios/uikit/Sources/AppModel.swift", f"(1 ... {_ROWS}).map"),
        (_ANDROID.format("compose"), f"(1..{_ROWS}).map {{ Notice("),
        (_ANDROID.format("views"), f"(1..{_ROWS}).map {{ Notice("),
        ("flutter/lib/model.dart", f"List.generate({_ROWS}, (i) => Notice("),
    ],
)
def test_every_app_seeds_the_same_notices(model: str, seed: str) -> None:
    assert seed in (_SHOWCASE / model).read_text(encoding="utf-8")


def test_the_views_app_declares_an_id_for_every_row() -> None:
    ids = (_SHOWCASE / "android/views/src/main/res/values/ids.xml").read_text(encoding="utf-8")
    declared = [int(n) for n in re.findall(r'name="notice_row_(\d+)"', ids)]
    assert declared == list(range(1, _ROWS + 1))


@pytest.mark.parametrize(
    ("scenario", "pattern"),
    [
        ("scenarios/notices.yaml", r"notice\.row\.(\d+)"),
        ("ios/scenarios-noax/notices.yaml", r"Notice (\d+)"),
    ],
)
def test_the_scenarios_target_only_rows_the_apps_seed(scenario: str, pattern: str) -> None:
    # Every row a suite names, so a stale number in an off-screen guard fails too. Comment lines
    # are dropped: the -noax header's aside about exact titles names rows without using them.
    text = (_SHOWCASE / scenario).read_text(encoding="utf-8")
    body = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert {int(n) for n in re.findall(pattern, body)} == {1, 2, _ROWS}
    assert "scroll:" in body  # a bounded condition wait, not a per-device swipe chain


def test_the_uikit_notices_list_renders_rows_lazily() -> None:
    # A UITableView lists every row in the tree, so the off-screen assertions in both
    # notices.yaml suites could never hold on the UIKit builds (#2978).
    source = (_SHOWCASE / "ios/uikit/Sources/NoticesController.swift").read_text(encoding="utf-8")
    assert "class NoticesController: UICollectionViewController" in source
    assert "isPrefetchingEnabled = false" in source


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
def test_the_noax_suite_acts_on_one_row_on_either_toolkit(traits: tuple[str, ...]) -> None:
    text = (_SHOWCASE / "ios/scenarios-noax/notices.yaml").read_text(encoding="utf-8")
    steps = [step for scenario in yaml.safe_load(text) for step in scenario["steps"]]
    targets = [s["tap"] for s in steps if "tap" in s]
    targets += [s["scroll"]["to"] for s in steps if "scroll" in s]
    rows = [sel for sel in targets if sel["label"].startswith("Notice ")]
    assert rows
    for sel in rows:
        tree = [_row(sel["label"], trait) for trait in traits]
        assert base.resolve_unique(tree, sel) == tree[0]
