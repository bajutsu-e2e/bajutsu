#!/usr/bin/env python3
"""Summarize the resident server's per-request stage laps from a logcat dump (BE-0537 unit 1).

The Android resident server logs one line per request, under the tag ``BajutsuResidentServer``,
saying where the request's time went::

    source waits: idle=3ms postdate=41ms dump=212ms drop=0ms dump=198ms total=470ms budget=3500ms

Nobody collected those laps, so the share of a read that each stage costs was a hypothesis. This
script reads a ``adb logcat -d`` dump, groups the requests by label (``source``, ``act``, ...), sums a
stage that repeats inside one request (the settle dumps twice), and reports the median and p90 of
each stage across requests.

Diagnostic only, like ``make step-bench``: it reads text a run left behind and never touches a
verdict, and no model is involved.

Usage::

    adb -s <serial> logcat -c
    make step-bench ARGS="..."
    adb -s <serial> logcat -d -s BajutsuResidentServer:D | python scripts/resident_laps.py
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict
from collections.abc import Iterable, Sequence
from pathlib import Path

# `source waits: idle=3ms dump=212ms total=470ms budget=3500ms`, after logcat's own prefix.
_LINE = re.compile(
    r"BajutsuResidentServer:\s+(?P<label>.+?) waits: (?P<laps>.*?)total=(?P<total>\d+)ms"
)
_LAP = re.compile(r"(\w+)=(\d+)ms")


def parse(lines: Iterable[str]) -> dict[str, list[dict[str, int]]]:
    """Group the requests of a log by label; each request is its summed laps plus ``total``."""
    requests: dict[str, list[dict[str, int]]] = defaultdict(list)
    for line in lines:
        m = _LINE.search(line)
        if m is None:
            continue
        laps: dict[str, int] = defaultdict(int)
        for stage, ms in _LAP.findall(m["laps"]):
            laps[stage] += int(ms)
        laps["total"] = int(m["total"])
        requests[m["label"]].append(dict(laps))
    return dict(requests)


def percentile(values: Sequence[float], q: float) -> float:
    """The ``q`` quantile (0..1) of ``values`` by linear interpolation; ``values`` must be non-empty."""
    xs = sorted(values)
    pos = q * (len(xs) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def summarize(
    requests: dict[str, list[dict[str, int]]],
) -> dict[str, dict[str, tuple[int, float, float]]]:
    """Per label and stage: ``(n, median, p90)``, the times in ms.

    A request without a stage counts it as 0 in the times, so a stage's time is spread over every
    request. ``n`` is how many requests recorded the stage. The server laps some stages
    conditionally: ``postdate`` only with a ``since`` mark, and ``drop`` or ``dropFailed``, never
    both. Such a row is diluted when its ``n`` is below the request count.
    """
    out: dict[str, dict[str, tuple[int, float, float]]] = {}
    for label, reqs in requests.items():
        stages = [*sorted({s for r in reqs for s in r} - {"total"}), "total"]
        out[label] = {
            stage: (
                sum(1 for r in reqs if stage in r),
                percentile([r.get(stage, 0) for r in reqs], 0.5),
                percentile([r.get(stage, 0) for r in reqs], 0.9),
            )
            for stage in stages
        }
    return out


def render(requests: dict[str, list[dict[str, int]]]) -> str:
    """A Markdown table per label, one row per stage."""
    lines: list[str] = []
    for label, stages in summarize(requests).items():
        lines += [
            f"### {label} ({len(requests[label])} requests)",
            "",
            "| Stage | n | Median ms | p90 ms |",
            "|---|---|---|---|",
        ]
        lines += [
            f"| {stage} | {n} | {med:.0f} | {p90:.0f} |" for stage, (n, med, p90) in stages.items()
        ]
        lines.append("")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("log", nargs="?", help="a logcat dump; reads standard input when omitted")
    args = parser.parse_args(argv)
    if args.log:
        with Path(args.log).open(encoding="utf-8", errors="replace") as fh:
            requests = parse(fh)
    else:
        requests = parse(sys.stdin)
    if not requests:
        print("no resident-server lap lines found", file=sys.stderr)
        return 1
    print(render(requests))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
