"""MkDocs hook: rewrite links that escape ``docs/`` at build time.

A ``docs/`` page links to files outside the published tree (``../AGENTS.md``, ``../roadmaps/…``,
``../bajutsu/…``). Those paths resolve when GitHub renders the source, but ``mkdocs build --strict``
rejects them as unresolvable internal links. This hook leaves the source untouched and rewrites at
build time, so the source keeps a relative link that works on GitHub.

A link is left alone when it resolves to a file that exists inside ``docs/`` (MkDocs handles it),
and rewritten to ``https://github.com/…/blob/main/<path>`` (``tree`` for a directory) otherwise. The
decision resolves the link against the page's path and tests the result on disk, never by counting
``../`` segments: ``../concepts.md`` from ``docs/reference/cli.md`` stays inside ``docs/`` while
``../roadmaps/…`` from ``docs/README.md`` escapes it.

The rewriting core (:func:`rewrite_links`) is a pure function; :func:`on_page_markdown` is the thin
MkDocs adapter. No LLM, no network: the only I/O is the existence check against the working tree.

Limitation: the link parser stops a destination (or its optional title) at the first ``)``, so a
link whose URL or title contains a literal ``)`` is not handled.
"""

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Repository invariants with no single source in the mkdocs config to pull from.
REPO_BASE = "https://github.com/bajutsu-e2e/bajutsu"
DOCS_DIR_NAME = "docs"
DOCS_PREFIX = f"{DOCS_DIR_NAME}/"

# A markdown link/image destination: ``](dest)`` or ``](dest "title")``, optionally ``](<dest>)``.
_INLINE_RE = re.compile(r"\]\(\s*(?P<dest>[^)\s]+)(?P<rest>\s+[^)]*)?\)")
# A link reference definition at the start of a line: ``[label]: dest "optional title"``.
_REFDEF_RE = re.compile(r"^(?P<head>\s{0,3}\[[^\]]+\]:\s+)(?P<dest>\S+)(?P<rest>.*)$", re.MULTILINE)
# A URL with an explicit scheme (http:, mailto:, tel:, …); never a repo-relative path.
_SCHEME_RE = re.compile(r"^[a-zA-Z][\w+.-]*:")


@dataclass(frozen=True)
class LinkContext:
    """The build facts the rewriter needs to resolve a link.

    Attributes:
        repo_root: Repository root, used to test whether a target exists under ``docs/``.
    """

    repo_root: Path


def _with_fragment(url: str, fragment: str) -> str:
    """Re-attach a ``#fragment`` (kept verbatim from the source link) to a rewritten URL."""
    return f"{url}#{fragment}" if fragment else url


def _rewrite_dest(dest: str, src_path: str, ctx: LinkContext) -> str:
    """Rewrite one link destination, or return it unchanged when it should be left alone.

    Args:
        dest: The raw destination text (may be wrapped in ``<>`` and carry a ``#fragment``).
        src_path: The page's source path relative to ``docs/`` (e.g. ``reference/cli.md``).
        ctx: The build facts.

    Returns:
        The destination, rewritten to an absolute URL when it escapes ``docs/``, otherwise
        unchanged.
    """
    inner = dest[1:-1] if dest.startswith("<") and dest.endswith(">") else dest
    # Leave alone: explicit schemes, site-absolute / protocol-relative paths, pure fragments, and
    # any leftover ``<…>`` (the literal ``BE-NNNN-<slug>`` placeholder in docs prose).
    if _SCHEME_RE.match(inner) or inner.startswith(("/", "#")) or "<" in inner or ">" in inner:
        return dest

    path, _, fragment = inner.partition("#")
    if not path:  # a bare ``#anchor`` on this page
        return dest

    repo_rel = posixpath.normpath(posixpath.join(DOCS_DIR_NAME, posixpath.dirname(src_path), path))
    if repo_rel.startswith(".."):  # escapes the repo root entirely — can't form a URL, leave it
        return dest

    target = ctx.repo_root / repo_rel
    under_docs = repo_rel == DOCS_DIR_NAME or repo_rel.startswith(DOCS_PREFIX)
    if under_docs and target.exists():
        return dest  # resolves inside the built tree; let MkDocs handle it

    kind = "tree" if target.is_dir() else "blob"
    return _with_fragment(f"{REPO_BASE}/{kind}/main/{repo_rel}", fragment)


def rewrite_links(markdown: str, src_path: str, *, ctx: LinkContext) -> str:
    """Rewrite every link that escapes ``docs/`` in a page's markdown to an absolute URL.

    Args:
        markdown: The page's markdown source.
        src_path: The page's source path relative to ``docs/`` (forward slashes).
        ctx: The build facts.

    Returns:
        The markdown with escaping inline links, images, and reference definitions rewritten to
        GitHub URLs; links resolving inside ``docs/`` are left untouched.
    """

    def _inline(m: re.Match[str]) -> str:
        return f"]({_rewrite_dest(m.group('dest'), src_path, ctx)}{m.group('rest') or ''})"

    def _refdef(m: re.Match[str]) -> str:
        return f"{m.group('head')}{_rewrite_dest(m.group('dest'), src_path, ctx)}{m.group('rest')}"

    return _REFDEF_RE.sub(_refdef, _INLINE_RE.sub(_inline, markdown))


def on_page_markdown(markdown: str, *, page: Any, config: Any, **_: Any) -> str:
    """MkDocs hook entry point: rewrite repo-escaping links before rendering."""
    ctx = LinkContext(repo_root=Path(config["docs_dir"]).resolve().parent)
    return rewrite_links(markdown, page.file.src_path.replace("\\", "/"), ctx=ctx)
