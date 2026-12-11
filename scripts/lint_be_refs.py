#!/usr/bin/env python3
"""Require every roadmap-item reference in a Markdown document to be a link.

A reader who meets ``BE-0123`` in prose should reach the item in one click, so a bare id is a defect.
The rule covers the hand-written Markdown outside ``docs/`` (``docs/`` states current facts and
carries no ids at all, a rule ``scripts/lint_docs.py`` owns): item bodies, the READMEs, the
``AGENTS.md`` notes, the skill sources, and the demo pages.

What counts as a reference is an id in running prose or in a heading. These stay plain:

- fenced code blocks, and inline code that is not the id of an existing item (a command, a literal,
  or an illustrative id that matches no item; write an example id as ``BE-NNNN``);
- the target and text of an existing link (inline or reference style), which is already a link;
- an item's own id inside its own files, because the item is the subject there;
- the ``BE-XXXX`` and ``BE-NNNN`` placeholders, which are not four digits.

``--fix`` wraps each bare id in a link to the item's current file, in the language of the page that
holds it. An id with no item behind it is reported and never rewritten.

Run it with ``make lint-be-refs`` (in ``make check``). Pure and offline.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from roadmap_ids import is_numbered_dir, iter_item_dirs

REPO = Path(__file__).resolve().parent.parent

# docs/ is policed by lint_docs.py. .claude/skills is a generated copy of .apm/skills, so the fix
# belongs in the source and `make skills` carries it over. docs/api/roadmap.md is built, not written.
SKIP_PREFIXES = ("docs/", ".claude/skills/")

# `\b` never separates a digit from kana or kanji (both are `\w`), so the id is anchored on its own
# character class: a Japanese particle may touch it, a longer slug or number may not.
_ID_RE = re.compile(r"(?<![0-9A-Za-z-])BE-(\d{4})(?![0-9A-Za-z-])")
_FENCED_RE = re.compile(r"^[ \t]*(```|~~~).*?^[ \t]*\1[^\n]*$", re.MULTILINE | re.DOTALL)
_REF_DEF_RE = re.compile(r"^[ \t]*\[(?P<label>[^\]\n]+)\]:[^\n]*$", re.MULTILINE)
_SHORTCUT_RE = re.compile(r"\[(?P<label>[^\[\]\n]+)\](?![(\[:])")
# One token at a time: an existing link, an inline code span, or a bare id. Links come first so an
# id inside a link's text or target is consumed whole and never re-examined.
_TOKEN_RE = re.compile(
    r"(?P<link>\[(?:[^\]\n]|\n(?!\s*\n))*\](?:\([^)\n]*\)|\[[^\]\n]*\]))"
    r"|(?P<code>(?P<ticks>`+)(?P<body>.+?)(?P=ticks))"
    r"|(?P<id>(?<![0-9A-Za-z-])BE-(?P<num>\d{4})(?![0-9A-Za-z-]))"
)
# A bare URL ends at the first byte RFC 3986 forbids, so any Japanese punctuation and the ASCII
# `,` `"` `)` end it, and an id right after it still counts.
_AUTOLINK_RE = re.compile(r"<https?://[^>\s]*>|https?://[A-Za-z0-9._~:/?#@!$&'*+;=%-]+")
_OWN_ID_RE = re.compile(r"^BE-(\d{4})-")


@dataclass(frozen=True)
class BareRef:
    """One bare roadmap id: where it is and whether an item exists for it."""

    path: Path
    line: int
    ref: str
    resolvable: bool

    def render(self) -> str:
        """The ``path:line: message`` form compilers and editors share."""
        reason = "link it" if self.resolvable else "no such roadmap item"
        return f"{self.path}:{self.line}: bare roadmap id {self.ref}: {reason}"


def item_dirs(roadmap: Path) -> dict[str, Path]:
    """Map each ``BE-NNNN`` id to its item directory."""
    return {d.name[:7]: d for d in iter_item_dirs(roadmap) if is_numbered_dir(d.name)}


def bagu_generated(repo: Path) -> frozenset[str]:
    """The files the bagu kit renders, listed in its lock file.

    Their text comes from kit templates (a template may show an example id) and the extension files
    under ``.bagu/ext/``, which this rule covers as ordinary Markdown, so a fix belongs there.
    """
    lock = repo / ".bagu" / "lock.json"
    if not lock.is_file():
        return frozenset()
    return frozenset(json.loads(lock.read_text(encoding="utf-8")).get("files", {}))


def tracked_markdown(repo: Path) -> list[Path]:
    """The hand-written Markdown this rule covers, as repo-relative paths."""
    out = subprocess.run(
        ["git", "ls-files", "*.md"], cwd=repo, check=True, capture_output=True, text=True
    ).stdout
    generated = bagu_generated(repo)
    return sorted(
        Path(name)
        for name in out.splitlines()
        if not name.startswith(SKIP_PREFIXES) and name not in generated and (repo / name).is_file()
    )


def own_id(path: Path) -> str | None:
    """The id of the item whose directory holds ``path``, or ``None`` outside an item."""
    if path.parts[0] != "roadmaps" or len(path.parts) < 3:
        return None
    match = _OWN_ID_RE.match(path.parts[1])
    return f"BE-{match.group(1)}" if match else None


def link_target(path: Path, be_id: str, dirs: dict[str, Path], repo: Path) -> str | None:
    """The relative link from ``path`` to the item ``be_id``, in the page's language."""
    item = dirs.get(be_id)
    if item is None:
        return None
    suffix = "-ja.md" if path.stem.endswith("-ja") else ".md"
    target = item / f"{item.name}{suffix}"
    if not target.is_file():
        target = item / f"{item.name}.md"
    return Path(os.path.relpath(target, (repo / path).parent)).as_posix()


def scan_text(
    text: str, path: Path, dirs: dict[str, Path], repo: Path
) -> list[tuple[int, int, str]]:
    """The ``(start, end, replacement)`` edits that link each bare id in ``text``.

    Scans the whole page rather than line by line, because a link's text may wrap across lines and
    an id inside it is already linked.
    """
    blocked = [m.span() for m in _AUTOLINK_RE.finditer(text)]
    blocked += [m.span() for m in _FENCED_RE.finditer(text)]
    blocked += [m.span() for m in _REF_DEF_RE.finditer(text)]
    labels = {m.group("label").lower() for m in _REF_DEF_RE.finditer(text)}
    # `[label]` is a link when the page defines `[label]: target`, so its id is already linked.
    blocked += [m.span() for m in _SHORTCUT_RE.finditer(text) if m.group("label").lower() in labels]
    own = own_id(path)
    edits: list[tuple[int, int, str]] = []
    for match in _TOKEN_RE.finditer(text):
        if match.group("link") or any(a <= match.start() < b for a, b in blocked):
            continue
        if match.group("code"):
            be_id = match.group("body")
            if not _ID_RE.fullmatch(be_id):
                continue
        else:
            be_id = match.group("id")
        if be_id == own:
            continue
        target = link_target(path, be_id, dirs, repo)
        if target is None and match.group("code"):
            continue  # a code-spanned id with no item is an illustration, not a reference
        label, start, end = match.group(0), match.start(), match.end()
        if target and text[start - 1 : start] == "[" and text[end : end + 1] == "]":
            start, end = start - 1, end + 1  # literal brackets: replace them, do not nest inside
        edits.append((start, end, f"[{label}]({target})" if target else ""))
    return edits


def check_file(path: Path, dirs: dict[str, Path], repo: Path, fix: bool) -> list[BareRef]:
    """Every bare id in ``path``; with ``fix``, rewrite the resolvable ones in place."""
    text = (repo / path).read_text(encoding="utf-8")
    edits = scan_text(text, path, dirs, repo)
    found = [
        BareRef(path, text.count("\n", 0, start) + 1, text[start:end].strip("`"), bool(rep))
        for start, end, rep in edits
    ]
    if fix and any(rep for _, _, rep in edits):
        for start, end, rep in reversed(edits):
            if rep:
                text = text[:start] + rep + text[end:]
        (repo / path).write_text(text, encoding="utf-8")
    return found


def run(repo: Path, fix: bool) -> list[BareRef]:
    """Check (or fix) every covered file; return what remains to report."""
    dirs = item_dirs(repo / "roadmaps")
    remaining: list[BareRef] = []
    for path in tracked_markdown(repo):
        found = check_file(path, dirs, repo, fix)
        remaining += [f for f in found if not (fix and f.resolvable)]
    return remaining


def main(argv: list[str] | None = None) -> int:
    """CLI entry point: exit 1 when a bare id remains."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fix", action="store_true", help="wrap each bare id in a link")
    args = parser.parse_args(argv)
    remaining = run(REPO, args.fix)
    for finding in remaining:
        print(finding.render())
    if remaining:
        print(f"{len(remaining)} bare roadmap id(s); run `make lint-be-refs ARGS=--fix`")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
