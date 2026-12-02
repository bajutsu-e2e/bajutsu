"""Turn `capture.py` frames and recordings into changed-area distributions (BE-0547 Unit 1).

Each screenshot becomes a luminance grid at several cell sizes. Grids are compared with the product's
own `changed_area`, once over the whole screen and once over the cells of the small scrolled
container that `region.json` records. Run from the repo root:

    uv run python roadmaps/BE-0547-rendered-screen-settle-signal/misc/render-settle/analyze.py \\
        --platform android --capture /tmp/render-settle/android \\
        --out roadmaps/BE-0547-rendered-screen-settle-signal/misc/render-settle/results/android.json
"""

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import tempfile
from itertools import pairwise
from pathlib import Path
from typing import Any

from PIL import Image

from bajutsu.common.drivers.base import RenderGrid, changed_area

# Device pixels per density-independent unit: iPhone 17 is 3x, Pixel 8 is 420 dpi.
SCALE = {"ios": 3.0, "android": 420 / 160}
# The box frame `region.json` holds is in the unit of element frames: points on iOS, pixels on Android.
FRAME_SCALE = {"ios": SCALE["ios"], "android": 1.0}
CELLS = (2, 4, 8)
TOLERANCES = (0, 2, 4, 8, 16)
# The pairs compared in one capture are at most this far apart, the longest window a wait would look back.
PAIR_WINDOW_S = 2.0


def grid(image: Image.Image, cell: int, scale: float, at: float) -> RenderGrid:
    """Mean luminance per cell, partial cells at the right and bottom edges included."""
    small = image.convert("L").reduce(round(cell * scale))
    return RenderGrid(cell, small.width, small.height, small.tobytes(), int(at * 1000))


def load(path: Path) -> Image.Image:
    """A screenshot file: an iOS PNG, or Android's raw `screencap` output (header, then RGBA)."""
    if path.suffix == ".png":
        return Image.open(path)
    data = path.read_bytes()
    width, height = (int.from_bytes(data[i : i + 4], "little") for i in (0, 4))
    return Image.frombytes("RGBA", (width, height), data[len(data) - width * height * 4 :])


def crop(g: RenderGrid, box_px: tuple[float, float, float, float], scale: float) -> RenderGrid:
    """The cells whose centre lies inside `box_px`."""
    size = round(g.cell_points * scale)
    x, y, w, h = box_px
    left, right = math.ceil(x / size - 0.5), math.floor((x + w) / size - 0.5) + 1
    top, bottom = math.ceil(y / size - 0.5), math.floor((y + h) / size - 0.5) + 1
    luma = b"".join(
        g.luma[r * g.columns + left : r * g.columns + right] for r in range(top, bottom)
    )
    return RenderGrid(g.cell_points, right - left, bottom - top, luma, g.captured_at)


def stats(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)

    def at(q: float) -> float:
        return round(ordered[min(len(ordered) - 1, int(q * len(ordered)))], 6)

    return {"n": len(ordered), "p50": at(0.5), "p95": at(0.95), "max": round(ordered[-1], 6)}


def _island_drawn(image: Image.Image) -> bool:
    """`simctl` now and then paints the Dynamic Island pill over a screenshot; drop that frame."""
    return max(image.crop((500, 60, 700, 120)).tobytes()) < 8


def analyze_capture(
    folder: Path, platform: str, box_px: tuple[float, float, float, float]
) -> dict[str, Any]:
    meta = json.loads((folder / "meta.json").read_text())
    scale = SCALE[platform]
    loaded = [(load(folder / s["file"]).convert("L"), s) for s in meta["shots"]]
    if platform == "ios":
        loaded = [(im, s) for im, s in loaded if not _island_drawn(im)]
    images, shots = [im for im, _ in loaded], [s for _, s in loaded]
    dropped = len(meta["shots"]) - len(shots)
    out: dict[str, Any] = {
        "frames": len(shots),
        "island_frames_dropped": dropped,
        "capture_s": stats([s["end"] - s["start"] for s in shots]),
    }
    for cell in CELLS:
        whole = [grid(im, cell, scale, s["start"]) for im, s in zip(images, shots, strict=True)]
        for region, grids in (
            ("screen", whole),
            ("region", [crop(g, box_px, scale) for g in whole]),
        ):
            for tolerance in TOLERANCES:
                key = f"cell{cell}/tol{tolerance}/{region}"
                # Every pair within the look-back window: what a window's first grid can be compared with.
                pairs = [
                    changed_area(a, b, tolerance).fraction
                    for i, a in enumerate(grids)
                    for b in grids[i + 1 :]
                    if b.captured_at - a.captured_at <= PAIR_WINDOW_S * 1000
                ] or [changed_area(grids[0], grids[-1], tolerance).fraction]
                entry: dict[str, Any] = {
                    "pairs": stats(pairs),
                    "consecutive": stats(
                        [changed_area(a, b, tolerance).fraction for a, b in pairwise(grids)]
                        or [0.0]
                    ),
                }
                if meta["has_action"]:
                    # The baseline is the last frame finished before the action, as onset's first grid is.
                    before = [i for i, s in enumerate(shots) if s["end"] <= meta["action_start"]]
                    base = before[-1] if before else 0
                    after = [
                        (
                            shots[i]["start"] - meta["action_end"],
                            changed_area(grids[base], g, tolerance),
                        )
                        for i, g in enumerate(grids)
                        if i > base
                    ]
                    entry["from_baseline"] = [
                        [round(t, 3), round(area.fraction, 6)] for t, area in after
                    ]
                out[key] = entry
    return out


def _decodable(path: Path) -> bool:
    probe = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-f", "null", "-"],
        check=False,
        capture_output=True,
    )
    return probe.returncode == 0


def video_frames(path: Path, folder: Path) -> list[tuple[float, Path]]:
    """Every encoded frame with its presentation time; a recording emits frames only on change."""
    result = subprocess.run(
        [
            "ffmpeg",
            "-i",
            str(path),
            "-vf",
            "showinfo",
            "-fps_mode",
            "passthrough",
            str(folder / "%05d.png"),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    times = [float(t) for t in re.findall(r"pts_time:([0-9.]+)", result.stderr)]
    return list(zip(times, sorted(folder.glob("*.png")), strict=True))


def analyze_video(
    path: Path, platform: str, box_px: tuple[float, float, float, float]
) -> dict[str, Any]:
    """The frame-by-frame timeline of one motion at the default cell, for the quiet-window length."""
    scale = SCALE[platform]
    with tempfile.TemporaryDirectory() as tmp:
        frames = video_frames(path, Path(tmp))
        grids = [grid(Image.open(p), 4, scale, t) for t, p in frames]
    # A video encoder adds noise that a screenshot does not, so only a coarse tolerance is meaningful.
    return {
        region: [
            [round(b.captured_at / 1000, 3), round(changed_area(a, b, 8).fraction, 6)]
            for a, b in pairwise(gs)
        ]
        for region, gs in (("screen", grids), ("region", [crop(g, box_px, scale) for g in grids]))
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", choices=sorted(SCALE), required=True)
    parser.add_argument("--capture", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    region = json.loads((args.capture / "region.json").read_text())
    box_px = tuple(v * FRAME_SCALE[args.platform] for v in region["box"])
    result: dict[str, Any] = {"platform": args.platform, "region_box_px": box_px}
    result["frames"] = {
        folder.name: analyze_capture(folder, args.platform, box_px)
        for folder in sorted((args.capture / "frames").iterdir())
    }
    result["video"] = {
        path.stem: analyze_video(path, args.platform, box_px)
        for path in sorted((args.capture / "video").glob("*.mp4"))
        # A recording the host stopped before its first frame has nothing to decode.
        if _decodable(path)
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, separators=(",", ":")) + "\n")
    print(f"wrote {args.out} ({args.out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
