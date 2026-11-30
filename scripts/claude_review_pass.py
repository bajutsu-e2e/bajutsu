"""Bound how often the advisory Claude review runs on one pull request, and what each pass covers.

A reviewer asked to "find everything" never runs out of findings, so the review cannot end on its
own silence. This script ends it instead: the first pass reads the whole diff, the second reads only
what changed since the first, and later requests are skipped unless someone asks for
``@claude review full``. The state lives in one bot comment on the pull request.

``plan`` runs before the review and ``record`` after it, both from
``.github/workflows/claude-review.yml``.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gh_cli

MAX_PASSES = 2
MARKER = "<!-- bajutsu-claude-review:passes"
DELTA_PATH = Path(".claude-review/delta.diff")

_LEDGER = re.compile(re.escape(MARKER) + r" count=(\d+) sha=([0-9a-f]+) -->")
# Anchored to a line start, so a sentence that only mentions the override does not trigger it.
_FULL_REQUEST = re.compile(r"^[ \t]*@claude review full\b", re.MULTILINE)

_FULL_SCOPE = (
    "This is a full pass. Review the ENTIRE diff exhaustively and raise every finding at once, "
    "because no later pass will look at unchanged lines again."
)


@dataclass(frozen=True)
class Ledger:
    """What earlier passes covered: how many ran, and the head commit the last one saw."""

    count: int
    sha: str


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
            return Ledger(int(match[1]), match[2])
    return None


def decide(
    ledger: Ledger | None, finding_shas: Sequence[str], head: str, comment_body: str
) -> Plan:
    """Choose what this run reviews.

    Args:
        finding_shas: The commit of each Claude finding already posted, oldest first. A pull request
            reviewed before the ledger existed counts as having had one pass.
        comment_body: The requesting comment, empty for the automatic open/reopen run.
    """
    if ledger is None and finding_shas:
        ledger = Ledger(1, finding_shas[-1])
    count = ledger.count if ledger else 0
    base = ledger.sha if ledger else ""
    if ledger is None or _FULL_REQUEST.search(comment_body):
        return Plan("full", count, base)
    if count >= MAX_PASSES:
        return Plan("skip", count, base, f"the limit of {MAX_PASSES} passes is reached")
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
            f"This is a verification pass, the last one. The changes since commit {plan.base} could "
            f"not be fetched, so the whole pull request diff is in scope. {floor}, and no "
            "prose-quality findings."
        )
    return (
        f"This is a verification pass, the last one. Read {DELTA_PATH} for the changes since commit "
        f"{plan.base}, and comment only on lines that appear both there and in the pull request diff. "
        f"{floor} that those changes introduced, including a fix of an earlier finding that is "
        "wrong. Post no prose-quality findings and nothing on unchanged lines."
    )


def ledger_body(ledger: Ledger, prefix: str, note: str = "") -> str:
    """The comment that stores the ledger and tells the author what happens next."""
    if ledger.count >= MAX_PASSES:
        outlook = "Further `@claude review` requests are skipped"
    else:
        outlook = "The next `@claude review` checks only what changed since then"
    text = (
        f"{prefix} has run {ledger.count} review pass(es), the latest at {ledger.sha}. "
        f"{outlook}; `@claude review full` forces a full pass."
    )
    if note:
        text += f" This request was skipped because {note}."
    return f"{MARKER} count={ledger.count} sha={ledger.sha} -->\n{text}"


def _bot_comments(repo: str, pr: str) -> list[tuple[str, str]]:
    """``(id, body)`` of the workflow's own ledger comments, so a human quoting one is ignored."""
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
    return [(str(r["id"]), r["body"]) for r in rows if r["body"].startswith(MARKER)]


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


def _plan(env: Mapping[str, str]) -> None:
    repo, pr, prefix = env["REPO"], env["PR"], env["FINDING_PREFIX"]
    head = gh_cli.run(
        ["pr", "view", pr, "--repo", repo, "--json", "headRefOid", "--jq", ".headRefOid"],
        capture=True,
    ).strip()
    ledger = parse_ledger([body for _, body in _bot_comments(repo, pr)])
    shas = [] if ledger else _finding_shas(repo, pr, prefix)
    plan = decide(ledger, shas, head, env.get("COMMENT_BODY", ""))
    has_delta = plan.mode == "verify" and _write_delta(repo, plan.base, head)
    if plan.mode == "skip":
        print(f"::notice::Claude review skipped because {plan.reason}.")
    _write_outputs(
        {
            "mode": plan.mode,
            "count": str(plan.count),
            "base": plan.base,
            "head": head,
            "reason": plan.reason,
            "scope_section": scope_section(plan, has_delta=has_delta),
        },
        env["GITHUB_OUTPUT"],
    )


def _record(env: Mapping[str, str]) -> None:
    repo, pr = env["REPO"], env["PR"]
    if env["MODE"] == "skip":
        ledger, note = Ledger(int(env["COUNT"]), env["BASE"]), env["REASON"]
    else:
        ledger, note = Ledger(int(env["COUNT"]) + 1, env["HEAD_SHA"]), ""
    old = [comment_id for comment_id, _ in _bot_comments(repo, pr)]
    # Post before deleting: losing the ledger would restart the count. Re-creating rather than
    # editing puts the explanation at the latest request's point in the timeline.
    body = ledger_body(ledger, env["FINDING_PREFIX"], note)
    gh_cli.run(["api", f"repos/{repo}/issues/{pr}/comments", "-f", f"body={body}"], capture=True)
    for comment_id in old:
        gh_cli.run_allow_failure(
            ["api", "-X", "DELETE", f"repos/{repo}/issues/comments/{comment_id}"]
        )


def main(argv: Sequence[str] | None = None) -> None:
    """Run the ``plan`` or ``record`` half, reading its inputs from the workflow's environment."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "record"))
    command = parser.parse_args(argv).command
    (_plan if command == "plan" else _record)(os.environ)


if __name__ == "__main__":
    main()
