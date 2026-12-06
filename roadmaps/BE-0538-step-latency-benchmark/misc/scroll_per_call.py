"""BE-0538 unit 7: time of one ``POST /scroll`` call, by scroll step size.

``scripts/step_bench.py`` sums every transport record of one step, and a small step size takes
several drags to reach the target row. This reads the ``driver_trace.json`` of every measured
repetition directly and pools each call on its own, then summarizes with the benchmark's own
statistics so the interval is computed the same way.

    uv run python roadmaps/BE-0538-step-latency-benchmark/misc/scroll_per_call.py \
        0.05=<out-dir> 0.125=<out-dir> 0.3=<out-dir> 0.6=<out-dir>

Each ``<out-dir>`` is the ``--out`` directory of one ``step_bench.py`` invocation.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
import step_bench

CALL = "POST /scroll"


def final_attempt(doc: dict[str, Any]) -> list[dict[str, Any]]:
    """The records of the last crash-recovery attempt, the same reading ``step_bench`` applies."""
    records = [r for r in doc.get("records", []) if isinstance(r, dict)]
    last = max((a for r in records if isinstance(a := r.get("attempt"), int)), default=1)
    return [r for r in records if r.get("attempt", 1) == last]


def calls(out: Path) -> tuple[list[float], list[int]]:
    """Every measured ``POST /scroll`` time under ``out``, and the call count of each repetition."""
    times: list[float] = []
    per_run: list[int] = []
    for run in sorted((out / "runs").glob("base-run*")):  # warm-ups are named base-warmup*
        found = sorted(run.glob("*/manifest.json"))  # step_bench.find_run_dir takes the last
        manifest = found[-1] if found else None
        if manifest is None:
            continue
        doc = json.loads(manifest.read_text(encoding="utf-8"))
        for scen in doc.get("scenarios", []):
            if not scen.get("ok"):
                continue
            trace = manifest.parent / str(scen.get("sid", "")) / "driver_trace.json"
            if not trace.is_file():
                continue
            records = final_attempt(json.loads(trace.read_text(encoding="utf-8")))
            run_times = [
                float(r["elapsed_s"])
                for r in records
                if r.get("category") == "transport" and r.get("name") == CALL
            ]
            times += run_times
            per_run.append(len(run_times))
    return times, per_run


def main(argv: list[str]) -> int:
    rows = []
    for arg in argv:
        size, _, directory = arg.partition("=")
        times, per_run = calls(Path(directory))
        if not times:
            print(f"{size}: no {CALL} records under {directory}", file=sys.stderr)
            continue
        rows.append((size, step_bench.summarize(times), per_run))
    if not rows:
        return 1
    print(
        f"| step size | repetitions | `{CALL}` calls | calls per run (min–max) | p50 (s) | p90 (s) | low–high (s) | 95% CI of p50 (s) |"
    )
    print("|---|---|---|---|---|---|---|---|")
    for size, s, per_run in rows:
        print(
            f"| {size} | {len(per_run)} | {s.n} | {min(per_run)}–{max(per_run)} | {s.p50:.3f} | {s.p90:.3f} "
            f"| {s.low:.3f}–{s.high:.3f} | {s.ci_low:.3f}–{s.ci_high:.3f} |"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
