"""The design catalog's "Reads …" captions must match the CSS rules that draw each component (BE-0553).

The caption lives in serve.components.mjs and the truth lives in the CSS layers, so nothing
else keeps them honest. This reads both templates as text: no JavaScript runs.
"""

from __future__ import annotations

import re

from bajutsu.serve._paths import TEMPLATES_DIR

_ENTRY = re.compile(
    r"\{id:'([\w-]+)',group:'(\w+)',label:'[^']+',tokens:\[([^\]]*)\],cls:\[([^\]]*)\]"
)


def _names(raw: str) -> list[str]:
    return re.findall(r"'([^']+)'", raw)


def _catalog() -> list[tuple[str, str, list[str], list[str]]]:
    src = (TEMPLATES_DIR / "serve.components.mjs").read_text(encoding="utf-8")
    return [(i, g, _names(t), _names(c)) for i, g, t, c in _ENTRY.findall(src)]


def _component_rules() -> list[tuple[str, str]]:
    # BE-0560 unit 5 split serve.css into layers; reading the concatenated layer set in served
    # order keeps this check's reach identical — the marker heads serve.components.css, and the
    # segment from it onward is what this check has always read.
    css = "".join(
        (TEMPLATES_DIR / name).read_text(encoding="utf-8")
        for name in ("serve.base.css", "serve.components.css", "serve.views.css")
    )
    css = css[css.index("/* Design-system components (BE-0553)") :]
    return [(sel.strip(), body) for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)]


def _tokens_read(classes: list[str], rules: list[tuple[str, str]]) -> set[str]:
    found: set[str] = set()
    for sel, body in rules:
        if any(re.search(rf"\.{re.escape(c)}(?![\w-])", sel) for c in classes):
            found.update(re.findall(r"var\((--[\w-]+)\)", body))
    return found


def test_every_catalog_entry_is_parsed_and_grouped() -> None:
    entries = _catalog()
    # The parser must see every entry, or the checks below would pass vacuously. The count is
    # whitespace-insensitive, so an entry the stricter parser misses fails here instead of passing.
    src = (TEMPLATES_DIR / "serve.components.mjs").read_text(encoding="utf-8")
    assert len(entries) == len(re.findall(r"\{\s*id\s*:", src)) >= 28
    assert {g for _, g, _, _ in entries} == {
        "Actions",
        "Status",
        "Navigation",
        "Data",
        "Input",
        "Layout",
        "Overlay",
    }


def test_each_components_caption_names_exactly_the_tokens_its_rules_read() -> None:
    rules = _component_rules()
    for cid, _group, tokens, classes in _catalog():
        read = _tokens_read(classes, rules)
        # Two entries draw colors inline from the render function (the timeline segments), so a
        # declared token may legitimately come from there rather than from a rule.
        inline = {"--ok", "--ng"} if cid == "timeline-bar" else set()
        assert set(tokens) == read | inline, cid
