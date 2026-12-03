"""Turn Maestro's view hierarchy, from either entry point, into the `Element`s every backend shares.

Maestro documents neither schema, so this follows the step 0 fixtures in `tests/fixtures/maestro/`.
The two entry points print two forms of one tree:

* `maestro hierarchy` (CLI) nests `{"attributes": {...}, "children": [...]}` with full attribute
  names and string booleans.
* `inspect_screen` (MCP) abbreviates names (`rid`, `txt`, `a11y`) and leaves out every value equal
  to a default, both of which its own `ui_schema` states.

Both are normalized into UI Automator's attribute names and handed to the adb backend's parser. The
selector mapping, the derived label of a clickable container, and the trait rules then match the
adb actuator's to the letter, so a scenario resolves the same element on either actuator.

A node without bounds (the root, a window wrapper) is not a UI node: its children join its parent.
The hierarchy also carries System UI windows, such as the status bar, which a `uiautomator dump`
of the app window leaves out. A window holding any System UI resource id is dropped, unless every
window is System UI (the notification shade is open), in which case the screen is what is in front.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any
from xml.etree import ElementTree as ET

from bajutsu.common.drivers import base
from bajutsu.common.drivers.adb import parse_hierarchy

_SYSTEMUI_PREFIX = "com.android.systemui:"

# The MCP form's abbreviations and defaults, used when a payload leaves its own `ui_schema` out.
_MCP_ABBREVIATIONS = {
    "b": "bounds",
    "txt": "text",
    "rid": "resource-id",
    "a11y": "content-desc",
    "hint": "hintText",
    "cls": "class",
    "scroll": "scrollable",
    "c": "children",
}
_MCP_DEFAULTS: dict[str, Any] = {
    "enabled": True,
    "clickable": False,
    "focused": False,
    "selected": False,
    "checked": False,
    "scrollable": False,
}

# The CLI's names for the attributes UI Automator spells otherwise.
_CLI_RENAMES = {"accessibilityText": "content-desc", "hintText": "hint"}

# The UI Automator attributes the adb parser reads; anything else Maestro adds is dropped.
_KEPT = (
    "bounds",
    "text",
    "resource-id",
    "content-desc",
    "hint",
    "class",
    "clickable",
    "enabled",
    "focused",
    "selected",
    "checked",
    "scrollable",
)


class HierarchyUnreadable(ValueError):
    """The text is neither of Maestro's two hierarchy forms."""


def parse(text: str) -> list[base.Element]:
    """The elements of a Maestro hierarchy in either form, System UI windows dropped.

    Raises:
        HierarchyUnreadable: `text` is not JSON, or is JSON in neither form.
    """
    try:
        data: Any = json.loads(text)
    except json.JSONDecodeError as exc:
        raise HierarchyUnreadable(f"Maestro hierarchy is not JSON: {exc}") from exc
    if isinstance(data, dict) and "ui_schema" in data and isinstance(data.get("elements"), list):
        nodes = [_from_mcp(n, data["ui_schema"]) for n in data["elements"]]
    elif isinstance(data, dict) and "attributes" in data:
        nodes = [_from_cli(data)]
    else:
        raise HierarchyUnreadable("Maestro hierarchy is in neither the CLI nor the MCP form")
    root = ET.Element("hierarchy")
    windows = [w for n in nodes for w in _flatten_unbounded(n)]
    app_windows = [w for w in windows if not _is_system_ui(w)]
    root.extend(app_windows or windows)
    return parse_hierarchy(ET.tostring(root, encoding="unicode"))


def _node(attrs: Mapping[str, str], children: list[ET.Element]) -> ET.Element:
    node = ET.Element("node", {k: attrs[k] for k in _KEPT if attrs.get(k)})
    node.extend(children)
    return node


def _flag(value: object) -> str:
    return "true" if value is True or value == "true" else "false"


def _from_cli(raw: Mapping[str, Any]) -> ET.Element:
    attrs = {_CLI_RENAMES.get(k, k): str(v) for k, v in (raw.get("attributes") or {}).items()}
    children = [_from_cli(c) for c in raw.get("children") or []]
    return _node(attrs, children)


def _from_mcp(raw: Mapping[str, Any], schema: Mapping[str, Any]) -> ET.Element:
    abbreviations = {**_MCP_ABBREVIATIONS, **(schema.get("abbreviations") or {})}
    defaults = {**_MCP_DEFAULTS, **(schema.get("defaults") or {})}
    full: dict[str, Any] = {abbreviations.get(k, k): v for k, v in defaults.items()}
    full.update({abbreviations.get(k, k): v for k, v in raw.items()})
    children = [_from_mcp(c, schema) for c in full.pop("children", None) or []]
    attrs: dict[str, str] = {}
    for key, value in full.items():
        name = _CLI_RENAMES.get(key, key)
        attrs[name] = _flag(value) if isinstance(value, bool) else str(value)
    return _node(attrs, children)


def _flatten_unbounded(node: ET.Element) -> list[ET.Element]:
    """`node` itself when it has bounds; otherwise its bounded descendants, nearest first."""
    if node.get("bounds"):
        return [node]
    return [w for child in node for w in _flatten_unbounded(child)]


def _is_system_ui(window: ET.Element) -> bool:
    return any((n.get("resource-id") or "").startswith(_SYSTEMUI_PREFIX) for n in window.iter())
