"""BE-0538 unit 9: the lowest drag speed at which a scroll drag overshoots its request.

Reads the ``scroll.log`` of the scratch runner (see unit9-overshoot.md), one line per drag:

    scroll speed=<points/s> request=<points> travel=<points> rows=<n>

``travel`` is the median vertical move of the rows present in both element-tree reads that bracket
the drag. A drag overshoots when it travels more than its request by more than ``TOLERANCE`` points
(BE-0400 found a drag at a safe speed comes back about 10 points short, never long).

    uv run python roadmaps/BE-0538-step-latency-benchmark/misc/overshoot_onset.py <scroll.log>
"""

from __future__ import annotations

import math
import re
import sys
from collections import defaultdict
from pathlib import Path

TOLERANCE = 10.0  # points of travel beyond the request that count as overshoot
SIZES = (0.05, 0.125, 0.3, 0.6)  # step sizes, as fractions of the viewport
_LINE = re.compile(r"scroll speed=(\S+) request=(\S+) travel=(\S+) rows=(\d+)")


def parse(log: Path) -> list[tuple[float, float, float]]:
    """``(speed, request, travel)`` for every drag that had a row to measure."""
    out = []
    for line in log.read_text(encoding="utf-8").splitlines():
        m = _LINE.match(line)
        if m and int(m.group(4)) > 0 and not math.isnan(float(m.group(3))):
            out.append((float(m.group(1)), float(m.group(2)), float(m.group(3))))
    return out


def size_of(request: float, viewport: float) -> float:
    """The step size whose drag length (``size * viewport``) matches ``request``, within a point."""
    nearest = min(SIZES, key=lambda s: abs(s * viewport - request))
    if abs(nearest * viewport - request) > 1.0:
        raise SystemExit(f"drag request {request} matches no step size at viewport {viewport}")
    return nearest


def main(argv: list[str]) -> int:
    drags = parse(Path(argv[0]))
    viewport = float(argv[1]) if len(argv) > 1 else 874.0
    cells: dict[tuple[float, float], list[float]] = defaultdict(list)
    for speed, request, travel in drags:
        cells[(size_of(request, viewport), speed)].append(travel - request)
    speeds = sorted({sp for _, sp in cells})
    print(
        "| step size | "
        + " | ".join(f"{int(s)}" for s in speeds)
        + " | first speed that overshoots |"
    )
    print("|---|" + "---|" * (len(speeds) + 1))
    for size in SIZES:
        row, onset = [], "none up to " + str(int(speeds[-1]))
        for sp in speeds:
            diffs = cells.get((size, sp))
            if not diffs:
                row.append("–")
                continue
            worst = max(diffs)
            row.append(f"{worst:+.0f}")
            if worst > TOLERANCE and onset.startswith("none"):
                onset = str(int(sp))
        print(f"| {size} | " + " | ".join(row) + f" | {onset} |")
    print(
        "\nCells: the largest travel minus request over the drags of that cell, in points "
        "(negative is short of the request, above +10 is overshoot)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
