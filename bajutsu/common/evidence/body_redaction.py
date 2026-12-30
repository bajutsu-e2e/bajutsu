"""Mask key-named values in a network body or URL by its format.

A text pattern reaches one scalar after a key, so an array, an object, an XML element or a value
holding a delimiter keeps part of itself. Each function here reads one format instead. A body that
is none of them is returned unchanged, for the caller's text patterns to handle.
"""

from __future__ import annotations

import json
import re
import urllib.parse
from collections.abc import Set
from typing import Any

# Comments and CDATA run to the end when unterminated, and no branch can cross a `<`, so a hostile
# body is scanned in linear time.
_XML_TOKEN = re.compile(
    r"<!--(?:(?!-->).)*(?:-->|\Z)"
    r"|<!\[CDATA\[(?:(?!\]\]>).)*(?:\]\]>|\Z)"
    r"""|<(/?)([^\s/<>!?"']+)((?:"[^"<]*"|'[^'<]*'|[^'"<>])*)>""",
    re.S,
)
# The value is optional so a long bare name is consumed once rather than retried from each offset.
_XML_ATTRIBUTE = re.compile(r"""([^\s=/"'<>]+)(?:(\s*=\s*)("[^"]*"|'[^']*'))?""")
_FORM_SHAPE = re.compile(r"""[^\s=&<>{}"]+=[^\s<>{}"]*""")
_URL = re.compile(r"""https?://[^\s"'<>]+""")


def parse_json(body: str, names: Set[str]) -> tuple[Any, bool]:
    """The parsed JSON *body*, and whether any object in it has a key in *names*.

    Every object is seen as it is parsed, including one a later duplicate key overrides, so
    serializing the result again drops that hidden value. `(None, False)` when not JSON.
    """
    if not body.lstrip().startswith(("{", "[")):
        return None, False
    named = False

    def collect(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        nonlocal named
        named = named or any(k.lower() in names for k, _ in pairs)
        return dict(pairs)

    try:
        return json.loads(body, object_pairs_hook=collect), named
    except (ValueError, RecursionError):
        return None, False


def is_form(body: str, content_type: str) -> bool:
    """Whether *body* is form-encoded, by its declared type or, with none, by its shape."""
    if content_type:
        return "x-www-form-urlencoded" in content_type
    return all(_FORM_SHAPE.fullmatch(piece) for piece in body.split("&"))


def mask_form(text: str, names: Set[str], placeholder: str) -> str:
    """Replace the whole value of each `name=value` pair whose name is in *names*.

    The pairs are read as `parse_qsl` reads them but rewritten in place, so an unmasked pair keeps
    its original encoding.
    """
    pieces = text.split("&")
    for i, piece in enumerate(pieces):
        for name, value in urllib.parse.parse_qsl(piece, keep_blank_values=True):
            # `user[password]` names `password` too.
            parts = [name, *re.findall(r"[^\[\]]+", name)]
            if value and any(p.lower() in names for p in parts):
                pieces[i] = f"{piece.partition('=')[0]}={placeholder}"
    return "&".join(pieces)


def mask_url(url: str, names: Set[str], placeholder: str) -> str:
    """`mask_form` over a URL's query and fragment."""
    head, hash_mark, fragment = url.partition("#")
    base, question, query = head.partition("?")
    return (
        base
        + question
        + mask_form(query, names, placeholder)
        + hash_mark
        + mask_form(fragment, names, placeholder)
    )


def mask_urls_in(text: str, names: Set[str], placeholder: str) -> str:
    """`mask_url` over every absolute URL quoted inside free text."""
    return _URL.sub(lambda m: mask_url(m.group(0), names, placeholder), text)


def mask_xml(body: str, names: Set[str], placeholder: str) -> str:
    """Mask the content of each element named in *names*, with every attribute it carries.

    An element not named in *names* keeps its content, and loses only the value of an attribute
    whose own name is in *names*. A name matches with or without its namespace prefix. The body is scanned rather than parsed, so
    the rest keeps its bytes, no entity is ever expanded, and a truncated element is masked to the
    end.
    """

    def named(name: str) -> bool:
        return name.lower() in names or name.rpartition(":")[2].lower() in names

    def attributes(text: str, *, every: bool) -> str:
        def mask(m: re.Match[str]) -> str:
            if m.group(3) is None or not (every or named(m.group(1))):
                return m.group(0)
            quote = m.group(3)[0]
            return f"{m.group(1)}{m.group(2)}{quote}{placeholder}{quote}"

        return _XML_ATTRIBUTE.sub(mask, text)

    out: list[str] = []
    copied = 0
    inside: str | None = None  # the masked element now open
    depth = 0
    for m in _XML_TOKEN.finditer(body):
        closing, name, rest = m.group(1), m.group(2), m.group(3)
        if name is None:
            continue
        empty = rest.endswith("/")
        if inside is not None:
            if name == inside:
                depth += -1 if closing else 0 if empty else 1
                if not depth:
                    out.append(placeholder)
                    copied, inside = m.start(), None
            continue
        if closing:
            continue
        out.append(body[copied : m.start()])
        out.append(f"<{name}{attributes(rest, every=named(name))}>")
        copied = m.end()
        if named(name) and not empty:
            inside, depth = name, 1
    out.append(placeholder if inside is not None else body[copied:])
    return "".join(out)
