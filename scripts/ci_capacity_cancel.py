#!/usr/bin/env python3
"""Name the cancelled jobs of a run that GitHub never started for lack of runner capacity (BE-0579).

The `E2E (iOS)` gate sees `cancelled` for a superseded run, a `timeout-minutes` kill, and a hosted
runner pool with no free slot alike. A job of the last kind has no step and no log, so a reader
opens it only to learn the change broke nothing. This script reads the run's jobs and each named
job's check-run annotations and prints one `::error::` line per job that never started, with the
instruction to re-run it.

It only explains; the gate keeps its non-zero exit whatever this prints, and an API error leaves a
job classified as an ordinary cancellation. No model is involved.

Usage:
    python3 scripts/ci_capacity_cancel.py --repo OWNER/NAME --run-id ID "codegen (xcuitest)" ...
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ci_annotations

Gh = Callable[[Sequence[str]], str]

ADVICE = "A re-run starts on its own; re-run by hand if it does not."


def _gh(args: Sequence[str]) -> str:
    return subprocess.run(
        ["gh", *args], text=True, capture_output=True, check=True, errors="replace"
    ).stdout


def never_started(job: Mapping[str, Any]) -> bool:
    """Whether the job has no assigned runner and no step that ever began."""
    if job.get("runner_name"):
        return False
    return not any(step.get("started_at") for step in job.get("steps") or [])


def run_jobs(gh: Gh, repo: str, run_id: str) -> list[dict[str, Any]]:
    """Every job of the run, or none when the API cannot say."""
    try:
        listing = ci_annotations.gh_api(
            gh,
            ["--paginate", f"repos/{repo}/actions/runs/{run_id}/jobs", "--jq", ".jobs[] | @json"],
        )
    except subprocess.CalledProcessError:
        print(f"run {run_id}: jobs unreadable, taken as ordinary cancellations", file=sys.stderr)
        return []
    return [json.loads(line) for line in listing.splitlines() if line.strip()]


def capacity_cancelled(gh: Gh, repo: str, run_id: str, names: Sequence[str]) -> list[str]:
    """The named jobs that never started because no hosted runner acquired them, in `names` order."""
    wanted = set(names)
    jobs = {job["name"]: job for job in run_jobs(gh, repo, run_id) if job.get("name") in wanted}
    found = []
    for name in dict.fromkeys(names):
        job = jobs.get(name)
        if job is None or not never_started(job):
            continue
        text = ci_annotations.messages(gh, repo, job.get("id"))
        if text is not None and ci_annotations.CAPACITY_ANNOTATION in text:
            found.append(name)
    return found


def report(names: Sequence[str]) -> str:
    """The `::error::` lines for the jobs that never started."""
    return "\n".join(
        f"::error::{name} never started: hosted-runner capacity. {ADVICE}" for name in names
    )


def main(argv: Sequence[str] | None = None, *, gh: Gh = _gh) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--repo", required=True, help="owner/name")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("jobs", nargs="*", help="display names of the jobs that reported cancelled")
    args = parser.parse_args(argv)
    names = capacity_cancelled(gh, args.repo, args.run_id, args.jobs)
    if not names:
        return 0
    print(report(names))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        lines = "".join(f"- `{name}` never started: hosted-runner capacity.\n" for name in names)
        with Path(summary).open("a", encoding="utf-8") as handle:
            handle.write(f"### E2E (iOS): runner capacity\n\n{lines}\n{ADVICE}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
