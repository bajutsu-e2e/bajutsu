#!/usr/bin/env python3
"""Proposals: scaffold, check, find, number, and guard a project's numbered design documents.

Usage (from anywhere inside a project that enables the `proposals` pack):

    python3 .bagu/lib/proposals.py new <slug> --title "..." [--topic T] [--status S] [--author H]
    python3 .bagu/lib/proposals.py check [--base REF]
    python3 .bagu/lib/proposals.py find [--status S] [--topic T] [--grep W] [--id ID]
    python3 .bagu/lib/proposals.py allocate [--dry-run]
    python3 .bagu/lib/proposals.py guard BASE HEAD

Every name (directory, id prefix, digit count, placeholder, statuses, topics, mirror languages)
comes from `[proposals]` and `[languages]` in `.bagu/config.toml`. See docs/proposals.md.

Standard library only on purpose: `allocate` and `guard` run in the job that holds the token able
to push to the default branch, and that job must pull in no third-party code.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bagu_config import SCHEMA, Config, ConfigError, find_root, load  # noqa: E402
from proposal_vocab import FIELD_ORDER, Vocabulary, load_vocabulary  # noqa: E402

KIT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_TEMPLATE = KIT_DIR / "templates" / "packs" / "proposals" / "files" / "proposal.md"

DEFAULT_MARKER: str = SCHEMA["proposals"]["metadata_marker"][1]
META_DELIMITER = "|---|---|"

# The block is machine-read, so every tool works on one canonical vocabulary: the English field
# names in FIELD_ORDER and the configured statuses and topics. A file in another language may
# write its header, field names, status words, and topics through that language's table
# (proposal_vocab.py); reading maps them back to the canonical words before any check runs.
ALWAYS_REQUIRED = {"Proposal", "Author", "Status"}

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_META_ROW_RE = re.compile(r"^\| (.+?) \| (.+?) \|\s*$", re.MULTILINE)
_STATUS_RE = re.compile(r"^\*\*(.+)\*\*$")
_HANDLE_RE = re.compile(r"^\[@([^\]]+)\]\(https://github\.com/([^)]+)\)$")
_SEARCH_LINK_RE = re.compile(r"^\[([^\]]+)\]\((\S+)\)$")
_LINK_RE = re.compile(r"\]\(<?(?P<target>[^)\s>]+)>?(?:\s+\"[^\"]*\")?\)")
_SCHEME_RE = re.compile(r"[a-z][a-z0-9+.-]*:")
# Any indentation counts, so a fence nested in a list item is still a fence.
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
_CODE_SPAN_RE = re.compile(r"(`+)(.+?)\1")
_TOKEN_RE = re.compile(r"\{\{([a-z_]+)\}\}")

# Which statuses close the tracking issue comes from `proposals.closed_statuses`. These words only
# choose the close reason GitHub records for a closed status, so renaming a status never reopens or
# closes anything; a closed status that matches none of them closes as `completed`.
NOT_PLANNED_WORDS = frozenset(
    {
        "deferred",
        "rejected",
        "withdrawn",
        "declined",
        "superseded",
        "obsolete",
        "abandoned",
        "closed",
        "postponed",
        "cancelled",
        "canceled",
        "dropped",
        "replaced",
    }
)


class ProposalError(RuntimeError):
    """A user-facing failure; printed without a traceback."""


def status_class(status: str, closed_statuses: tuple[str, ...] | list[str]) -> str:
    """Return `open`, `completed`, or `not_planned` for a status.

    Args:
        status: the proposal's `Status` value.
        closed_statuses: the configured `proposals.closed_statuses`, matched case-insensitively.
    """
    word = status.strip().casefold()
    if word not in {s.casefold() for s in closed_statuses}:
        return "open"
    return "not_planned" if word in NOT_PLANNED_WORDS else "completed"


@dataclass(frozen=True)
class Layout:
    """Where proposals live and how they are named, resolved from the configuration."""

    root: Path
    rel_dir: str
    prefix: str
    digits: int
    placeholder: str  # the full placeholder id, e.g. `P-XXXX`
    statuses: tuple[str, ...]
    closed_statuses: tuple[str, ...]
    topics: tuple[str, ...]
    primary: str
    mirrors: tuple[tuple[str, str], ...]  # (language, file suffix), empty when not mirrored
    repo: str
    default_branch: str
    tracking_label: str
    allow_manual: bool
    marker: str = DEFAULT_MARKER
    vocab: Mapping[str, Vocabulary] | None = None  # language -> table; None means canonical everywhere

    @classmethod
    def from_config(cls, root: Path, config: Config) -> Layout:
        p = config.data["proposals"]
        lang = config.data["languages"]
        mirrors: list[tuple[str, str]] = []
        if "proposals" in lang["mirror_targets"]:
            for i, code in enumerate(lang["mirrors"]):
                # One configured suffix serves the first mirror; any further language needs a
                # distinct file name, and `-<code>` is the only one that cannot collide.
                mirrors.append((code, lang["mirror_suffix"] if i == 0 else f"-{code}"))
        vocab = {
            code: load_vocabulary(root, code, statuses=p["statuses"], topics=p["topics"])
            for code in (lang["primary"], *(code for code, _ in mirrors))
        }
        return cls(
            root=root,
            rel_dir=p["dir"].strip("/"),
            prefix=p["prefix"],
            digits=p["digits"],
            placeholder=f"{p['prefix']}-{p['placeholder']}",
            statuses=tuple(p["statuses"]),
            closed_statuses=tuple(p["closed_statuses"]),
            topics=tuple(p["topics"]),
            primary=lang["primary"],
            mirrors=tuple(mirrors),
            repo=config.data["project"]["repo"] or os.environ.get("GITHUB_REPOSITORY", ""),
            default_branch=config.data["project"]["default_branch"],
            tracking_label=p["tracking_label"],
            allow_manual=p["allow_manual"],
            marker=p["metadata_marker"],
            vocab=vocab,
        )

    @property
    def dir(self) -> Path:
        return self.root / self.rel_dir

    @property
    def meta_begin(self) -> str:
        return f"<!-- {self.marker} -->"

    @property
    def meta_end(self) -> str:
        return f"<!-- /{self.marker} -->"

    def words(self, lang: str) -> Vocabulary:
        """The metadata vocabulary of one language; canonical when it has no table."""
        return (self.vocab or {}).get(lang) or Vocabulary(lang)

    def fields(self, text: str, lang: str | None = None) -> dict[str, str]:
        """A file's metadata in the canonical vocabulary: canonical keys, Status and Topic mapped back.

        Rows whose key no table explains are dropped; `check` reports them.
        """
        words = self.words(lang or self.primary)
        out: dict[str, str] = {}
        for key, value in metadata_rows(text, self.marker) or []:
            canonical = words.read_field(key)
            if canonical is not None:
                out[canonical] = self._read_value(words, canonical, value)
        return out

    def _read_value(self, words: Vocabulary, canonical: str, value: str) -> str:
        if canonical == "Status" and (m := _STATUS_RE.match(value)):
            return f"**{words.read_status(m.group(1), self.statuses)}**"
        if canonical == "Topic":
            return words.read_topic(value, self.topics)
        return value

    def is_tracking_link(self, value: str, lang: str, proposal_id: str) -> bool:
        """Whether a `Tracking issue` value is the search link for `proposal_id`.

        The query is compared decoded, because `+` and `%20` (or a literal and an escaped `"`)
        are the same search to GitHub and both spellings occur in hand-written files.
        """
        m = _SEARCH_LINK_RE.match(value)
        if not m or m.group(1) not in self.words(lang).search_texts():
            return False
        got, want = urlsplit(m.group(2)), urlsplit(self.tracking_url(proposal_id))
        same_place = (got.scheme, got.netloc, got.path, got.fragment) == (want.scheme, want.netloc, want.path, "")
        return same_place and parse_qs(got.query) == parse_qs(want.query)

    @property
    def numbered_re(self) -> re.Pattern[str]:
        return re.compile(rf"^{re.escape(self.prefix)}-(\d{{{self.digits}}})-(.+)$")

    @property
    def placeholder_re(self) -> re.Pattern[str]:
        return re.compile(rf"^{re.escape(self.placeholder)}-(.+)$")

    @property
    def id_re(self) -> re.Pattern[str]:
        """An id inside prose: a numbered id or the placeholder, not glued to more id text."""
        return re.compile(
            rf"(?<![\w-]){re.escape(self.prefix)}-(?:\d{{{self.digits}}}|{re.escape(self.placeholder[len(self.prefix) + 1 :])})(?![\w])"
        )

    def token(self, number: int) -> str:
        return f"{self.prefix}-{number:0{self.digits}d}"

    def languages(self) -> list[tuple[str, str]]:
        """(language, file suffix) for every file a proposal holds, the primary first."""
        return [(self.primary, ""), *self.mirrors]

    def tracking_url(self, proposal_id: str) -> str:
        """The issue search that finds a proposal's tracking issue, derived from the id alone."""
        query = f'is:issue label:{self.tracking_label} in:title "{proposal_id}"'
        return f"https://github.com/{self.repo}/issues?q={quote(query, safe='')}"


@dataclass(frozen=True)
class Proposal:
    """One proposal directory."""

    id: str  # a numbered id, or the placeholder id while unallocated
    number: int | None
    slug: str
    path: Path

    @property
    def is_placeholder(self) -> bool:
        return self.number is None

    @property
    def name(self) -> str:
        return self.path.name

    def file(self, suffix: str = "") -> Path:
        return self.path / f"{self.name}{suffix}.md"


def iter_proposals(layout: Layout) -> Iterator[Proposal]:
    """Every proposal directory directly under the proposals directory, sorted by name."""
    if not layout.dir.is_dir():
        return
    numbered, placeholder = layout.numbered_re, layout.placeholder_re
    for d in sorted(layout.dir.iterdir()):
        if not d.is_dir():
            continue
        if m := numbered.match(d.name):
            yield Proposal(layout.token(int(m.group(1))), int(m.group(1)), m.group(2), d)
        elif m := placeholder.match(d.name):
            yield Proposal(layout.placeholder, None, m.group(1), d)


# ---------------------------------------------------------------------------------------------
# Parsing


def fenced(lines: list[str]) -> list[bool]:
    """For each line, whether it is a code fence or inside a fenced block.

    Follows CommonMark where a naive toggle goes wrong: a backtick run followed by more backticks
    on the same line is an inline code span, not a fence, and a block closes only on a bare run
    of the same character at least as long as the one that opened it.
    """
    out: list[bool] = []
    opener: str | None = None
    for line in lines:
        m = _FENCE_RE.match(line)
        if opener is None:
            if m and not (m.group(1)[0] == "`" and "`" in m.group(2)):
                opener = m.group(1)
                out.append(True)
            else:
                out.append(False)
        else:
            if m and m.group(1)[0] == opener[0] and len(m.group(1)) >= len(opener) and not m.group(2).strip():
                opener = None
            out.append(True)
    return out


def heading_positions(text: str) -> list[tuple[str, int]]:
    """(name, line index) of every `## ` heading outside a fenced code block."""
    lines = text.splitlines()
    return [
        (line[3:].strip(), i)
        for i, (line, code) in enumerate(zip(lines, fenced(lines)))
        if not code and line.startswith("## ")
    ]


def headings(text: str) -> list[str]:
    return [name for name, _ in heading_positions(text)]


def metadata_block(text: str, marker: str = DEFAULT_MARKER) -> list[str] | None:
    """The non-blank lines between the first pair of markers, or None when there is no block."""
    begin, end = re.escape(f"<!-- {marker} -->"), re.escape(f"<!-- /{marker} -->")
    block = re.search(begin + r"\n(.*?)\n" + end, text, re.DOTALL)
    if block is None:
        return None
    return [line for line in block.group(1).splitlines() if line.strip()]


def metadata_rows(text: str, marker: str = DEFAULT_MARKER) -> list[tuple[str, str]] | None:
    """The block's (field, value) rows as written, or None when the block is absent.

    The header row is whatever precedes the delimiter, so a translated header is skipped too.
    """
    lines = metadata_block(text, marker)
    if lines is None:
        return None
    if len(lines) >= 2 and set(lines[1].replace("|", "").strip()) <= {"-", ":"}:
        lines = lines[2:]
    return [(k.strip(), v.strip()) for k, v in _META_ROW_RE.findall("\n".join(lines)) if not set(k.strip()) <= {"-"}]


def metadata(text: str, marker: str = DEFAULT_MARKER) -> dict[str, str]:
    """The rows as written, untranslated; `Layout.fields` gives the canonical view."""
    return dict(metadata_rows(text, marker) or [])


def status_of(fields: dict[str, str]) -> str | None:
    m = _STATUS_RE.match(fields.get("Status", ""))
    return m.group(1) if m else None


def title_of(text: str, proposal_id: str) -> str | None:
    m = re.search(rf"^# {re.escape(proposal_id)} — (.+)$", text, re.MULTILINE)
    return m.group(1).strip() if m else None


def section_body(text: str, index: int = 0) -> str:
    """The body of the `index`-th H2 section (fence-aware), stripped."""
    positions = heading_positions(text)
    if len(positions) <= index:
        return ""
    lines = text.splitlines()
    start = positions[index][1] + 1
    end = positions[index + 1][1] if index + 1 < len(positions) else len(lines)
    return "\n".join(lines[start:end]).strip()


def summary(text: str) -> str:
    """The first paragraph of the first section, blockquote markers removed."""
    para: list[str] = []
    for line in section_body(text).splitlines():
        line = line.lstrip("> ").strip()
        if not line:
            if para:
                break
            continue
        para.append(line)
    return " ".join(para)


def _without_code(text: str) -> str:
    """The text with fenced blocks and code spans blanked, so only real links remain."""
    source = text.splitlines()
    lines = ["" if code else _CODE_SPAN_RE.sub(lambda m: m.group(1) * 2, line) for line, code in zip(source, fenced(source))]
    return "\n".join(lines)


# ---------------------------------------------------------------------------------------------
# Templates and `new`


def template_path(layout: Layout, lang: str, suffix: str) -> Path:
    """The template one language's file follows: a project override first, then the kit's."""
    override = layout.dir / f"TEMPLATE{suffix}.md"
    if override.is_file():
        return override
    if lang != layout.primary:
        # A language pack may ship a translated skeleton; without one the mirror starts in the
        # primary language's shape and the project translates it.
        packed = KIT_DIR / "templates" / "packs" / lang / "files" / "proposal.md"
        if packed.is_file():
            return packed
    return DEFAULT_TEMPLATE


def template_headings(layout: Layout, lang: str, suffix: str) -> list[str]:
    return headings(template_path(layout, lang, suffix).read_text(encoding="utf-8"))


def language_switch(layout: Layout, stem: str, current: str) -> str:
    """The first line of every file of a mirrored proposal: one entry per language."""
    parts = []
    for lang, suffix in layout.languages():
        label = layout.words(lang).label
        parts.append(f"**{label}**" if lang == current else f"[{label}]({stem}{suffix}.md)")
    return " · ".join(parts)


def render_file(
    layout: Layout,
    lang: str,
    suffix: str,
    *,
    proposal_id: str,
    slug: str,
    title: str,
    status: str,
    topic: str,
    author: str,
) -> str:
    stem = f"{proposal_id}-{slug}"
    words = layout.words(lang)
    key = words.write_field
    rows = [
        words.header_row,
        META_DELIMITER,
        f"| {key('Proposal')} | [{proposal_id}]({stem}{suffix}.md) |",
        f"| {key('Author')} | [@{author}](https://github.com/{author}) |",
        f"| {key('Status')} | **{words.write_status(status)}** |",
    ]
    if layout.repo:
        rows.append(f"| {key('Tracking issue')} | [{words.search}]({layout.tracking_url(proposal_id)}) |")
    if topic:
        rows.append(f"| {key('Topic')} | {words.write_topic(topic)} |")
    values = {
        "language_switch": language_switch(layout, stem, lang) if layout.mirrors else "",
        "id": proposal_id,
        "title": title,
        "metadata": "\n".join([layout.meta_begin, *rows, layout.meta_end]),
    }
    raw = template_path(layout, lang, suffix).read_text(encoding="utf-8")

    def repl(m: re.Match[str]) -> str:
        if m.group(1) not in values:
            raise ProposalError(f"template uses unknown token {{{{{m.group(1)}}}}}")
        return values[m.group(1)]

    return _TOKEN_RE.sub(repl, raw).lstrip("\n").rstrip("\n") + "\n"


def resolve_author(explicit: str | None) -> str:
    """The author handle: the flag, then `$GITHUB_ACTOR`, then `git config github.user`."""
    if explicit:
        return explicit.lstrip("@")
    if actor := os.environ.get("GITHUB_ACTOR"):
        return actor
    result = subprocess.run(["git", "config", "--get", "github.user"], capture_output=True, text=True)
    if handle := result.stdout.strip():
        return handle
    raise ProposalError("no author handle: pass --author, or run `git config github.user <handle>`")


def scaffold(
    layout: Layout, slug: str, title: str, *, topic: str, status: str, author: str
) -> Path:
    """Create a placeholder proposal directory and its files; return the directory."""
    if not title.strip():
        raise ProposalError("--title must not be empty")
    if not SLUG_RE.match(slug):
        raise ProposalError(f"slug must be kebab-case (lower-case words joined by '-'): {slug!r}")
    if status not in layout.statuses:
        raise ProposalError(f"unknown status {status!r}; one of: {', '.join(layout.statuses)}")
    if layout.topics and topic not in layout.topics:
        raise ProposalError(f"unknown or missing --topic {topic!r}; one of: {', '.join(layout.topics)}")
    author = author.lstrip("@")
    target = layout.dir / f"{layout.placeholder}-{slug}"
    if target.exists():
        raise ProposalError(f"{target} already exists")
    clash = [p.name for p in iter_proposals(layout) if p.slug == slug]
    if clash:
        raise ProposalError(f"slug {slug!r} is already used by {clash[0]}")
    target.mkdir(parents=True)
    for lang, suffix in layout.languages():
        text = render_file(
            layout,
            lang,
            suffix,
            proposal_id=layout.placeholder,
            slug=slug,
            title=title,
            status=status,
            topic=topic,
            author=author,
        )
        (target / f"{target.name}{suffix}.md").write_text(text, encoding="utf-8")
    return target


# ---------------------------------------------------------------------------------------------
# `check`


def _subsequence(present: list[str], order: list[str]) -> bool:
    it = iter(order)
    return all(field in it for field in present)


def _dead_links(path: Path, text: str, root: Path) -> list[str]:
    problems = []
    for number, line in enumerate(_without_code(text).splitlines(), start=1):
        for m in _LINK_RE.finditer(line):
            target = m.group("target").split("#", 1)[0]
            if not target or target.startswith("/") or _SCHEME_RE.match(target):
                continue
            if not (path.parent / target).exists():
                rel = path.relative_to(root).as_posix()
                problems.append(f"{rel}:{number}: link target does not exist: {target!r}")
    return problems


def check_file(
    layout: Layout, proposal: Proposal, lang: str, suffix: str, text: str
) -> tuple[list[str], dict[str, str]]:
    """Return (problems, metadata) for one language file of a proposal."""
    problems: list[str] = []
    lines = text.splitlines()
    stem = proposal.name
    if layout.mirrors:
        want = language_switch(layout, stem, lang)
        if not lines or lines[0] != want:
            problems.append(f"first line must be the language switch {want!r}")
    if title_of(text, proposal.id) is None:
        problems.append(f"missing a '# {proposal.id} — <title>' heading (em dash, U+2014)")

    fields: dict[str, str] = {}
    words = layout.words(lang)
    rows = metadata_rows(text, layout.marker)
    if rows is None:
        problems.append(f"metadata block must be fenced by {layout.meta_begin} … {layout.meta_end}")
    else:
        block_lines = metadata_block(text, layout.marker) or []
        if not block_lines or block_lines[0] not in words.header_rows() or block_lines[1:2] != [META_DELIMITER]:
            problems.append(f"metadata block must open with {words.header_row!r} and {META_DELIMITER!r}")
        written = [k for k, _ in rows]
        unknown = [k for k in written if words.read_field(k) is None]
        if unknown:
            hint = f" (neither a field name nor a translation in the `{lang}` metadata table)" if words.fields else ""
            problems.append(f"unknown metadata field(s): {', '.join(unknown)}{hint}")
        keys = [c for c in (words.read_field(k) for k in written) if c is not None]
        fields = layout.fields(text, lang)
        required = set(ALWAYS_REQUIRED) | ({"Topic"} if layout.topics else set())
        missing = required - set(keys)
        if missing:
            problems.append(f"missing metadata field(s): {', '.join(words.write_field(k) for k in sorted(missing))}")
        if len(set(keys)) != len(keys):
            problems.append("a metadata field appears twice")
        if not _subsequence(keys, FIELD_ORDER):
            order = [words.write_field(k) for k in FIELD_ORDER]
            problems.append(f"metadata fields out of order: {written}; order is {order}")
        own = f"[{proposal.id}]({stem}{suffix}.md)"
        if "Proposal" in fields and fields["Proposal"] != own:
            problems.append(f"Proposal must be {own!r}, got {fields['Proposal']!r}")
        if "Author" in fields:
            m = _HANDLE_RE.match(fields["Author"])
            if not m or m.group(1) != m.group(2):
                problems.append(f"Author must be '[@handle](https://github.com/handle)', got {fields['Author']!r}")
        if "Status" in fields:
            status = status_of(fields)
            if status is None:
                problems.append(f"Status must be bold (**…**), got {fields['Status']!r}")
            elif status not in layout.statuses:
                allowed = ", ".join(words.write_status(s) for s in layout.statuses)
                problems.append(f"unknown Status {status!r}; one of: {allowed}")
        tracking = fields.get("Tracking issue")
        if tracking is not None and layout.repo and not layout.is_tracking_link(tracking, lang, proposal.id):
            want = f"[{words.search}]({layout.tracking_url(proposal.id)})"
            problems.append(f"Tracking issue must be {want!r} (derived from the id), got {tracking!r}")
        if layout.topics and "Topic" in fields and fields["Topic"] not in layout.topics:
            allowed = ", ".join(words.write_topic(t) for t in layout.topics)
            problems.append(f"unknown Topic {fields['Topic']!r}; one of: {allowed}")

    want_headings = template_headings(layout, lang, suffix)
    got = headings(text)
    if got != want_headings:
        problems.append(f"H2 headings must be exactly {want_headings} in order, got {got}")

    status = status_of(fields)
    if status is not None and status.casefold() == "rejected" and heading_positions(text):
        start = heading_positions(text)[0][1]
        following = (line for line in lines[start + 1 :] if line.strip())
        first, second = next(following, ""), next(following, "")
        marker = f"> **{words.write_status(status)}" if lang == layout.primary else "> **"
        if not first.startswith(marker) or not second.startswith(">") or not second[1:].strip():
            problems.append(
                f"a rejected proposal opens its first section with a '{marker} — <reason>.**' line "
                "and continues the blockquote with why it was rejected rather than deferred"
            )

    problems += _dead_links(proposal.file(suffix), text, layout.root)
    return [f"{stem}{suffix}.md: {p}" for p in problems], fields


def dangling_placeholders(layout: Layout) -> list[str]:
    """Links or paths that name a placeholder proposal from outside its own directory.

    Allocation rewrites only the proposal's own files, so such a reference dangles once the
    proposal is numbered. The naming pattern itself (`<placeholder>-<slug>`) is allowed.
    """
    token = re.escape(layout.placeholder)
    pattern = re.compile(rf"\]\([^)]*{token}(?!-<)|{token}-(?!<)")
    problems = []
    if not layout.dir.is_dir():
        return problems
    for path in sorted(layout.dir.rglob("*.md")):
        rel_parts = path.relative_to(layout.dir).parts
        if layout.placeholder_re.match(rel_parts[0]) or path.name.startswith("TEMPLATE"):
            continue
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if pattern.search(line):
                rel = path.relative_to(layout.root).as_posix()
                problems.append(f"{rel}:{lineno}: names an unallocated proposal: {line.strip()}")
    return problems


def check_tree(layout: Layout) -> list[str]:
    """Every format problem across all proposals, numbered and placeholder alike."""
    problems: list[str] = []
    seen: dict[int, str] = {}
    for proposal in iter_proposals(layout):
        if not SLUG_RE.match(proposal.slug):
            problems.append(f"{proposal.name}: slug must be kebab-case")
        if proposal.number is not None:
            if proposal.number in seen:
                problems.append(f"{proposal.name}: id {proposal.id} is also used by {seen[proposal.number]}")
            seen[proposal.number] = proposal.name
        primary_fields: dict[str, str] | None = None
        for lang, suffix in layout.languages():
            path = proposal.file(suffix)
            if not path.is_file():
                problems.append(f"{proposal.name}: missing {path.name}")
                continue
            found, fields = check_file(layout, proposal, lang, suffix, path.read_text(encoding="utf-8"))
            problems += found
            if primary_fields is None and lang == layout.primary:
                primary_fields = fields
            elif primary_fields is not None:
                for key in ("Status", "Topic"):
                    if fields.get(key) != primary_fields.get(key):
                        problems.append(
                            f"{path.name}: {key} {fields.get(key)!r} disagrees with the primary file's "
                            f"{primary_fields.get(key)!r}"
                        )
    return problems + dangling_placeholders(layout)


def _git(root: Path, *args: str, check: bool = True) -> str:
    result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
    if check and result.returncode != 0:
        raise ProposalError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout if result.returncode == 0 else ""


def numbers_on_ref(layout: Layout, ref: str) -> set[int]:
    """Proposal numbers present on a git ref; empty when the ref or git is unavailable."""
    try:
        out = _git(layout.root, "ls-tree", "--name-only", ref, f"{layout.rel_dir}/", check=False)
    except FileNotFoundError:
        return set()
    numbers = set()
    for line in out.splitlines():
        if m := layout.numbered_re.match(line.rsplit("/", 1)[-1]):
            numbers.add(int(m.group(1)))
    return numbers


def manual_numbers(layout: Layout, base: str) -> list[str]:
    """Numbered proposals that exist here but not on `base`: numbered by hand instead of allocated."""
    if layout.allow_manual:
        return []
    _git(layout.root, "rev-parse", "--verify", f"{base}^{{commit}}")
    on_base = numbers_on_ref(layout, base)
    return [
        f"{p.name}: a new proposal must use the placeholder id {layout.placeholder}; "
        "ids are allocated after merge"
        for p in iter_proposals(layout)
        if p.number is not None and p.number not in on_base
    ]


# ---------------------------------------------------------------------------------------------
# `find`


def resolve_id(layout: Layout, raw: str) -> str:
    """The canonical id for `P-0012`, `p-0012`, `0012`, `12`, or the placeholder."""
    text = raw.strip()
    if text.upper().startswith(f"{layout.prefix.upper()}-"):
        text = text[len(layout.prefix) + 1 :]
    if text.upper() == layout.placeholder[len(layout.prefix) + 1 :].upper():
        return layout.placeholder
    if not text.isdigit():
        raise ProposalError(f"unknown proposal id {raw!r}; expected {layout.token(1)}, a number, or {layout.placeholder}")
    return layout.token(int(text))


@dataclass(frozen=True)
class Row:
    id: str
    title: str
    status: str
    topic: str
    path: str


def find(
    layout: Layout,
    *,
    status: str | None = None,
    topic: str | None = None,
    grep: str | None = None,
    proposal_id: str | None = None,
) -> list[Row]:
    """Proposals matching every given filter, sorted by topic then id."""
    if status is not None:
        match = [s for s in layout.statuses if s.casefold() == status.casefold()]
        if not match:
            raise ProposalError(f"unknown status {status!r}; one of: {', '.join(layout.statuses)}")
        status = match[0]
    wanted = resolve_id(layout, proposal_id) if proposal_id is not None else None
    needle = grep.casefold() if grep is not None else None
    rows = []
    for p in iter_proposals(layout):
        if wanted is not None and p.id != wanted:
            continue
        path = p.file()
        if not path.is_file():
            raise ProposalError(f"{path}: missing")
        text = path.read_text(encoding="utf-8")
        fields = layout.fields(text)
        row = Row(
            id=p.id,
            title=title_of(text, p.id) or "",
            status=status_of(fields) or "",
            topic=fields.get("Topic", ""),
            path=path.relative_to(layout.root).as_posix(),
        )
        if status is not None and row.status != status:
            continue
        if topic is not None and topic.casefold() not in row.topic.casefold():
            continue
        if needle is not None:
            hay = " ".join([row.id, row.title, row.topic, summary(text)]).casefold()
            if needle not in hay:
                continue
        rows.append(row)
    return sorted(rows, key=lambda r: (r.topic, r.id))


def render_table(rows: list[Row], *, with_status: bool) -> str:
    if with_status:
        head = ["| ID | Proposal | Status | Topic | Path |", "|---|---|---|---|---|"]
        cells = [(r.id, r.title, r.status, r.topic, r.path) for r in rows]
    else:
        head = ["| ID | Proposal | Topic | Path |", "|---|---|---|---|"]
        cells = [(r.id, r.title, r.topic, r.path) for r in rows]
    # A pipe inside a title would shift every later column.
    body = ["| " + " | ".join(c.replace("|", r"\|") for c in row) + " |" for row in cells]
    return "\n".join([*head, *body])


# ---------------------------------------------------------------------------------------------
# `allocate`


def used_numbers(layout: Layout) -> set[int]:
    """Numbers to steer clear of: the working tree, plus the remote default branch (best effort).

    A checkout cut from an older default branch would otherwise compute `max + 1` from a stale
    view and hand out a number a parallel merge already took.
    """
    here = {p.number for p in iter_proposals(layout) if p.number is not None}
    return here | numbers_on_ref(layout, f"origin/{layout.default_branch}")


def merge_order(layout: Layout, proposals: list[Proposal]) -> list[Proposal]:
    """Placeholders in the order their first file landed on the first-parent history, then by slug.

    The first-parent history of the default branch is its merge order, so a backlog of
    placeholders numbered in one later run gets the same numbers it would have got one merge at a
    time. A proposal git does not know (untracked) sorts last.
    """
    try:
        commits = _git(layout.root, "rev-list", "--first-parent", "--reverse", "HEAD", check=False).split()
    except FileNotFoundError:
        commits = []
    position = {sha: i for i, sha in enumerate(commits)}
    last = len(commits) + 1

    def key(p: Proposal) -> tuple[int, str]:
        rel = p.file().relative_to(layout.root).as_posix()
        out = _git(
            layout.root, "log", "--first-parent", "--format=%H", "--diff-filter=A", "HEAD", "--", rel, check=False
        ).split()
        return (position.get(out[-1], last) if out else last, p.slug)

    return sorted(proposals, key=key)


def _move(root: Path, src: Path, dst: Path) -> None:
    result = subprocess.run(["git", "mv", str(src), str(dst)], cwd=root, capture_output=True, text=True)
    if result.returncode != 0:
        # Not tracked yet (a local draft): a plain rename leaves the same tree for `git add`.
        src.rename(dst)


def rename_proposal(layout: Layout, proposal: Proposal, new_token: str) -> Path:
    """Move a placeholder proposal to `new_token` and rewrite the id inside its own files.

    Walks the whole subtree, so supporting files and nested directories whose names carry the
    placeholder move too. A file that is not UTF-8 text (an image) moves but is not rewritten.
    """
    old = layout.placeholder
    new_dir = proposal.path.parent / f"{new_token}-{proposal.slug}"
    if new_dir.exists():
        raise ProposalError(f"refusing to assign {new_token}: {new_dir} already exists")
    _move(layout.root, proposal.path, new_dir)
    # Deepest first: moving a directory moves its subtree, invalidating paths collected below it.
    for entry in sorted(new_dir.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if old in entry.name:
            _move(layout.root, entry, entry.with_name(entry.name.replace(old, new_token)))
    for f in sorted(new_dir.rglob("*")):
        if not f.is_file():
            continue
        try:
            text = f.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if old in text:
            f.write_text(text.replace(old, new_token), encoding="utf-8")
    return new_dir


def allocate(layout: Layout, *, dry_run: bool = False) -> list[tuple[str, str]]:
    """Number every placeholder proposal; return (slug, new id) in allocation order."""
    pending = [p for p in iter_proposals(layout) if p.is_placeholder]
    if not pending:
        return []
    used = used_numbers(layout)
    next_number = max(used, default=0) + 1
    limit = 10**layout.digits - 1
    allocations = []
    for proposal in merge_order(layout, pending):
        while next_number in used:  # never hand out a taken number, even if `used` has gaps
            next_number += 1
        if next_number > limit:
            raise ProposalError(f"no {layout.digits}-digit id left for {proposal.slug}")
        token = layout.token(next_number)
        if not dry_run:
            rename_proposal(layout, proposal, token)
        used.add(next_number)
        allocations.append((proposal.slug, token))
        print(f"{'Would allocate' if dry_run else 'Allocated'} {token} for {proposal.slug}")
        next_number += 1
    return allocations


# ---------------------------------------------------------------------------------------------
# `guard`


def _show(root: Path, ref: str, path: str) -> bytes | None:
    result = subprocess.run(["git", "show", f"{ref}:{path}"], cwd=root, capture_output=True)
    return result.stdout if result.returncode == 0 else None


def guard(layout: Layout, base: str, head: str) -> list[str]:
    """Problems that make `base..head` more than a pure placeholder-to-id rename.

    The allocation commit is pushed with a token that may bypass branch protection, so no review
    or required check stands in its way. The legitimate commit always has one narrow shape: every
    file of a placeholder proposal deleted and re-added under a new id, its text differing only by
    that id. Anything else is refused, which caps what a misused token can land.
    """
    root = layout.root
    raw = _git(root, "diff", "--name-status", "--no-renames", "-z", base, head)
    parts = [p for p in raw.split("\0") if p]
    changes = list(zip(parts[0::2], parts[1::2]))
    problems: list[str] = []
    inside = f"{layout.rel_dir}/"
    deleted: set[str] = set()
    added: list[str] = []
    for status, path in changes:
        if not path.startswith(inside):
            problems.append(f"{path}: outside {inside}")
        elif status == "D":
            deleted.add(path)
        elif status == "A":
            added.append(path)
        else:
            problems.append(f"{path}: changed in place ({status}); allocation only renames")

    base_numbers = numbers_on_ref(layout, base)
    new_numbers: set[int] = set()
    matched: set[str] = set()
    for path in added:
        rest = path[len(inside) :]
        top = rest.split("/", 1)[0]
        m = layout.numbered_re.match(top)
        if not m:
            problems.append(f"{path}: added outside a numbered proposal directory")
            continue
        token = layout.token(int(m.group(1)))
        old = inside + rest.replace(token, layout.placeholder)
        if old not in deleted:
            problems.append(f"{path}: no placeholder file {old} was removed for it")
            continue
        matched.add(old)
        new_numbers.add(int(m.group(1)))
        before, after = _show(root, base, old), _show(root, head, path)
        if before is None or after is None:
            problems.append(f"{path}: cannot read both sides of the rename")
            continue
        try:
            expected = before.decode("utf-8").replace(layout.placeholder, token).encode("utf-8")
        except UnicodeDecodeError:
            expected = before
        if after != expected:
            problems.append(f"{path}: content differs beyond replacing {layout.placeholder} with {token}")
    for path in sorted(deleted - matched):
        problems.append(f"{path}: removed without a numbered counterpart")

    clash = sorted(new_numbers & base_numbers)
    if clash:
        problems.append(f"id(s) already taken on {base}: {', '.join(layout.token(n) for n in clash)}")
    if new_numbers and not clash:
        start = max(base_numbers, default=0) + 1
        want = set(range(start, start + len(new_numbers)))
        if new_numbers != want:
            got = ", ".join(layout.token(n) for n in sorted(new_numbers))
            problems.append(f"allocated ids {got} are not the next free ids from {layout.token(start)}")

    if _git(root, "rev-parse", head).strip() != _git(root, "rev-parse", "HEAD").strip():
        problems.append(f"check out {head} before guarding it: the format check reads the working tree")
    else:
        problems += check_tree(layout)
    return problems


# ---------------------------------------------------------------------------------------------
# CLI


def _layout() -> Layout:
    root = find_root(Path.cwd())
    config = load(root)
    if not config.has_pack("proposals"):
        raise ProposalError("the `proposals` pack is not enabled in .bagu/config.toml")
    return Layout.from_config(root, config)


def _report(title: str, problems: list[str]) -> int:
    if problems:
        print(f"{title}:", file=sys.stderr)
        for p in problems:
            print(f"  {p}", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="proposals.py", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    new = sub.add_parser("new", help="create a placeholder proposal from the template")
    new.add_argument("slug", help="kebab-case slug")
    new.add_argument("--title", required=True)
    new.add_argument("--topic", default="")
    new.add_argument("--status", default=None, help="defaults to the first configured status")
    new.add_argument("--author", default=None, help="GitHub handle (default: $GITHUB_ACTOR, git config github.user)")
    check = sub.add_parser("check", help="validate every proposal's format")
    check.add_argument("--base", help="also fail on proposals numbered by hand since this ref")
    find_p = sub.add_parser("find", help="print matching proposals as a Markdown table")
    find_p.add_argument("--status")
    find_p.add_argument("--topic")
    find_p.add_argument("--grep")
    find_p.add_argument("--id", dest="proposal_id")
    alloc = sub.add_parser("allocate", help="number placeholder proposals in merge order")
    alloc.add_argument("--dry-run", action="store_true")
    guard_p = sub.add_parser("guard", help="fail unless BASE..HEAD is a pure allocation rename")
    guard_p.add_argument("base")
    guard_p.add_argument("head")
    args = parser.parse_args(argv)
    try:
        layout = _layout()
        if args.cmd == "new":
            status = args.status or layout.statuses[0]
            target = scaffold(
                layout,
                args.slug,
                args.title,
                topic=args.topic,
                status=status,
                author=resolve_author(args.author),
            )
            print(f"Created {target.relative_to(layout.root).as_posix()}/ with id {layout.placeholder}.")
            print("The real id is allocated after the pull request merges; never pick one by hand.")
            return 0
        if args.cmd == "check":
            problems = check_tree(layout)
            if args.base:
                problems += manual_numbers(layout, args.base)
            code = _report("proposal format problems", problems)
            if code == 0:
                count = sum(1 for _ in iter_proposals(layout))
                print(f"proposals check: {count} proposal(s) match the format")
            return code
        if args.cmd == "find":
            if not any([args.status, args.topic, args.grep, args.proposal_id]):
                print("give at least one filter: --status, --topic, --grep, or --id", file=sys.stderr)
                return 1
            rows = find(
                layout, status=args.status, topic=args.topic, grep=args.grep, proposal_id=args.proposal_id
            )
            print(render_table(rows, with_status=args.status is None))
            return 0
        if args.cmd == "allocate":
            if not allocate(layout, dry_run=args.dry_run):
                print(f"No {layout.placeholder} proposals; nothing to allocate.")
            return 0
        if args.cmd == "guard":
            code = _report("allocation guard failed", guard(layout, args.base, args.head))
            if code == 0:
                print("allocation guard: the diff is a pure placeholder-to-id rename and the tree checks clean")
            return code
    except (ProposalError, ConfigError) as exc:
        print(f"proposals: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    sys.exit(main())
