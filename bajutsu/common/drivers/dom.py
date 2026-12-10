"""DOM → Element normalization shared by the Playwright backend and the WebView bridge.

Walks a flat list of DOM-node records (the shape QUERY_JS produces) into the normalized
``Element`` the rest of the core consumes. Pure and unit-tested — no browser, no Simulator.
"""

from __future__ import annotations

from typing import Any

from bajutsu.common.drivers import base

# One pass over the document, in document order, so an `index` selector counts positions the same
# way whichever kind of node each candidate is. Two kinds of node come back:
#
# - a control or tagged node (`sel`): `data-testid` is its identifier, its role or tag its trait;
# - a text node's own element (`<p>`, `<span>`, a heading) that `sel` does not match: flagged `text`
#   and normalized to the `staticText` trait iOS reports for a label, so a scenario can find and
#   assert on plain copy. Text inside an interactive control is skipped, since the control's own
#   label already carries it, as is text that only repeats its nearest tagged ancestor's label —
#   either would turn a selector that resolved to one element into an ambiguous one.
#
# Which attributes name an element is the caller's choice (BE-0543): `idAttrs`, in priority order,
# defaults to `data-testid` so a caller that passes nothing behaves as it always did. An element a
# listed attribute adds to the walk and nothing else would have (an `id` on a `<div>`) is *extra*:
# it never becomes a text element's tagged ancestor, and it carries no label unless it is a text
# element the walk already reported, so a `label` selector that resolves to one element today does
# not turn ambiguous after the list grows.
DEFAULT_ID_ATTRIBUTES: tuple[str, ...] = ("data-testid",)

# The identifier rule, shared with the driver's hit test so the two read the same attribute: the
# value of the first listed attribute the element has. Expects `idAttrs` in scope.
ID_OF_JS = """const idOf = (el) => {
    for (const a of idAttrs) {
      const v = el.getAttribute(a);
      if (v !== null) return v;
    }
    return null;
  };"""

_QUERY_TEMPLATE = """
(idAttrs) => {
  // Playwright hands a function `null` for an argument left out, which a default parameter would
  // not replace, so the default is applied here.
  if (!idAttrs) idAttrs = ['data-testid'];
  /*ID_OF*/
  // A link, image, or <time> keeps its meaningful value in an attribute, not the `value`
  // property. A custom ARIA range widget (role=slider/progressbar/…) reports through aria-value*,
  // which wins even when its host element has a `value` of its own (`<button>`'s "", `<li>`'s 0).
  // A native control (form field, determinate <progress>, <meter>) keeps its live `value`: its
  // aria-valuenow can lag what was typed or set. An indeterminate <progress> publishes its ARIA
  // value or nothing — never the 0 its `value` property reports, which would read as a
  // determinate 0%. An empty aria-valuetext falls through to aria-valuenow. (<area> needs no arm:
  // the UA stylesheet hides it, so the walk below never collects one.)
  const valueOf = (el) => {
    const tag = el.tagName.toLowerCase();
    if (tag === 'a') return el.getAttribute('href');
    if (tag === 'img') return el.getAttribute('src');
    if (tag === 'time') return el.getAttribute('datetime');
    const aria = el.getAttribute('aria-valuetext') || el.getAttribute('aria-valuenow');
    if (tag === 'progress' && !el.hasAttribute('value')) return aria;
    const native = tag === 'input' || tag === 'select' || tag === 'textarea'
                   || tag === 'progress' || tag === 'meter';
    if (aria !== null && !native && el.hasAttribute('role')) return aria;
    if ('value' in el) return el.value;
    return aria;
  };
  // A labelled form field takes its name from its first associated <label> (`for` or wrapping, as
  // the browser resolves `el.labels`) after `aria-label` and before its own text, so a styled
  // checkbox whose <label> draws it is addressable by the name a user reads (BE-0523). Any other
  // labelable element (a <button>, an <output>) is named from its own content first, as the
  // accessibility mapping names it, and falls back to its <label> only when empty. A label
  // wrapping a <select> or <textarea> would otherwise fold the control's own options or text into
  // the name, so that subtree is left out of a copy of the label.
  const labelText = (tie, el) => {
    if (!(tie.contains(el) && el.matches('select, textarea'))) {
      return (tie.innerText || tie.textContent || '').trim();
    }
    const copy = tie.cloneNode(true);
    for (const inner of copy.querySelectorAll('select, textarea')) inner.remove();
    return (copy.textContent || '').trim();
  };
  const nameOf = (el) => {
    const aria = el.getAttribute('aria-label');
    if (aria) return aria;
    const text = (el.innerText || el.textContent || '').trim();
    if (text && !el.matches('input, select, textarea')) return text.slice(0, 200);
    const tie = el.labels && el.labels.length ? el.labels[0] : null;
    const tied = tie ? labelText(tie, el) : '';
    if (tied) return tied.slice(0, 200);
    return text ? text.slice(0, 200) : null;
  };
  // A native checkbox or radio reports its type, which the role map reads as the toggle trait an
  // ARIA role=checkbox / role=radio already gets; any other element reports its tag.
  const nativeRole = (el) => {
    const tag = el.tagName.toLowerCase();
    return tag === 'input' && (el.type === 'checkbox' || el.type === 'radio') ? el.type : tag;
  };
  const out = [];
  const base = '[data-testid], button, a, input, select, textarea, [role]';
  const added = idAttrs.filter((a) => a !== 'data-testid').map((a) => '[' + a + ']');
  const sel = added.length ? base + ', ' + added.join(', ') : base;
  const controls = 'button, a, input, select, textarea, [role=button], [role=link], '
    + '[role=tab], [role=menuitem], [role=menuitemcheckbox], [role=menuitemradio], [role=option], '
    + '[role=checkbox], [role=radio], [role=switch], [role=combobox], [role=listbox], '
    + '[role=slider], [role=spinbutton], [role=textbox], [role=searchbox]';
  // A replaced element's children are fallback content no user sees while the element renders.
  const skip = 'head, script, style, noscript, template, select, datalist, '
    + 'video, audio, canvas, object, iframe';
  const labels = new Map();
  const ownsText = (el) => {
    for (const n of el.childNodes) {
      if (n.nodeType === Node.TEXT_NODE && n.data.trim()) return true;
    }
    return false;
  };
  // Whether a plain element is reported as a text element: its own copy, outside any control, that
  // does not merely repeat its nearest tagged ancestor's label.
  const isText = (el, label) => {
    if (!ownsText(el) || el.closest(skip)) return false;
    // A stray text node directly under <body> would otherwise make the whole page one label.
    if (el === document.body || el === document.documentElement) return false;
    const parent = el.parentElement;
    if (parent && parent.closest(controls)) return false;
    const host = parent && parent.closest(base);
    return !(host && labels.get(host) === label);
  };
  for (const el of document.querySelectorAll('*')) {
    const tagged = el.matches(sel);
    const extra = tagged && !el.matches(base);
    if (!tagged && (!ownsText(el) || el.closest(skip))) continue;
    // A stray text node directly under <body> would otherwise make the whole page one label.
    if (!tagged && (el === document.body || el === document.documentElement)) continue;
    const r = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden') continue;
    if (r.width === 0 && r.height === 0) continue;
    const label = nameOf(el);
    const asText = (!tagged || extra) && isText(el, label);
    if (!tagged && !asText) continue;
    if (asText) {
      out.push({
        identifier: tagged ? idOf(el) : null, role: null, label: label, value: null, text: true,
        secure: false, disabled: false, selected: false,
        frame: [r.x, r.y, r.width, r.height],
      });
      continue;
    }
    if (!extra) labels.set(el, label);
    out.push({
      identifier: idOf(el),
      role: el.getAttribute('role') || nativeRole(el),
      label: extra ? null : label,
      value: valueOf(el),
      secure: el.type === 'password',
      disabled: el.disabled === true || el.getAttribute('aria-disabled') === 'true',
      selected: el.getAttribute('aria-selected') === 'true'
                || el.getAttribute('aria-checked') === 'true'
                || el.checked === true,
      frame: [r.x, r.y, r.width, r.height],
    });
  }
  return out;
}
"""
QUERY_JS = _QUERY_TEMPLATE.replace("/*ID_OF*/", ID_OF_JS)
# The page scripts carry their own default (Playwright hands a function `null` for an argument left
# out), and the driver omits that argument whenever the configured list equals the constant, so the
# literal in the script and `DEFAULT_ID_ATTRIBUTES` have to stay equal.
ID_ATTRIBUTES_DEFAULT_JS = repr(list(DEFAULT_ID_ATTRIBUTES))
assert f"if (!idAttrs) idAttrs = {ID_ATTRIBUTES_DEFAULT_JS};" in QUERY_JS

# The accessible-name rule `QUERY_JS` applies, lifted out so the web driver's hit check compares the
# very name the tree reported (BE-0523) rather than a second copy that could drift from it.
_NAME_OF_END = "    return text ? text.slice(0, 200) : null;\n  };\n"
NAME_OF_JS = QUERY_JS[
    QUERY_JS.index("  const labelText = ") : QUERY_JS.index(_NAME_OF_END) + len(_NAME_OF_END)
]

# `QUERY_JS` with each record also carrying `getAttribute(name)` for every name in `attrs` (BE-0466's
# `read_attributes`), `null` for a missing attribute, so one walk serves a whole assertion block. Derived rather than written out, so the walk — and with it what
# `resolve_unique` sees — cannot drift from the query's; `QUERY_JS` itself stays the string the
# BajutsuKit WebView bridge mirrors (`tests/test_dom_query_js_sync.py`), which reads no attribute.
_FRAME_FIELD = "frame: [r.x, r.y, r.width, r.height],"
_QUERY_HEAD = "(idAttrs) => {"
assert QUERY_JS.count(_FRAME_FIELD) == 2 and QUERY_JS.startswith("\n" + _QUERY_HEAD)
ATTRIBUTE_QUERY_JS = QUERY_JS.replace(_QUERY_HEAD, "(attrs, idAttrs) => {", 1).replace(
    _FRAME_FIELD, f"{_FRAME_FIELD} attributes: attrs.map((a) => el.getAttribute(a)),"
)

# The field rules `QUERY_JS` applies to one element, lifted out so a `css` match (BE-0542) reads the
# very value, role, and name the tree would report for the same element rather than a second copy.
_VALUE_OF_START, _VALUE_OF_END = "  const valueOf = ", "  // A labelled form field takes its name"
_NATIVE_ROLE_START, _NATIVE_ROLE_END = "  const nativeRole = ", "  const out = [];"
VALUE_OF_JS = QUERY_JS[QUERY_JS.index(_VALUE_OF_START) : QUERY_JS.index(_VALUE_OF_END)]
NATIVE_ROLE_JS = QUERY_JS[QUERY_JS.index(_NATIVE_ROLE_START) : QUERY_JS.index(_NATIVE_ROLE_END)]

# Resolve each CSS string with the page's own `querySelectorAll` (BE-0542): every visible match,
# built into a record with the field rules above. Unlike `QUERY_JS` it applies no collection filter,
# so a `<canvas>` or a plain `<div>` the tree never lists can match. Visible is `display` /
# `visibility` as the tree reads it, and, as the BE-0525 point-action resolver requires, a box with
# a width *and* height above zero, so a hidden copy neither counts nor becomes the target. A string
# the browser rejects comes back as `{error}` rather than a thrown error, which the driver would
# report as a browser fault.
CSS_QUERY_JS = (
    "(sels, idAttrs, attrs) => {\n"
    "  if (!idAttrs) idAttrs = ['data-testid'];\n"
    "  if (!attrs) attrs = [];\n"
    f"  {ID_OF_JS}\n{VALUE_OF_JS}{NAME_OF_JS}{NATIVE_ROLE_JS}"
    "  return sels.map((sel) => {\n"
    "    let nodes;\n"
    "    try { nodes = document.querySelectorAll(sel); }\n"
    "    catch (e) { return {error: String((e && e.message) || e)}; }\n"
    "    const elements = [];\n"
    "    for (const el of nodes) {\n"
    "      const style = getComputedStyle(el);\n"
    "      if (style.display === 'none' || style.visibility === 'hidden') continue;\n"
    "      const r = el.getBoundingClientRect();\n"
    "      if (!(r.width > 0 && r.height > 0)) continue;\n"
    "      elements.push({\n"
    "        identifier: idOf(el),\n"
    "        role: el.getAttribute('role') || nativeRole(el),\n"
    "        label: nameOf(el),\n"
    "        value: valueOf(el),\n"
    "        secure: el.type === 'password',\n"
    "        disabled: el.disabled === true || el.getAttribute('aria-disabled') === 'true',\n"
    "        selected: el.getAttribute('aria-selected') === 'true'\n"
    "                  || el.getAttribute('aria-checked') === 'true'\n"
    "                  || el.checked === true,\n"
    "        frame: [r.x, r.y, r.width, r.height],\n"
    "        attributes: attrs.map((a) => el.getAttribute(a)),\n"
    "      });\n"
    "    }\n"
    "    return {elements: elements};\n"
    "  });\n"
    "}"
)
assert f"if (!idAttrs) idAttrs = {ID_ATTRIBUTES_DEFAULT_JS};" in CSS_QUERY_JS

# Every visible element of the document, for the `tag` selector (BE-0577). A separate script from
# `QUERY_JS`, which stays the string the BajutsuKit WebView bridge mirrors: widening that walk to
# collect every element would edit it and the copy, and the sync test pins the two. It applies no
# collection filter, so a `<dialog>`, a `<nav>`, or a bare `<div>` the tree never lists can match.
# Visible is `display` / `visibility` and a box that is not zero in both width and height, as
# `QUERY_JS` reads it. Each record carries the lowercase element name and `tagOnly`, which keeps it
# out of every selector without `tag`. One `frame:` line, so the attribute variant derives from it.
TAGGED_QUERY_JS = (
    "(idAttrs) => {\n"
    "  if (!idAttrs) idAttrs = ['data-testid'];\n"
    f"  {ID_OF_JS}\n{VALUE_OF_JS}{NAME_OF_JS}{NATIVE_ROLE_JS}"
    "  const out = [];\n"
    "  for (const el of document.querySelectorAll('*')) {\n"
    "    const style = getComputedStyle(el);\n"
    "    if (style.display === 'none' || style.visibility === 'hidden') continue;\n"
    "    const r = el.getBoundingClientRect();\n"
    "    if (r.width === 0 && r.height === 0) continue;\n"
    "    out.push({\n"
    "      identifier: idOf(el),\n"
    "      role: el.getAttribute('role') || nativeRole(el),\n"
    "      label: nameOf(el),\n"
    "      value: valueOf(el),\n"
    "      secure: el.type === 'password',\n"
    "      disabled: el.disabled === true || el.getAttribute('aria-disabled') === 'true',\n"
    "      selected: el.getAttribute('aria-selected') === 'true'\n"
    "                || el.getAttribute('aria-checked') === 'true'\n"
    "                || el.checked === true,\n"
    f"      {_FRAME_FIELD}\n"
    "      tag: el.tagName.toLowerCase(),\n"
    "      tagOnly: true,\n"
    "    });\n"
    "  }\n"
    "  return out;\n"
    "}"
)
assert f"if (!idAttrs) idAttrs = {ID_ATTRIBUTES_DEFAULT_JS};" in TAGGED_QUERY_JS
assert TAGGED_QUERY_JS.count(_FRAME_FIELD) == 1
assert TAGGED_QUERY_JS.startswith(_QUERY_HEAD)
# `TAGGED_QUERY_JS` reading the named attributes per record, as `ATTRIBUTE_QUERY_JS` does for the page
# query, so an `attribute` assertion on a `tag` selector reads from the same instant.
TAGGED_ATTRIBUTE_QUERY_JS = TAGGED_QUERY_JS.replace(
    _QUERY_HEAD, "(attrs, idAttrs) => {", 1
).replace(_FRAME_FIELD, f"{_FRAME_FIELD} attributes: attrs.map((a) => el.getAttribute(a)),")

# Every `<input type=file>` the page's own `querySelectorAll` matches (BE-0535), hidden ones included:
# a page often hides the input behind a styled button, and the ordinary tree skips an element with no
# box. `index` is the node's position in that same `querySelectorAll` result, which the driver reads
# again to reach the element handle `set_input_files` needs. A string the browser rejects comes back
# as `{error}` rather than a thrown error, which the driver would report as a browser fault.
FILE_INPUT_QUERY_JS = (
    "(sel, idAttrs) => {\n"
    "  if (!idAttrs) idAttrs = ['data-testid'];\n"
    f"  {ID_OF_JS}\n{VALUE_OF_JS}{NAME_OF_JS}{NATIVE_ROLE_JS}"
    "  let nodes;\n"
    "  try { nodes = document.querySelectorAll(sel); }\n"
    "  catch (e) { return {error: String((e && e.message) || e)}; }\n"
    "  const inputs = [];\n"
    "  [...nodes].forEach((el, index) => {\n"
    "    if (!(el instanceof HTMLInputElement) || el.type !== 'file') return;\n"
    "    const r = el.getBoundingClientRect();\n"
    "    inputs.push({\n"
    "      identifier: idOf(el),\n"
    "      role: el.getAttribute('role') || nativeRole(el),\n"
    "      label: nameOf(el),\n"
    "      value: valueOf(el),\n"
    "      secure: false,\n"
    "      disabled: el.disabled === true,\n"
    "      selected: false,\n"
    "      frame: [r.x, r.y, r.width, r.height],\n"
    "      multiple: el.multiple === true,\n"
    "      index: index,\n"
    "    });\n"
    "  });\n"
    "  return {inputs: inputs};\n"
    "}"
)
assert f"if (!idAttrs) idAttrs = {ID_ATTRIBUTES_DEFAULT_JS};" in FILE_INPUT_QUERY_JS

# The trait a plain text element carries — the same name iOS reports for a static label.
STATIC_TEXT = "staticText"

# Map HTML tags and ARIA roles to the platform-neutral trait names that doctor's
# ACTIONABLE_TRAITS recognises.  Unmapped roles pass through as-is (so a developer-set
# ARIA role like "slider" still lands in traits even without an explicit entry here).
_ROLE_MAP: dict[str, str] = {
    # links
    "a": base.Trait.LINK,
    "link": base.Trait.LINK,
    # buttons / tappable openers
    "button": base.Trait.BUTTON,
    "select": base.Trait.BUTTON,
    "combobox": base.Trait.BUTTON,
    "listbox": base.Trait.BUTTON,
    # text inputs
    "input": "textField",
    "textbox": "textField",
    "spinbutton": "textField",
    "searchbox": "searchField",
    "textarea": "textView",
    # toggles
    "checkbox": "switch",
    "radio": "switch",
    "switch": "switch",
    # selectable items
    "option": "cell",
    "menuitem": "cell",
    "menuitemcheckbox": "cell",
    "menuitemradio": "cell",
    # slider and tab pass through as-is (they already match ACTIONABLE_TRAITS)
}


def _str_or_none(v: Any) -> str | None:
    if v is None or v == "":
        return None
    return str(v)


def _norm_role(role: str | None) -> str | None:
    if not role:
        return None
    return _ROLE_MAP.get(role, role)


def _to_element(rec: dict[str, Any]) -> base.Element:
    traits: list[str] = []
    role = _norm_role(_str_or_none(rec.get("role")))
    if role:
        traits.append(role)
    if rec.get("text"):
        traits.append(STATIC_TEXT)
    # `input[type=password]` carries no ARIA role, so it reaches `_ROLE_MAP` as a bare `input` and
    # normalizes to `textField` indistinguishably from a plain one. The trait is added alongside
    # that role rather than replacing it, so the field stays a text input to selectors and the crawl.
    if rec.get("secure"):
        traits.append(base.Trait.SECURE_TEXT_FIELD)
    if rec.get("disabled"):
        traits.append(base.Trait.NOT_ENABLED)
    if rec.get("selected"):
        traits.append(base.Trait.SELECTED)
    f = rec.get("frame") or [0, 0, 0, 0]
    el: base.Element = {
        "identifier": _str_or_none(rec.get("identifier")),
        "label": _str_or_none(rec.get("label")),
        "value": _str_or_none(rec.get("value")),
        "traits": traits,
        "frame": (float(f[0]), float(f[1]), float(f[2]), float(f[3])),
        "nativeZ": None,
    }
    if rec.get("tagOnly"):
        el["tag"] = str(rec["tag"]).lower()
        el["tagOnly"] = True
    return el


def parse_dom(records: list[dict[str, Any]]) -> list[base.Element]:
    """Map the QUERY_JS records to normalized Elements (the browser-free, unit-tested core)."""
    return [_to_element(r) for r in records if isinstance(r, dict)]


def parse_css_matches(
    results: list[Any], css: list[str]
) -> list[list[base.Element] | base.SelectorError]:
    """Map `CSS_QUERY_JS` results to one Elements list per string, or the error the browser gave (BE-0542)."""
    out: list[list[base.Element] | base.SelectorError] = []
    for sel, res in zip(css, results, strict=True):
        if isinstance(res, dict) and "error" in res:
            out.append(base.SelectorError(f"invalid css selector {sel!r}: {res['error']}"))
        elif isinstance(res, dict) and isinstance(res.get("elements"), list):
            out.append(parse_dom(res["elements"]))
        else:
            # Counting zero would let a negated `exists` pass on a read that never happened.
            out.append(
                base.SelectorError(
                    f"web browser fault: css read for {sel!r} returned {type(res).__name__}"
                )
            )
    return out


def parse_css_attribute_matches(
    results: list[Any], css: list[str]
) -> list[list[tuple[base.Element, list[str | None]]] | base.SelectorError]:
    """`parse_css_matches`, each match paired with the attributes the same script read for it (BE-0542).

    The `attribute` assertion resolves a `css` selector in the page call that reads the attribute,
    so the match and its value come from one instant, as a tree selector's do (BE-0466).
    """
    out: list[list[tuple[base.Element, list[str | None]]] | base.SelectorError] = []
    for sel, res in zip(css, results, strict=True):
        if isinstance(res, dict) and isinstance(res.get("elements"), list):
            out.append(parse_dom_with_attributes(res["elements"]))
        else:
            (err,) = parse_css_matches([res], [sel])
            out.append(err if isinstance(err, base.SelectorError) else base.SelectorError(str(sel)))
    return out


def parse_dom_with_attributes(
    records: list[dict[str, Any]],
) -> list[tuple[base.Element, list[str | None]]]:
    """`parse_dom`, each Element paired with the attributes `ATTRIBUTE_QUERY_JS` read for it (BE-0466).

    Positional, in the order the names were passed to the script. Unlike `value`, an empty string is
    kept: an attribute present with no value reads as `""`, which an `attribute` assertion tells
    apart from a missing one (`None`).
    """
    out: list[tuple[base.Element, list[str | None]]] = []
    for r in records:
        if isinstance(r, dict):
            raw = r.get("attributes")
            values = [None if v is None else str(v) for v in raw] if isinstance(raw, list) else []
            out.append((_to_element(r), values))
    return out
