#!/usr/bin/env python3
"""Enforce the mechanical documentation rules of ``docs/AGENTS.md``.

Documentation drifts in two ways a reviewer rarely catches: text accretes (history, status, a
second explanation beside the first) and facts go stale (a path that moved, a link that died, a
page nobody registered). The rules that guard against both are deterministic string and filesystem
checks, so they belong on the gate rather than in review.

Run it with ``make lint-docs`` (in ``make check``). Pure and offline: it reads Markdown files, the
tree, and ``mkdocs.yml``.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

MAX_LINES = 250
REFERENCES_HEADING = "## References"

# Repository documents outside docs/ that follow the same content rules.
ROOT_DOCUMENTS = ("README.md", "CONTRIBUTING.md")

# Machine-written pages: their content is checked by regenerating them, not by these rules.
GENERATED_DIR = Path("docs/reference/generated")
# Built by `make roadmap-dashboard` and gitignored: absent from a clean checkout, and machine-written
# when present, so a link to it need not resolve and its content is not checked.
BUILD_ONLY_PAGES = frozenset({Path("docs/api/roadmap.md")})
# Folder notes for agents; mkdocs.yml excludes them from the site. Every README.md is a site page.
NON_SITE_NAMES = frozenset({"AGENTS.md"})
# Page types that must name the code they describe.
SOURCE_REQUIRED_DIRS = (Path("docs/reference"), Path("docs/internals"))

# Markdown elsewhere in the repository (demos, skills, folder notes) must still link to real files.
# Roadmap items are checked by scripts/lint_roadmap.py; the rest are vendored, scratch, or local build
# trees (a Swift or Xcode build leaves SwiftPM checkouts under build/, .build/, and DerivedData/). The
# skill bundle holds copies of docs pages whose relative links resolve only inside docs/.
LINK_ONLY_SKIP_DIRS = frozenset(
    {
        "roadmaps",
        "docs",
        "node_modules",
        ".venv",
        ".git",
        "tmp",
        "build",
        ".build",
        ".build-control-channel",
        "DerivedData",
        "site",
        "worktrees",
        "__pycache__",
        "scenario_author_skill",
    }
)
# The vendored bagu kit's templates and the project's extension fragments: their relative links
# resolve only once `sync` renders them into place, and the rendered files are checked where they land.
LINK_ONLY_SKIP_PREFIXES = (".bagu/templates/", ".bagu/ext/")

_ROADMAP_ID_RE = re.compile(r"\bBE-\d{4}\b")
_HISTORY_RE = re.compile(
    r"\b(previously|formerly|no longer|used to be|originally|historically"
    r"|(?:was|were|has been|have been) (?:renamed|removed|replaced|retired|deprecated)"
    r"|in earlier versions|prior to version|as of version"
    r"|not yet (?:implemented|supported|wired)|coming soon|work in progress|to be implemented)\b",
    re.IGNORECASE,
)
_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
_LINK_RE = re.compile(r"\[[^\]\n]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_REPO_PATH_RE = re.compile(
    r"(?:bajutsu|scripts|tests|demos|docs|tools|deploy|roadmaps|scenarios"
    r"|BajutsuKit|BajutsuAndroid\w*|IdentifierTool|\.github|\.apm)/[\w./-]*"
)
_MARKS = "✅❌☑"
_TABLE_ROW_RE = re.compile(r"^\s*\|")
_NAV_ENTRY_RE = re.compile(r"([\w./-]+\.md)\s*$")


@dataclass(frozen=True)
class Finding:
    """One rule violation, addressed the way an editor jumps to it."""

    path: Path
    line: int
    message: str

    def render(self) -> str:
        """The ``path:line: message`` form compilers and editors share."""
        return f"{self.path}:{self.line}: {self.message}"


def prose_lines(text: str) -> list[tuple[int, str]]:
    """The numbered lines outside fenced code blocks, where the prose rules apply."""
    lines: list[tuple[int, str]] = []
    in_fence = False
    for number, line in enumerate(text.splitlines(), start=1):
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if not in_fence:
            lines.append((number, line))
    return lines


def check_history(path: Path, text: str) -> list[Finding]:
    """Roadmap ids anywhere, and history or status wording in prose."""
    findings = [
        Finding(path, number, f"roadmap id {match.group(0)}: a page states current facts only")
        for number, line in enumerate(text.splitlines(), start=1)
        for match in _ROADMAP_ID_RE.finditer(line)
    ]
    findings += [
        Finding(path, number, f"history or status wording: {match.group(0)!r}")
        for number, line in prose_lines(text)
        for match in _HISTORY_RE.finditer(line)
    ]
    return findings


def check_shape(path: Path, text: str) -> list[Finding]:
    """One title, then a summary paragraph, within the line budget."""
    findings: list[Finding] = []
    lines = text.splitlines()
    body = len(lines)
    if REFERENCES_HEADING in lines:
        start = lines.index(REFERENCES_HEADING)
        if not any(line.startswith("##") for line in lines[start + 1 :]):
            body = start
    if body > MAX_LINES:
        findings.append(
            Finding(path, MAX_LINES + 1, f"{body} lines exceeds {MAX_LINES}: split the page")
        )
    content = [(n, line) for n, line in enumerate(lines, start=1) if line.strip()]
    if not content or not content[0][1].startswith("# "):
        findings.append(Finding(path, 1, "the page must open with one `# ` title"))
        return findings
    if len(content) < 2 or content[1][1].lstrip().startswith(("#", "|", "-", "*", "`", ">", "<")):
        findings.append(Finding(path, content[0][0], "the title needs a summary paragraph"))
    return findings


def check_table_legends(path: Path, text: str) -> list[Finding]:
    """A table that uses a mark (✅ ❌ ☑) has a legend naming that mark just above it."""
    findings: list[Finding] = []
    lines = prose_lines(text)
    index = 0
    while index < len(lines):
        if not _TABLE_ROW_RE.match(lines[index][1]):
            index += 1
            continue
        end = index
        while end < len(lines) and _TABLE_ROW_RE.match(lines[end][1]):
            end += 1
        used = {mark for _, row in lines[index:end] for mark in _MARKS if mark in row}
        above = " ".join(
            line
            for _, line in lines[max(0, index - 3) : index]
            if line.strip() and not _TABLE_ROW_RE.match(line)
        )
        findings += [
            Finding(path, lines[index][0], f"table uses {mark} without a legend above it")
            for mark in sorted(used)
            if mark not in above
        ]
        index = end
    return findings


def check_references(root: Path, path: Path, text: str) -> list[Finding]:
    """A reference or internals page closes with a list of links to its sources."""
    relative = path.relative_to(root)
    if path.name == "README.md" and relative.parent != Path("docs/reference/scenario"):
        return []  # a folder index points at pages, not at code
    if not any(directory in relative.parents for directory in SOURCE_REQUIRED_DIRS):
        return []
    lines = text.splitlines()
    if REFERENCES_HEADING in lines:
        tail = lines[lines.index(REFERENCES_HEADING) + 1 :]
        if not any(line.startswith("##") for line in tail) and any(
            line.startswith("- [") for line in tail
        ):
            return []
    return [
        Finding(path, 1, "a reference or internals page ends with a `## References` list of links")
    ]


def check_paths(root: Path, path: Path, text: str) -> list[Finding]:
    """Every repository path written in backticks exists."""
    findings: list[Finding] = []
    for number, line in prose_lines(text):
        for match in _INLINE_CODE_RE.finditer(line):
            token = match.group(1).strip()
            if _REPO_PATH_RE.fullmatch(token) and not (root / token).exists():
                findings.append(Finding(path, number, f"path does not exist: {token}"))
    return findings


def check_links(root: Path, path: Path, text: str) -> list[Finding]:
    """Every relative link points at an existing file."""
    findings: list[Finding] = []
    for number, line in prose_lines(text):
        # A link written inside a code span is an example of syntax, not a link.
        for match in _LINK_RE.finditer(_INLINE_CODE_RE.sub("", line)):
            target = match.group(1).split("#", 1)[0]
            if not target or re.match(r"[a-z][a-z0-9+.-]*:", target):
                continue
            resolved = (path.parent / target).resolve()
            if resolved.exists():
                continue
            if resolved.is_relative_to(root) and resolved.relative_to(root) in BUILD_ONLY_PAGES:
                continue
            findings.append(Finding(path, number, f"link target does not exist: {target}"))
    return findings


def nav_pages(mkdocs: Path) -> set[Path]:
    """The pages ``mkdocs.yml`` lists under ``nav``, relative to ``docs/``.

    The file carries Python-object tags that a safe YAML load rejects, so the entries are read by
    line instead of by parsing.
    """
    pages: set[Path] = set()
    in_nav = False
    for line in mkdocs.read_text(encoding="utf-8").splitlines():
        if line.startswith("nav:"):
            in_nav = True
            continue
        if in_nav and line and not line.startswith((" ", "#")):
            break
        if in_nav and (match := _NAV_ENTRY_RE.search(line)):
            pages.add(Path(match.group(1)))
    return pages


def site_pages(root: Path) -> list[Path]:
    """Every Markdown file under ``docs/`` that the site publishes."""
    docs = root / "docs"
    return sorted(
        p
        for p in docs.rglob("*.md")
        if p.name not in NON_SITE_NAMES and p.relative_to(root) not in BUILD_ONLY_PAGES
    )


def other_documents(root: Path) -> list[Path]:
    """Every Markdown file outside ``docs/`` and ``roadmaps/`` that is not a vendored tree."""
    return sorted(
        p
        for p in root.rglob("*.md")
        if not LINK_ONLY_SKIP_DIRS.intersection(p.relative_to(root).parts[:-1])
        and not p.relative_to(root).as_posix().startswith(LINK_ONLY_SKIP_PREFIXES)
        and p.relative_to(root).as_posix() not in ROOT_DOCUMENTS
    )


def check_indexes(root: Path, pages: list[Path]) -> list[Finding]:
    """Every folder with pages has a README.md that links each page and each subfolder index."""
    findings: list[Finding] = []
    folders = {page.parent for page in pages if GENERATED_DIR not in page.relative_to(root).parents}
    for folder in sorted(folders):
        index = folder / "README.md"
        if not index.exists():
            findings.append(Finding(folder, 1, "folder has no README.md index"))
            continue
        linked = {
            (index.parent / match.group(1).split("#", 1)[0]).resolve()
            for _, line in prose_lines(index.read_text(encoding="utf-8"))
            for match in _LINK_RE.finditer(line)
        }
        listed = [
            page
            for page in pages
            if page.parent == folder
            and page != index
            and page.relative_to(root) not in BUILD_ONLY_PAGES
        ]
        listed += [sub / "README.md" for sub in folders if sub.parent == folder]
        findings += [
            Finding(index, 1, f"index does not link {target.relative_to(folder).as_posix()}")
            for target in sorted(listed)
            if target.resolve() not in linked
        ]
    return findings


def lint(root: Path) -> list[Finding]:
    """Check the documents under one repository root and return every finding."""
    findings: list[Finding] = []
    generated = root / GENERATED_DIR
    pages = site_pages(root)
    listed = nav_pages(root / "mkdocs.yml")

    for page in pages:
        relative = page.relative_to(root / "docs")
        if relative not in listed:
            findings.append(Finding(page, 1, "page is not in the mkdocs.yml nav"))
        if generated in page.parents:
            continue
        text = page.read_text(encoding="utf-8")
        findings += check_history(page, text)
        findings += check_shape(page, text)
        findings += check_references(root, page, text)
        findings += check_table_legends(page, text)
        findings += check_paths(root, page, text)
        findings += check_links(root, page, text)

    findings += check_indexes(root, pages)

    for entry in sorted(listed):
        if not (root / "docs" / entry).exists() and Path("docs") / entry not in BUILD_ONLY_PAGES:
            findings.append(Finding(root / "mkdocs.yml", 1, f"nav entry has no page: {entry}"))

    for name in ROOT_DOCUMENTS:
        document = root / name
        if not document.exists():
            continue
        text = document.read_text(encoding="utf-8")
        findings += check_history(document, text)
        findings += check_paths(root, document, text)
        findings += check_links(root, document, text)

    for document in other_documents(root):
        findings += check_links(root, document, document.read_text(encoding="utf-8"))

    return findings


def main(argv: list[str] | None = None) -> int:
    """Print every finding and exit non-zero when there is one."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="repository root")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    findings = lint(root)
    for finding in findings:
        relative = Finding(finding.path.relative_to(root), finding.line, finding.message)
        print(relative.render())
    if findings:
        print(f"\n{len(findings)} documentation finding(s). Rules: docs/AGENTS.md", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
