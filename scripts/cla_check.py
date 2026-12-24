#!/usr/bin/env python3
"""Decide whether a pull request's contributors have signed the CLA, and record a signature.

Two entry points share one decision:

- `check` runs on `pull_request_target`. It exits 1 and keeps one comment current when someone
  who must sign has not.
- `sign` runs on `issue_comment`. A comment holding the signing phrase records the commenter in
  the signatures file, then re-runs the pull request's last `check` so the required status turns
  green without a new commit.

Who must sign follows from what GitHub authenticates, never from what a commit claims. The PR
author's login and account id come from the API, so the PR author must always be on record unless
exempt. A commit's author name and email are free text anyone can forge, so they only add people
who must sign (when they resolve to an account); an agent identity is never a way to skip the PR
author. Exempt as PR author: the listed bots and the steering committee. The agent identity is
skipped only as a commit author.

The file lives on its own branch, so a signature is a commit there. No model is involved: the
result is a pure function of the PR and the file.

Usage:
    python3 scripts/cla_check.py check --repo OWNER/NAME --pr N
    python3 scripts/cla_check.py sign --repo OWNER/NAME --pr N --comment-id ID
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

Gh = Callable[[Sequence[str]], str]

SIGNATURES_BRANCH = "cla-signatures"
SIGNATURES_PATH = "signatures/cla.json"
AGREEMENT_PATH = "CLA.md"
# The agreement's version is a line a person edits when the terms change, so a typo fix keeps every
# signature while a new text asks everyone to sign again.
VERSION_LINE = re.compile(r"^Version:[ \t]*(\S.*?)[ \t]*$", re.MULTILINE)
SIGN_PHRASE = "I have read the CLA and I agree to its terms."
# Marks the one comment this script keeps current, so a rerun edits it and never adds a second.
MARKER = "<!-- bajutsu-cla -->"

# Authenticated accounts that never sign: automation, and the steering committee. Removing a
# member from the committee removes the handle here in the same change.
EXEMPT_LOGINS = frozenset(
    {
        "dependabot[bot]",
        "bajutsu-approver-bot[bot]",
        "bajutsu-automation-bot[bot]",
        "github-actions[bot]",
        "0x0c",
        "paihu",
        "hirosassa",
    }
)
# The agent identity on commits it makes for a person: GitHub resolves its noreply email to the
# `claude` account, and the name is free text for a commit with no account. Either removes only
# that commit author from the people who must sign, never the PR author, so neither is exempt as
# a PR author.
AGENT_COMMIT_IDS = frozenset({81847})
AGENT_COMMIT_NAMES = frozenset({"claude"})

_RETRIES = 3
# Stands in for the PR author when GitHub reports none, so a PR never passes with nobody on record.
NO_PR_AUTHOR = "(pull request author unknown)"
BOT_COMMENTER = "github-actions[bot]"


@dataclass(frozen=True)
class Person:
    """A GitHub account that must sign: the stable id plus the login to show."""

    id: int
    login: str


@dataclass(frozen=True)
class Verdict:
    """The outcome of a check: who still has to sign, and who cannot because they have no account."""

    missing: tuple[Person, ...]
    unresolved: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return not self.missing and not self.unresolved


def _gh(args: Sequence[str]) -> str:
    return subprocess.run(
        ["gh", *args], text=True, capture_output=True, check=True, errors="replace"
    ).stdout


def is_signing_comment(body: str) -> bool:
    """Whether a comment is exactly the signing phrase, ignoring case and surrounding space."""
    return body.strip().casefold() == SIGN_PHRASE.casefold()


def is_exempt(login: str) -> bool:
    return login.casefold() in {name.casefold() for name in EXEMPT_LOGINS}


def required_signers(
    pr_author: Person | None, commit_authors: Sequence[tuple[Person | None, str]]
) -> tuple[list[Person], list[str]]:
    """The people who must be on record, and the commit author names that map to no account.

    `pr_author` is `None` when GitHub did not report one. A commit author is `(account, name)`.
    An exempt PR author exempts the whole PR: a committee member answers for what they push. The
    PR author is otherwise always required, so forged commit authors cannot empty the list.
    """
    if pr_author is not None and is_exempt(pr_author.login):
        return [], []
    people: dict[int, Person] = {}
    unresolved: list[str] = []
    if pr_author is None:
        unresolved.append(NO_PR_AUTHOR)
    else:
        people[pr_author.id] = pr_author
    for account, name in commit_authors:
        if account is not None:
            if not is_exempt(account.login) and account.id not in AGENT_COMMIT_IDS:
                people.setdefault(account.id, account)
        elif name.casefold() not in AGENT_COMMIT_NAMES and name not in unresolved:
            unresolved.append(name)
    return list(people.values()), unresolved


def decide(
    pr_author: Person | None,
    commit_authors: Sequence[tuple[Person | None, str]],
    signed_ids: set[int],
) -> Verdict:
    """Combine the required signers with the signatures on file."""
    required, unresolved = required_signers(pr_author, commit_authors)
    missing = tuple(person for person in required if person.id not in signed_ids)
    return Verdict(missing, tuple(unresolved))


def _safe(name: str) -> str:
    """A commit author name made safe to show in a code span of a comment the bot posts."""
    cleaned = "".join(ch for ch in name if ch.isprintable() and ch != "`").strip()[:64]
    return cleaned or "(empty name)"


def render_comment(verdict: Verdict, repo: str, version: str) -> str:
    """The text of the one status comment; the agreement link is absolute because a PR resolves none."""
    if verdict.ok:
        return f"{MARKER}\nAll contributors of this pull request have signed the CLA."
    link = f"https://github.com/{repo}/blob/HEAD/{AGREEMENT_PATH}"
    lines = [
        MARKER,
        f"Every contributor must sign the [CLA]({link}) once for each version. This is version `{version}`.",
    ]
    if verdict.missing:
        names = ", ".join(f"@{p.login}" for p in verdict.missing)
        lines += [
            "",
            f"Still to sign: {names}.",
            "To sign, post a comment with exactly this text:",
            "",
            f"> {SIGN_PHRASE}",
        ]
    if verdict.unresolved:
        names = ", ".join(f"`{_safe(n)}`" for n in verdict.unresolved)
        lines += [
            "",
            f"No GitHub account is linked to this author: {names}.",
            "Link the commit email to a GitHub account or rewrite the commit author, then push again.",
        ]
    return "\n".join(lines)


def _paged(gh: Gh, path: str) -> list[dict[str, Any]]:
    out = gh(["api", "--paginate", "--slurp", f"{path}?per_page=100"])
    pages = json.loads(out)
    return [item for page in pages for item in page]


def _person(raw: dict[str, Any] | None) -> Person | None:
    if not raw or raw.get("id") is None or not raw.get("login"):
        return None
    return Person(int(raw["id"]), str(raw["login"]))


def agreement_version(gh: Gh, repo: str) -> str:
    """The `Version:` line of the default branch's `CLA.md`; a missing line fails loudly.

    A guess here would count signatures against the wrong text, so an unreadable version stops the
    check instead.
    """
    info = json.loads(gh(["api", f"repos/{repo}/contents/{AGREEMENT_PATH}"]))
    match = VERSION_LINE.search(base64.b64decode(info["content"]).decode())
    if match is None:
        raise RuntimeError(f"{AGREEMENT_PATH} has no `Version:` line")
    return match.group(1)


def read_signatures(
    gh: Gh, repo: str, version: str | None = None
) -> tuple[set[int], str | None, dict[str, Any]]:
    """`(signed ids, blob sha, document)`; an absent file or branch is an empty record.

    With `version`, only entries that name it count as signed. The document keeps every entry, so
    the record of an earlier version stays.
    """
    try:
        raw = gh(["api", f"repos/{repo}/contents/{SIGNATURES_PATH}?ref={SIGNATURES_BRANCH}"])
    except subprocess.CalledProcessError as exc:
        if "404" in (exc.stderr or "") or "Not Found" in (exc.stderr or ""):
            return set(), None, {"signedContributors": []}
        raise
    info = json.loads(raw)
    doc = json.loads(base64.b64decode(info["content"]).decode())
    ids = {
        int(entry["id"])
        for entry in doc.get("signedContributors", [])
        if version is None or entry.get("version") == version
    }
    return ids, str(info["sha"]), doc


def check(gh: Gh, repo: str, pr: int) -> Verdict:
    """Evaluate a pull request, keep its comment current, and return the verdict."""
    info = json.loads(gh(["api", f"repos/{repo}/pulls/{pr}"]))
    pr_author = _person(info.get("user"))
    commits = _paged(gh, f"repos/{repo}/pulls/{pr}/commits")
    authors = [
        (_person(c.get("author")), str((c.get("commit", {}).get("author") or {}).get("name", "")))
        for c in commits
    ]
    version = agreement_version(gh, repo)
    signed, _, _ = read_signatures(gh, repo, version)
    verdict = decide(pr_author, authors, signed)
    _upsert_comment(gh, repo, pr, render_comment(verdict, repo, version), quiet=verdict.ok)
    return verdict


def _upsert_comment(gh: Gh, repo: str, pr: int, body: str, *, quiet: bool) -> None:
    """Edit the marked comment, or add it; a passing PR that never had one gets none."""
    existing = [
        c
        for c in _paged(gh, f"repos/{repo}/issues/{pr}/comments")
        if (c.get("user") or {}).get("login") == BOT_COMMENTER
        and (c.get("body") or "").startswith(MARKER)
    ]
    if existing:
        gh(
            [
                "api",
                "-X",
                "PATCH",
                f"repos/{repo}/issues/comments/{existing[0]['id']}",
                "-f",
                f"body={body}",
            ]
        )
    elif not quiet:
        gh(["api", f"repos/{repo}/issues/{pr}/comments", "-f", f"body={body}"])


def _agreement_commit(gh: Gh, repo: str) -> str:
    out = gh(["api", f"repos/{repo}/commits?path={AGREEMENT_PATH}&per_page=1", "--jq", ".[0].sha"])
    return out.strip() or "unknown"


def _ensure_branch(gh: Gh, repo: str) -> None:
    """Create the signatures branch with no parent, holding an empty record, when it is absent."""
    try:
        gh(["api", f"repos/{repo}/git/ref/heads/{SIGNATURES_BRANCH}"])
    except subprocess.CalledProcessError as exc:
        stderr = exc.stderr or ""
        if "404" not in stderr and "Not Found" not in stderr:
            raise
    else:
        return
    content = json.dumps({"signedContributors": []}, indent=2) + "\n"
    tree = json.loads(
        gh(
            [
                "api",
                f"repos/{repo}/git/trees",
                "-f",
                "tree[][path]=" + SIGNATURES_PATH,
                "-f",
                "tree[][mode]=100644",
                "-f",
                "tree[][type]=blob",
                "-f",
                f"tree[][content]={content}",
            ]
        )
    )
    commit = json.loads(
        gh(
            [
                "api",
                f"repos/{repo}/git/commits",
                "-f",
                "message=chore(cla): start the signatures record",
                "-f",
                f"tree={tree['sha']}",
            ]
        )
    )
    gh(
        [
            "api",
            f"repos/{repo}/git/refs",
            "-f",
            f"ref=refs/heads/{SIGNATURES_BRANCH}",
            "-f",
            f"sha={commit['sha']}",
        ]
    )


def record_signature(gh: Gh, repo: str, person: Person, comment_url: str, now: datetime) -> bool:
    """Append `person` to the file; `False` when already there. Retries a lost write race."""
    _ensure_branch(gh, repo)
    version = agreement_version(gh, repo)
    commit = _agreement_commit(gh, repo)
    for _ in range(_RETRIES):
        ids, sha, doc = read_signatures(gh, repo, version)
        if person.id in ids:
            return False
        doc.setdefault("signedContributors", []).append(
            {
                "id": person.id,
                "login": person.login,
                "signedAt": now.isoformat(timespec="seconds"),
                "version": version,
                "agreement": commit,
                "comment": comment_url,
            }
        )
        body = base64.b64encode((json.dumps(doc, indent=2) + "\n").encode()).decode()
        args = [
            "api",
            "-X",
            "PUT",
            f"repos/{repo}/contents/{SIGNATURES_PATH}",
            "-f",
            f"message=chore(cla): {person.login} signs",
            "-f",
            f"content={body}",
            "-f",
            f"branch={SIGNATURES_BRANCH}",
        ]
        if sha:
            args += ["-f", f"sha={sha}"]
        try:
            gh(args)
        except subprocess.CalledProcessError as exc:
            stderr = exc.stderr or ""
            print(f"::warning::signature write refused: {stderr.strip()}", file=sys.stderr)
            # Only a stale blob sha is a race worth retrying; a rule violation never clears.
            if "rule violation" in stderr.lower() or (
                "does not match" not in stderr and "409" not in stderr
            ):
                raise
        else:
            return True
    raise RuntimeError("could not record the signature after repeated write conflicts")


def sign(gh: Gh, repo: str, pr: int, comment_id: str, *, now: datetime | None = None) -> bool:
    """Record the commenter when the comment is the phrase, then re-run the PR's last check."""
    comment = json.loads(gh(["api", f"repos/{repo}/issues/comments/{comment_id}"]))
    person = _person(comment.get("user"))
    if person is None or not is_signing_comment(str(comment.get("body", ""))):
        return False
    record_signature(gh, repo, person, str(comment.get("html_url", "")), now or datetime.now(UTC))
    _rerun_check(gh, repo, pr)
    return True


def _rerun_check(gh: Gh, repo: str, pr: int) -> None:
    """Re-run the last `check` run of the PR's branch so its required status is recomputed."""
    head = json.loads(gh(["api", f"repos/{repo}/pulls/{pr}"]))["head"]
    runs = json.loads(
        gh(
            [
                "api",
                f"repos/{repo}/actions/workflows/cla.yml/runs?event=pull_request_target"
                f"&head_sha={head['sha']}&per_page=1",
            ]
        )
    )["workflow_runs"]
    if not runs:
        print(f"::warning::no `CLA` run to re-run for pull request {pr}; push or reopen it")
        return
    try:
        gh(["api", "-X", "POST", f"repos/{repo}/actions/runs/{runs[0]['id']}/rerun"])
    except subprocess.CalledProcessError as exc:
        print(f"::warning::re-run refused: {(exc.stderr or '').strip()}")


def main(argv: Sequence[str] | None = None, *, gh: Gh = _gh) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = parser.add_subparsers(dest="mode", required=True)
    for name in ("check", "sign"):
        p = sub.add_parser(name)
        p.add_argument("--repo", required=True, help="owner/name")
        p.add_argument("--pr", required=True, type=int)
        if name == "sign":
            p.add_argument("--comment-id", required=True)
    args = parser.parse_args(argv)
    try:
        if args.mode == "check":
            verdict = check(gh, args.repo, args.pr)
            if not verdict.ok:
                print("::error::Contributors of this pull request have not signed the CLA.")
                return 1
            return 0
        if not sign(gh, args.repo, args.pr, args.comment_id):
            print("::warning::The comment is not exactly the signing phrase; nothing was recorded.")
    except RuntimeError as exc:
        print(f"::error::{exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
