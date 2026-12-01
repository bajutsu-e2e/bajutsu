#!/usr/bin/env python3
"""Measure how much of the rendered screen changes on the showcase app (BE-0547 unit 1).

Reproduce from the repository root, against a booted device whose showcase app and device-side
server are built:

    uv run python roadmaps/BE-0547-rendered-screen-settle-signal/misc/render-settle/measure.py \
        --target showcase-compose --udid emulator-5554 --out android.json

The grids come from each backend's own `render_grid`, so the numbers are what a wait would see.
"""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path
from typing import Any

from bajutsu.common.config import load_config_file, resolve, resolve_preconditions
from bajutsu.common.drivers import base
from bajutsu.common.platform_lifecycle import environment_for

CONFIG = Path("demos/showcase/showcase.config.yaml")
CELL_POINTS = 4
TOLERANCES = (0, 2, 4, 8, 16)
# How long each condition is sampled. An action's motion is over well inside this.
IDLE_S = 4.0
ACTION_S = 2.0

Region = tuple[int, int, int, int]  # left, top, right, bottom in cells


def _changed(
    a: base.RenderGrid, b: base.RenderGrid, tolerance: int, region: Region | None
) -> float:
    if region is None:
        return base.changed_area(a, b, tolerance).fraction
    left, top, right, bottom = region
    cells = [
        r * a.columns + c
        for r in range(top, min(bottom, a.rows))
        for c in range(left, min(right, a.columns))
    ]
    return sum(abs(a.luma[i] - b.luma[i]) > tolerance for i in cells) / len(cells)


def _sample(driver: base.RenderGridProvider, seconds: float) -> list[base.RenderGrid]:
    deadline = time.monotonic() + seconds
    grids = [driver.render_grid(CELL_POINTS)]
    while time.monotonic() < deadline:
        grids.append(driver.render_grid(CELL_POINTS))
    return grids


def _summary(grids: list[base.RenderGrid], region: Region | None) -> dict[str, object]:
    spans = [b.captured_at - a.captured_at for a, b in pairwise(grids)]
    out: dict[str, object] = {
        "samples": len(grids),
        "medianCaptureIntervalMs": sorted(spans)[len(spans) // 2] if spans else None,
    }
    for tolerance in TOLERANCES:
        pairs = [_changed(a, b, tolerance, region) for a, b in pairwise(grids)]
        from_first = [_changed(grids[0], g, tolerance, region) for g in grids[1:]]
        out[f"tolerance{tolerance}"] = {
            "maxConsecutive": round(max(pairs, default=0.0), 5),
            "medianConsecutive": round(sorted(pairs)[len(pairs) // 2], 5) if pairs else 0.0,
            "maxFromFirst": round(max(from_first, default=0.0), 5),
        }
    return out


class Bench:
    def __init__(self, target: str, udid: str) -> None:
        config = load_config_file(CONFIG)
        self.eff = resolve(config, target).rebased(CONFIG.parent.resolve(), confine=False)
        self.ios = self.eff.platform == "ios"
        self.env = environment_for("xcuitest" if self.ios else "adb", udid)
        self.results: dict[str, object] = {}
        # Typed loosely: the script uses both the `Driver` surface and `render_grid`.
        self.driver: Any = None

    def start(self, launch_env: dict[str, str]) -> None:
        pre = resolve_preconditions(self.eff)
        self.driver = self.env.start(self.eff, pre, extra_env=launch_env)
        assert isinstance(self.driver, base.RenderGridProvider)
        self.wait({"idMatches": ["stable.row.1", "stable_row_1"]})

    def wait(self, sel: base.Selector) -> base.Element:
        deadline = time.monotonic() + 30
        while True:
            try:
                return base.resolve_unique(self.driver.query(), sel)
            except base.SelectorError:
                if time.monotonic() > deadline:
                    raise

    def tap(self, sel: base.Selector) -> None:
        self.wait(sel)
        self.driver.tap(sel)

    def region(self, sel: base.Selector) -> Region:
        """The element's frame in grid cells. Frames are points on iOS and pixels on Android."""
        x, y, w, h = self.wait(sel)["frame"]
        scale = 1.0 if self.ios else self.driver.display_scale()
        edge = CELL_POINTS * scale
        return (int(x // edge), int(y // edge), int(-(-(x + w) // edge)), int(-(-(y + h) // edge)))

    def record(
        self, name: str, grids: list[base.RenderGrid], regions: dict[str, Region] | None = None
    ) -> None:
        entry: dict[str, object] = {"screen": _summary(grids, None)}
        for label, region in (regions or {}).items():
            entry[label] = {"cells": list(region), **_summary(grids, region)}
        self.results[name] = entry
        print(name, json.dumps(entry["screen"]))

    def act(
        self, name: str, action: Callable[[], None], regions: dict[str, Region] | None = None
    ) -> None:
        """Sample the screen across an action, starting from a grid taken before it."""
        before = self.driver.render_grid(CELL_POINTS)
        action()
        self.record(name, [before, *_sample(self.driver, ACTION_S)], regions)


def run(bench: Bench, animations: bool) -> None:
    suffix = "-animated" if animations else ""
    bench.start({"SHOWCASE_UITEST": "0" if animations else "1"})
    time.sleep(1.0)  # let the launch finish before the idle sample
    bench.record(f"idle{suffix}", _sample(bench.driver, IDLE_S))

    row: base.Selector = {"idMatches": ["stable.row.1", "stable_row_1"]}
    bench.act(f"transition{suffix}", lambda: bench.tap(row))

    bench.tap({"label": "Log", "traits": ["button"]})
    toggle: base.Selector = {"idMatches": ["log.intense", "log_intense"]}
    area = bench.region(toggle)
    bench.act(f"toggle{suffix}", lambda: bench.tap(toggle), {"toggle": area})

    bench.tap({"label": "Notices", "traits": ["button"]})
    first: base.Selector = {"idMatches": ["notice.row.1", "notice_row_1"]}
    left, top, right, bottom = bench.region(first)
    # A small scrolled container: a strip three rows high around the top of the list.
    strip = (left, top, right, top + 3 * (bottom - top))
    width, height = bench.driver.viewport()
    mid = width / 2
    bench.act(
        f"scroll{suffix}",
        lambda: bench.driver.swipe((mid, height * 0.75), (mid, height * 0.35)),
        {"container": strip},
    )

    # A whole-screen change with content on both sides, beside the sparse detail push above.
    bench.act(
        f"tab-switch{suffix}",
        lambda: bench.tap({"label": "Permissions", "traits": ["button"]}),
    )

    # Last, since the keyboard it raises covers the tab bar.
    bench.tap({"label": "Search", "traits": ["button"]})
    field: base.Selector = {"idMatches": ["search.field", "search_field"]}
    bench.tap(field)
    time.sleep(1.0)  # the keyboard's own entrance is not the motion under test
    bench.record(f"caret{suffix}", _sample(bench.driver, IDLE_S), {"field": bench.region(field)})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True)
    parser.add_argument("--udid", required=True)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    bench = Bench(args.target, args.udid)
    try:
        for animations in (False, True):
            run(bench, animations=animations)
    finally:
        args.out.write_text(
            json.dumps(
                {"target": args.target, "cellPoints": CELL_POINTS, "conditions": bench.results},
                indent=2,
            )
            + "\n"
        )


if __name__ == "__main__":
    main()
