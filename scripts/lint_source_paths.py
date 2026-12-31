#!/usr/bin/env python3
"""Require every `bajutsu/….py` and `docs/….md` path that a source file cites to exist.

Comments, docstrings, error messages, and config files in Python, Swift, Kotlin, YAML, and Make point
at Python modules and documentation pages by path. Splitting or moving either leaves those pointers
behind, and nothing else reads them.

Markdown files are out of scope as sources (``scripts/lint_docs.py`` owns their paths), though
Markdown pages are checked as targets. ``tests/`` and ``roadmaps/`` name invented or past paths on
purpose, and ``.bagu/`` is vendored and cites the bagu repository's own ``docs/``. A page that
``make docs`` generates is cited before it exists, so it passes.

Run it with ``make lint-source-paths`` (in ``make check``). Pure and offline.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

SKIP_PREFIXES = ("tests/", "roadmaps/", ".bagu/")

# Generated and gitignored, so absent from a fresh checkout.
BUILD_ONLY = frozenset({"docs/api/roadmap.md"})

# A preceding `/` or `.` means the text is a URL or a longer relative path, not a repo-root one.
_PATH_RE = re.compile(r"(?<![\w./-])(?:bajutsu/[\w./-]*\w\.py|docs/[\w./-]*\w\.md)\b")


def tracked_sources(repo: Path) -> list[str]:
    """The repo-relative tracked files this rule covers."""
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=repo, check=True, capture_output=True, text=True
    ).stdout
    return [
        name
        for name in out.split("\0")
        if name and not name.endswith(".md") and not name.startswith(SKIP_PREFIXES)
    ]


def missing_paths(repo: Path, name: str) -> list[str]:
    """One ``file:line: message`` per cited path in ``name`` that does not exist."""
    file = repo / name
    if not file.is_file():
        return []
    try:
        text = file.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return []  # a binary asset cites nothing
    return [
        f"{name}:{number}: no such file: {match.group(0)}"
        for number, line in enumerate(text.splitlines(), 1)
        for match in _PATH_RE.finditer(line)
        if match.group(0) not in BUILD_ONLY and not (repo / match.group(0)).is_file()
    ]


def main(repo: Path = REPO) -> int:
    """CLI entry point: exit 1 when a cited path does not exist."""
    findings = [f for name in tracked_sources(repo) for f in missing_paths(repo, name)]
    for finding in findings:
        print(finding)
    if findings:
        print(f"{len(findings)} dead cited path(s); point each at the file that exists now")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
