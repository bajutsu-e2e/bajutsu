"""Rich-text decomposition.

Turn selectors / matchers / assertions into (class, text) token parts the template renders.
"""

from __future__ import annotations

import json
from typing import Any

from bajutsu.common.drivers import base
from bajutsu.common.report.format import Part, _gnum

# --- rich-text decomposition (selectors / matchers -> token parts) ---


def _join(*groups: list[Part]) -> list[Part]:
    """Concatenate non-empty part-groups, separated by a single space."""
    out: list[Part] = []
    for g in groups:
        if not g:
            continue
        if out:
            out.append(("", " "))
        out.extend(g)
    return out


def _id_text(v: Any) -> str:
    """An id / idMatches value for display; a list of OR candidates joins with ` | ` (BE-0221)."""
    return " | ".join(base.id_candidates(v))


def _sel_parts(sel: dict[str, Any]) -> list[Part]:
    groups: list[list[Part]] = []
    if sel.get("id") is not None:
        groups.append([("id", "#" + _id_text(sel["id"]))])
    if sel.get("idMatches") is not None:
        groups.append([("id", "id~" + _id_text(sel["idMatches"]))])
    if sel.get("label") is not None:
        groups.append([("str", f"“{sel['label']}”")])
    if sel.get("labelMatches") is not None:
        groups.append([("re", f"label~/{sel['labelMatches']}/")])
    if sel.get("traits"):
        groups.append([("kw", "[" + ", ".join(sel["traits"]) + "]")])
    if sel.get("value") is not None:
        groups.append([("", "value="), ("str", f"“{sel['value']}”")])
    if sel.get("index") is not None:
        groups.append([("num", f"n={sel['index']}")])
    if sel.get("within"):
        groups.append([("", "within("), *_sel_parts(sel["within"]), ("", ")")])
    return _join(*groups) or [("", "?")]


def _pt_parts(p: Any) -> list[Part]:
    if isinstance(p, (list, tuple)) and len(p) == 2:
        return [("", "("), ("num", _gnum(p[0])), ("", ", "), ("num", _gnum(p[1])), ("", ")")]
    return [("", "?")]


def _textmatch_parts(m: dict[str, Any]) -> list[Part]:
    for op, sign in (("equals", "=="), ("contains", "contains"), ("matches", "matches")):
        if m.get(op) is not None:
            return [("", f"{sign} "), ("str", f"“{m[op]}”")]
    return [("", "?")]


def _countmatch_parts(m: dict[str, Any]) -> list[Part]:
    for op, sign in (("equals", "=="), ("atLeast", "≥"), ("atMost", "≤")):
        if m.get(op) is not None:
            return [("", f"{sign} "), ("num", str(m[op]))]
    return [("", "?")]


def _request_parts(m: dict[str, Any]) -> tuple[list[Part], list[Part]]:
    """(target, comparison) for a request matcher.

    Target is the matched method / endpoint, comparison is the expected status / count. Shared by
    the `request` assertion and the `until: { request }` wait.
    """
    tg: list[list[Part]] = []
    if m.get("method") is not None:
        tg.append([("kw", str(m["method"]).upper())])
    if m.get("url") is not None:
        tg.append([("str", str(m["url"]))])
    if m.get("urlMatches") is not None:
        tg.append([("re", f"url~/{m['urlMatches']}/")])
    if m.get("path") is not None:
        tg.append([("str", str(m["path"]))])
    if m.get("pathMatches") is not None:
        tg.append([("re", f"path~/{m['pathMatches']}/")])
    cg: list[list[Part]] = []
    for field in ("query", "body"):  # key/value dictionaries (BE-0463), shown as compact JSON
        if m.get(field) is not None:
            text = json.dumps(m[field], separators=(",", ":"), ensure_ascii=False)
            cg.append([("", f"{field} ⊇ "), ("str", text)])
    if m.get("status") is not None:
        cg.append([("", "status == "), ("num", str(m["status"]))])
    if m.get("bodyMatches") is not None:
        cg.append([("", "body~"), ("re", f"/{m['bodyMatches']}/")])
    if m.get("count") is not None:
        cg.append([("", "count == "), ("num", str(m["count"]))])
    return _join(*tg) or [("", "?")], _join(*cg)


def _assert_parts(a: dict[str, Any]) -> tuple[str, list[Part], list[Part]]:
    """Decompose one assertion into (kind, target-parts, comparison-parts)."""
    if "exists" in a:
        ex = a["exists"]
        sel = ex.get("sel", ex)
        return ("not exists" if ex.get("negate") else "exists"), _sel_parts(sel), []
    for kind in ("value", "label"):
        if kind in a:
            m = a[kind]
            return kind, _sel_parts(m["sel"]), _textmatch_parts(m)
    if "count" in a:
        m = a["count"]
        return "count", _sel_parts(m["sel"]), _countmatch_parts(m)
    for kind in ("enabled", "disabled", "selected"):
        if kind in a:
            return kind, _sel_parts(a[kind]), []
    if "request" in a:
        target, comp = _request_parts(a["request"])
        return "request", target, comp
    if "visual" in a:
        m = a["visual"]
        vcomp: list[Part] = [("", "≤ "), ("num", f"{_gnum(m.get('threshold', 0))}%")]
        if m.get("element"):  # element-scoped comparison (BE-0171)
            vcomp += [("", " · "), ("kw", "element-scoped")]
        if m.get("exclude"):
            vcomp += [("", " · "), ("kw", f"{len(m['exclude'])} excluded")]
        return "visual", [("str", str(m.get("baseline", "?")))], vcomp
    return "?", [], []


def _directional_parts(payload: dict[str, Any]) -> list[Part]:
    """Detail for a directional gesture — `<direction> on <sel> · <amount>`.

    Shared by `swipe`'s `{on,direction}` form and `drag`, which carry the same payload shape, so a
    field added to that shape renders identically for both instead of drifting between two branches.
    """
    parts: list[Part] = [("", f"{payload.get('direction', '')} on "), *_sel_parts(payload["on"])]
    if payload.get("amount") is not None:
        parts += [("", " · "), ("num", _gnum(payload["amount"]))]
    return parts


# One branch per step action: the count tracks the schema's size, not tangled logic, and a split
# would leave no single place a new step action's rendering clearly belongs (BE-0386).
def _step_desc_parts(action: str, payload: Any) -> list[Part]:  # noqa: C901, PLR0911
    """The tokenized detail for a single (non-assert) step action."""
    if action in ("tap", "doubleTap"):
        return _sel_parts(payload)
    if action == "longPress":
        return [*_sel_parts(payload["sel"]), ("", " · "), ("num", f"{_gnum(payload['duration'])}s")]
    if action == "type":
        out: list[Part] = [("str", f"“{payload.get('text', '')}”")]
        if payload.get("into"):
            out += [("", " into "), *_sel_parts(payload["into"])]
        if payload.get("submit"):
            out += [("", " + submit")]
        return out
    if action == "press":
        return _press_parts(payload)
    if action == "swipe":
        if payload.get("on"):
            return _directional_parts(payload)
        return [*_pt_parts(payload.get("from")), ("", " → "), *_pt_parts(payload.get("to"))]
    if action == "pinch":
        return [*_sel_parts(payload["sel"]), ("", " · ×"), ("num", _gnum(payload["scale"]))]
    if action == "rotate":
        return [
            *_sel_parts(payload["sel"]),
            ("", " · "),
            ("num", f"{_gnum(payload['radians'])} rad"),
        ]
    if action == "drag":
        return _directional_parts(payload)
    if action == "scroll":
        parts: list[Part] = [
            ("", f"{payload.get('direction', '')} to "),
            *_sel_parts(payload["to"]),
        ]
        if payload.get("within"):
            parts += [("", " within "), *_sel_parts(payload["within"])]
        return parts
    if action == "wait":
        return _wait_parts(payload)
    if action == "sleep":
        # The reason is what a reviewer weighs a fixed pause by, so it renders beside the length.
        return [
            ("num", f"{_gnum(payload['seconds'])}s"),
            ("", " — "),
            ("str", str(payload["reason"])),
        ]
    if action == "parallel":
        out = [("num", str(len(payload.get("steps") or []))), ("", " requests")]
        expected = payload.get("statusCounts")
        if expected:
            wanted = ", ".join(f"{status}: {n}" for status, n in expected.items())
            out += [("", " · expecting "), ("str", wanted)]
        return out
    if action == "relaunch":
        return [("", "relaunch")]
    if action in ("navigate", "openUrl"):
        # The string-valued actions (BE-0464, BE-0487): the payload is the URL itself.
        return [("str", str(payload))]
    if action == "setViewport":
        return [("num", f"{payload['width']}×{payload['height']}")]
    return []


def _press_parts(payload: Any) -> list[Part]:
    """A `press` step's key, its repeat count when not 1, and its `into` field (BE-0527).

    A dumped `press` is always the mapping form; a hand-written report payload may be the shorthand
    string.
    """
    if isinstance(payload, str):
        return [("str", payload)]
    parts: list[Part] = [("str", str(payload.get("key", "")))]
    if (count := payload.get("count", 1)) != 1:
        parts += [("", " × "), ("num", _gnum(count))]
    if payload.get("into"):
        parts += [("", " into "), *_sel_parts(payload["into"])]
    return parts


def _wait_parts(payload: dict[str, Any]) -> list[Part]:
    if payload.get("for"):
        cond: list[Part] = [("", "for "), *_sel_parts(payload["for"])]
    else:
        until = payload.get("until")
        if isinstance(until, dict) and "gone" in until:
            cond = [("", "until gone "), *_sel_parts(until["gone"])]
        elif isinstance(until, dict) and "request" in until:
            target, comp = _request_parts(until["request"])
            segs = [s for s in (target, comp) if s and s != [("", "?")]]
            cond = [("", "until request ")]
            for j, seg in enumerate(segs):
                if j:
                    cond.append(("", " · "))
                cond.extend(seg)
        else:
            cond = [("", f"until {until}")]
    return [*cond, ("", " (≤"), ("num", f"{_gnum(payload.get('timeout'))}s"), ("", ")")]
