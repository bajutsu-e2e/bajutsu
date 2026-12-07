"""Map a Maestro selector onto a Bajutsu selector without loosening what it matches (BE-0567)."""

from __future__ import annotations

import re
import warnings
from dataclasses import dataclass
from typing import Any

from bajutsu.maestro.report import Unsupported, flag

# Any of these makes a `text` a pattern rather than a literal (BE-0567 *Selectors and waits*).
_METACHARS = re.compile(r"[\\^$.|?*+()\[\]{}]")
# Constructs Java and Python read differently, or that Python's `re` does not have.
_DIALECT_GAPS = re.compile(r"\\[zZhHvVRQEGpP]|&&|\(\?<[A-Za-z]")
# Selector keys this module reads; every other key on a command is that command's own parameter.
SELECTOR_KEYS = frozenset(
    {
        "text",
        "id",
        "index",
        "enabled",
        "selected",
        "checked",
        "focused",
        "childOf",
        "css",
        "above",
        "below",
        "leftOf",
        "rightOf",
        "containsChild",
        "containsDescendants",
        "traits",
        "width",
        "height",
        "tolerance",
    }
)
_NO_EQUIVALENT = (
    "checked",
    "focused",
    "above",
    "below",
    "leftOf",
    "rightOf",
    "containsChild",
    "containsDescendants",
    "traits",
    "width",
    "height",
    "tolerance",
)


@dataclass(frozen=True)
class Matcher:
    """A translated selector, and whether it also demands the element be enabled."""

    selector: dict[str, Any]
    require_enabled: bool = False


def check_pattern(pattern: str) -> None:
    """Refuse a regular expression Python would read differently from Maestro.

    Raises:
        Unsupported: the pattern uses a construct with no faithful Python reading.
    """
    if _DIALECT_GAPS.search(pattern):
        raise Unsupported(f"regular expression {pattern!r} means something else in Python's `re`")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error")  # a set-operation lookalike warns instead of failing
            re.compile(pattern)
    except (re.error, Warning) as e:
        raise Unsupported(f"regular expression {pattern!r} does not compile in Python: {e}") from e


def text_selector(text: str) -> dict[str, Any]:
    """A literal `label`, or an anchored `labelMatches` (which otherwise only searches)."""
    if not text:
        raise Unsupported("an empty text selector matches no particular element")
    if not _METACHARS.search(text):
        return {"label": text}
    check_pattern(text)
    return {"labelMatches": f"^(?:{text})$"}


def id_selector(ident: str) -> dict[str, Any]:
    """A literal `id`, or an `idMatches` glob when the pattern uses `.*` and nothing else.

    A lone `.` is read literally: dotted identifiers are the common form, and the literal reading
    only matches fewer elements.
    """
    if not ident:
        raise Unsupported("an empty id selector matches no particular element")
    parts = ident.split(".*")
    if any(_METACHARS.search(p.replace(".", "")) for p in parts):
        raise Unsupported(f"id pattern {ident!r} has no glob form (only `.*` translates)")
    if len(parts) == 1:
        return {"id": ident}
    # A glob has no escape character, but a literal `[`, `?`, or `*` cannot reach here: each is a
    # metacharacter the check above refused.
    return {"idMatches": "*".join(parts)}


def matcher(value: Any, *, platform: str) -> Matcher:
    """Translate a selector in its shorthand (string) or mapping form.

    Raises:
        Unsupported: a key has no Bajutsu equivalent, or the mapping selects nothing.
    """
    if isinstance(value, str):
        return Matcher(text_selector(value))
    if not isinstance(value, dict):
        raise Unsupported(f"a selector is a string or a mapping, got {value!r}")
    unknown = [k for k in value if k not in SELECTOR_KEYS or k in _NO_EQUIVALENT]
    if unknown:
        raise Unsupported(f"selector key {sorted(unknown)[0]!r} has no Bajutsu equivalent")
    if "css" in value:
        return _css(value, platform)
    selector: dict[str, Any] = {}
    if "text" in value:
        selector.update(text_selector(_scalar(value["text"], "text")))
    if "id" in value:
        selector.update(id_selector(_scalar(value["id"], "id")))
    if traits := _state_traits(value):
        selector["traits"] = traits
    if "childOf" in value:
        selector["within"] = _parent(value["childOf"], platform)
    require_enabled = "enabled" in value and flag(value["enabled"], "enabled")
    if not selector:
        raise Unsupported("the selector names no text, id, state, or parent")
    if "index" in value:
        selector["index"] = _index(value["index"])
    return Matcher(selector, require_enabled)


def _scalar(value: Any, key: str) -> str:
    # `str()` of an empty `text:` would select the literal label "None".
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise Unsupported(f"`{key}` needs a value, got {value!r}")
    return str(value)


def _css(value: dict[str, Any], platform: str) -> Matcher:
    if platform != "web":
        raise Unsupported("a css selector exists on web only")
    if set(value) != {"css"}:
        raise Unsupported("a css selector cannot be combined with other selector keys")
    return Matcher({"css": str(value["css"])})


def _state_traits(value: dict[str, Any]) -> list[str]:
    traits = []
    if "enabled" in value and not flag(value["enabled"], "enabled"):
        traits.append("notEnabled")
    if "selected" in value:
        if not flag(value["selected"], "selected"):
            raise Unsupported("`selected: false` has no Bajutsu equivalent")
        traits.append("selected")
    return traits


def _parent(value: Any, platform: str) -> dict[str, Any]:
    parent = matcher(value, platform=platform)
    if parent.require_enabled or "css" in parent.selector:
        raise Unsupported("`childOf` takes a text or id parent")
    return parent.selector


def _index(value: Any) -> int:
    index = int(value) if isinstance(value, str) and value.isdigit() else value
    if isinstance(index, bool) or not isinstance(index, int) or index < 0:
        raise Unsupported(f"`index` must be a non-negative integer, got {value!r}")
    return index
