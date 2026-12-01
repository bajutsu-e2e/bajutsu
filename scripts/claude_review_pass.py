"""Bound what each run of the advisory Claude review covers on one pull request.

A reviewer asked to "find everything" never runs out of findings, so re-reading the whole diff on
every push cannot converge. The first pass reads the whole diff. Every later pass reads only what
changed since the previous completed one, and a run with nothing new to read is skipped.
``@claude review full`` asks for the whole diff again. The state lives in one bot comment on the
pull request, the only status comment the review leaves there.

``plan`` runs before the review and marks that comment as in progress; ``report`` runs after it and
writes the outcome. Both run from ``.github/workflows/claude-review.yml``.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gh_cli

# Every status comment starts with this, including the retired no-findings note, so one sweep
# leaves a single comment.
STATUS_PREFIX = "<!-- bajutsu-claude-review:"
MARKER = STATUS_PREFIX + "passes"
DELTA_PATH = Path(".claude-review/delta.diff")

_LEDGER = re.compile(re.escape(MARKER) + r" count=(\d+) sha=([0-9a-f]*)(?: running=(\d+))? -->")
# Anchored to a line start, so a sentence that only mentions the override does not trigger it.
_FULL_REQUEST = re.compile(r"^[ \t]*@claude review full\b", re.MULTILINE)

# Lets a reader tell the review's state at a glance. A skipped or unfinished run carries none,
# because it says nothing about the code.
_RUNNING = "🔄"
_CLEAN = "✅"
_FINDINGS = "⛔️"

_FULL_SCOPE = (
    "This is a full pass. Review the ENTIRE diff exhaustively and raise every finding at once, "
    "because later passes look only at what changed since."
)


@dataclass(frozen=True)
class Ledger:
    """What earlier passes covered: how many ran, and the head commit the last one saw.

    ``running`` is the id of the workflow run reviewing right now, empty when none is.
    """

    count: int
    sha: str
    running: str = ""


@dataclass(frozen=True)
class Plan:
    """The decision for this run. ``mode`` is ``full``, ``verify``, or ``skip``."""

    mode: str
    count: int
    base: str
    reason: str = ""


def parse_ledger(bodies: Sequence[str]) -> Ledger | None:
    """Read the newest ledger from the bot's comment bodies, given oldest first."""
    for body in reversed(bodies):
        if match := _LEDGER.search(body):
            return Ledger(int(match[1]), match[2], match[3] or "")
    return None


def decide(
    ledger: Ledger | None, finding_shas: Sequence[str], head: str, comment_body: str
) -> Plan:
    """Choose what this run reviews.

    Args:
        finding_shas: The commit of each Claude finding already posted, oldest first. A pull request
            reviewed before the ledger existed counts as having had one pass.
        comment_body: The requesting comment, empty for an automatic pull-request run.
    """
    if ledger is None and finding_shas:
        ledger = Ledger(1, finding_shas[-1])
    count = ledger.count if ledger else 0
    base = ledger.sha if ledger else ""
    if count == 0 or _FULL_REQUEST.search(comment_body):
        return Plan("full", count, base)
    if head == base:
        return Plan("skip", count, base, "nothing was pushed since the last pass")
    return Plan("verify", count, base)


def scope_section(plan: Plan, *, has_delta: bool) -> str:
    """The sentence of the review prompt that states what this pass may comment on."""
    if plan.mode != "verify":
        return _FULL_SCOPE
    floor = "Post only a correctness bug, a security hole, or a prime-directive violation"
    if not has_delta:
        # The reviewer's tools cannot diff from an arbitrary commit, so only severity can narrow it.
        return (
            f"This is a verification pass. The changes since commit {plan.base} could "
            f"not be fetched, so the whole pull request diff is in scope. {floor}, and no "
            "prose-quality findings."
        )
    return (
        f"This is a verification pass. Read {DELTA_PATH} for the changes since commit "
        f"{plan.base}, and comment only on lines that appear both there and in the pull request diff. "
        f"{floor} that those changes introduced, including a fix of an earlier finding that is "
        "wrong. Post no prose-quality findings and nothing on unchanged lines."
    )


def status_body(ledger: Ledger, prefix: str, status: str) -> str:
    """The status comment: the hidden ledger, what the latest run did, and what happens next.

    Args:
        status: One line about the latest run.
    """
    if ledger.count:
        outlook = f"The next push or `@claude review` checks only what changed since {ledger.sha}"
    else:
        outlook = "The next push or `@claude review` runs the full pass"
    running = f" running={ledger.running}" if ledger.running else ""
    return (
        f"{MARKER} count={ledger.count} sha={ledger.sha}{running} -->\n"
        f"{prefix} — {status}\n\n"
        f"Review passes so far: {ledger.count}. {outlook}; "
        "`@claude review full` forces a full pass."
    )


def outcome_line(outcome: str, head: str, new: int, total: int, run_url: str) -> str:
    """The status line of a run that has ended.

    Args:
        outcome: The review step's outcome; anything but ``success`` counts no pass.
        new: Findings this run added.
        total: Claude findings now on the pull request.
    """
    run = f"([run]({run_url}))"
    if outcome != "success":
        return f"**Review did not finish** for {head}, so no pass was counted. {run}"
    if new > 0:
        return f"{_FINDINGS} **Reviewed** {head}: {new} new finding(s). {run}"
    # The reviewer suppresses repeats, so earlier findings may still stand.
    earlier = f" {total} earlier Claude finding(s) are on this PR (resolved ones included)."
    return f"{_CLEAN} **Reviewed** {head}: no new findings.{earlier if total else ''} {run}"


def _status_line(body: str, prefix: str) -> str:
    lead = f"{prefix} — "
    return next((line[len(lead) :] for line in body.splitlines() if line.startswith(lead)), "")


def _bot_comments(repo: str, pr: str) -> list[tuple[str, str]]:
    """``(id, body)`` of the workflow's own status comments, so a human quoting one is ignored."""
    out = gh_cli.run(
        [
            "api",
            "--paginate",
            f"repos/{repo}/issues/{pr}/comments",
            "--jq",
            '.[] | select(.user.login == "github-actions[bot]") | {id, body}',
        ],
        capture=True,
    )
    rows = [json.loads(line) for line in out.splitlines() if line]
    return [(str(r["id"]), r["body"]) for r in rows if r["body"].startswith(STATUS_PREFIX)]


def _finding_shas(repo: str, pr: str, prefix: str) -> list[str]:
    out = gh_cli.run(
        [
            "api",
            "--paginate",
            f"repos/{repo}/pulls/{pr}/comments",
            "--jq",
            ".[] | {body, sha: .original_commit_id}",
        ],
        capture=True,
    )
    rows = [json.loads(line) for line in out.splitlines() if line]
    return [r["sha"] for r in rows if r["body"].startswith(prefix)]


def _write_delta(repo: str, base: str, head: str) -> bool:
    result = gh_cli.run_allow_failure(
        [
            "api",
            "-H",
            "Accept: application/vnd.github.diff",
            f"repos/{repo}/compare/{base}...{head}",
        ]
    )
    if result.returncode != 0:
        return False
    DELTA_PATH.parent.mkdir(parents=True, exist_ok=True)
    DELTA_PATH.write_text(result.stdout, encoding="utf-8")
    return True


def _write_outputs(outputs: Mapping[str, str], path: str) -> None:
    with Path(path).open("a", encoding="utf-8") as handle:
        for key, value in outputs.items():
            handle.write(f"{key}={value}\n")


def _delete(repo: str, comment_ids: Sequence[str]) -> None:
    # A concurrent run may already have deleted one, which is the outcome wanted.
    for comment_id in comment_ids:
        gh_cli.run_allow_failure(
            ["api", "-X", "DELETE", f"repos/{repo}/issues/comments/{comment_id}"]
        )


def _post(repo: str, pr: str, body: str, old: Sequence[str]) -> None:
    """Post a fresh status comment, at the current point of the timeline, and drop the old ones."""
    # Post before deleting: losing the ledger would restart the count.
    gh_cli.run(["api", f"repos/{repo}/issues/{pr}/comments", "-f", f"body={body}"], capture=True)
    _delete(repo, old)


def _plan(env: Mapping[str, str]) -> None:
    repo, pr, prefix = env["REPO"], env["PR"], env["FINDING_PREFIX"]
    head = gh_cli.run(
        ["pr", "view", pr, "--repo", repo, "--json", "headRefOid", "--jq", ".headRefOid"],
        capture=True,
    ).strip()
    comments = _bot_comments(repo, pr)
    ledger = parse_ledger([body for _, body in comments])
    shas = _finding_shas(repo, pr, prefix)
    plan = decide(ledger, shas, head, env.get("COMMENT_BODY", ""))
    has_delta = plan.mode == "verify" and _write_delta(repo, plan.base, head)
    _write_outputs(
        {
            "mode": plan.mode,
            "count": str(plan.count),
            "base": plan.base,
            "head": head,
            "reason": plan.reason,
            "finding_count": str(len(shas)),
            "scope_section": scope_section(plan, has_delta=has_delta),
        },
        env["GITHUB_OUTPUT"],
    )
    if plan.mode == "skip":
        print(f"::notice::Claude review skipped because {plan.reason}.")
        return
    kind = "full" if plan.mode == "full" else "verification"
    status = (
        f"{_RUNNING} **Review in progress**: {kind} pass over {head}. ([run]({env['RUN_URL']}))"
    )
    body = status_body(Ledger(plan.count, plan.base, env["RUN_ID"]), prefix, status)
    try:
        _post(repo, pr, body, [comment_id for comment_id, _ in comments])
    except subprocess.CalledProcessError as error:
        # The comment only informs; the review must still run.
        print(f"::warning::Could not post the review status comment: {error.stderr}")


def _report(env: Mapping[str, str]) -> None:
    repo, pr, prefix = env["REPO"], env["PR"], env["FINDING_PREFIX"]
    comments = _bot_comments(repo, pr)
    old = [comment_id for comment_id, _ in comments]
    # Read the count back from the pull request, so an overlapping run's pass is not lost.
    ledger = parse_ledger([body for _, body in comments]) or Ledger(int(env["COUNT"]), env["BASE"])
    other_is_running = ledger.running not in ("", env["RUN_ID"])

    if env["MODE"] == "skip":
        if not other_is_running:
            status = f"**Request skipped** because {env['REASON']}."
            _post(repo, pr, status_body(Ledger(ledger.count, ledger.sha), prefix, status), old)
        return

    if env["OUTCOME"] == "success":
        ledger = Ledger(ledger.count + 1, env["HEAD_SHA"], ledger.running)
    if other_is_running:
        # Keep showing the run still in progress; only the tally changes.
        status = _status_line(comments[-1][1], prefix)
    else:
        total = len(_finding_shas(repo, pr, prefix))
        new = total - int(env["FINDING_COUNT"])
        status = outcome_line(env["OUTCOME"], env["HEAD_SHA"], new, total, env["RUN_URL"])
        ledger = Ledger(ledger.count, ledger.sha)
    # Posted anew rather than edited: a comment cannot be moved, and an edited one would stay above
    # the findings this run added.
    _post(repo, pr, status_body(ledger, prefix, status), old)


def main(argv: Sequence[str] | None = None) -> None:
    """Run the ``plan`` or ``report`` half, reading its inputs from the workflow's environment."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "report"))
    command = parser.parse_args(argv).command
    (_plan if command == "plan" else _report)(os.environ)


if __name__ == "__main__":
    main()
