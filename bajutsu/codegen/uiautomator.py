"""Generate a native UI Automator test (Kotlin) from a recorded scenario (BE-0209).

A passing scenario is the deterministic source of truth; emitting a UI Automator test lets a
team run the same flow in their existing Android instrumentation CI — no bajutsu runtime, no
adb driver of ours, and no AI at test time. The mapping is purely structural (no AI).

UI Automator is the closer twin of the adb backend (`common/drivers/adb.py`): both take a
cross-process, black-box view of the app through `resource-id` / `text` / `content-desc`, so the
emitter is the faithful *reverse* of the driver's own read of the tree — `resource-id` (with the
`<package>:id/` prefix the driver strips) → `By.res`, `text` → `By.text`, `content-desc` →
`By.desc`. The generated test drives `UiDevice` / `UiObject2` and asserts with JUnit, mirroring
what the driver does at run time rather than an Espresso view-matcher idiom.

Only a single-field selector (`id` / `label` / `value` / `idMatches` / `labelMatches`) maps to a
`BySelector`; a compound selector (`traits` / `within` / `index`, or several fields together) has
no faithful single-selector form and emits a `// TODO`. The clipboard steps and assertion go
through the same BajutsuAndroid receiver `run` drives (BE-0233). Constructs a generated test cannot
drive — the rest of the device-control family, multi-touch beyond pinch, and every network
assertion — emit a labeled `// TODO` naming why, never a wrong guess, so the output is always
reviewable. A runtime-only
construct the shared walk cannot translate at all (`if` / `forEach` / `while` / `extract`) fails loudly with
a `CodegenError` instead of a silent no-op stub (BE-0297).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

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
    ms,
    network_unsupported,
    permissions_setup_lines,
    placeholder_todo,
    render_test_file,
    sleep_comment,
    sleep_ms,
    step_lines,
    unsupported_step,
    web_selector_todo,
)
from bajutsu.common.assertions import request_label
from bajutsu.common.backend_cli.adb import CLIPBOARD_ACTION, CLIPBOARD_RESULT_OK
from bajutsu.common.drivers import base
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
    ClearClipboard,
    Copy,
    Delete,
    Drag,
    Email,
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
from bajutsu.common.scenario.models.assertions import CountMatch, TextMatch, Wait
from bajutsu.common.scenario.models.point_selector import PointSelector

# The adb backend has no network-interception surface (common/drivers/adb.py CAPABILITIES), so a network
# `request` assertion / `until: { request }` wait has no faithful translation — a labeled TODO
# naming the endpoint, like the device-control steps, not a bare "unsupported".
_NO_NETWORK = network_unsupported("the adb backend")

# Directional swipe on an element: UiObject2.swipe(Direction, percent). The percent is the drag
# extent as a fraction of the element — intrinsic to the gesture, like the XCUITest swipe helpers.
_SWIPE_PERCENT = "0.75f"
_DIRECTION = {"up": "UP", "down": "DOWN", "left": "LEFT", "right": "RIGHT"}

# fnmatch metacharacters an `idMatches` glob may carry beyond a literal. `*`/`?` map cleanly to a
# regex (`.*`/`.`); a `[…]` character class needs the fnmatch-vs-regex negation translation
# (`[!` → `[^`), so a glob carrying one falls back to `// TODO` rather than a subtly-wrong regex.
_GLOB_CLASS_CHARS = set("[]")

# A scenario `id` is the *local* name (the adb driver strips the `<package>:id/` prefix); a native
# id carries that prefix in the tree while a Compose testTag surfaced via testTagsAsResourceId does
# not, so the emitted selector makes the prefix optional to match either — the reverse of the strip.
_ID_PREFIX = "(.*:id/)?"

# Subdirectory the generated test writes failure evidence to, inside the directory the harness
# collects off the device (see the comment above
# `_PREAMBLE_TEMPLATE`).
_DIAGNOSTICS_DIR = "codegen-diagnostics"

# The instrumentation argument naming that collected directory. The Android Gradle Plugin passes it
# and copies the directory into build/outputs/connected_android_test_additional_output after the run.
_ADDITIONAL_OUTPUT_ARG = "additionalTestOutputDir"

# logcat tag for the same evidence. The instrumentation's logcat is already collected per test by
# Gradle, so tagging the window list makes it readable even when the file pull off the device fails.
_LOG_TAG = "BajutsuCodegen"


# The Kotlin every generated file starts with. Each `__NAME__` in it takes a value from here, so
# the constants stay where Python shares them with the adb backend.
#
# The literals the template itself fixes:
#
# - LAUNCH_TIMEOUT_MS is one launch attempt's window wait, generous enough that a slow cold start is
#   waited out instead of restarted. A window that never arrives within it is stuck rather than
#   slow, so `launch` re-issues the intent, LAUNCH_ATTEMPTS times.
# - ACT_TIMEOUT_MS: a CI emulator's first render often outruns a short wait (the reason for the
#   E2E_WAIT_FLOOR in demos/showcase/android/Makefile). A wait returns as soon as the element
#   appears, so a high ceiling never slows a fast render.
# - TRACKING_KICK_ATTEMPTS counts the window changes to provoke while the window list reads empty.
#   Each kick is bounded by the key press's own wait, so the count is the whole budget.
# - CACHE_REREAD_SLICE_MS is how long one accessibility read is believed before `waitSliced` drops
#   the cache behind it. It is not a sleep. It is small enough that a wedged read costs a fraction
#   of a second, and large enough that a healthy wait pays only a couple of cache drops per second.
#
# The values `file_preamble` fills in, each defined above or imported from the adb backend:
#
# - DIAGNOSTICS_DIR sits in the directory the Android Gradle Plugin copies off the device
#   (android-e2e-signals.yml uploads it). It is not the app's external files directory, which `adb`
#   cannot read from Android 11 on.
# - CLIPBOARD_ACTION and CLIPBOARD_RESULT_OK are the pair the adb backend sends (BE-0233).
_PREAMBLE_TEMPLATE = Path(__file__).parent / "templates" / "UiAutomatorPreamble.kt"
_PLACEHOLDER = re.compile(r"__([A-Z_]+?)__")


def _render_preamble(values: dict[str, str]) -> list[str]:
    """The preamble template's lines with every placeholder filled, in one pass."""
    text = _PREAMBLE_TEMPLATE.read_text(encoding="utf-8")
    return _PLACEHOLDER.sub(lambda m: values[m.group(1)], text).split("\n")


def _s(text: str) -> str:
    """A Kotlin double-quoted string literal.

    Kotlin reads `$` as a template expression inside a `"…"` literal, so it is escaped on top of
    the shared set.
    """
    escaped = escape_literal(text, {'"': '\\"', "$": "\\$"})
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


def _glob_to_regex(glob: str) -> str | None:
    """Render an `idMatches` fnmatch glob as a Java regex (prefix-optional), or None (→ TODO).

    `*` → `.*`, `?` → `.`, every other character escaped; a `[…]` class returns None because its
    fnmatch-vs-regex negation differs (`[!` vs `[^`) and a wrong regex would match the wrong ids.
    """
    if any(c in _GLOB_CLASS_CHARS for c in glob):
        return None
    body = "".join(".*" if c == "*" else "." if c == "?" else re.escape(c) for c in glob)
    return _ID_PREFIX + body


def _by(sel: base.Selector) -> str | None:
    """A UI Automator `BySelector` expression for a single-field selector, or None (→ TODO).

    Only one primary field maps faithfully; a compound selector composes constraints UI Automator's
    `By` chaining cannot express the same way the driver resolves them, so it stays a TODO rather
    than a broadened match that drops a constraint.
    """
    keys = set(sel)
    # An `id` / `idMatches` list of OR candidates (BE-0221) matches *any* candidate. This emitter
    # targets either Android toolkit — Compose surfaces the dotted SPEC id, Views the underscore
    # form — so it emits an alternation over all candidates rather than picking one, and the
    # generated test resolves against whichever id the target build actually exposes.
    if keys == {"id"}:
        ids = base.id_candidates(sel["id"])
        if len(ids) == 1:
            return f"byId({_s(ids[0])})"
        return "byAnyId(" + ", ".join(_s(i) for i in ids) + ")"
    if keys == {"label"}:
        return f"By.text({_s(sel['label'])})"
    if keys == {"value"}:
        return f"By.desc({_s(sel['value'])})"
    if keys == {"idMatches"}:
        cands = base.id_candidates(sel["idMatches"])
        regexes = [r for g in cands if (r := _glob_to_regex(g)) is not None]
        if len(regexes) != len(cands):
            return None  # a `[…]` class in any candidate has no faithful regex form (→ TODO)
        pattern = regexes[0] if len(regexes) == 1 else "|".join(f"(?:{r})" for r in regexes)
        return f"By.res(Pattern.compile({_s(pattern)}))"
    if keys == {"labelMatches"}:
        # `By.text(Pattern)` is a full-string match, unlike `labelMatches`' `re.search`, so only a
        # metacharacter-free pattern (a plain substring) maps faithfully — via `By.textContains`. A
        # real regex has no faithful single-selector form, so it stays unsupported (→ TODO).
        pattern = sel["labelMatches"]
        if not is_plain_substring(pattern):
            return None
        return f"By.textContains({_s(pattern)})"
    return None


def _ui_selector(sel: base.Selector) -> str | None:
    """A `UiSelector` for `UiScrollable.scrollIntoView`, or None (→ TODO).

    `scrollIntoView` takes a `UiSelector`, not the `BySelector` the rest of this emitter uses, so
    `scroll` maps only the primary id / label forms; a compound selector stays a labeled TODO. An id
    matches whether or not the app namespaces it with a `<package>:id/` prefix, mirroring `byId`.
    """
    keys = set(sel)
    if keys == {"id"}:
        ids = base.id_candidates(sel["id"])
        if len(ids) == 1:
            inner = f"Pattern.quote({_s(ids[0])})"
        else:
            alt = ' + "|" + '.join(f"Pattern.quote({_s(i)})" for i in ids)
            inner = f'"(" + {alt} + ")"'
        return f'UiSelector().resourceIdMatches("{_ID_PREFIX}" + {inner})'
    if keys == {"label"}:
        return f"UiSelector().text({_s(sel['label'])})"
    return None


def _unsupported_selector_todo(sel: base.Selector) -> str:
    """A labeled `// TODO` naming the selector fields that have no single UI Automator selector."""
    fields = ", ".join(sorted(sel))
    return (
        f"// TODO: unsupported selector ({fields}) — only a single id / label / value / "
        "idMatches / labelMatches maps to a UI Automator BySelector"
    )


def _act(sel: base.Selector, call: str) -> list[str]:
    """An `act(<by>).<call>` line, or a TODO when the selector can't be rendered.

    `act` (below, in the preamble template) waits for the element before returning it — `findObject`
    alone is a single-shot query with no implicit wait — unlike the adb driver's `tap()`, whose
    resolve step retries with a timeout (`resolve_unique` itself is single-shot, no wait), so an
    action right after `launch()` or a UI transition can race the render.
    """
    by = _by(sel)
    if by is None:
        return [_unsupported_selector_todo(sel)]
    return [f"act({by}).{call}"]


# The `KeyEvent` constant the adb driver sends for each `press` key (its `PRESS_KEYCODES`), by name.
_PRESS_KEYCODE_NAMES = {
    "Enter": "KEYCODE_ENTER",
    "Escape": "KEYCODE_ESCAPE",
    "Tab": "KEYCODE_TAB",
    "Space": "KEYCODE_SPACE",
    "Backspace": "KEYCODE_DEL",
    "Delete": "KEYCODE_FORWARD_DEL",
    "ArrowUp": "KEYCODE_DPAD_UP",
    "ArrowDown": "KEYCODE_DPAD_DOWN",
    "ArrowLeft": "KEYCODE_DPAD_LEFT",
    "ArrowRight": "KEYCODE_DPAD_RIGHT",
    "Home": "KEYCODE_MOVE_HOME",
    "End": "KEYCODE_MOVE_END",
    "PageUp": "KEYCODE_PAGE_UP",
    "PageDown": "KEYCODE_PAGE_DOWN",
}


def _press(press: Press) -> list[str]:
    """Click `into` when given, then `pressKeyCode` the key `count` times, as the driver does (BE-0527)."""
    lines: list[str] = []
    if press.into is not None:
        by = _by(press.into.as_selector())
        if by is None:
            return [_unsupported_selector_todo(press.into.as_selector())]
        lines.append(f"act({by}).click()")
    call = f"device.pressKeyCode(KeyEvent.{_PRESS_KEYCODE_NAMES[press.key]})"
    lines.append(call if press.count == 1 else f"repeat({press.count}) {{ {call} }}")
    return lines


# The freeze constants count quarter turns from the natural orientation, so these hold on a device
# whose natural orientation is portrait, as on a phone (BE-0585). `run` reads the natural size first.
_FREEZE_ROTATION = {
    "portrait": "ROTATION_FREEZE_0",
    "landscapeLeft": "ROTATION_FREEZE_90",
    "portraitUpsideDown": "ROTATION_FREEZE_180",
    "landscapeRight": "ROTATION_FREEZE_270",
}


def _tap_step(sel: PointSelector) -> list[str]:
    return _act(sel.as_selector(), "click()")


def _double_tap_step(_action: PointSelector) -> list[str]:
    return ["// TODO: doubleTap — UI Automator has no double-tap gesture; not generated"]


def _sleep_step(sleep: Sleep) -> list[str]:
    return [sleep_comment(sleep.reason), f"Thread.sleep({sleep_ms(sleep.seconds)})"]


def _back_step(_action: Back) -> list[str]:
    # UI Automator has a native system back — the peer of the adb driver's `keyevent 4` — so
    # codegen emits it faithfully rather than an unlabeled TODO (BE-0210).
    return ["device.pressBack()"]


def _long_press_step(long_press: LongPress) -> list[str]:
    # UiObject2.longClick() uses the platform long-press timeout; the scenario's duration has no
    # parameter here, so it is dropped (the honest closest gesture, not a wrong fixed sleep).
    return _act(long_press.sel.as_selector(), "longClick()")


def _type_step(typed: TypeText) -> list[str]:
    if typed.into is not None:
        return _act(typed.into.as_selector(), f"text = {_s(typed.text)}")
    return [
        "// TODO: type without a target — UI Automator types into a resolved element; not generated"
    ]


def _clear_step(clear: Clear) -> list[str]:
    # UiObject2.clear() empties the focused field — the faithful peer of the driver's
    # select-all-then-backspace clear (BE-0265).
    return _act(clear.into.as_selector(), "clear()")


def _delete_step(delete: Delete) -> list[str]:
    by = _by(delete.into.as_selector())
    if by is None:
        return [_unsupported_selector_todo(delete.into.as_selector())]
    # Focus, then backspace `count` times (KEYCODE_DEL) — one key event per character (BE-0265).
    return [
        f"act({by}).click()",
        f"repeat({delete.count}) {{ device.pressKeyCode(KeyEvent.KEYCODE_DEL) }}",
    ]


def _select_step(select: SelectText) -> list[str]:
    by = _by(select.into.as_selector())
    if by is None:
        return [_unsupported_selector_todo(select.into.as_selector())]
    # Focus, then Ctrl+A selects the whole field (BE-0265).
    return [
        f"act({by}).click()",
        "device.pressKeyCode(KeyEvent.KEYCODE_A, KeyEvent.META_CTRL_ON)",
    ]


def _copy_step(_action: Copy) -> list[str]:
    return ["device.pressKeyCode(KeyEvent.KEYCODE_C, KeyEvent.META_CTRL_ON)"]


def _paste_step(paste: Paste) -> list[str]:
    by = _by(paste.into.as_selector())
    if by is None:
        return [_unsupported_selector_todo(paste.into.as_selector())]
    # Focus, then Ctrl+V pastes the clipboard at the caret — the driver's own chord.
    return [
        f"act({by}).click()",
        "device.pressKeyCode(KeyEvent.KEYCODE_V, KeyEvent.META_CTRL_ON)",
    ]


def _swipe_step(sw: Swipe) -> list[str]:
    if sw.on is not None and sw.direction is not None:
        return _act(
            sw.on.as_selector(),
            f"swipe(Direction.{_DIRECTION[sw.direction]}, {_SWIPE_PERCENT})",
        )
    return ["// TODO: coordinate swipe (from/to) is not generated"]


def _drag_step(drag: Drag) -> list[str]:
    # UiObject2.swipe is a real drag, so an element-anchored `drag` (BE-0227) emits the same
    # primitive a directional `swipe` does — on Android a drag both scrolls and moves handles.
    return _act(
        drag.on.as_selector(),
        f"swipe(Direction.{_DIRECTION[drag.direction]}, {_SWIPE_PERCENT})",
    )


def _scroll_step(sc: Scroll) -> list[str]:
    # UI Automator has a native scroll-to-element: `UiScrollable.scrollIntoView` searches the
    # scrollable list, bounded by `setMaxSearchSwipes` — the peer of `maxScrolls` (BE-0326).
    # `direction` picks the list orientation; `within` has no faithful UiScrollable scope, so it
    # is left to the first scrollable container. `amount` has no faithful mapping either —
    # scrollIntoView does its own stepping (BE-0400).
    ui = _ui_selector(sc.to.as_selector())
    if ui is None:
        return [_unsupported_selector_todo(sc.to.as_selector())]
    orient = "setAsHorizontalList" if sc.direction in ("left", "right") else "setAsVerticalList"
    return [
        f"UiScrollable(UiSelector().scrollable(true)).{orient}()"
        f".setMaxSearchSwipes({sc.max_scrolls}).scrollIntoView({ui})"
    ]


def _pinch_step(pinch: Pinch) -> list[str]:
    # UiObject2 pinchOpen / pinchClose take the gesture extent as a fraction; scale >= 1 zooms in.
    call = "pinchOpen(0.5f)" if pinch.scale >= 1 else "pinchClose(0.5f)"
    return _act(pinch.sel.as_selector(), call)


def _rotate_step(_action: Rotate) -> list[str]:
    return ["// TODO: rotate — UI Automator has no rotate gesture; not generated"]


def _set_picker_value_step(spv: SetPickerValue) -> list[str]:
    # `run` walks the wheel through the resident server's accessibility scroll actions (BE-0480),
    # which `UiObject2` does not expose, so a faithful translation needs a helper of its own.
    sel = json.dumps(spv.sel.as_selector(), ensure_ascii=False, sort_keys=True)
    return [
        f"// TODO: setPickerValue(sel: {sel}, value: {_s(spv.value)}) — walks a NumberPicker "
        "through accessibility scroll actions UiObject2 does not expose; not generated"
    ]


def _relaunch_step(_action: Relaunch) -> list[str]:
    return ["launch(extras)"]


def _set_orientation_step(set_orientation: Orientation) -> list[str]:
    return [
        f"uiAutomation().setRotation(android.app.UiAutomation.{_FREEZE_ROTATION[set_orientation]})"
    ]


def _set_clipboard_step(set_clipboard: SetClipboard) -> list[str]:
    return [f'clipboard("set", {_s(set_clipboard.text)})']


def _clear_clipboard_step(_action: ClearClipboard) -> list[str]:
    return ['clipboard("clear")']


def _assert_step(assertions: list[Assertion]) -> list[str]:
    return [line for a in assertions for line in _emit_assertion(a)]


def _navigate_step(navigate: Navigate) -> list[str]:
    # Web-only (BE-0464); an Android intent is a separate item, so there is nothing to generate.
    return [f"// TODO: navigate(url: {_s(navigate.url)}) — web-only; not generated"]


def _set_viewport_step(v: SetViewport) -> list[str]:
    # Web-only (BE-0528): a device's screen has no size a test can set.
    return [f"// TODO: setViewport(width: {v.width}, height: {v.height}) — web-only; not generated"]


def _set_location_step(loc: SetLocation) -> list[str]:
    # `run` drives it on adb (BE-0211, BE-0481); only the generated test lacks that route.
    return [
        f"// TODO: setLocation(lat: {loc.lat}, lon: {loc.lon}) — the emulator console / "
        "in-app location receiver route (BE-0211, BE-0481) is not generated"
    ]


def _push_step(_action: Push) -> list[str]:
    return ["// TODO: push — not generated; run it with bajutsu run"]


def _email_step(email: Email) -> list[str]:
    return [f"// TODO: email(into: {email.extract.var}) — poll mailbox + extract; not generated"]


def _open_url_step(open_url: OpenUrl) -> list[str]:
    # The adb driver sends a scoped `am start` VIEW intent (BE-0487); the generated test has no
    # shell channel to send one from.
    return [f"// TODO: openUrl({_s(open_url.url)}) — am start VIEW intent; not generated"]


def _handle_system_alert_step(_action: HandleSystemAlert) -> list[str]:
    # An iOS SpringBoard prompt (BE-0316); no Android equivalent — a system dialog is reached by
    # an ordinary tap there. A labeled TODO, consistent with the device-family fallbacks above.
    return ["// TODO: handleSystemAlert — iOS-only (tap the system dialog directly); not generated"]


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
    "clear_clipboard": _clear_clipboard_step,
    "set_clipboard": _set_clipboard_step,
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
    # An `assert` step keeps its checkable assertions: only the css ones become a TODO each.
    if step.assert_ is None and (todo := web_selector_todo(step, _s)) is not None:
        return [todo]
    return emit_by_kind(_STEP_EMITTERS, step)


def _emit_wait(w: Wait) -> list[str]:
    """The lines for a `wait` step: an existence / gone poll to the step's timeout, or a comment.

    Both polls go through the `awaitPresent` / `awaitGone` helpers in the file preamble rather than
    a bare `device.wait(...)`: the helpers slice the budget so a pinned accessibility read cannot
    consume it whole, and they fail naming the selector and the timeout instead of raising an
    unlabeled `AssertionError`.
    """
    timeout = ms(w.timeout)
    if w.for_ is not None:
        by = _by(w.for_.as_selector())
        if by is None:
            return [_unsupported_selector_todo(w.for_.as_selector())]
        return [f"awaitPresent({by}, {timeout}L)"]
    if isinstance(w.until, Gone):
        by = _by(w.until.gone.as_selector())
        if by is None:
            return [_unsupported_selector_todo(w.until.gone.as_selector())]
        return [f"awaitGone({by}, {timeout}L)"]
    if isinstance(w.until, WaitRequest):
        return [f"// TODO: wait until request ({request_label(w.until.request)}) — {_NO_NETWORK}"]
    if w.until == "renderSettled":
        # A strict condition with no equivalent here, so never passed off as an idle wait (BE-0547).
        return [
            "// TODO: wait until renderSettled — the generated test cannot compare render grids"
        ]
    # "screenChanged" / "settled" — `findObject` does not auto-wait (unlike Playwright/XCUITest), so
    # a bare comment would let the next line run mid-transition. `waitForIdle` blocks until the UI
    # goes idle: the closest faithful condition wait, never a fixed sleep (prime directive #2).
    return [f"device.waitForIdle({timeout}L)"]


def _emit_text_assertion(m: TextMatch, prop: str) -> list[str]:
    """A label / value assertion reading `.text` / `.contentDescription` off the resolved element."""
    by = _by(m.sel.as_selector())
    if by is None:
        return [_unsupported_selector_todo(m.sel.as_selector())]
    actual = f"device.findObject({by}).{prop}"
    if m.equals is not None:
        return [f"assertEquals({_s(m.equals)}, {actual})"]
    if m.contains is not None:
        return [f"assertTrue({actual}.contains({_s(m.contains)}))"]
    return [f"assertTrue({actual}.contains(Regex({_s(m.matches or '')})))"]


def _emit_count(c: CountMatch) -> list[str]:
    by = _by(c.sel.as_selector())
    if by is None:
        return [_unsupported_selector_todo(c.sel.as_selector())]
    size = f"device.findObjects({by}).size"
    if c.equals is not None:
        return [f"assertEquals({c.equals}, {size})"]
    if c.at_least is not None:
        return [f"assertTrue({size} >= {c.at_least})"]
    return [f"assertTrue({size} <= {c.at_most})"]


def _emit_state(sel: base.Selector, prop: str, want: bool) -> list[str]:
    by = _by(sel)
    if by is None:
        return [_unsupported_selector_todo(sel)]
    check = "assertTrue" if want else "assertFalse"
    return [f"{check}(device.findObject({by}).{prop})"]


# One branch per assertion kind: the count tracks the schema's size, not tangled logic, and a split
# would leave no single place a new assertion kind clearly belongs (BE-0386).
def _emit_assertion(a: Assertion) -> list[str]:  # noqa: C901, PLR0911
    if (todo := placeholder_todo(a, "assert")) is not None:
        return [todo]
    if (todo := web_selector_todo(a, _s)) is not None:
        return [todo]
    if a.exists is not None:
        by = _by(a.exists.sel.as_selector())
        if by is None:
            return [_unsupported_selector_todo(a.exists.sel.as_selector())]
        check = "assertFalse" if a.exists.negate else "assertTrue"
        return [f"{check}(device.hasObject({by}))"]
    if a.value is not None:
        return _emit_text_assertion(a.value, "contentDescription")
    if a.label is not None:
        return _emit_text_assertion(a.label, "text")
    if a.enabled is not None:
        return _emit_state(a.enabled.as_selector(), "isEnabled", True)
    if a.disabled is not None:
        return _emit_state(a.disabled.as_selector(), "isEnabled", False)
    if a.selected is not None:
        return _emit_state(a.selected.as_selector(), "isSelected", True)
    if a.count is not None:
        return _emit_count(a.count)
    if a.attribute is not None:
        return [_attribute_todo(a.attribute)]
    if a.clipboard is not None:
        if a.clipboard.equals is not None:
            return [f'assertEquals({_s(a.clipboard.equals)}, clipboard("get"))']
        # `run` checks `matches` with re.search, so an unanchored containsMatchIn is its peer.
        return [
            f'assertTrue(Regex({_s(a.clipboard.matches or "")}).containsMatchIn(clipboard("get")))'
        ]
    if a.request is not None:
        return [f"// TODO: request assertion ({request_label(a.request)}) — {_NO_NETWORK}"]
    if a.request_sequence is not None:
        seq = ", ".join(request_label(m, with_count=False) for m in a.request_sequence)
        return [f"// TODO: requestSequence assertion ({seq}) — {_NO_NETWORK}"]
    if a.response_schema is not None:
        return [
            f"// TODO: responseSchema assertion ({request_label(a.response_schema.request)}) — "
            f"{_NO_NETWORK}"
        ]
    return ["// TODO: unsupported assertion"]


class _UiAutomatorGen:
    """UI Automator target for the shared scenario walk (BE-0083): Kotlin/UiDevice line syntax."""

    def __init__(self, class_name: str, package: str) -> None:
        self._class_name = class_name
        self._idents = IdentAllocator()
        self._package = package

    def file_preamble(self) -> list[str]:
        return _render_preamble(
            {
                "CLASS_NAME": self._class_name,
                "PACKAGE": _s(self._package),
                "DIAGNOSTICS_DIR": _s(_DIAGNOSTICS_DIR),
                "ADDITIONAL_OUTPUT_ARG": _s(_ADDITIONAL_OUTPUT_ARG),
                "LOG_TAG": _s(_LOG_TAG),
                "CLIPBOARD_ACTION": _s(CLIPBOARD_ACTION),
                "CLIPBOARD_RESULT_OK": str(CLIPBOARD_RESULT_OK),
                "ID_PREFIX": _ID_PREFIX,
            }
        )

    def scenario_open(self, name: str) -> str:
        return f"  @Test\n  fun {self._idents.allocate(name)}() {{"

    def cleanup_lines(self, cleanup: list[CleanupRule]) -> CleanupEmission:
        # JUnit4's `@After` is per class, and reading the test's outcome inside it needs a
        # `TestWatcher` rule the generated class does not have. The language construct is per test
        # and needs neither: an Espresso/UI Automator assertion throws, so a `catch` sees the very
        # failure the verdict would have been and `finally` runs the cleanup on both paths.
        if not cleanup:
            return CleanupEmission()
        branching = any(rule.on != "always" for rule in cleanup)
        prologue = (["var bajutsuFailed = false"] if branching else []) + ["try {"]
        epilogue = (
            [
                "} catch (bajutsuError: Throwable) {",
                *indent_lines(["bajutsuFailed = true", "throw bajutsuError"]),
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
        # The mutable extras map the launch-env lines fill and `launch(extras)` consumes; always
        # emitted so a relaunch step can re-launch with the same env even when there is none.
        return [
            "val extras = mutableMapOf<String, String>()",
            *permissions_setup_lines(scenario),
            *interrupts_setup_lines(scenario),
        ]

    def launch_env_line(self, key: str, value: str) -> str:
        return f"extras[{_s(key)}] = {_s(value)}"

    def launch_line(self) -> str:
        return "launch(extras)"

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


def to_uiautomator(
    scenarios: list[Scenario],
    class_name: str,
    package: str,
    app_launch_env: dict[str, str] | None = None,
) -> str:
    """Render scenarios as one instrumented test class with a `@Test` method per scenario."""
    return render_test_file(scenarios, app_launch_env, _UiAutomatorGen(class_name, package))


def class_name_for(stem: str) -> str:
    """Derive the Kotlin test-class name from a file stem (`…UITest`)."""
    return class_name(stem, "UITest")
