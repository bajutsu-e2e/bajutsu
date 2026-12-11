#!/usr/bin/env python3
"""Check the mechanical pull request conventions: commit subjects, the PR title, the branch.

Usage, from the project root:

    python3 .bagu/lib/pr_lint.py                    every check against origin/<default branch>
    python3 .bagu/lib/pr_lint.py --title-only       the PR title in $PR_TITLE (CI)
    python3 .bagu/lib/pr_lint.py --commit-msg FILE  one commit message (the commit-msg hook)
    python3 .bagu/lib/pr_lint.py --branch-id BRANCH print the proposal id a branch encodes

Settings: `pr.types`, `pr.scopes`, `pr.scope_optional`, `pr.title_max`, `pr.title_pattern`,
`pr.id_prefix` / `pr.id_digits` (falling back to `proposals.prefix` / `proposals.digits` with the
proposals pack), and `branches.prefix`. A subject is `type(scope): summary`; only the types in
`pr.scope_optional` may omit the scope. Exit status is non-zero only on a clear mechanical
violation; reminders never fail.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bagu_config import Config, ConfigError, find_root, load, pr_id  # noqa: E402

# Commits git writes itself, about other commits: a hook must let them through unchanged.
_SKIP_COMMIT_RE = re.compile(r"^(Merge |Revert |fixup! |squash! |amend! )")
_SCOPE = r"\(([a-z0-9,_./-]+)\)"

# Path signals for the behavior-without-test reminder. A heuristic, so it only ever reminds.
_CODE_SUFFIXES = frozenset(
    {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java", ".kt", ".swift",
     ".rb", ".php", ".c", ".cc", ".cpp", ".h", ".hpp", ".cs", ".scala", ".ex", ".exs", ".sh"}
)
_TEST_DIRS = frozenset({"test", "tests", "__tests__", "spec", "specs", "testing"})
_TEST_NAME_RE = re.compile(r"(^test_|_test\.|\.test\.|\.spec\.|Tests?\.[a-z]+$)")


@dataclass(frozen=True)
class Rules:
    """The settings the checks read, resolved once from the configuration."""

    types: tuple[str, ...]
    title_max: int
    branch_prefix: str
    default_branch: str
    id_prefix: str | None  # None when titles carry no id
    id_digits: int = 4
    scopes: tuple[str, ...] = ()  # empty allows any scope
    scope_optional: tuple[str, ...] = ("docs",)
    title_pattern: str = ""

    @classmethod
    def from_config(cls, config: Config) -> Rules:
        prefix, digits = pr_id(config.data)
        return cls(
            types=tuple(config.get("pr.types")),
            title_max=config.get("pr.title_max"),
            branch_prefix=config.get("branches.prefix"),
            default_branch=config.get("project.default_branch"),
            id_prefix=prefix or None,
            id_digits=digits or 4,
            scopes=tuple(config.get("pr.scopes")),
            scope_optional=tuple(config.get("pr.scope_optional")),
            title_pattern=config.get("pr.title_pattern"),
        )

    def subject_re(self) -> re.Pattern[str]:
        required = [t for t in self.types if t not in self.scope_optional]
        optional = [t for t in self.types if t in self.scope_optional]
        parts = []
        if required:
            parts.append(rf"(?:{'|'.join(map(re.escape, required))}){_SCOPE}")
        if optional:
            parts.append(rf"(?:{'|'.join(map(re.escape, optional))})(?:{_SCOPE})?")
        if not parts:
            raise ConfigError("`pr.types` is empty")
        return re.compile(rf"^(?:{'|'.join(parts)}): \S.*$")

    def subject_problem(self, subject: str) -> str | None:
        """Why a subject breaks the form or names a scope outside `pr.scopes`, or None."""
        match = self.subject_re().match(subject)
        if not match:
            return "not `type(scope): summary`"
        scope = next((g for g in match.groups() if g is not None), None)
        if self.scopes and scope is not None:
            unknown = [s for s in scope.split(",") if s not in self.scopes]
            if unknown:
                return f"scope {', '.join(unknown)} is not one of {', '.join(self.scopes)}"
        return None

    def id_from_ref(self, ref: str) -> str | None:
        """The proposal id a branch name encodes (`<prefix>p-0012-slug` -> `P-0012`), or None.

        The id must open a path segment, so `fix/deep-0012` never reads as an id.
        """
        if self.id_prefix is None:
            return None
        pattern = rf"(?:^|/){re.escape(self.id_prefix)}-(\d{{{self.id_digits}}})(?![0-9])"
        match = re.search(pattern, ref, re.IGNORECASE)
        return f"{self.id_prefix}-{match.group(1)}" if match else None

    def title_prefix_re(self) -> re.Pattern[str] | None:
        if self.id_prefix is None:
            return None
        return re.compile(rf"^\[{re.escape(self.id_prefix)}-\d{{{self.id_digits}}}\] ")


def bad_commit_subjects(rules: Rules, subjects: list[str]) -> list[str]:
    """The subjects, in input order, that are not conventional scoped subjects."""
    return [s for s in subjects if rules.subject_problem(s) is not None]


def commit_msg_problem(rules: Rules, message: str) -> str | None:
    """The problem with a commit message's subject, or None when it is fine or not gated.

    The subject is the first line that is neither blank nor a `#` comment. Merge, revert, fixup,
    squash, and empty messages are never gated.
    """
    subject = next(
        (ln for ln in message.splitlines() if ln.strip() and not ln.lstrip().startswith("#")), ""
    )
    if not subject or _SKIP_COMMIT_RE.match(subject):
        return None
    problem = rules.subject_problem(subject)
    if problem is None:
        return None
    return f"commit subject is {problem} (types: {', '.join(rules.types)}): {subject!r}"


def pr_title_problems(rules: Rules, title: str, branch_id: str | None) -> list[str]:
    """Every PR-title violation, in order; empty when the title is well formed.

    Args:
        branch_id: The proposal id the branch encodes. When set, the title must lead with
            exactly `[<id>] `, which catches both a missing prefix and one copied from elsewhere.
    """
    problems: list[str] = []
    prefix_re = rules.title_prefix_re()
    prefix = prefix_re.match(title) if prefix_re else None
    body = title[prefix.end() :] if prefix else title
    form = rules.subject_problem(body)
    if form is not None:
        problems.append(f"PR title must be a conventional subject such as `feat(scope): summary` ({form}): {title!r}")
    if rules.title_max and len(title) > rules.title_max:
        problems.append(f"PR title is {len(title)} characters; the limit is {rules.title_max}")
    if rules.title_pattern and not re.search(rules.title_pattern, title):
        problems.append(f"PR title must match `pr.title_pattern` ({rules.title_pattern}): {title!r}")
    if branch_id is not None and not title.startswith(f"[{branch_id}] "):
        problems.append(f"branch encodes {branch_id}; the PR title must start with '[{branch_id}] ': {title!r}")
    return problems


def _is_test_path(path: str) -> bool:
    parts = path.split("/")
    return bool(_TEST_DIRS.intersection(p.lower() for p in parts[:-1])) or bool(
        _TEST_NAME_RE.search(parts[-1])
    )


def behavior_without_test(paths: list[str]) -> bool:
    """Whether the diff changes source code while touching no test file (a reminder, never a gate)."""
    code = [p for p in paths if Path(p).suffix in _CODE_SUFFIXES and not p.startswith(".")]
    changed_code = any(not _is_test_path(p) for p in code)
    changed_tests = any(_is_test_path(p) for p in paths)
    return changed_code and not changed_tests


def _git_lines(args: list[str]) -> list[str]:
    result = subprocess.run(["git", *args], capture_output=True, text=True, check=False)
    if result.returncode != 0:
        # An empty list would print a false "all clear" without having checked anything.
        raise SystemExit(f"pr_lint: `git {' '.join(args)}` failed: {result.stderr.strip()}")
    return [line for line in result.stdout.splitlines() if line]


def _title_only(rules: Rules) -> int:
    title = os.environ.get("PR_TITLE")
    if not title:
        raise SystemExit("pr_lint --title-only: PR_TITLE is not set")
    problems = pr_title_problems(rules, title, rules.id_from_ref(os.environ.get("HEAD_REF", "")))
    if problems:
        print("pr_lint: PR title violation(s):", file=sys.stderr)
        for p in problems:
            print(f"  {p}", file=sys.stderr)
        return 1
    print("pr_lint: PR title OK.")
    return 0


def _commit_msg(rules: Rules, path: str) -> int:
    try:
        # A non-UTF-8 message degrades to a pass-through; never block a commit on the hook's own failure.
        message = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return 0
    problem = commit_msg_problem(rules, message)
    if problem is None:
        return 0
    print(f"commit-msg: {problem}", file=sys.stderr)
    example = next((t for t in rules.types if t not in rules.scope_optional), rules.types[0])
    print(f"  Write a subject such as `{example}(scope): summary`.", file=sys.stderr)
    return 1


def _full(rules: Rules) -> int:
    base = f"origin/{rules.default_branch}"
    subjects = _git_lines(["log", "--format=%s", f"{base}..HEAD"])
    # Three dots diff against the merge base, so others' merged work never counts as ours.
    paths = _git_lines(["diff", "--name-only", f"{base}...HEAD"])
    head_ref = os.environ.get("HEAD_REF") or (_git_lines(["rev-parse", "--abbrev-ref", "HEAD"]) or [""])[0]
    branch_id = rules.id_from_ref(head_ref)
    violations: list[str] = []
    reminders: list[str] = []

    subjects = [s for s in subjects if not _SKIP_COMMIT_RE.match(s)]
    bad = bad_commit_subjects(rules, subjects)
    if bad:
        violations.append("commit subject(s) not `type(scope): summary`:")
        violations.extend(f"    {s} ({rules.subject_problem(s)})" for s in bad)
    title = os.environ.get("PR_TITLE")
    if title is not None:
        violations.extend(pr_title_problems(rules, title, branch_id))
    elif branch_id is not None:
        reminders.append(f"branch encodes {branch_id}; the PR title must start with '[{branch_id}] '.")
    if rules.branch_prefix and head_ref not in ("HEAD", "") and not head_ref.startswith(rules.branch_prefix):
        reminders.append(f"agent branches start with `{rules.branch_prefix}`; this one is `{head_ref}`.")
    if behavior_without_test(paths):
        reminders.append("source code changed but no test file did: add or adjust a test.")

    if violations:
        print("pr_lint: violation(s):", file=sys.stderr)
        for v in violations:
            print(f"  {v}", file=sys.stderr)
    if reminders:
        print("pr_lint: reminder(s) (advisory):")
        for r in reminders:
            print(f"  {r}")
    if not violations and not reminders:
        print("pr_lint: commit subjects conventional; no reminders.")
    return 1 if violations else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--title-only", action="store_true", help="check $PR_TITLE against $HEAD_REF")
    group.add_argument("--commit-msg", metavar="FILE", help="check one commit message file")
    group.add_argument("--branch-id", metavar="BRANCH", help="print the proposal id BRANCH encodes")
    args = parser.parse_args(argv)
    try:
        rules = Rules.from_config(load(find_root(Path.cwd())))
    except ConfigError as exc:
        print(f"pr_lint: {exc}", file=sys.stderr)
        # A hook must never block a commit on its own failure.
        return 0 if args.commit_msg is not None else 2
    if args.title_only:
        return _title_only(rules)
    if args.commit_msg is not None:
        return _commit_msg(rules, args.commit_msg)
    if args.branch_id is not None:
        found = rules.id_from_ref(args.branch_id)
        if found:
            print(found)
        return 0 if found else 1
    return _full(rules)


if __name__ == "__main__":
    sys.exit(main())
