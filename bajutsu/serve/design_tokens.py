"""Parse the serve Web UI's design tokens out of ``bajutsu/templates/serve.tokens.css``.

The stylesheet is the single source of truth for the tokens: the page inlines it, and the read-only
``GET /api/design-tokens`` route exposes the same declarations as JSON through this parser.
"""

from __future__ import annotations

import re

# Token-name prefix -> group. Anything unmatched is a color, so a new palette token lands in the
# color group without a registry edit.
_TOKEN_GROUP_PREFIXES: tuple[tuple[str, str], ...] = (
    ("--motion-", "transitions"),
    ("--fs-", "typography"),
    ("--sp-", "spacing"),
    ("--radius-", "shape"),
    ("--focus-", "shape"),
    ("--measure-", "layout"),
)


def _token_group(name: str) -> str:
    """The group *name* belongs to, by its first matching prefix (colors when none match)."""
    for prefix, group in _TOKEN_GROUP_PREFIXES:
        if name.startswith(prefix):
            return group
    return "colors"


def parse_design_tokens(css: str) -> dict[str, dict[str, dict[str, str]]]:
    """Extract every custom property declared in *css*, grouped by kind.

    Args:
        css: The token stylesheet's text (``serve.tokens.css``).

    Returns:
        A mapping with the keys ``"colors"``, ``"transitions"``, ``"typography"``, ``"spacing"``,
        ``"shape"`` and ``"layout"``. Each maps a token name to its metadata: ``"default"`` is the value the
        ``:root`` block declares (the dark appearance, which doubles as the fallback), or ``""`` when
        only another block declares it. A transition token also carries ``"type"``: ``"keyframe"``,
        ``"easing"`` or ``"duration"``.
    """
    # Strip /* … */ comments once so the discovery scan and the default fill read the same text.
    css_no_comments = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)

    tokens_found: dict[str, dict[str, str]] = {}
    for match in re.finditer(r"--([\w-]+)\s*:", css_no_comments):
        token_name = f"--{match.group(1)}"
        if _token_group(token_name) == "transitions":
            # Infer the type from the trailing segment, so a name that merely contains a keyword
            # (e.g. --motion-release containing "ease") is not misclassified.
            last_seg = token_name.rsplit("-", 1)[-1]
            if last_seg in ("enter", "leave"):
                t = "keyframe"
            elif last_seg == "ease":
                t = "easing"
            else:
                t = "duration"
            tokens_found[token_name] = {"type": t, "default": ""}
        else:
            tokens_found[token_name] = {"default": ""}

    # `:root` shares its rule with `[data-theme="dark"]`; match any selector list that contains it
    # so a reorder of that list does not silently zero every default.
    root_match = re.search(r":root\b[^{]*\{([^}]*)\}", css_no_comments)
    if root_match:
        for match in re.finditer(r"--([\w-]+)\s*:\s*([^;]+);", root_match.group(1)):
            token_name = f"--{match.group(1)}"
            if token_name in tokens_found:
                tokens_found[token_name]["default"] = match.group(2).strip()

    groups: dict[str, dict[str, dict[str, str]]] = {
        "colors": {},
        "transitions": {},
        "typography": {},
        "spacing": {},
        "shape": {},
        "layout": {},
    }
    for name, meta in tokens_found.items():
        groups[_token_group(name)][name] = meta
    return groups
