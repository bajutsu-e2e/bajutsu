#!/usr/bin/env python3
"""Keep one GitHub Issue per on-device lane open while its signal jobs fail on `main` (BE-0561).

A signal job gates nothing, and on a shared-code change it no longer runs on the pull request, so
without this a regression it alone can see would sit unread in the Actions tab. The last job of each
signal workflow hands its `needs` results here: a failure opens the lane's Issue, or comments on the
one already open, and a run where every job succeeded closes it. The decision reads job results
only; no model is involved, and nothing here reaches a scenario's verdict.

The iOS gate workflow's run after a merge reports the same way, as the ``ios-post-merge`` lane.

Environment: ``LANE`` (``ios`` / ``android`` / ``ios-post-merge``), ``WORKFLOW_FILE``,
``GREEN_EVENT`` (the event whose last green run bounds the compare link; ``schedule`` by default),
``NEEDS_JSON`` (``toJSON(needs)``), ``GH_TOKEN``, and the runner's own ``GITHUB_REPOSITORY`` / ``GITHUB_RUN_ID`` / ``GITHUB_SHA`` /
``GITHUB_SERVER_URL``. Standard library only: the job runs the system ``python3``.
"""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable, Mapping, Sequence

Gh = Callable[[Sequence[str]], str]

LABEL = "e2e-signal-failure"
_TITLES = {
    "ios": "[CI signal] iOS signal jobs are failing on main",
    "android": "[CI signal] Android signal jobs are failing on main",
    # The iOS gate jobs a shared-code pull request leaves to the run after its merge. A separate
    # Issue, so a green nightly signal run cannot close it.
    "ios-post-merge": "[CI signal] iOS post-merge jobs are failing on main",
}
# A job killed by its `timeout-minutes` reports `cancelled`, so it counts as a failure; a cancelled
# *run* never reaches this script, because the calling job is guarded on `!cancelled()`.
_FAILED = ("failure", "cancelled")


def _gh(args: Sequence[str]) -> str:
    return subprocess.run(["gh", *args], capture_output=True, text=True, check=True).stdout


def failed_jobs(needs: Mapping[str, Mapping[str, object]]) -> list[str]:
    """The ids of the jobs that failed, from a workflow's ``toJSON(needs)``."""
    return sorted(job for job, fields in needs.items() if fields.get("result") in _FAILED)


def all_succeeded(needs: Mapping[str, Mapping[str, object]]) -> bool:
    """Whether every job ran and passed — a skipped job proves nothing, so it keeps the Issue open."""
    return bool(needs) and all(fields.get("result") == "success" for fields in needs.values())


def issue_title(lane: str) -> str:
    """The title that identifies a lane's Issue, so a later run finds the one already open."""
    return _TITLES[lane]


def _open_issue(gh: Gh, repo: str, title: str) -> int | None:
    listing = gh(
        ["issue", "list", "--repo", repo, "--label", LABEL, "--state", "open",
         "--limit", "100", "--json", "number,title"]
    )  # fmt: skip
    return next((int(i["number"]) for i in json.loads(listing) if i["title"] == title), None)


def _last_green_sha(gh: Gh, repo: str, workflow: str, event: str) -> str | None:
    listing = gh(
        ["run", "list", "--repo", repo, "--workflow", workflow, "--branch", "main",
         "--event", event, "--status", "success", "--limit", "1", "--json", "headSha"]
    )  # fmt: skip
    runs = json.loads(listing)
    return str(runs[0]["headSha"]) if runs else None


def failure_report(
    failed: Sequence[str], run_url: str, repo_url: str, sha: str, green: str | None
) -> str:
    """The text of the Issue body, and of each later comment, for one failing run."""
    lines = [
        f"Failed jobs: {', '.join(f'`{job}`' for job in failed)}",
        "",
        f"- Run: {run_url}",
    ]
    lines.append(f"- Commit: {sha}")
    if green and green != sha:
        lines.append(f"- Changes since the last green run: {repo_url}/compare/{green}...{sha}")
    lines += [
        "",
        "How to respond: [signal job failures]"
        f"({repo_url}/blob/main/docs/contributing/gate-and-ci.md).",
    ]
    return "\n".join(lines)


def report(env: Mapping[str, str], *, gh: Gh = _gh) -> str:
    """Open, update, or close the lane's Issue for one run, and say which happened."""
    lane = env["LANE"]
    repo = env["GITHUB_REPOSITORY"]
    sha = env["GITHUB_SHA"]
    repo_url = f"{env.get('GITHUB_SERVER_URL', 'https://github.com')}/{repo}"
    run_url = f"{repo_url}/actions/runs/{env['GITHUB_RUN_ID']}"
    needs = json.loads(env["NEEDS_JSON"])
    title = issue_title(lane)
    failed = failed_jobs(needs)
    if not failed and not all_succeeded(needs):
        return "unchanged"

    number = _open_issue(gh, repo, title)
    if not failed:
        if number is None:
            return "unchanged"
        gh(
            ["issue", "close", str(number), "--repo", repo,
             "--comment", f"Every job passed: {run_url}"]
        )  # fmt: skip
        return "closed"

    green = _last_green_sha(gh, repo, env["WORKFLOW_FILE"], env.get("GREEN_EVENT", "schedule"))
    body = failure_report(failed, run_url, repo_url, sha, green)
    if number is not None:
        gh(["issue", "comment", str(number), "--repo", repo, "--body", body])
        return "commented"
    gh(
        ["label", "create", LABEL, "--repo", repo, "--force", "--color", "B60205",
         "--description", "An on-device signal job is failing on main (BE-0561)"]
    )  # fmt: skip
    gh(["issue", "create", "--repo", repo, "--title", title, "--label", LABEL, "--body", body])
    return "opened"


def main() -> int:
    print(report(os.environ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
