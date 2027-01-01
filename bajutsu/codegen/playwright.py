"""Generate a native Playwright test (TypeScript) from a recorded scenario.

A passing scenario is the deterministic source of truth; emitting a Playwright test lets a
team run the same flow in their existing Playwright CI — no bajutsu runtime, no browser
driver of ours, and no AI at test time. The mapping is purely structural (no AI).

The emitted test uses Playwright's *semantic* locators (`getByTestId` / `getByRole`) and
web-first assertions (`expect(...).toBeVisible()`), which auto-wait and retry — the opposite
of the `run` driver, which coordinate-clicks through the shared resolver. That is correct:
the destination framework is the runtime, so the test must speak its idiom, and determinism
in the handoff artifact is owned by Playwright's auto-waiting (the same split the XCUITest
emitter makes). The only fixed timings emitted are gesture durations.

A construct with no faithful Playwright form emits a `// TODO` line rather than failing, so the
output is always reviewable; a runtime-only construct the shared walk cannot translate at all
(`if` / `forEach` / `while` / `extract`) fails loudly with a `CodegenError` instead of a silent no-op stub
(BE-0297).
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from contextvars import ContextVar
from typing import Any

from bajutsu.codegen._playwright_dict_match import DICT_MATCH_JS
from bajutsu.codegen.common import (
    RUNNER_ONLY_EMITTERS,
    WHITESPACE_ESCAPES,
    CleanupEmission,
    StepEmitters,
    emit_by_kind,
    escape_literal,
    indent_lines,
    interrupts_setup_lines,
    ms,
    permissions_setup_lines,
    placeholder_todo,
    render_test_file,
    sleep_comment,
    sleep_ms,
    step_lines,
    unsupported_step,
)
from bajutsu.common.assertions import request_label
from bajutsu.common.drivers import base
from bajutsu.common.drivers.dom import DEFAULT_ID_ATTRIBUTES
from bajutsu.common.scenario import (
    Assertion,
    CleanupRule,
    Gone,
    Press,
    RequestMatch,
    Scenario,
    Step,
)
from bajutsu.common.scenario.models.actions import (
    Back,
    Clear,
    Copy,
    Delete,
    Drag,
    HandleSystemAlert,
    LongPress,
    Navigate,
    OpenUrl,
    Paste,
    Pinch,
    Relaunch,
    Rotate,
    Scroll,
    SelectText,
    SetViewport,
    Sleep,
    Swipe,
    TypeText,
)
from bajutsu.common.scenario.models.assertions import (
    AttributeMatch,
    CountMatch,
    TextMatch,
    Wait,
    WaitRequest,
)
from bajutsu.common.scenario.models.point_selector import PointSelector

# Wheel-scroll distance (px) a directional swipe emits — intrinsic to the gesture (BE-0227). The
# delta is the physical scroll direction: an `up` swipe pushes the surface up, so the page scrolls
# *down* (positive delta_y), mirroring `page.mouse.wheel` and how the driver realizes the same step.
_SWIPE_PX = 100
_WHEEL_DELTA = {
    "up": (0, _SWIPE_PX),
    "down": (0, -_SWIPE_PX),
    "left": (_SWIPE_PX, 0),
    "right": (-_SWIPE_PX, 0),
}
# Element-center drag offset (px) a `drag` emits (BE-0227). Unlike the wheel above, this is the
# travel direction itself — the pointer moves the way the drag points — so `right` drags right.
_DRAG_DELTA = {
    "up": (0, -_SWIPE_PX),
    "down": (0, _SWIPE_PX),
    "left": (-_SWIPE_PX, 0),
    "right": (_SWIPE_PX, 0),
}

# Glob metacharacters a CSS attribute operator cannot express (single-char `?`, char classes,
# and interior `*`); a glob carrying any of these falls back to `// TODO`.
_GLOB_UNSUPPORTED = set("?[]")
# Regex metacharacters to escape when turning a `contains` substring into a JS RegExp literal.
_RE_SPECIAL = re.compile(r"[.*+?^${}()|[\]\\/]")
# Selector fields the emitter cannot represent as an AND-constraint on a Playwright locator.
# A selector carrying either (beside its primary field) is rendered as `// TODO` rather than
# silently dropped, which would target a broader element set than the scenario means.
_UNSUPPORTED_FIELDS = ("within", "value")


# The id attributes the current render targets (BE-0543); set by `to_playwright`.
_id_attributes: ContextVar[tuple[str, ...]] = ContextVar(
    "_id_attributes", default=DEFAULT_ID_ATTRIBUTES
)


# The shared whitespace escapes plus the two separators ECMA-262 also counts as a `LineTerminator`,
# which it forbids raw inside a RegExp literal or a `//` comment. Each escape means the same
# character in a string literal and in a RegExp.
_JS_ESCAPES = {**WHITESPACE_ESCAPES, "\u2028": "\\u2028", "\u2029": "\\u2029"}
_JS_UNSAFE = re.compile("[" + "".join(_JS_ESCAPES) + "]")
# One regex token that needs care in a RegExp literal: an escape pair (kept whole, so the backslash
# of `\\<LF>` or `\\/` is not read as an escaped backslash), or a bare `/` or unsafe character.
_RE_RAW_TOKEN = re.compile("\\\\(.)|([" + "".join(_JS_ESCAPES) + "/])", re.DOTALL)


def _js_escape(text: str) -> str:
    """Escape the line terminators (and tab) in already-escaped RegExp source."""
    return _JS_UNSAFE.sub(lambda m: _JS_ESCAPES[m.group(0)], text)


def _ts(text: str) -> str:
    """A TypeScript single-quoted string literal."""
    escaped = escape_literal(text, {"'": "\\'", **_JS_ESCAPES})
    return f"'{escaped}'"


def _css_attr_value(value: str) -> str:
    """Escape a string for use inside a double-quoted CSS attribute-selector value."""
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _re_contains(text: str) -> str:
    """A JS RegExp literal matching `text` as a literal substring."""
    return "/" + _js_escape(_RE_SPECIAL.sub(lambda m: "\\" + m.group(0), text)) + "/"


def _re_raw(pattern: str) -> str:
    """A JS RegExp literal from an already-regex pattern.

    `/` would end the literal and a raw line terminator is a syntax error inside one, so both are
    escaped; the rest of the pattern is passed through as the regex it already is.
    """

    def escape(m: re.Match[str]) -> str:
        bare = m.group(2)
        if bare is not None:
            return "\\/" if bare == "/" else _JS_ESCAPES[bare]
        return _JS_ESCAPES.get(m.group(1), m.group(0))

    return "/" + _RE_RAW_TOKEN.sub(escape, pattern) + "/"


# Playwright observes network natively, but the runner evaluates a request matcher over the
# exchanges collected *so far* (its collector records each finished exchange), not over future
# traffic. `page.waitForResponse` only sees the future, so it would miss requests made during the
# preceding steps and could hang where the runtime passes. To match the runtime, the generated test
# installs an exchange recorder up front (see `_RECORDER_SETUP`) and the assertions read that list:
# `request` is a point-in-time `filter`/`some`, `requestSequence` a forward scan, and `until:{request}`
# an `expect.poll` (an already-observed exchange passes at once; otherwise it waits). `bodyMatches`
# is a regex over the *request* body (`match_request` tests `ex.request_body`, failing when it is
# None), so the predicate reads `e.body` and guards `!== null` first (BE-0085).

# Installed before navigation so it captures the whole flow. Captured on 'requestfinished' and
# 'requestfailed' — the same
# events the runtime web collector uses (`bajutsu/common/drivers/web_network.py`), so `status` is null when a request
# has no response, matching the collector's finished-exchange list (an earlier 'response' hook could
# not represent that case). The explicit `+` joins keep each list item one string (no implicit
# adjacent-literal concatenation, which reads as a missing comma).
_RECORDER_SETUP = [
    "// Record finished and failed exchanges so the request assertions below read the traffic observed so far",
    "// (like the runner's collector), not only future traffic.",
    "const exchanges: { method: string; url: string; status: number | null; "
    + "body: string | null }[] = [];",
    "page.on('requestfinished', async req => {",
    "  const res = await req.response();",
    "  exchanges.push({ method: req.method(), url: req.url(), "
    + "status: res ? res.status() : null, body: req.postData() });",
    "});",
    "page.on('requestfailed', async req => {",
    "  // A request the page cancelled is not counted: whether the cancel lands in time is a race.",
    "  if (/ERR_ABORTED|NS_BINDING_ABORTED|cancelled/.test(req.failure()?.errorText ?? '')) return;",
    "  const res = await req.response();",
    "  exchanges.push({ method: req.method(), url: req.url(), "
    + "status: res ? res.status() : null, body: req.postData() });",
    "});",
]


def _re_test_js(pattern: str, subject: str) -> str:
    """A JS `regexp.test(subject)` for a `re.search`-style matcher (substring or regex)."""
    return f"{_re_raw(pattern)}.test({subject})"


def _request_predicate(req: RequestMatch) -> str:
    """The JS boolean predicate for a request matcher, over a recorded exchange `e`.

    `e` carries `method` / `url` / `status` / `body`. Only set matcher fields are emitted, AND-ed,
    mirroring `match_request`. `body_matches` guards `e.body !== null` first: the runner fails a body
    matcher when the request has no body, so without the guard a pattern like `.*` would match a
    body-less request and pass incorrectly. `query` / `body` call the `bajutsuDict` helper the setup
    emits (BE-0463).
    """
    pathname = "new URL(e.url).pathname"  # `path` is path-only in the runner, so drop the query
    clauses: list[str] = []
    if req.method is not None:
        clauses.append(f"e.method === {_ts(req.method.upper())}")
    if req.url is not None:
        clauses.append(f"e.url === {_ts(req.url)}")
    if req.url_matches is not None:
        clauses.append(_re_test_js(req.url_matches, "e.url"))
    if req.path is not None:
        clauses.append(f"{pathname} === {_ts(req.path)}")
    if req.path_matches is not None:
        clauses.append(_re_test_js(req.path_matches, pathname))
    if req.status is not None:
        clauses.append(f"e.status === {req.status}")
    if req.body_matches is not None:
        clauses.append(f"e.body !== null && {_re_test_js(req.body_matches, 'e.body')}")
    if req.query is not None or req.body is not None:
        clauses.append(f"bajutsuDict(e, {_json_js(req.query)}, {_json_js(req.body)})")
    return " && ".join(clauses) if clauses else "true"


def _json_js(matcher: dict[str, Any] | None) -> str:
    """A dictionary matcher as a JS value, or `null` when unset.

    Parsed from a string rather than written as an object literal, where a `__proto__` key would set
    the prototype instead of naming a field.
    """
    if matcher is None:
        return "null"
    return f"JSON.parse({_ts(json.dumps(matcher, separators=(',', ':'), ensure_ascii=False))})"


def _emit_request_assertion(req: RequestMatch) -> list[str]:
    """A `request` assertion as a check over the recorded exchanges.

    `count` (when set) is exact, mirroring the runtime `request` check; otherwise at least one match
    is required. Point-in-time over what was observed so far — never a `waitForResponse`.
    """
    pred = _request_predicate(req)
    label = f"// request {request_label(req)}"
    if req.count is not None:
        return [label, f"expect(exchanges.filter(e => {pred}).length).toBe({req.count});"]
    return [label, f"expect(exchanges.some(e => {pred})).toBeTruthy();"]


def _emit_until_request(req: RequestMatch, timeout_ms: int) -> list[str]:
    """An `until: { request }` wait: poll the growing recorder to the step's timeout.

    `count` is a lower bound for an `until` wait (the runner keeps polling until it is reached); an
    already-observed exchange satisfies `expect.poll` immediately, matching the runtime which checks
    the collected exchanges before continuing to poll.
    """
    pred = _request_predicate(req)
    need = req.count if req.count is not None else 1
    return [
        f"// wait until request {request_label(req)}",
        f"await expect.poll(() => exchanges.filter(e => {pred}).length, "
        f"{{ timeout: {timeout_ms} }}).toBeGreaterThanOrEqual({need});",
    ]


def _emit_request_sequence(seq: list[RequestMatch]) -> list[str]:
    """A `requestSequence` as an in-order forward scan over the recorded exchanges.

    Mirrors `_eval_request_sequence`: advance through the matchers as exchanges are seen in order and
    require every matcher to be reached. Order is the check, so `count` is left off the labels.
    """
    header = "// requestSequence " + " → ".join(request_label(m, with_count=False) for m in seq)
    return [
        header,
        "{",
        "  const seq = [",
        *[f"    (e) => {_request_predicate(m)}," for m in seq],
        "  ];",
        "  let i = 0;",
        "  for (const e of exchanges) if (i < seq.length && seq[i](e)) i++;",
        "  expect(i).toBe(seq.length);",
        "}",
    ]


def _network_matchers(scenario: Scenario) -> list[RequestMatch]:
    """Every request matcher a step or `expect` reads (request / requestSequence / until request)."""

    def from_assertions(assertions: list[Assertion]) -> list[RequestMatch]:
        out: list[RequestMatch] = []
        for a in assertions:
            if a.request is not None:
                out.append(a.request)
            if a.request_sequence is not None:
                out.extend(a.request_sequence)
        return out

    matchers: list[RequestMatch] = []
    for step in scenario.steps:
        if step.wait is not None and isinstance(step.wait.until, WaitRequest):
            matchers.append(step.wait.until.request)
        if step.assert_ is not None:
            matchers.extend(from_assertions(step.assert_))
    return matchers + from_assertions(scenario.expect)


def _attr_selector(op: str, value: str, prefix: str = "") -> str:
    """One CSS attribute selector per id attribute the target lists, joined as alternatives (BE-0543).

    `prefix` (an element name, BE-0577) leads each alternative, so `dialog[data-testid="x"], dialog[id="x"]`
    stays a single element rather than a comma that splits off the element name.
    """
    return ", ".join(f'{prefix}[{a}{op}"{_css_attr_value(value)}"]' for a in _id_attributes.get())


def _glob_to_css(glob: str) -> str | None:
    """Render an `idMatches` fnmatch glob as a CSS attribute selector over the id attributes.

    A leading/trailing `*` maps to the `$=` / `^=` / `*=` operators; an exact glob to `=`. A glob
    with an interior `*`, a `?`, or a `[…]` class has no CSS equivalent and returns None (→ TODO).
    """
    if any(c in _GLOB_UNSUPPORTED for c in glob):
        return None
    lead, trail = glob.startswith("*"), glob.endswith("*")
    core = glob.strip("*")
    if not core or "*" in core:  # empty, or an interior `*` a CSS operator cannot express
        return None
    op = {(True, True): "*=", (False, True): "^=", (True, False): "$="}.get((lead, trail), "=")
    return _attr_selector(op, core)


def describe_name_for(stem: str) -> str:
    """Humanize a file stem into a `test.describe(...)` group name."""
    cleaned = re.sub(r"[^0-9a-zA-Z]+", " ", stem).strip().title()
    return cleaned or "Generated"


# Traits with a Playwright ARIA role; `notEnabled` / `selected` are states, not roles, and
# `getByRole('notEnabled')` is invalid (TypeScript error, or a locator that matches nothing).
_ROLE_TRAITS = frozenset({"button", "link"})
_ADDRESSING_FIELDS = ("css", "id", "idMatches", "label", "labelMatches", "traits")
_TRAITS_REASON = (
    "only one `button` / `link` trait maps to an ARIA role; other traits are states, not roles"
)
_COMBINATION_REASON = "more than one addressing field; a single locator would drop a constraint"


def _combination_reason(sel: base.Selector) -> str | None:
    """Why the addressing fields have no single faithful locator, or None when they do.

    One addressing field renders alone; `label` beside one role trait renders as `getByRole` with a
    name. Anything else would drop a constraint and match more than the scenario says.
    """
    traits = sel.get("traits") or []
    fields = {f for f in _ADDRESSING_FIELDS if f in sel}
    if not traits:  # an empty `traits: []` validates but constrains nothing
        fields.discard("traits")
    if traits and (len(traits) > 1 or traits[0] not in _ROLE_TRAITS):
        return _TRAITS_REASON
    if len(fields) > 1 and fields != {"label", "traits"}:
        return _COMBINATION_REASON
    return None


def _primary_locator(sel: base.Selector) -> str | None:
    """The base Playwright locator for a selector's primary field, before `index` narrowing."""
    if "css" in sel:
        # BE-0525. `_ts`, not raw text: an author's selector often holds a `'` (`[aria-label='15']`),
        # and the gate never parses generated output. The visible filter keeps a hidden copy out of
        # Playwright's strict mode, matching the runner's count; open shadow roots still differ.
        return f"page.locator({_ts(sel['css'])}).filter({{ visible: true }})"
    if "tag" in sel:
        # BE-0577. A tag alone, or a tag beside an id, is one CSS selector; any other pairing (a label,
        # a trait, a glob) has no single locator, so it falls back to the labeled TODO.
        others = set(sel) - {"tag", "index"}
        if not others:
            tagged = sel["tag"]
        elif others == {"id"}:
            tagged = _attr_selector("=", base.id_candidates(sel["id"])[0], prefix=sel["tag"])
        else:
            return None
        return f"page.locator({_ts(tagged)}).filter({{ visible: true }})"
    # A generated test targets one platform, so an `id` / `idMatches` list of cross-platform OR
    # candidates (BE-0221) emits its primary (first) form — the id the web build actually surfaces.
    if "id" in sel:
        ident = base.id_candidates(sel["id"])[0]
        if _id_attributes.get() == DEFAULT_ID_ATTRIBUTES:
            return f"page.getByTestId({_ts(ident)})"
        # `getByTestId` names `data-testid` alone, and at run time the matching attribute is not
        # known, so any listed one may match. A element carrying two listed attributes with different
        # values is the one case the generated test can resolve differently from the run.
        return f"page.locator({_ts(_attr_selector('=', ident))})"
    traits = sel.get("traits")
    if "label" in sel:
        if traits:
            return f"page.getByRole({_ts(traits[0])}, {{ name: {_ts(sel['label'])}, exact: true }})"
        return f"page.getByText({_ts(sel['label'])}, {{ exact: true }})"
    if traits:
        return f"page.getByRole({_ts(traits[0])})"
    if "idMatches" in sel:
        css = _glob_to_css(base.id_candidates(sel["idMatches"])[0])
        return f"page.locator({_ts(css)})" if css is not None else None
    if "labelMatches" in sel:
        # `labelMatches` is a regex (re.search); a JS RegExp preserves that, unlike a plain string.
        return f"page.getByText({_re_raw(sel['labelMatches'])})"
    return None


def _locator(sel: base.Selector) -> str | None:
    """A Playwright locator expression for one element, or None if not faithfully renderable.

    Selector fields are AND-ed. `index` narrows with `.nth()`; `within` / `value` have no faithful
    Playwright equivalent here, so a selector carrying either is left unsupported (→ TODO) rather
    than rendered as a broader match that drops the constraint.
    """
    if any(field in sel for field in _UNSUPPORTED_FIELDS) or _combination_reason(sel) is not None:
        return None
    loc = _primary_locator(sel)
    if loc is None:
        return None
    if "index" in sel:
        loc += f".nth({sel['index']})"
    return loc


# Why a selector field has no faithful Playwright locator (BE-0085) — named in the labeled TODO so a
# reviewer sees *which* field blocked the locator and *why*, rather than a bare "unsupported selector".
_WITHIN_REASON = "geometric frame containment, not a Playwright locator scope"
_VALUE_REASON = "no Playwright locator constrains an element's current value"
_TAG_REASON = "a tag beside a label, trait, or glob has no single Playwright locator"
_GLOB_REASON = "fnmatch glob has no CSS attribute-selector equivalent (interior `*`, `?`, or `[…]`)"


def _unsupported_selector_todo(sel: base.Selector) -> str:
    """A labeled `// TODO` naming which selector field has no Playwright locator, and why."""
    if "within" in sel:
        field, reason = "within", _WITHIN_REASON
    elif "value" in sel:
        field, reason = "value", _VALUE_REASON
    elif (combo := _combination_reason(sel)) is not None:
        # An empty `traits: []` constrains nothing, so it stays out of the label too.
        present = [f for f in _ADDRESSING_FIELDS if f in sel and (f != "traits" or sel["traits"])]
        field, reason = ("traits" if combo is _TRAITS_REASON else "+".join(present)), combo
    elif "tag" in sel:
        field, reason = "tag", _TAG_REASON
    else:  # an `idMatches` glob the CSS attribute operators cannot express
        field, reason = "idMatches", _GLOB_REASON
    return f"// TODO: unsupported selector ('{field}': {reason})"


def _act(sel: base.Selector, call: str) -> list[str]:
    """A `await <locator>.<call>;` line, or a TODO when the selector can't be rendered."""
    loc = _locator(sel)
    if loc is None:
        return [_unsupported_selector_todo(sel)]
    return [f"await {loc}.{call};"]


def _emit_swipe_direction(loc: str, direction: str) -> list[str]:
    # A directional swipe scrolls, so wheel over the element — matching the web driver (BE-0227). The
    # old mouse drag left the page unscrolled.
    dx, dy = _WHEEL_DELTA[direction]
    # A block scope keeps `const box` re-declarable across multiple swipes in one test.
    return [
        "{",
        f"  const box = await {loc}.boundingBox();",
        "  if (box) {",
        "    const cx = box.x + box.width / 2;",
        "    const cy = box.y + box.height / 2;",
        "    await page.mouse.move(cx, cy);",
        f"    await page.mouse.wheel({dx}, {dy});",
        "  }",
        "}",
    ]


def _emit_drag_direction(loc: str, direction: str) -> list[str]:
    # A `drag` is a real pointer drag of the element (BE-0227) — matching the web driver, which drags
    # (move → down → move → up) for `drag` where it wheels for a directional `swipe`.
    dx, dy = _DRAG_DELTA[direction]
    # A block scope keeps `const box` re-declarable across multiple drags in one test.
    return [
        "{",
        f"  const box = await {loc}.boundingBox();",
        "  if (box) {",
        "    const cx = box.x + box.width / 2;",
        "    const cy = box.y + box.height / 2;",
        "    await page.mouse.move(cx, cy);",
        "    await page.mouse.down();",
        f"    await page.mouse.move(cx + {dx}, cy + {dy}, {{ steps: 10 }});",
        "    await page.mouse.up();",
        "  }",
        "}",
    ]


def _press(press: Press) -> list[str]:
    """Focus `into` when given, then `keyboard.press` the key `count` times (BE-0527).

    The vocabulary is Playwright's own key names, so the driver's call is emitted verbatim.
    """
    lines: list[str] = []
    if press.into is not None:
        sel = press.into.as_selector()
        loc = _locator(sel)
        if loc is None:
            return [_unsupported_selector_todo(sel)]
        lines.append(f"await {loc}.focus();")
    return lines + [f"await page.keyboard.press({_ts(press.key)});"] * press.count


def _tap_step(sel: PointSelector) -> list[str]:
    return _act(sel.as_selector(), "click()")


def _double_tap_step(sel: PointSelector) -> list[str]:
    return _act(sel.as_selector(), "dblclick()")


def _sleep_step(sleep: Sleep) -> list[str]:
    return [
        sleep_comment(sleep.reason),
        f"await page.waitForTimeout({sleep_ms(sleep.seconds)});",
    ]


def _back_step(_action: Back) -> list[str]:
    # The web's `back` is browser history — the same primitive the driver's `back()` uses
    # (`page.go_back()`), so codegen emits it faithfully rather than an unlabeled TODO (BE-0210).
    return ["await page.goBack();"]


def _navigate_step(navigate: Navigate) -> list[str]:
    url = navigate.url
    if "${" in url:
        # Substituted by the runner at run time; the generated test has no binding to read it from.
        return [f"// TODO: navigate({_ts(url)}) — runtime-substituted URL; not generated"]
    # `new URL(ref, base)` resolves a reference exactly as the driver's `urljoin` does (BE-0464).
    return [f"await page.goto(new URL({_ts(url)}, BASE_URL).toString());"]


def _set_viewport_step(v: SetViewport) -> list[str]:
    # The same condition the driver waits on (BE-0528): the page reporting the new size.
    return [
        f"await page.setViewportSize({{ width: {v.width}, height: {v.height} }});",
        "await page.waitForFunction(([w, h]) => window.innerWidth === w && "
        f"window.innerHeight === h, [{v.width}, {v.height}], {{ timeout: {ms(v.timeout)} }});",
    ]


def _open_url_step(open_url: OpenUrl) -> list[str]:
    # Mobile-only (BE-0487): the web backend opens a URL with `navigate`.
    return [f"// TODO: openUrl({_ts(open_url.url)}) — iOS / Android only; not generated"]


def _long_press_step(long_press: LongPress) -> list[str]:
    return _act(
        long_press.sel.as_selector(),
        f"click({{ delay: {ms(long_press.duration)} }})",
    )


def _type_step(typed: TypeText) -> list[str]:
    if typed.into is not None:
        return _act(typed.into.as_selector(), f"fill({_ts(typed.text)})")
    return [f"await page.keyboard.type({_ts(typed.text)});"]


def _clear_step(clear: Clear) -> list[str]:
    # Playwright's Locator.clear() focuses and empties the field — the faithful peer of the
    # driver's select-all-then-backspace clear (BE-0265).
    return _act(clear.into.as_selector(), "clear()")


def _delete_step(delete: Delete) -> list[str]:
    sel = delete.into.as_selector()
    loc = _locator(sel)
    if loc is None:
        return [_unsupported_selector_todo(sel)]
    # Focus, then backspace `count` times from the end — no repeat-count on a single press.
    return [f"await {loc}.focus();"] + [
        "await page.keyboard.press('Backspace');" for _ in range(delete.count)
    ]


def _select_step(select: SelectText) -> list[str]:
    # Locator.selectText() selects the whole content — the web peer of select-all (BE-0265).
    return _act(select.into.as_selector(), "selectText()")


def _copy_step(_action: Copy) -> list[str]:
    # `ControlOrMeta`, as for paste below: a bare Ctrl+C copies nothing in Chromium on macOS.
    return ["await page.keyboard.press('ControlOrMeta+c');"]


def _paste_step(paste: Paste) -> list[str]:
    sel = paste.into.as_selector()
    loc = _locator(sel)
    if loc is None:
        return [_unsupported_selector_todo(sel)]
    # Focus, then the paste chord — `ControlOrMeta` so the generated spec pastes on a macOS host too.
    return [f"await {loc}.focus();", "await page.keyboard.press('ControlOrMeta+v');"]


def _swipe_step(sw: Swipe) -> list[str]:
    if sw.on is not None and sw.direction is not None:
        sel = sw.on.as_selector()
        loc = _locator(sel)
        if loc is None:
            return [_unsupported_selector_todo(sel)]
        return _emit_swipe_direction(loc, sw.direction)
    return ["// TODO: coordinate swipe (from/to) is not generated"]


def _drag_step(drag: Drag) -> list[str]:
    sel = drag.on.as_selector()
    loc = _locator(sel)
    if loc is None:
        return [_unsupported_selector_todo(sel)]
    return _emit_drag_direction(loc, drag.direction)


def _scroll_step(scroll: Scroll) -> list[str]:
    # A Playwright locator auto-scrolls its target into view before acting, so `scroll` maps to
    # `scrollIntoViewIfNeeded` on the target — `direction` / `within` / `maxScrolls` / `amount`
    # are subsumed by the browser's own scroll into view, which does its own stepping (BE-0326,
    # BE-0400).
    return _act(scroll.to.as_selector(), "scrollIntoViewIfNeeded()")


def _pinch_step(_action: Pinch) -> list[str]:
    return ["// TODO: multi-touch (pinch) is not generated for web"]


def _rotate_step(_action: Rotate) -> list[str]:
    return ["// TODO: multi-touch (rotate) is not generated for web"]


def _handle_system_alert_step(_action: HandleSystemAlert) -> list[str]:
    # An iOS SpringBoard permission prompt (BE-0316); the web has no OS-level prompt, so there is
    # nothing to generate — a labeled TODO, like the multi-touch fallbacks above.
    return ["// TODO: handleSystemAlert — iOS-only; the web has no OS-level prompt; not generated"]


def _relaunch_step(_action: Relaunch) -> list[str]:
    return ["await page.goto(BASE_URL);"]


def _assert_step(assertions: list[Assertion]) -> list[str]:
    return [line for a in assertions for line in _emit_assertion(a)]


def _wait_step(wait: Wait) -> list[str]:
    return _emit_wait(wait)


# One entry per scenario step kind, so a kind the schema gains has to be placed here (BE-0386).
_STEP_EMITTERS: StepEmitters = {
    **RUNNER_ONLY_EMITTERS,
    "tap": _tap_step,
    "tap_point": unsupported_step,
    "double_tap": _double_tap_step,
    "long_press": _long_press_step,
    "type": _type_step,
    "select": _select_step,
    "clear": _clear_step,
    "delete": _delete_step,
    "copy_": _copy_step,
    "paste": _paste_step,
    "press": _press,
    "select_option": unsupported_step,
    "select_photos": unsupported_step,
    "set_picker_value": unsupported_step,
    "choose_files": unsupported_step,
    "swipe": _swipe_step,
    "drag": _drag_step,
    "scroll": _scroll_step,
    "back": _back_step,
    "navigate": _navigate_step,
    "open_url": _open_url_step,
    "set_viewport": _set_viewport_step,
    "pinch": _pinch_step,
    "rotate": _rotate_step,
    "wait": _wait_step,
    "sleep": _sleep_step,
    "assert_": _assert_step,
    "relaunch": _relaunch_step,
    "set_location": unsupported_step,
    "set_posture": unsupported_step,
    "set_orientation": unsupported_step,
    "push": unsupported_step,
    "use": unsupported_step,
    "http": unsupported_step,
    "email": unsupported_step,
    "clear_keychain": unsupported_step,
    "clear_clipboard": unsupported_step,
    "set_clipboard": unsupported_step,
    "set_mocks": unsupported_step,
    "background": unsupported_step,
    "foreground": unsupported_step,
    "override_status_bar": unsupported_step,
    "clear_status_bar": unsupported_step,
    "handle_system_alert": _handle_system_alert_step,
    "web": unsupported_step,
    "app": unsupported_step,
    "steps": unsupported_step,
    "if_": unsupported_step,
    "for_each": unsupported_step,
    "while_": unsupported_step,
    "group": unsupported_step,
}


def _emit_step(step: Step) -> list[str]:
    return emit_by_kind(_STEP_EMITTERS, step)


def _emit_wait(w: Wait) -> list[str]:
    timeout = ms(w.timeout)
    if w.for_ is not None:
        sel = w.for_.as_selector()
        loc = _locator(sel)
        if loc is None:
            return [_unsupported_selector_todo(sel)]
        return [f"await expect({loc}).toBeVisible({{ timeout: {timeout} }});"]
    if isinstance(w.until, Gone):
        sel = w.until.gone.as_selector()
        loc = _locator(sel)
        if loc is None:
            return [_unsupported_selector_todo(sel)]
        return [f"await expect({loc}).toBeHidden({{ timeout: {timeout} }});"]
    if isinstance(w.until, WaitRequest):
        # Poll the recorded exchanges to the step's timeout, so an already-observed request passes at
        # once and a future one is awaited — matching the runtime (BE-0085).
        return _emit_until_request(w.until.request, timeout)
    if w.until == "renderSettled":
        # A strict condition with no equivalent here, so never passed off as an auto-wait (BE-0547).
        return [
            "// TODO: wait until renderSettled — the generated test cannot compare render grids"
        ]
    # "screenChanged" / "settled" — Playwright auto-waits, so a comment suffices.
    return [f"// {w.until} — Playwright auto-waits"]


# One branch per assertion kind: the count tracks the schema's size, not tangled logic, and a split
# would leave no single place a new assertion kind clearly belongs (BE-0386).
def _emit_assertion(a: Assertion) -> list[str]:  # noqa: C901, PLR0911
    if (todo := placeholder_todo(a, "assert")) is not None:
        return [todo]
    if a.exists is not None:
        sel = a.exists.sel.as_selector()
        loc = _locator(sel)
        if loc is None:
            return [_unsupported_selector_todo(sel)]
        check = "toBeHidden()" if a.exists.negate else "toBeVisible()"
        return [f"await expect({loc}).{check};"]
    if a.value is not None:
        return _emit_text_match(a.value, "toHaveValue", "toHaveValue")
    if a.label is not None:
        return _emit_text_match(a.label, "toHaveText", "toContainText")
    if a.attribute is not None:
        return _emit_attribute(a.attribute)
    if a.enabled is not None:
        return _expect(a.enabled.as_selector(), "toBeEnabled()")
    if a.disabled is not None:
        return _expect(a.disabled.as_selector(), "toBeDisabled()")
    if a.selected is not None:
        return _expect(a.selected.as_selector(), "toBeChecked()")
    if a.count is not None:
        return _emit_count(a.count)
    if a.request is not None:
        return _emit_request_assertion(a.request)
    if a.request_sequence is not None:
        return _emit_request_sequence(a.request_sequence)
    if a.response_schema is not None:
        # A JSON Schema assertion needs a schema library the generated file shouldn't assume, so it
        # stays a labeled TODO naming the endpoint and the schema file (BE-0085).
        m = a.response_schema
        return [
            f"// TODO: responseSchema assertion ({request_label(m.request)} ~ {m.schema_path}) — "
            "validating a JSON Schema needs a schema library in the test; not generated"
        ]
    if a.visual is not None:
        return ["// TODO: visual assertion is not generated"]
    return ["// TODO: unsupported assertion"]


def _expect(sel: base.Selector, matcher: str) -> list[str]:
    loc = _locator(sel)
    if loc is None:
        return [_unsupported_selector_todo(sel)]
    return [f"await expect({loc}).{matcher};"]


def _emit_text_match(m: TextMatch, equals_matcher: str, contains_matcher: str) -> list[str]:
    sel = m.sel.as_selector()
    loc = _locator(sel)
    if loc is None:
        return [_unsupported_selector_todo(sel)]
    if m.equals is not None:
        return [f"await expect({loc}).{equals_matcher}({_ts(m.equals)});"]
    if m.contains is not None:
        if contains_matcher == "toContainText":
            return [f"await expect({loc}).toContainText({_ts(m.contains)});"]
        return [f"await expect({loc}).{equals_matcher}({_re_contains(m.contains)});"]
    return [f"await expect({loc}).{equals_matcher}({_re_raw(m.matches or '')});"]


def _emit_attribute(m: AttributeMatch) -> list[str]:
    sel = m.sel.as_selector()
    loc = _locator(sel)
    if loc is None:
        return [_unsupported_selector_todo(sel)]
    name = _ts(m.name)
    if m.absent:
        return [f"await expect({loc}).not.toHaveAttribute({name});"]
    if m.equals is not None:
        want = _ts(m.equals)
    elif m.contains is not None:
        want = _re_contains(m.contains)
    else:
        want = _re_raw(m.matches or "")
    return [f"await expect({loc}).toHaveAttribute({name}, {want});"]


def _emit_count(c: CountMatch) -> list[str]:
    sel = c.sel.as_selector()
    loc = _locator(sel)
    if loc is None:
        return [_unsupported_selector_todo(sel)]
    if c.equals is not None:
        return [f"await expect({loc}).toHaveCount({c.equals});"]
    if c.at_least is not None:
        return [f"expect(await {loc}.count()).toBeGreaterThanOrEqual({c.at_least});"]
    return [f"expect(await {loc}.count()).toBeLessThanOrEqual({c.at_most});"]


class _PlaywrightGen:
    """Playwright target for the shared scenario walk (BE-0083): TypeScript/Playwright line syntax."""

    def __init__(self, describe_name: str, base_url: str) -> None:
        self._describe_name = describe_name
        self._base_url = base_url

    def file_preamble(self) -> list[str]:
        return [
            "// Generated by bajutsu — do not edit by hand. Re-generate with `bajutsu codegen`.",
            "import { test, expect } from '@playwright/test';",
            "",
            f"const BASE_URL = {_ts(self._base_url)};",
            "",
            f"test.describe({_ts(self._describe_name)}, () => {{",
        ]

    def scenario_open(self, name: str) -> str:
        return f"  test({_ts(name)}, async ({{ page }}) => {{"

    def cleanup_lines(self, cleanup: list[CleanupRule]) -> CleanupEmission:
        # Playwright registers `afterEach` on a describe block, not on one `test`, so a per-scenario
        # teardown is the language construct instead: `expect` throws, so a `catch` sees the very
        # failure the run's verdict would have been, and `finally` runs the cleanup on both paths —
        # the case a trailing step could never cover.
        if not cleanup:
            return CleanupEmission()
        branching = any(rule.on != "always" for rule in cleanup)
        prologue = (["let bajutsuFailed = false;"] if branching else []) + ["try {"]
        epilogue = (
            [
                "} catch (bajutsuError) {",
                *indent_lines(["bajutsuFailed = true;", "throw bajutsuError;"]),
                "} finally {",
            ]
            if branching
            else ["} finally {"]
        )
        for rule in cleanup:
            lines = [line for step in rule.steps for line in step_lines(self, step)]
            if rule.on == "always":
                epilogue.extend(indent_lines(lines))
            else:
                cond = "!bajutsuFailed" if rule.on == "success" else "bajutsuFailed"
                epilogue.extend(indent_lines([f"if ({cond}) {{"]))
                epilogue.extend(indent_lines(lines, 2))
                epilogue.extend(indent_lines(["}"]))
        epilogue.append("}")
        return CleanupEmission(prologue, epilogue, 1)

    def setup_lines(self, scenario: Scenario) -> list[str]:
        # Install the network-exchange recorder before navigation, but only when the scenario asserts
        # over the network — otherwise the scaffold stays free of unused plumbing. `permissions`
        # (BE-0276) has no browser equivalent (no TCC/pm-style OS permission model), so it is always
        # a TODO when present, regardless of the target this scenario also runs on.
        matchers = _network_matchers(scenario)
        lines = list(_RECORDER_SETUP) if matchers else []
        if any(m.query is not None or m.body is not None for m in matchers):
            lines += DICT_MATCH_JS.splitlines()
        return lines + permissions_setup_lines(scenario) + interrupts_setup_lines(scenario)

    def launch_env_line(self, key: str, value: str) -> str:
        return f"await page.addInitScript(() => localStorage.setItem({_ts(key)}, {_ts(value)}));"

    def launch_line(self) -> str:
        return "await page.goto(BASE_URL);"

    def step_lines(self, step: Step) -> list[str]:
        return _emit_step(step)

    def assertion_lines(self, assertion: Assertion) -> list[str]:
        return _emit_assertion(assertion)

    def scenario_close(self) -> str:
        return "  });"

    def file_footer(self) -> list[str]:
        return ["});"]


def to_playwright(
    scenarios: list[Scenario],
    describe_name: str,
    base_url: str,
    app_launch_env: dict[str, str] | None = None,
    id_attributes: Sequence[str] = DEFAULT_ID_ATTRIBUTES,
) -> str:
    """Render scenarios as one `test.describe` block with a `test(...)` per scenario.

    `id_attributes` is the target's `driver.idAttributes`: the default list emits `getByTestId`, and
    any other list a CSS locator that accepts each listed attribute (BE-0543).
    """
    # The locator helpers are free functions many layers below the emitter, so the list rides a
    # context variable for the one render rather than a parameter through every one of them.
    token = _id_attributes.set(tuple(id_attributes))
    try:
        return render_test_file(scenarios, app_launch_env, _PlaywrightGen(describe_name, base_url))
    finally:
        _id_attributes.reset(token)
