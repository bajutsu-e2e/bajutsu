#!/usr/bin/env python3
"""Audit the agent skills under `skills.dir`: no invisible Unicode, and a well-formed frontmatter.

Usage, from the project root:

    python3 .bagu/lib/skills_audit.py [--root DIR]

A skill is an instruction an agent follows, so text a reviewer cannot see (bidirectional
overrides, zero-width characters, Unicode tag characters) is a prompt-injection channel and fails
the audit in every file of every skill. Each `<skills.dir>/<name>/SKILL.md` must open with a
frontmatter block whose `name` equals the directory name and whose `description` is non-empty, the
two fields an agent uses to decide when to load the skill. Offline and standard library only.
"""

from __future__ import annotations

import argparse
import re
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bagu_config import ConfigError, find_root, load  # noqa: E402

# Characters that render as nothing or reorder text: bidi embeddings, overrides and isolates,
# zero-width characters, word joiners, invisible operators, the BOM, and the tag block.
_INVISIBLE = re.compile(
    "[​-‏‪-‮⁠-⁤⁦-⁩⁪-⁯﻿\U000e0000-\U000e007f]"
)
_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_KEY_RE = re.compile(r"^([A-Za-z][\w-]*):(.*)$")
MAX_DESCRIPTION = 1024


@dataclass(frozen=True)
class Finding:
    """One problem, addressed as `path:line: message`."""

    path: Path
    line: int
    message: str

    def render(self) -> str:
        return f"{self.path}:{self.line}: {self.message}"


def invisible_characters(path: Path, text: str) -> list[Finding]:
    """Every invisible or text-reordering character, with its code point and name."""
    findings = []
    for number, line in enumerate(text.splitlines(), start=1):
        for match in _INVISIBLE.finditer(line):
            char = match.group(0)
            name = unicodedata.name(char, "UNNAMED")
            findings.append(Finding(path, number, f"invisible character U+{ord(char):04X} {name}"))
    return findings


def parse_frontmatter(text: str) -> dict[str, str] | None:
    """The top-level `key: value` pairs of a leading `---` block, or None when there is none.

    Only the scalar shape skills use is read; an indented or list continuation line belongs to
    the key above it.
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    fields: dict[str, str] = {}
    last = None
    for line in lines[1:]:
        if line.strip() == "---":
            return fields
        match = _KEY_RE.match(line)
        if match:
            last = match.group(1)
            fields[last] = match.group(2).strip().strip("\"'")
        elif last and line[:1] in (" ", "\t") and line.strip():
            joined = f"{fields[last]} {line.strip()}".strip()
            fields[last] = joined.lstrip(">|").strip()
    return None


def check_skill(skill_dir: Path) -> list[Finding]:
    """Frontmatter shape of one skill directory's SKILL.md."""
    skill = skill_dir / "SKILL.md"
    if not skill.is_file():
        return [Finding(skill_dir, 1, "skill directory has no SKILL.md")]
    fields = parse_frontmatter(skill.read_text(encoding="utf-8", errors="replace"))
    if fields is None:
        return [Finding(skill, 1, "SKILL.md must open with a `---` frontmatter block that is closed")]
    findings = []
    name = fields.get("name", "")
    if not name:
        findings.append(Finding(skill, 1, "frontmatter has no `name`"))
    elif name != skill_dir.name:
        findings.append(Finding(skill, 1, f"frontmatter name `{name}` differs from the directory `{skill_dir.name}`"))
    elif not _NAME_RE.match(name):
        findings.append(Finding(skill, 1, f"skill name `{name}` must be lowercase words joined by `-`"))
    description = fields.get("description", "")
    if not description:
        findings.append(Finding(skill, 1, "frontmatter has no `description`"))
    elif len(description) > MAX_DESCRIPTION:
        findings.append(Finding(skill, 1, f"description is {len(description)} characters; the limit is {MAX_DESCRIPTION}"))
    return findings


def audit(skills_dir: Path) -> list[Finding]:
    """Every finding under the skills directory; an absent directory has none."""
    if not skills_dir.is_dir():
        return []
    findings: list[Finding] = []
    for path in sorted(p for p in skills_dir.rglob("*") if p.is_file()):
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue  # a binary asset carries no instructions
        findings += invisible_characters(path, text)
    for child in sorted(p for p in skills_dir.iterdir() if p.is_dir() and not p.name.startswith(".")):
        findings += check_skill(child)
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, help="project root (default: found from the working directory)")
    args = parser.parse_args(argv)
    try:
        root = (args.root or find_root(Path.cwd())).resolve()
        skills_dir = root / load(root).get("skills.dir")
    except ConfigError as exc:
        print(f"skills_audit: {exc}", file=sys.stderr)
        return 2
    findings = audit(skills_dir)
    for finding in findings:
        print(Finding(finding.path.relative_to(root), finding.line, finding.message).render())
    if findings:
        print(f"\n{len(findings)} skill finding(s).", file=sys.stderr)
        return 1
    print(f"skills_audit: {skills_dir.relative_to(root)} is clean")
    return 0


if __name__ == "__main__":
    sys.exit(main())
