"""BE-0538 unit 8: summarize the three parts of an iOS element read from the scratch-worktree log.

The scratch worktree (see unit8-elements.md) appends one line per read:

    runner snapshot=<s> svsState=<s>     from the runner's queryElements()
    driver zorder=<s>                    from the driver's /zorder round trip

Usage: elements_parts.py <parts.log> [<step-bench-out-dir>]. With the benchmark's output directory it
also prints the ``GET /elements`` transport time from ``bench.json`` so the parts sit beside their total.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
import step_bench

_PAIR = re.compile(r"(\w+)=([0-9.eE+-]+)")


def parse(log: Path) -> dict[str, list[float]]:
    """Every logged time by part name (``snapshot``, ``svsState``, ``zorder``)."""
    parts: dict[str, list[float]] = {}
    for line in log.read_text(encoding="utf-8").splitlines():
        for name, value in _PAIR.findall(line):
            parts.setdefault(name, []).append(float(value))
    return parts


def transport_total(out: Path) -> list[float]:
    """Each ``GET /elements`` transport time per step the benchmark recorded, one value per repetition."""
    doc = json.loads((out / "bench.json").read_text(encoding="utf-8"))
    totals: list[float] = []
    for variant in doc.get("variants", {}).values():
        for key, row in variant.get("sections", {}).get("transports", {}).items():
            if key.endswith(" GET /elements"):
                totals += [float(v) for v in row.get("samples", [])]
    return totals


def main(argv: list[str]) -> int:
    parts = parse(Path(argv[0]))
    if len(argv) > 1:
        totals = transport_total(Path(argv[1]))
        if totals:
            parts["GET /elements (transport)"] = totals
    print("| part | reads | p50 (ms) | p90 (ms) | low–high (ms) | 95% CI of p50 (ms) |")
    print("|---|---|---|---|---|---|")
    for name, values in parts.items():
        s = step_bench.summarize(values)
        ms = 1000.0
        print(
            f"| {name} | {s.n} | {s.p50 * ms:.1f} | {s.p90 * ms:.1f} | {s.low * ms:.1f}–{s.high * ms:.1f} "
            f"| {s.ci_low * ms:.1f}–{s.ci_high * ms:.1f} |"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
