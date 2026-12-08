#!/usr/bin/env python3
"""Report how long CI jobs wait for a runner and how long they then run (BE-0561).

Reads the run history of each workflow through the GitHub API (`gh`) and prints two tables:

- queue wait and run time, at the median and the 90th percentile, per job, runner label, and trigger;
- per job across every trigger, how many runs finished, how many passed, and the current streak of
  passes — the count a signal job's promotion to the gate is judged on (BE-0282's rule).

A skipped job never asked for a runner, and a superseded one says nothing about the job, so neither
is counted. A job killed by its `timeout-minutes` also reports `cancelled`; it counts as a failure.
The report only observes; it decides nothing.

Usage:
    python3 scripts/ci_queue_report.py [--workflow ios-e2e.yml ...] [--limit 30] [--json]
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import subprocess
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime
from typing import Any

Gh = Callable[[Sequence[str]], str]

DEFAULT_WORKFLOWS = (
    "ci.yml",
    "codeql.yml",
    "codeql-swift.yml",
    "ios-e2e.yml",
    "ios-e2e-signals.yml",
    "android-e2e.yml",
    "android-e2e-signals.yml",
    "web-e2e.yml",
)


def _gh(args: Sequence[str]) -> str:
    return subprocess.run(["gh", *args], capture_output=True, text=True, check=True).stdout


def _seconds(start: str | None, end: str | None) -> float | None:
    if not start or not end:
        return None
    parse = datetime.fromisoformat
    span = parse(end.replace("Z", "+00:00")) - parse(start.replace("Z", "+00:00"))
    return max(span.total_seconds(), 0.0)


def _timed_out(gh: Gh, repo: str, job_id: object) -> bool:
    """Whether a cancelled job was killed by its timeout: only the check run's annotation says so."""
    try:
        messages = gh(
            ["api", f"repos/{repo}/check-runs/{job_id}/annotations", "--jq", ".[].message"]
        )
    except subprocess.CalledProcessError:
        return False
    return "exceeded the maximum execution time" in messages


def percentile(values: Sequence[float], share: float) -> float | None:
    """The nearest-rank percentile, so every reported number is one a job really took."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(math.ceil(share * len(ordered)) - 1, 0)]


def collect(
    workflows: Iterable[str], limit: int, *, repo: str, gh: Gh = _gh
) -> list[dict[str, Any]]:
    """One record per finished job of each workflow's last `limit` completed runs.

    A workflow the repository does not hold yet is reported and left out, rather than failing the
    whole report.
    """
    records: list[dict[str, Any]] = []
    for workflow in workflows:
        try:
            runs = json.loads(
                gh(["run", "list", "--repo", repo, "--workflow", workflow, "--status", "completed",
                    "--limit", str(limit), "--json", "databaseId,event"])
            )  # fmt: skip
        except subprocess.CalledProcessError as error:
            print(f"{workflow}: no run history ({(error.stderr or '').strip()})")
            continue
        for run in runs:
            listing = gh(
                ["api", "--paginate", f"repos/{repo}/actions/runs/{run['databaseId']}/jobs",
                 "--jq", ".jobs[] | @json"]
            )  # fmt: skip
            for line in listing.splitlines():
                job = json.loads(line)
                conclusion = job.get("conclusion")
                if conclusion == "cancelled":
                    # One that never started cannot have timed out, and costs no API call.
                    if not job.get("runner_name") or not _timed_out(gh, repo, job.get("id")):
                        continue
                elif conclusion not in ("success", "failure"):
                    continue
                records.append(
                    {
                        "workflow": workflow,
                        "event": run["event"],
                        "job": job["name"],
                        "runner": ",".join(job.get("labels") or []),
                        "passed": job["conclusion"] == "success",
                        "queue_s": _seconds(job.get("created_at"), job.get("started_at")),
                        "run_s": _seconds(job.get("started_at"), job.get("completed_at")),
                        "started_at": job.get("started_at") or "",
                    }
                )
    return records


def _grouped(
    records: Iterable[Mapping[str, Any]], *keys: str
) -> dict[tuple[str, ...], list[Mapping[str, Any]]]:
    groups: dict[tuple[str, ...], list[Mapping[str, Any]]] = {}
    for record in records:
        groups.setdefault(tuple(str(record[k]) for k in keys), []).append(record)
    return dict(sorted(groups.items()))


def timing_rows(records: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Median and 90th-percentile queue wait and run time per job, runner label, and trigger."""
    rows = []
    for (runner, workflow, job, event), group in _grouped(
        records, "runner", "workflow", "job", "event"
    ).items():
        row: dict[str, Any] = {
            "runner": runner,
            "workflow": workflow,
            "job": job,
            "event": event,
            "runs": len(group),
        }
        for field in ("queue_s", "run_s"):
            values = [r[field] for r in group if r[field] is not None]
            row[f"{field[:-2]}_p50_s"] = statistics.median(values) if values else None
            row[f"{field[:-2]}_p90_s"] = percentile(values, 0.9)
        rows.append(row)
    return rows


def history_rows(records: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Runs, passes, and the current pass streak per job, across every trigger."""
    rows = []
    for (workflow, job), group in _grouped(records, "workflow", "job").items():
        streak = 0
        for record in sorted(group, key=lambda r: r["started_at"], reverse=True):
            if not record["passed"]:
                break
            streak += 1
        rows.append(
            {
                "workflow": workflow,
                "job": job,
                "runs": len(group),
                "passed": sum(1 for r in group if r["passed"]),
                "streak": streak,
            }
        )
    return rows


def render(rows: Sequence[Mapping[str, Any]]) -> str:
    """A Markdown table of `rows`, one column per key."""
    if not rows:
        return "no records"
    headers = list(rows[0])

    def cell(value: Any) -> str:
        if value is None:
            return "-"
        return f"{value:.0f}" if isinstance(value, float) else str(value)

    lines = [f"| {' | '.join(headers)} |", f"|{'---|' * len(headers)}"]
    lines += [f"| {' | '.join(cell(row[h]) for h in headers)} |" for row in rows]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None, *, gh: Gh = _gh) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--workflow", action="append", help="repeatable; default: the gate set")
    parser.add_argument("--limit", type=int, default=30, help="completed runs per workflow")
    parser.add_argument("--repo", help="owner/name; default: the current checkout's")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    repo = (
        args.repo
        or gh(["repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner"]).strip()
    )
    records = collect(args.workflow or DEFAULT_WORKFLOWS, args.limit, repo=repo, gh=gh)
    timing, history = timing_rows(records), history_rows(records)
    if args.json:
        print(json.dumps({"timing": timing, "history": history}, indent=2))
    else:
        print(f"## Queue wait and run time (seconds)\n\n{render(timing)}\n")
        print(f"## Runs per job across all triggers\n\n{render(history)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
