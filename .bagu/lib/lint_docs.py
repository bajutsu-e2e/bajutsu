#!/usr/bin/env python3
"""Enforce the mechanical documentation rules (the ones marked "gate" in `<docs.dir>/AGENTS.md`).

Usage, from the project root:

    python3 .bagu/lib/lint_docs.py [--root DIR]

Documentation drifts in two ways a reviewer rarely catches: text accretes (history, status, a
second explanation beside the first) and facts go stale (a path that moved, a link that died, a
page nobody registered). Both are guarded by deterministic string and filesystem checks, so they
belong on the gate. Settings: `docs.dir`, `docs.max_lines`, `docs.generated`, `docs.nav`, and,
with the proposals pack, the proposal id pattern. Offline and standard library only.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bagu_config import Config, ConfigError, find_root, load  # noqa: E402

REFERENCES_HEADING = "## References"
# Repository documents outside the docs directory that follow the same content rules.
ROOT_DOCUMENTS = ("README.md", "CONTRIBUTING.md")
# Folder notes for agents, not published pages.
NON_SITE_NAMES = frozenset({"AGENTS.md", "CLAUDE.md"})
INDEX_NAMES = ("README.md", "index.md")
# Markdown under these directories is vendored, built, or scratch: never link-checked.
SKIP_DIRS = frozenset(
    {"node_modules", ".venv", "venv", ".git", "tmp", "site", "dist", "build", "vendor",
     "third_party", "__pycache__", ".bagu", ".tox", ".mypy_cache", ".pytest_cache", "target"}
)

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
_PATH_TOKEN_RE = re.compile(r"[\w.-]+/[\w./-]*")
_MARKS = "✅❌☑"
_TABLE_ROW_RE = re.compile(r"^\s*\|")
_NAV_ENTRY_RE = re.compile(r"([\w./-]+\.md)\s*$")


@dataclass(frozen=True)
class Settings:
    """What the rules read from the configuration."""

    docs_dir: str = "docs"
    max_lines: int = 250
    generated: tuple[str, ...] = ()
    nav: str = ""
    id_regex: str | None = None  # the proposal id pattern, when the proposals pack is on
    skip_prefixes: tuple[str, ...] = field(default_factory=tuple)

    @classmethod
    def from_config(cls, config: Config) -> Settings:
        proposals = config.has_pack("proposals")
        skip = [config.get("branches.worktree_dir")]
        if proposals:
            # Proposals have their own linter and their own rules.
            skip.append(config.get("proposals.dir"))
        return cls(
            docs_dir=config.get("docs.dir"),
            max_lines=config.get("docs.max_lines"),
            generated=tuple(config.get("docs.generated")),
            nav=config.get("docs.nav"),
            id_regex=config.get("proposals.id_regex") if proposals else None,
            skip_prefixes=tuple(s.strip("/") for s in skip if s),
        )


@dataclass(frozen=True)
class Finding:
    """One rule violation, addressed the way an editor jumps to it."""

    path: Path
    line: int
    message: str

    def render(self) -> str:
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


def check_history(settings: Settings, path: Path, text: str) -> list[Finding]:
    """Proposal ids anywhere (code fences included), and history or status wording in prose."""
    findings: list[Finding] = []
    if settings.id_regex:
        id_re = re.compile(rf"\b{settings.id_regex}\b")
        findings += [
            Finding(path, number, f"proposal id {match.group(0)}: a page states current facts only")
            for number, line in enumerate(text.splitlines(), start=1)
            for match in id_re.finditer(line)
        ]
    findings += [
        Finding(path, number, f"history or status wording: {match.group(0)!r}")
        for number, line in prose_lines(text)
        for match in _HISTORY_RE.finditer(line)
    ]
    return findings


def check_shape(settings: Settings, path: Path, text: str) -> list[Finding]:
    """One title, then a summary paragraph, within the line budget."""
    findings: list[Finding] = []
    lines = text.splitlines()
    body = len(lines)
    # A closing References list does not count toward the budget.
    if REFERENCES_HEADING in lines:
        start = lines.index(REFERENCES_HEADING)
        if not any(line.startswith("##") for line in lines[start + 1 :]):
            body = start
    if body > settings.max_lines:
        findings.append(
            Finding(path, settings.max_lines + 1, f"{body} lines exceeds {settings.max_lines}: split the page")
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


def check_paths(root: Path, path: Path, text: str) -> list[Finding]:
    """A backticked path whose first segment is a top-level directory of the repository exists."""
    findings: list[Finding] = []
    for number, line in prose_lines(text):
        for match in _INLINE_CODE_RE.finditer(line):
            token = match.group(1).strip()
            if not _PATH_TOKEN_RE.fullmatch(token):
                continue
            first = token.split("/", 1)[0]
            if first in ("", ".", "..") or not (root / first).is_dir():
                continue
            # `.bagu/` holds optional project-owned files (invariants, lenses, extensions) that a
            # page may describe before the project writes them.
            if first == ".bagu":
                continue
            if not (root / token).exists():
                findings.append(Finding(path, number, f"path does not exist: {token}"))
    return findings


def check_links(path: Path, text: str) -> list[Finding]:
    """Every relative link points at an existing file."""
    findings: list[Finding] = []
    for number, line in prose_lines(text):
        # A link written inside a code span is an example of syntax, not a link.
        for match in _LINK_RE.finditer(_INLINE_CODE_RE.sub("", line)):
            target = match.group(1).split("#", 1)[0]
            if not target or re.match(r"[a-z][a-z0-9+.-]*:", target):
                continue
            if not (path.parent / target).exists():
                findings.append(Finding(path, number, f"link target does not exist: {target}"))
    return findings


def nav_pages(nav_file: Path) -> set[Path]:
    """The pages a MkDocs-style `nav:` block lists, relative to the docs directory.

    Read by line rather than parsed: such files often carry tags a safe YAML load rejects, and
    the standard library has no YAML parser.
    """
    pages: set[Path] = set()
    in_nav = False
    for line in nav_file.read_text(encoding="utf-8").splitlines():
        if line.startswith("nav:"):
            in_nav = True
            continue
        if in_nav and line and not line.startswith((" ", "#", "-")):
            break
        if in_nav and (match := _NAV_ENTRY_RE.search(line)):
            pages.add(Path(match.group(1)))
    return pages


def _is_generated(settings: Settings, root: Path, path: Path) -> bool:
    rel = path.relative_to(root)
    return any(rel == Path(g) or Path(g) in rel.parents for g in settings.generated)


def site_pages(settings: Settings, root: Path) -> list[Path]:
    """Every Markdown page under the docs directory except folder notes."""
    docs = root / settings.docs_dir
    if not docs.is_dir():
        return []
    return sorted(p for p in docs.rglob("*.md") if p.name not in NON_SITE_NAMES)


def other_documents(settings: Settings, root: Path) -> list[Path]:
    """Every other Markdown file that is neither vendored nor owned by another linter."""
    skip = (settings.docs_dir.strip("/"), *settings.skip_prefixes, *(g.strip("/") for g in settings.generated))
    out = []
    for p in root.rglob("*.md"):
        rel = p.relative_to(root)
        posix = rel.as_posix()
        if SKIP_DIRS.intersection(rel.parts[:-1]) or posix in ROOT_DOCUMENTS:
            continue
        if any(posix.startswith(f"{s}/") for s in skip if s):
            continue
        out.append(p)
    return sorted(out)


def _index_of(folder: Path) -> Path | None:
    return next((folder / n for n in INDEX_NAMES if (folder / n).exists()), None)


def check_indexes(settings: Settings, root: Path, pages: list[Path]) -> list[Finding]:
    """Every folder with pages has an index that links each page and each subfolder index."""
    findings: list[Finding] = []
    folders = {page.parent for page in pages if not _is_generated(settings, root, page.parent)}
    for folder in sorted(folders):
        index = _index_of(folder)
        if index is None:
            findings.append(Finding(folder, 1, f"folder has no {' or '.join(INDEX_NAMES)} index"))
            continue
        linked = {
            (index.parent / match.group(1).split("#", 1)[0]).resolve()
            for _, line in prose_lines(index.read_text(encoding="utf-8"))
            for match in _LINK_RE.finditer(line)
        }
        listed = [page for page in pages if page.parent == folder and page != index]
        listed += [i for sub in folders if sub.parent == folder and (i := _index_of(sub))]
        findings += [
            Finding(index, 1, f"index does not link {target.relative_to(folder).as_posix()}")
            for target in sorted(listed)
            if target.resolve() not in linked
        ]
    return findings


def lint(root: Path, settings: Settings) -> list[Finding]:
    """Check the documents under one repository root and return every finding."""
    findings: list[Finding] = []
    docs = root / settings.docs_dir
    pages = site_pages(settings, root)
    nav_file = root / settings.nav if settings.nav else None
    listed = nav_pages(nav_file) if nav_file and nav_file.is_file() else None
    if nav_file and listed is None:
        findings.append(Finding(nav_file, 1, "`docs.nav` names a file that does not exist"))

    for page in pages:
        if listed is not None and page.relative_to(docs) not in listed:
            findings.append(Finding(page, 1, f"page is not in the {settings.nav} nav"))
        if _is_generated(settings, root, page):
            continue
        text = page.read_text(encoding="utf-8")
        findings += check_history(settings, page, text)
        findings += check_shape(settings, page, text)
        findings += check_table_legends(page, text)
        findings += check_paths(root, page, text)
        findings += check_links(page, text)

    findings += check_indexes(settings, root, pages)

    if listed is not None and nav_file is not None:
        for entry in sorted(listed):
            if not (docs / entry).exists():
                findings.append(Finding(nav_file, 1, f"nav entry has no page: {entry}"))

    for name in ROOT_DOCUMENTS:
        document = root / name
        if document.is_file():
            text = document.read_text(encoding="utf-8")
            findings += check_history(settings, document, text)
            findings += check_paths(root, document, text)
            findings += check_links(document, text)

    for document in other_documents(settings, root):
        findings += check_links(document, document.read_text(encoding="utf-8"))
    return findings


def main(argv: list[str] | None = None) -> int:
    """Print every finding and exit non-zero when there is one."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, help="project root (default: found from the working directory)")
    args = parser.parse_args(argv)
    try:
        root = (args.root or find_root(Path.cwd())).resolve()
        settings = Settings.from_config(load(root))
    except ConfigError as exc:
        print(f"lint_docs: {exc}", file=sys.stderr)
        return 2
    findings = lint(root, settings)
    for finding in findings:
        print(Finding(finding.path.relative_to(root), finding.line, finding.message).render())
    if findings:
        print(f"\n{len(findings)} documentation finding(s). Rules: {settings.docs_dir}/AGENTS.md", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
