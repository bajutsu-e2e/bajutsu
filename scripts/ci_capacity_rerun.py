#!/usr/bin/env python3
"""Re-run one job of a finished run that GitHub never started for lack of runner capacity.

`scripts/ci_capacity_cancel.py` names such a job; this script acts on the name. A job qualifies when
it is `cancelled`, has no runner and no started step, and carries the "not acquired by Runner"
annotation. Only one job is re-run per call, through the single-job endpoint, which re-runs only
the starved job and its dependents and never a job whose failure is real; a community report says
GitHub refuses a second job of an older attempt. When the re-run's completion fires the workflow again, the next qualifying job is picked up then; that is unconfirmed for a `GITHUB_TOKEN` re-run, and if it does not, each run gets one automatic retry. The attempt cap is a ceiling on a run's attempts whatever their origin, manual re-runs included; it ends a persistent shortage once the event does refire.

The run must still be current: both E2E workflows cancel an in-progress run of the same ref, and a
re-run of a stale run could cancel the run of a newer push, so a run whose `head_sha` is no longer
its branch's head is left alone, and so is one whose head cannot be read.

It never fails on an API or payload error: a refused re-run is a warning and an unreadable read
re-runs nothing, because a retry helper that turns red adds a second
failure to the one it tried to fix. No model is involved.

Usage:
    python3 scripts/ci_capacity_rerun.py --repo OWNER/NAME --run-id ID --run-attempt N \\
        --head-sha SHA --head-branch BRANCH
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ci_annotations
import ci_capacity_cancel as cancel

MAX_ATTEMPTS = 5


def _gh(args: Sequence[str]) -> str:
    return subprocess.run(
        ["gh", *args], text=True, capture_output=True, check=True, errors="replace"
    ).stdout


def first_capacity_cancelled(gh: cancel.Gh, repo: str, run_id: str) -> tuple[int, str] | None:
    """The `(id, name)` of the first cancelled job that never started for capacity, if any."""
    for job in cancel.run_jobs(gh, repo, run_id):
        if job.get("conclusion") != "cancelled" or not cancel.never_started(job):
            continue
        text = ci_annotations.messages(gh, repo, job.get("id"))
        if text is not None and ci_annotations.CAPACITY_ANNOTATION in text:
            return int(job["id"]), str(job.get("name"))
    return None


def is_current(gh: cancel.Gh, repo: str, branch: str, sha: str) -> bool:
    """Whether `sha` is still the head of `branch`; an unreadable head counts as stale."""
    try:
        head = ci_annotations.gh_api(
            gh, [f"repos/{repo}/git/ref/heads/{branch}", "--jq", ".object.sha"]
        )
    except subprocess.CalledProcessError:
        return False
    return head.strip() == sha


def main(argv: Sequence[str] | None = None, *, gh: cancel.Gh = _gh) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--repo", required=True, help="owner/name")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--run-attempt", required=True, type=int)
    parser.add_argument("--head-repo", required=True, help="owner/name of the run's head")
    parser.add_argument("--head-sha", required=True)
    parser.add_argument("--head-branch", required=True)
    parser.add_argument("--max-attempts", type=int, default=MAX_ATTEMPTS)
    args = parser.parse_args(argv)
    try:
        found = first_capacity_cancelled(gh, args.repo, args.run_id)
    except (ValueError, KeyError, TypeError) as exc:
        print(f"::warning::run {args.run_id}: jobs payload unreadable ({exc}); re-running nothing")
        return 0
    if found is None:
        return 0
    job_id, name = found
    if args.run_attempt >= args.max_attempts:
        print(
            f"::notice::{name} never started for runner capacity, but run {args.run_id} is at "
            f"attempt {args.run_attempt} of {args.max_attempts}: not re-running."
        )
        return 0
    if args.head_repo != args.repo:
        print(
            f"::notice::{name} never started, but run {args.run_id} comes from a fork: not re-running."
        )
        return 0
    if not is_current(gh, args.repo, args.head_branch, args.head_sha):
        print(
            f"::notice::{name} never started, but run {args.run_id} is no longer its branch's head."
        )
        return 0
    try:
        gh(["api", "--method", "POST", f"repos/{args.repo}/actions/jobs/{job_id}/rerun"])
    except subprocess.CalledProcessError as exc:
        print(f"::warning::re-running {name} failed: {(exc.stderr or '').strip()}")
        return 0
    print(f"::notice::re-ran {name}: it never started for runner capacity.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
