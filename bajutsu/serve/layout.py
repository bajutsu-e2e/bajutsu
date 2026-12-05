"""Load and validate the serve Web UI's layout file (BE-XXXX).

``bajutsu/templates/serve.layout.yaml`` describes the list-and-detail screens as data. The browser
renders it (``serve.layout.mjs``); the server reads it as data, checks its shape here, and embeds it
as JSON in the page. A malformed file fails at start, not in a user's browser. The names the file
uses (components, icons, predicates, actions) are checked against the browser's registries by a
Node.js test, since the registries are JavaScript.
"""

from __future__ import annotations

import functools
import json
from pathlib import Path
from typing import Any

import yaml

from bajutsu.serve._paths import TEMPLATES_DIR

LAYOUT_FILE = TEMPLATES_DIR / "serve.layout.yaml"

# Mirrors of the browser registries in serve.layout.mjs; tests/serve/test_layout_registry.py keeps them equal.
COMPONENTS = frozenset({"hint", "block", "checkbox", "button"})
ICONS = frozenset(
    {
        "file",
        "sparkle",
        "lock",
        "bug",
        "server",
        "palette",
        "people",
        "bars",
        "pulse",
        "target",
        "compare",
        "pie",
    }
)
PREDICATES = frozenset({"always", "orgs-listed", "multi-target"})

_SCREEN_KEYS = {
    "id", "title", "sections", "element_class", "key_attr", "nav_label", "nav_testid",
    "nav_attrs", "back_testid", "detail_tail", "tail",
}  # fmt: skip
_SECTION_KEYS = {"id", "title", "icon", "testid", "panel_testid", "when", "groups", "slot"}
_NODE_KEYS = {"id", "title", "dom_id", "testid", "use", "props", "when", "on", "children", "slot"}
_KEY_ATTRS = {"data-section", "data-view"}


class LayoutError(ValueError):
    """The layout file is malformed."""


def _need(cond: bool, where: str, msg: str) -> None:
    if not cond:
        raise LayoutError(f"{LAYOUT_FILE.name}: {where}: {msg}")


def _unknown(obj: dict[str, Any], allowed: set[str], where: str) -> None:
    extra = sorted(set(obj) - allowed)
    _need(not extra, where, f"unknown key(s) {extra}")


def _claim(seen: set[str], value: Any, where: str, key: str) -> None:
    """Register one test id the renderer will emit; every screen shares one document."""
    _need(isinstance(value, str), where, f"`{key}` is a string")
    _need(value not in seen, where, f"duplicate {key} {value!r}")
    seen.add(value)


def _node(n: Any, where: str, depth: int, seen: set[str]) -> None:
    _need(isinstance(n, dict), where, "a node must be a mapping")
    _unknown(n, _NODE_KEYS, where)
    kinds = [k for k in ("use", "slot", "children") if k in n]
    _need(len(kinds) == 1, where, "a node has exactly one of `use`, `slot`, `children`")
    if "use" in n:
        _need(n["use"] in COMPONENTS, where, f"unknown component {n['use']!r}")
    if "slot" in n:
        _need(
            isinstance(n["slot"], str) and n["slot"].startswith("legacy:"),
            where,
            "a slot is named `legacy:<id>`",
        )
    if "children" in n:
        _need(depth < 3, where, "a group nests one level deep at most")
        _need(isinstance(n["children"], list), where, "`children` is a list")
        for i, c in enumerate(n["children"]):
            _node(c, f"{where}.children[{i}]", depth + 1, seen)
    if "when" in n:
        _need(n["when"] in PREDICATES, where, f"unknown predicate {n['when']!r}")
    for ev, action in (n.get("on") or {}).items():
        _need(isinstance(ev, str) and isinstance(action, str), where, "`on` maps names to names")
    for key in ("dom_id", "testid"):
        if key in n:
            _need(isinstance(n[key], str), where, f"`{key}` is a string")
            _need(n[key] not in seen, where, f"duplicate {key} {n[key]!r}")
            seen.add(n[key])


def _tail(nodes: Any, where: str, seen: set[str]) -> None:
    _need(isinstance(nodes, list), where, "must be a list")
    for i, n in enumerate(nodes):
        _node(n, f"{where}[{i}]", 1, seen)


def validate(layout: Any) -> None:
    """Check the layout's shape; raise ``LayoutError`` on the first fault."""
    _need(
        isinstance(layout, dict) and set(layout) == {"screens"}, "root", "expected only `screens`"
    )
    screens = layout["screens"]
    _need(isinstance(screens, list) and bool(screens), "screens", "a non-empty list")
    seen: set[str] = set()
    screen_ids: set[str] = set()
    for sc in screens:
        _need(isinstance(sc, dict), "screens", "a screen must be a mapping")
        sid = sc.get("id")
        _need(
            isinstance(sid, str) and sid not in screen_ids,
            "screens",
            f"bad or duplicate id {sid!r}",
        )
        screen_ids.add(sid)
        where = f"screen {sid}"
        _unknown(sc, _SCREEN_KEYS, where)
        _need(isinstance(sc.get("title"), str), where, "needs a title")
        _need(sc.get("key_attr", "data-section") in _KEY_ATTRS, where, "bad key_attr")
        _claim(seen, f"view.{sid}", where, "view testid")
        _claim(seen, sc.get("nav_testid", f"{sid}.tabs"), where, "nav_testid")
        _claim(seen, sc.get("back_testid", f"{sid}.back-to-list"), where, "back_testid")
        secs = sc.get("sections")
        _need(isinstance(secs, list) and bool(secs), where, "needs sections")
        sec_ids: set[str] = set()
        for s in secs:
            _need(isinstance(s, dict), where, "a section must be a mapping")
            swhere = f"{where} section {s.get('id')!r}"
            _unknown(s, _SECTION_KEYS, swhere)
            _need(
                isinstance(s.get("id"), str) and s["id"] not in sec_ids,
                swhere,
                "bad or duplicate id",
            )
            sec_ids.add(s["id"])
            # The ids the renderer emits, defaults included (serve.layout.mjs renderTab and
            # renderSectionBody). A slot-only section has no panel of its own: its block brings one.
            _claim(seen, s.get("testid", f"{sid}.tab-{s['id']}"), swhere, "testid")
            if "groups" in s:
                default = f"{sid}.panel-{s['id']}"
                _claim(seen, s.get("panel_testid", default), swhere, "panel_testid")
            _need(isinstance(s.get("title"), str), swhere, "needs a title")
            _need(s.get("icon") in ICONS, swhere, f"unknown icon {s.get('icon')!r}")
            _need(("groups" in s) != ("slot" in s), swhere, "exactly one of `groups`, `slot`")
            if "when" in s:
                _need(s["when"] in PREDICATES, swhere, f"unknown predicate {s['when']!r}")
            if "slot" in s:
                _need(
                    isinstance(s["slot"], str) and s["slot"].startswith("legacy:"),
                    swhere,
                    "a slot is named `legacy:<id>`",
                )
            for g in s.get("groups", []):
                _need(
                    isinstance(g, dict) and "children" in g,
                    swhere,
                    "a section holds groups; a component never sits directly in one",
                )
                _node(g, f"{swhere} group {g.get('id')!r}", 1, seen)
        _tail(sc.get("detail_tail", []), f"{where} detail_tail", seen)
        _tail(sc.get("tail", []), f"{where} tail", seen)


@functools.lru_cache(maxsize=1)
def load_layout(path: Path = LAYOUT_FILE) -> dict[str, Any]:
    """Read and validate the layout file."""
    layout = yaml.safe_load(path.read_text(encoding="utf-8"))
    validate(layout)
    return layout  # type: ignore[no-any-return]


def layout_json() -> str:
    """The layout as JSON safe to place inside a ``<script>`` element."""
    return json.dumps(load_layout(), ensure_ascii=False).replace("<", "\\u003c")
