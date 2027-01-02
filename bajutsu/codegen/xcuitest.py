"""Generate a native XCUITest (Swift) from a recorded scenario.

A passing scenario is the deterministic source of truth; emitting XCUITest lets a
team run the same flow in their existing Xcode / XCTest CI — no bajutsu runtime
or AI at test time, and XCUITest waits for hittability itself. The mapping is
purely structural (no AI).

Coverage: tap (by id or label) / doubleTap / type / longPress / swipe
(on+direction, or from/to as an XCUICoordinate drag) / pinch (withScale) /
rotate (radians) / wait (for, until gone) /
assertions (exists, notExists, value, label, enabled, disabled, selected, count).
Selectors map their compound forms too (BE-0026): a single id/label/idMatches/labelMatches
keeps its readable helper, while value / traits / index (or several fields together) compose
one NSPredicate query, a negative index counting from the live `count`. A `labelMatches`
regex, a `within` (geometric) scope, or a trait this emitter maps to no query drops the whole
step or assertion for a labeled `// TODO`, because a placeholder element would let a negated
`exists` or a zero `count` pass whatever the app does.
A device-family or network construct with no on-device XCUITest form emits a labeled
`// TODO` rather than failing, so the output is always reviewable; a runtime-only
construct the shared walk cannot translate at all (`if` / `forEach` / `while` / `extract`) fails
loudly with a `CodegenError` instead of a silent no-op stub (BE-0297).
"""

from __future__ import annotations

import functools
from collections.abc import Callable

from bajutsu.codegen.common import (
    RUNNER_ONLY_EMITTERS,
    CleanupEmission,
    IdentAllocator,
    StepEmitters,
    class_name,
    emit_by_kind,
    escape_literal,
    indent_lines,
    interrupts_setup_lines,
    is_plain_substring,
    network_unsupported,
    permissions_setup_lines,
    placeholder_todo,
    render_test_file,
    sleep_comment,
    step_lines,
    unsupported_step,
    web_selector_todo,
)
from bajutsu.codegen.common.codegen_error import CodegenError
from bajutsu.common.assertions import request_label
from bajutsu.common.drivers import base
from bajutsu.common.drivers.xcuitest.xcuitest_driver import IOS_PRESS_KEYS
from bajutsu.common.scenario import (
    Assertion,
    AttributeMatch,
    CleanupRule,
    Gone,
    Press,
    Scenario,
    Step,
    WaitRequest,
)
from bajutsu.common.scenario.models.actions import (
    Back,
    Clear,
    Copy,
    Delete,
    Drag,
    Email,
    Foreground,
    HandleSystemAlert,
    LongPress,
    Navigate,
    OpenUrl,
    Orientation,
    Paste,
    Pinch,
    Push,
    Relaunch,
    Rotate,
    Scroll,
    SelectText,
    SetClipboard,
    SetLocation,
    SetPickerValue,
    SetViewport,
    Sleep,
    Swipe,
    TypeText,
)
from bajutsu.common.scenario.models.assertions import Wait
from bajutsu.common.scenario.models.point_selector import PointSelector

# XCUITest drives the UI on-device and has no network-interception surface, so a network `request`
# assertion / `until: { request }` wait has no faithful translation — it stays a TODO, but a labeled
# one naming the endpoint and the reason (like the device-control steps), not a bare "unsupported".
# `request_label` (the same matcher description the runner / coverage use) names the endpoint.
_NO_NETWORK = network_unsupported("XCUITest")

# The `XCUIKeyboardKey` the runner types for each `press` key (BE-0527): `Enter` is `.return`, not the
# keypad's `.enter`, and `Backspace` is `.delete`, the backspace; `Delete` is the forward delete.
_SWIFT_PRESS_KEY = {
    "Enter": "return",
    "Escape": "escape",
    "Tab": "tab",
    "Space": "space",
    "Backspace": "delete",
    "Delete": "forwardDelete",
    "ArrowUp": "upArrow",
    "ArrowDown": "downArrow",
    "ArrowLeft": "leftArrow",
    "ArrowRight": "rightArrow",
    "Home": "home",
    "End": "end",
    "PageUp": "pageUp",
    "PageDown": "pageDown",
}


def _press(press: Press) -> list[str]:
    """Tap `into` when given, then type the key's `XCUIKeyboardKey` `count` times, as the runner does.

    Only a key the iOS backend declares is emitted: one it leaves out was not shown reaching the app
    on a Simulator, so an emitted call could do nothing. That fails here rather than emitting it
    (BE-0527).

    Raises:
        CodegenError: the key is outside the iOS backend's declared set.
    """
    if press.key not in IOS_PRESS_KEYS:
        raise CodegenError(
            f"press {press.key}: the iOS backend does not declare this key, so no XCUITest call is "
            "generated for it"
        )
    raw = f"XCUIKeyboardKey.{_SWIFT_PRESS_KEY[press.key]}.rawValue"
    text = raw if press.count == 1 else f"String(repeating: {raw}, count: {press.count})"
    if press.into is None:
        return [f"app.typeText({text})"]
    target = _element(press.into.as_selector())
    return [f"{target}.tap()", f"app.typeText({text})"]


_SWIFT_DIRECTION = {
    "up": "swipeUp",
    "down": "swipeDown",
    "left": "swipeLeft",
    "right": "swipeRight",
}


def _s(text: str) -> str:
    """A Swift double-quoted string literal."""
    escaped = escape_literal(text, {'"': '\\"'})
    return f'"{escaped}"'


def _attribute_todo(m: AttributeMatch) -> str:
    """A labeled TODO for a web-only `attribute` assertion (BE-0466), naming what it checks."""
    if m.absent:
        check = "absent: true"
    else:
        op = (
            "equals"
            if m.equals is not None
            else "contains"
            if m.contains is not None
            else "matches"
        )
        check = f"{op}: {_s(m.equals or m.contains or m.matches or '')}"
    return f"// TODO: attribute(name: {_s(m.name)}, {check}) — web-only; not generated"


class _UnsupportedSelector(Exception):
    """A selector the XCUITest emitter cannot express; the step or assertion becomes a TODO."""

    def __init__(self, sel: base.Selector) -> None:
        super().__init__(sel)
        self.sel = sel


def _unsupported_selector_todo(sel: base.Selector) -> str:
    """A labeled `// TODO` naming the selector fields with no faithful XCUITest query."""
    fields = ", ".join(sorted(sel))
    return (
        f"// TODO: unsupported selector ({fields}) — no faithful XCUITest query "
        "(a `within` scope, a regex `labelMatches`, or a trait the emitter maps to no query has none); not generated"
    )


def _todo_on_unsupported_selector[T: (Step, Assertion)](
    emit: Callable[[T], list[str]],
) -> Callable[[T], list[str]]:
    """Turn an unsupported selector into a labeled TODO, never a placeholder element.

    A placeholder inside a real assertion (a negated `exists`, a zero `count`) would pass whatever
    the app does, so the whole step or assertion is dropped for the TODO.
    """

    @functools.wraps(emit)
    def wrapper(item: T) -> list[str]:
        try:
            return emit(item)
        except _UnsupportedSelector as e:
            return [_unsupported_selector_todo(e.sel)]

    return wrapper


# Traits that map to an XCUIElement.ElementType (queryable as `elementType == <case>.rawValue`).
_TRAIT_ELEMENT_TYPE = {base.Trait.BUTTON: "button", base.Trait.LINK: "link"}


def _predicate(sel: base.Selector) -> tuple[str, list[str]] | None:
    """Build the NSPredicate (format, Swift args) ANDing every set field.

    None if any field has no faithful structural mapping (so the caller falls back to a
    TODO/unsupported marker).
    """
    clauses: list[str] = []
    args: list[str] = []
    # A generated test targets one platform, so an `id` / `idMatches` list of cross-platform OR
    # candidates (BE-0221) emits its primary (first) form — the id this platform actually surfaces.
    if "id" in sel:
        clauses.append("identifier == %@")
        args.append(_s(base.id_candidates(sel["id"])[0]))
    if "idMatches" in sel:
        clauses.append("identifier LIKE %@")
        args.append(_s(base.id_candidates(sel["idMatches"])[0]))
    if "label" in sel:
        clauses.append("label == %@")
        args.append(_s(sel["label"]))
    if "labelMatches" in sel:
        pattern = sel["labelMatches"]
        if not is_plain_substring(pattern):  # a real regex — no faithful NSPredicate form
            return None
        clauses.append("label CONTAINS %@")  # metacharacter-free: a plain substring (re.search)
        args.append(_s(pattern))
    if "value" in sel:
        clauses.append("value == %@")
        args.append(_s(sel["value"]))
    for trait in sel.get("traits", []):
        if trait in _TRAIT_ELEMENT_TYPE:
            clauses.append("elementType == %ld")
            args.append(f"XCUIElement.ElementType.{_TRAIT_ELEMENT_TYPE[trait]}.rawValue")
        elif trait == base.Trait.NOT_ENABLED:
            clauses.append("enabled == NO")
        elif trait == base.Trait.SELECTED:
            clauses.append("selected == YES")
        else:  # an unknown trait has no faithful query — don't broaden the match
            return None
    if not clauses:
        return None
    return " AND ".join(clauses), args


def _query(sel: base.Selector) -> str | None:
    """A Swift XCUIElementQuery expression for the selector.

    Scopes into a `within` container's subtree when present. None when the selector (or its
    container) can't be mapped faithfully.
    """
    if "within" in sel:
        # `within` is a *geometric* frame-containment constraint (the candidate's frame must sit
        # inside the container's; see common/drivers/base.py). XCUITest queries are tree-based, not
        # geometric, so there is no faithful structural form — it stays unsupported.
        return None
    base_query = "app.descendants(matching: .any)"
    pred = _predicate(sel)
    if pred is None:
        return None
    fmt, args = pred
    # Some clauses are self-contained (enabled == NO / selected == YES) and take no arg, so a
    # traits-only selector has an empty arg list — omit the trailing `, ` then (NSPredicate(format:)).
    predicate = (
        f"NSPredicate(format: {_s(fmt)}, {', '.join(args)})"
        if args
        else f"NSPredicate(format: {_s(fmt)})"
    )
    return f"{base_query}.matching({predicate})"


def _element(sel: base.Selector) -> str:
    """A Swift expression resolving to a single XCUIElement.

    Single addressing fields keep their readable helper; compound selectors (value / traits /
    `index`, or several fields) compose an NSPredicate query, picking the element by `index`
    (`element(boundBy:)`, a negative index offset from `count`) or `firstMatch`.
    """
    keys = set(sel)
    if keys == {"id"}:
        return f"el({_s(base.id_candidates(sel['id'])[0])})"
    if keys == {"label"}:
        return f"byLabel({_s(sel['label'])})"
    if keys == {"idMatches"}:
        return f"matchingId({_s(base.id_candidates(sel['idMatches'])[0])}).firstMatch"
    query = _query(sel)
    if query is None:
        raise _UnsupportedSelector(sel)
    index = sel.get("index")
    if index is None:
        return f"{query}.firstMatch"
    if index < 0:
        # A negative index counts from the end (`candidates[i]` in common/drivers/base.py); `boundBy:`
        # takes no negative literal, so offset from the live `count` — `count - 1` is the last.
        return f"{query}.element(boundBy: {query}.count - {-index})"
    return f"{query}.element(boundBy: {index})"


# SpringBoard owns the out-of-process permission prompt (BE-0316), so its button lives on a second
# XCUIApplication handle, not the app under test — the exact idiom a hand-written XCUITest uses.
_SPRINGBOARD = 'XCUIApplication(bundleIdentifier: "com.apple.springboard")'


def _system_alert_element(sel: base.Selector) -> str | None:
    """A Swift expression resolving to one SpringBoard alert button, or None (→ TODO) (BE-0316).

    `sel` is the label-based subset the schema enforces (label / labelMatches / index): a bare label
    is the idiomatic subscript, otherwise a predicate narrows the buttons query and `index` (or
    `firstMatch`) picks one — mirroring `_element`'s discipline, rooted at SpringBoard's buttons. A
    `labelMatches` that is a real regex has no faithful NSPredicate form (the same limit `_predicate`
    hits), so it returns None rather than a wrong `CONTAINS` substring match.
    """
    buttons = f"{_SPRINGBOARD}.buttons"
    if set(sel) == {"label"}:
        return f"{buttons}[{_s(sel['label'])}]"
    if "label" in sel:
        buttons = (
            f"{buttons}.matching(NSPredicate(format: {_s('label == %@')}, {_s(sel['label'])}))"
        )
    elif "labelMatches" in sel:
        pattern = sel["labelMatches"]
        if not is_plain_substring(pattern):  # a real regex — no faithful NSPredicate form
            return None
        buttons = (
            f"{buttons}.matching(NSPredicate(format: {_s('label CONTAINS %@')}, {_s(pattern)}))"
        )
    index = sel.get("index")
    if index is None:
        return f"{buttons}.firstMatch"
    if index < 0:
        # A negative index counts from the end (`candidates[i]` in common/drivers/base.py); `boundBy:` takes
        # no negative literal, so offset from the live `count`, exactly as `_element` does.
        return f"{buttons}.element(boundBy: {buttons}.count - {-index})"
    return f"{buttons}.element(boundBy: {index})"


def _count_expr(sel: base.Selector) -> str:
    if set(sel) == {"idMatches"}:
        return f"matchingId({_s(base.id_candidates(sel['idMatches'])[0])}).count"
    query = _query(sel)
    if query is None:
        raise _UnsupportedSelector(sel)
    return f"{query}.count"


def _await_and_tap_edit_menu_item(label: str) -> list[str]:
    """Wait for the edit menu's `label` item, then tap it (BE-0489, BE-0493).

    The driver waits for the item too; `tap()` itself carries no existence wait. The label is the
    English one; an app localized elsewhere renders its own.
    """
    item = f"app.staticTexts[{_s(label)}]"
    return [
        f'XCTAssertTrue({item}.waitForExistence(timeout: 5.0), "wait for the edit menu {label}")',
        f"{item}.tap()",
    ]


def _raise_edit_menu_item(target: str, label: str) -> list[str]:
    """Raise the edit menu on the field `target`, then tap its `label` item (BE-0489, BE-0493).

    A tap on an already-focused field raises the menu itself, so long-press only when it has not:
    a second tap reads as a double-tap on a UIKit field.
    """
    item = f"app.staticTexts[{_s(label)}]"
    return [
        f"{target}.tap()",
        f"if !{item}.waitForExistence(timeout: 1.0) {{ {target}.press(forDuration: 0.6) }}",
        *_await_and_tap_edit_menu_item(label),
    ]


def _tap_step(sel: PointSelector) -> list[str]:
    return [f"{_element(sel.as_selector())}.tap()"]


def _double_tap_step(sel: PointSelector) -> list[str]:
    return [f"{_element(sel.as_selector())}.doubleTap()"]


def _pinch_step(pinch: Pinch) -> list[str]:
    # velocity sign must match the scale: positive zooms in, negative zooms out.
    velocity = 1.0 if pinch.scale >= 1 else -1.0
    return [
        f"{_element(pinch.sel.as_selector())}.pinch(withScale: {pinch.scale}, velocity: {velocity})"
    ]


def _rotate_step(rotate: Rotate) -> list[str]:
    return [f"{_element(rotate.sel.as_selector())}.rotate({rotate.radians}, withVelocity: 1.0)"]


def _long_press_step(long_press: LongPress) -> list[str]:
    return [f"{_element(long_press.sel.as_selector())}.press(forDuration: {long_press.duration})"]


def _set_picker_value_step(spv: SetPickerValue) -> list[str]:
    # The native idiom, one call on the resolved wheel (BE-0356) — a generated test lands on the
    # row the same deterministic way `run` does, with no coordinate drag to reproduce.
    return [f"{_element(spv.sel.as_selector())}.adjust(toPickerWheelValue: {_s(spv.value)})"]


def _handle_system_alert_step(hsa: HandleSystemAlert) -> list[str]:
    # Wait for the SpringBoard prompt's button (bounded by the step's own timeout), then tap it —
    # exactly how a hand-written XCUITest clears a permission alert (BE-0316). Native idiom, no
    # screenshot, no vision model; the required timeout carries into the generated wait.
    if hsa.sel is None:
        # The `prompt`/`choice` form's label is only deterministic because `bajutsu run` pins the
        # Simulator's system language first (BE-0320). A generated test runs under bare
        # `xcodebuild`, which pins nothing — so baking in the label for the target's configured
        # locale would reintroduce exactly the machine-dependent match this form removes. A
        # labeled TODO, like the labelMatches case below.
        return [
            f"// TODO: handleSystemAlert — prompt: {hsa.prompt} resolves its label from the "
            "run's pinned locale, which a generated test does not pin; not generated"
        ]
    el = _system_alert_element(hsa.sel.as_selector())
    if el is None:  # a real-regex labelMatches has no faithful NSPredicate form
        return [
            "// TODO: handleSystemAlert — labelMatches regex has no NSPredicate form; not generated"
        ]
    return [
        f'XCTAssertTrue({el}.waitForExistence(timeout: {hsa.timeout}), "wait for system alert")',
        f"{el}.tap()",
    ]


def _type_step(typed: TypeText) -> list[str]:
    lines = []
    if typed.into is not None:
        target = _element(typed.into.as_selector())
        lines.append(f"{target}.tap()")
        lines.append(f"{target}.typeText({_s(typed.text)})")
    else:
        lines.append(f"app.typeText({_s(typed.text)})")
    return lines


def _clear_step(clear: Clear) -> list[str]:
    # No XCUIElement "clear" primitive: select-all through the edit menu, then delete the whole
    # selection — the same sequence the driver actuates on a TEXT_SELECTION backend (BE-0265).
    # The delete goes to the app, not the element: typing into the element could tap it again,
    # which ends the selection (BE-0493). An empty field offers no Select All, so the delete is
    # guarded instead of asserted: the driver's clear does nothing there either.
    target = _element(clear.into.as_selector())
    item = 'app.staticTexts["Select All"]'
    return [
        f"{target}.tap()",
        f"if !{item}.waitForExistence(timeout: 1.0) {{ {target}.press(forDuration: 0.6) }}",
        f"if {item}.waitForExistence(timeout: 5.0) {{",
        f"  {item}.tap()",
        "  app.typeText(XCUIKeyboardKey.delete.rawValue)",
        "}",
    ]


def _delete_step(delete: Delete) -> list[str]:
    # Focus, then type the delete key `count` times — one native backspace per key (BE-0265).
    target = _element(delete.into.as_selector())
    return [
        f"{target}.tap()",
        f"{target}.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, "
        f"count: {delete.count}))",
    ]


def _select_step(select: SelectText) -> list[str]:
    # The edit menu's Select All, as the driver taps it: Cmd+A stops working once another process
    # writes the pasteboard (BE-0493).
    return _raise_edit_menu_item(_element(select.into.as_selector()), "Select All")


def _copy_step(_action: Copy) -> list[str]:
    # The Copy item the preceding `select` left on screen. Unlike the driver, the exported test
    # does not select again, so a second `copy` in a row needs the `select` before it again.
    return _await_and_tap_edit_menu_item("Copy")


def _paste_step(paste: Paste) -> list[str]:
    # The edit menu's Paste, as the driver taps it: Cmd+V pastes nothing from another process's
    # clipboard (BE-0489).
    return _raise_edit_menu_item(_element(paste.into.as_selector()), "Paste")


def _sleep_step(sleep: Sleep) -> list[str]:
    return [
        sleep_comment(sleep.reason),
        f"Thread.sleep(forTimeInterval: {sleep.seconds:g})",
    ]


def _back_step(_action: Back) -> list[str]:
    # iOS has no hardware back; the generated XCUITest taps the OS navigation back button, the
    # same element the XCUITest driver taps at runtime. Reuse the shared constant so codegen
    # cannot drift from the driver if the id ever changes (BE-0210).
    return [f"{_element({'id': base.OS_BACK_BUTTON})}.tap()"]


def _swipe_step(sw: Swipe) -> list[str]:
    if sw.on is not None and sw.direction is not None:
        return [f"{_element(sw.on.as_selector())}.{_SWIFT_DIRECTION[sw.direction]}()"]
    if sw.from_ is not None and sw.to is not None:
        # A coordinate drag via XCUICoordinate (BE-0025), using a short press duration so
        # SwiftUI reads it as a pan, not an instantaneous flick.
        (fx, fy), (tx, ty) = sw.from_, sw.to
        return [f"coord({fx}, {fy}).press(forDuration: 0.1, thenDragTo: coord({tx}, {ty}))"]
    return ["// TODO: coordinate swipe (from/to) is not generated"]


def _drag_step(drag: Drag) -> list[str]:
    # XCUITest's `swipeX()` is a real drag, so an element-anchored `drag` (BE-0227) emits the
    # same primitive a directional `swipe` does — on iOS a drag both scrolls and moves handles.
    return [f"{_element(drag.on.as_selector())}.{_SWIFT_DIRECTION[drag.direction]}()"]


def _scroll_step(_action: Scroll) -> list[str]:
    # XCUITest has no single robust scroll-to-element primitive: `swipeUp()` scrolls a fixed
    # amount without re-querying (so it can under- or over-shoot), and `firstMatch` waits do not
    # scroll. Faithfully reproducing `scroll`'s bounded, re-querying loop is a hand-written helper,
    # so emit a labeled TODO rather than an unchecked `swipeUp()` chain that fakes the action (BE-0326).
    return [
        "// TODO: scroll to reveal an element — XCUITest has no single robust scroll-to-element; not generated"
    ]


def _wait_step(w: Wait) -> list[str]:
    if w.for_ is not None:
        return [
            f"XCTAssertTrue({_element(w.for_.as_selector())}"
            f'.waitForExistence(timeout: {w.timeout}), "wait for element")'
        ]
    if isinstance(w.until, Gone):
        return [
            f"XCTAssertTrue({_element(w.until.gone.as_selector())}"
            f'.waitForNonExistence(timeout: {w.timeout}), "wait until gone")'
        ]
    if isinstance(w.until, WaitRequest):
        return [f"// TODO: wait until request ({request_label(w.until.request)}) — {_NO_NETWORK}"]
    if w.until == "renderSettled":
        # A strict condition with no equivalent here, so never passed off as an auto-wait (BE-0547).
        return [
            "// TODO: wait until renderSettled — the generated test cannot compare render grids"
        ]
    return [f"// settle wait ({w.until}) — XCUITest auto-waits for hittability"]


def _assert_step(assertions: list[Assertion]) -> list[str]:
    return [line for a in assertions for line in _emit_assertion(a)]


def _relaunch_step(_action: Relaunch) -> list[str]:
    return ["app.terminate()", "app.launch()"]


def _navigate_step(navigate: Navigate) -> list[str]:
    # Web-only (BE-0464); an iOS deep link is a separate item, so there is nothing to generate.
    return [f"// TODO: navigate(url: {_s(navigate.url)}) — web-only; not generated"]


def _set_viewport_step(v: SetViewport) -> list[str]:
    # Web-only (BE-0528): a device's screen has no size a test can set.
    return [f"// TODO: setViewport(width: {v.width}, height: {v.height}) — web-only; not generated"]


def _open_url_step(open_url: OpenUrl) -> list[str]:
    url = open_url.url
    if "${" in url:
        # Substituted by the runner at run time; the generated test has no binding to read it from.
        return [f"// TODO: openUrl({_s(url)}) — runtime-substituted URL; not generated"]
    # The call the runner's `/app/openUrl` route makes (BE-0487), guarded as the runner guards it:
    # `open(_:)` exists from iOS 16.4, and a test target may deploy to an earlier system.
    return [
        "if #available(iOS 16.4, *) {",
        f"    app.open(URL(string: {_s(url.strip())})!)",
        "} else {",
        '    XCTFail("openUrl needs iOS 16.4 or later")',
        "}",
    ]


def _set_clipboard_step(set_clipboard: SetClipboard) -> list[str]:
    # simctl-backed in bajutsu; not currently generated for XCUITest (BE-0052).
    return [f"// TODO: setClipboard(text: {_s(set_clipboard.text)}) — simctl pbcopy; not generated"]


def _foreground_step(_action: Foreground) -> list[str]:
    return ["// TODO: foreground() — simctl launch (resume); not generated"]


def _set_location_step(loc: SetLocation) -> list[str]:
    # simctl-backed device control; no app-level XCUITest equivalent (BE-0026).
    return [
        f"// TODO: setLocation(lat: {loc.lat}, lon: {loc.lon}) — simctl location; not generated"
    ]


def _set_orientation_step(set_orientation: Orientation) -> list[str]:
    # The four scenario names are `UIDeviceOrientation`'s own case names (BE-0585).
    return [f"XCUIDevice.shared.orientation = .{set_orientation}"]


def _push_step(_action: Push) -> list[str]:
    return ["// TODO: push — simctl push (APNs payload); not generated"]


def _email_step(email: Email) -> list[str]:
    # Polls a mail server in the bajutsu runner; no XCUITest equivalent (BE-0046).
    return [f"// TODO: email(into: {email.extract.var}) — poll mailbox + extract; not generated"]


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
    "set_picker_value": _set_picker_value_step,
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
    "set_location": _set_location_step,
    "set_posture": unsupported_step,
    "set_orientation": _set_orientation_step,
    "push": _push_step,
    "use": unsupported_step,
    "http": unsupported_step,
    "email": _email_step,
    "clear_keychain": unsupported_step,
    "clear_clipboard": unsupported_step,
    "set_clipboard": _set_clipboard_step,
    "set_mocks": unsupported_step,
    "background": unsupported_step,
    "foreground": _foreground_step,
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


@_todo_on_unsupported_selector
def _emit_step(step: Step) -> list[str]:
    # An `assert` step keeps its checkable assertions: only the css ones become a TODO each.
    if step.assert_ is None and (todo := web_selector_todo(step, _s)) is not None:
        return [todo]
    return emit_by_kind(_STEP_EMITTERS, step)


# One branch per assertion kind: the count tracks the schema's size, not tangled logic, and a split
# would leave no single place a new assertion kind clearly belongs (BE-0386).
@_todo_on_unsupported_selector
def _emit_assertion(a: Assertion) -> list[str]:  # noqa: C901, PLR0911
    if (todo := placeholder_todo(a, "assert")) is not None:
        return [todo]
    if (todo := web_selector_todo(a, _s)) is not None:
        return [todo]
    if a.exists is not None:
        element = _element(a.exists.sel.as_selector())
        check = "XCTAssertFalse" if a.exists.negate else "XCTAssertTrue"
        return [f"{check}({element}.exists)"]
    if a.value is not None:
        element = _element(a.value.sel.as_selector())
        actual = f'(({element}.value as? String) ?? "")'
        if a.value.equals is not None:
            return [f"XCTAssertEqual({element}.value as? String, {_s(a.value.equals)})"]
        if a.value.contains is not None:
            return [f"XCTAssertTrue({actual}.contains({_s(a.value.contains)}))"]
        return [
            f"XCTAssertNotNil({actual}.range(of: {_s(a.value.matches or '')}, options: .regularExpression))"
        ]
    if a.label is not None:
        element = _element(a.label.sel.as_selector())
        if a.label.equals is not None:
            return [f"XCTAssertEqual({element}.label, {_s(a.label.equals)})"]
        if a.label.contains is not None:
            return [f"XCTAssertTrue({element}.label.contains({_s(a.label.contains)}))"]
        return [
            f"XCTAssertNotNil({element}.label.range(of: {_s(a.label.matches or '')}, options: .regularExpression))"
        ]
    if a.enabled is not None:
        return [f"XCTAssertTrue({_element(a.enabled.as_selector())}.isEnabled)"]
    if a.disabled is not None:
        return [f"XCTAssertFalse({_element(a.disabled.as_selector())}.isEnabled)"]
    if a.selected is not None:
        return [f"XCTAssertTrue({_element(a.selected.as_selector())}.isSelected)"]
    if a.count is not None:
        expr = _count_expr(a.count.sel.as_selector())
        if a.count.equals is not None:
            return [f"XCTAssertEqual({expr}, {a.count.equals})"]
        if a.count.at_least is not None:
            return [f"XCTAssertGreaterThanOrEqual({expr}, {a.count.at_least})"]
        return [f"XCTAssertLessThanOrEqual({expr}, {a.count.at_most})"]
    if a.attribute is not None:
        return [_attribute_todo(a.attribute)]
    if a.clipboard is not None:
        # simctl-level (pbpaste); no XCUITest equivalent, so emit a labeled TODO like the
        # device-state steps (BE-0052), naming the value asserted.
        op = "equals" if a.clipboard.equals is not None else "matches"
        want = a.clipboard.equals if a.clipboard.equals is not None else a.clipboard.matches
        return [f"// TODO: clipboard({op}: {_s(want or '')}) — simctl pbpaste; not generated"]
    if a.request is not None:
        # Match the runtime/coverage detail (`request_label` with count) so the TODO reads identically;
        # `count` is part of the assertion, so keep it.
        return [f"// TODO: request assertion ({request_label(a.request)}) — {_NO_NETWORK}"]
    if a.request_sequence is not None:
        # The sequence check is about order, not count — `with_count=False`, mirroring the runtime detail.
        seq = ", ".join(request_label(m, with_count=False) for m in a.request_sequence)
        return [f"// TODO: requestSequence assertion ({seq}) — {_NO_NETWORK}"]
    if a.response_schema is not None:
        return [
            f"// TODO: responseSchema assertion ({request_label(a.response_schema.request)}) — "
            f"{_NO_NETWORK}"
        ]
    return ["// TODO: unsupported assertion"]


class _XcuitestGen:
    """XCUITest target for the shared scenario walk (BE-0083): Swift/XCTest line syntax."""

    def __init__(self, class_name: str) -> None:
        self._class_name = class_name
        self._idents = IdentAllocator()

    def file_preamble(self) -> list[str]:
        return [
            "// Generated by bajutsu — do not edit by hand. Re-generate with `bajutsu codegen`.",
            "import XCTest",
            "",
            f"final class {self._class_name}: XCTestCase {{",
            "  private let app = XCUIApplication()",
            "  private func el(_ id: String) -> XCUIElement {",
            "    app.descendants(matching: .any)[id]",
            "  }",
            "  private func byLabel(_ label: String) -> XCUIElement {",
            "    app.descendants(matching: .any).matching("
            + 'NSPredicate(format: "label == %@", label)).firstMatch',
            "  }",
            "  private func matchingId(_ glob: String) -> XCUIElementQuery {",
            "    app.descendants(matching: .any).matching("
            + 'NSPredicate(format: "identifier LIKE %@", glob))',
            "  }",
            "  private func coord(_ x: CGFloat, _ y: CGFloat) -> XCUICoordinate {",
            "    app.coordinate(withNormalizedOffset: CGVector(dx: 0, dy: 0))"
            + ".withOffset(CGVector(dx: x, dy: y))",
            "  }",
            "",
        ]

    # `app` is the instance property; XCTest makes a fresh test-case instance per method.
    def scenario_open(self, name: str) -> str:
        return f"  func {self._idents.allocate(name)}() {{"

    def cleanup_lines(self, cleanup: list[CleanupRule]) -> CleanupEmission:
        # `XCTAssert` records a failure rather than throwing, so a `do`/`catch` around the body would
        # never see one. XCTest's own per-test teardown does: `addTeardownBlock` runs after the test
        # method whatever its outcome, and `testRun?.hasSucceeded` there *is* the verdict. One block
        # holds every rule, because registered blocks run last-in-first-out — two blocks would invert
        # the declaration order the runtime phase preserves. `[self]` lets the emitted step lines call
        # the class's own `el` / `byLabel` helpers unqualified, as they do in the test body.
        if not cleanup:
            return CleanupEmission()
        branching = any(rule.on != "always" for rule in cleanup)
        block = ["addTeardownBlock { [self] in"]
        if branching:
            block.extend(indent_lines(["let bajutsuPassed = testRun?.hasSucceeded == true"]))
        for rule in cleanup:
            lines = [line for step in rule.steps for line in step_lines(self, step)]
            if rule.on == "always":
                block.extend(indent_lines(lines))
            else:
                cond = "bajutsuPassed" if rule.on == "success" else "!bajutsuPassed"
                block.extend(indent_lines([f"if {cond} {{"]))
                block.extend(indent_lines(lines, 2))
                block.extend(indent_lines(["}"]))
        block.append("}")
        return CleanupEmission(prologue=block)

    def setup_lines(self, scenario: Scenario) -> list[str]:
        # XCUITest has no network-interception surface, so there is no pre-launch observer to
        # install beyond the `permissions` (BE-0276) and `interrupts` (BE-0314) TODOs below.
        return permissions_setup_lines(scenario) + interrupts_setup_lines(scenario)

    def launch_env_line(self, key: str, value: str) -> str:
        return f"app.launchEnvironment[{_s(key)}] = {_s(value)}"

    def launch_line(self) -> str:
        return "app.launch()"

    def step_lines(self, step: Step) -> list[str]:
        return _emit_step(step)

    def assertion_lines(self, assertion: Assertion) -> list[str]:
        if (todo := web_selector_todo(assertion, _s)) is not None:
            return [todo]
        return _emit_assertion(assertion)

    def scenario_close(self) -> str:
        return "  }"

    def file_footer(self) -> list[str]:
        return ["}"]


def to_xcuitest(
    scenarios: list[Scenario], class_name: str, app_launch_env: dict[str, str] | None = None
) -> str:
    """Render scenarios as one XCTestCase with a test method per scenario."""
    return render_test_file(scenarios, app_launch_env, _XcuitestGen(class_name))


def class_name_for(stem: str) -> str:
    """Derive the XCTestCase class name from a file stem (`…UITests`)."""
    return class_name(stem, "UITests")
