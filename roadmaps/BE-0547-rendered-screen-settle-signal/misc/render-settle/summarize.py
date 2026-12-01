"""Reduce `analyze.py` output to the table the defaults come from (BE-0547 Unit 1).

    uv run python roadmaps/BE-0547-rendered-screen-settle-signal/misc/render-settle/summarize.py \\
        --raw /tmp/render-settle/ios.json \\
        --out roadmaps/BE-0547-rendered-screen-settle-signal/misc/render-settle/results/ios.json
"""

from __future__ import annotations

import argparse
import json
from itertools import pairwise
from pathlib import Path
from typing import Any

# The defaults the item records; the latency and gap columns are measured against them.
CELL, TOLERANCE, ONSET_AREA, QUIET_AREA = 4, 4, 0.0025, 0.01
GROUPS = {
    "idle": ("idle-",),
    "caret": ("small-caret",),
    "spinner": ("small-spinner",),
    "toggle-switch": ("onset-toggle",),
    "toggle-button": ("onset-intense",),
    "screen-transition": ("large-push", "large-tab", "large-sheet", "large-cover"),
    "screen-scroll": ("large-scroll-",),
    "box-scroll": ("large-scrollbox",),
}
MOTION_GROUPS = (
    "toggle-switch",
    "toggle-button",
    "screen-transition",
    "screen-scroll",
    "box-scroll",
)


def peak(capture: dict[str, Any], key: str) -> float:
    """The largest change a wait would see: from the pre-action frame, or between nearby frames."""
    entry = capture[key]
    if "from_baseline" in entry:
        return max((f for _, f in entry["from_baseline"]), default=0.0)
    return float(entry["pairs"]["max"])


def _timing(raw: dict[str, Any]) -> tuple[dict[str, float], dict[str, Any]]:
    """The onset latencies of the frame captures and the pauses inside the recorded motions."""
    default = f"cell{CELL}/tol{TOLERANCE}/screen"
    latency = {}
    for name, capture in raw["frames"].items():
        seen = [t for t, f in capture[default].get("from_baseline", []) if f >= ONSET_AREA]
        if seen:
            latency[name] = seen[0]
    gaps = {}
    for name, timeline in raw["video"].items():
        big = [t for t, f in timeline["screen"] if f >= QUIET_AREA]
        gaps[name] = {
            "changes": len(big),
            "longest_gap_s": round(max((b - a for a, b in pairwise(big)), default=0.0), 3),
            "peak": max((f for _, f in timeline["screen"]), default=0.0),
        }
    return latency, gaps


def summarize(raw: dict[str, Any]) -> dict[str, Any]:
    frames = raw["frames"]
    table: dict[str, Any] = {}
    for cell in (2, 4, 8):
        for tolerance in (0, 2, 4, 8, 16):
            for region in ("screen", "region"):
                key = f"cell{cell}/tol{tolerance}/{region}"
                row: dict[str, Any] = {}
                for group, prefixes in GROUPS.items():
                    values, missed = [], []
                    for name, capture in frames.items():
                        if not name.startswith(prefixes):
                            continue
                        value = peak(capture, key)
                        # A capture whose screen never changed at all missed the motion it was
                        # recording (a stalled host); it says nothing about the motion's size.
                        if (
                            group in MOTION_GROUPS
                            and peak(capture, f"cell{cell}/tol{tolerance}/screen") < 0.001
                        ):
                            missed.append(name)
                        else:
                            values.append(value)
                    if values:
                        row[group] = {"n": len(values), "min": min(values), "max": max(values)}
                    if missed:
                        row.setdefault("missed", []).extend(missed)
                table[key] = row

    latency, gaps = _timing(raw)
    return {
        "platform": raw["platform"],
        "region_box_px": raw["region_box_px"],
        "capture_s_p50": {n: c["capture_s"]["p50"] for n, c in frames.items()},
        "island_frames_dropped": sum(c.get("island_frames_dropped", 0) for c in frames.values()),
        "changed_fraction": table,
        "onset_latency_s_after_action": latency,
        "recording_gaps": gaps,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = summarize(json.loads(args.raw.read_text()))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=1) + "\n")
    row = result["changed_fraction"][f"cell{CELL}/tol{TOLERANCE}/screen"]
    for region in ("screen", "region"):
        row = result["changed_fraction"][f"cell{CELL}/tol{TOLERANCE}/{region}"]
        print(
            region,
            {
                g: (round(100 * v["min"], 2), round(100 * v["max"], 2))
                for g, v in row.items()
                if g != "missed"
            },
        )
        print("missed", row.get("missed"))
    print(
        "latency", sorted(result["onset_latency_s_after_action"].items(), key=lambda kv: -kv[1])[:6]
    )
    print(
        "gaps",
        sorted(
            ((v["longest_gap_s"], n) for n, v in result["recording_gaps"].items()), reverse=True
        )[:10],
    )


if __name__ == "__main__":
    main()
