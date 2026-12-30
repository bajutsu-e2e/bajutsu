"""Preflight capability check (BE-0082).

Every backend declares what it can do via `Driver.capabilities()`. A scenario can ask for an
action the chosen backend can't perform — e.g. a two-finger pinch on a single-touch backend. Before
this check, the only gate was `gestures.py`'s `_require_multi_touch`, fired mid-run, so a scenario
whose last step needed an unsupported capability ran every earlier step on a device first, then
failed late. `unsupported()` moves that check up front: it is a pure function of (scenario,
capability set), so the runner can fail a scenario *before* any device work, deterministically and
with one aggregated message (prime directive #2: fail fast and clearly).

Several gates below were written for idb, the one backend that lacked `multiTouch` and
`textSelection`. With idb retired (BE-0290), no current backend lacks either, so those gates no
longer reject any scenario in practice; they stay because the check is capability-driven, not
backend-specific, and a future backend may reintroduce the gap.

The map gates only the **true hard requirements** the capability set cleanly decides:

- `pinch` / `rotate` need `multiTouch`.
- `selectOption` needs `selectOption` (BE-0191): a web-only action that sets a native `<select>`;
  iOS / Android backends raise `UnsupportedAction`, so a scenario with this step is rejected before
  any device work on those platforms.
- an `attribute` assertion needs `elementAttribute` (BE-0466): only the web backend reads an HTML
  attribute, so the assertion — in `expect`, a step's `assert`, an `if` or `interrupts` condition,
  or inside a `web:` / `app:` block — is rejected before any device work everywhere else.
- a `visual` assertion with `fullPage: true` needs `fullPageScreenshot` (BE-0536): only the web
  backend captures the whole scrollable page, and only on a browser kind whose full-page capture was
  measured, so it is rejected before any device work everywhere else, followed into `web:` / `app:`
  blocks and `interrupts` the way an `attribute` assertion is.
- a `css` selector in `tap` / `doubleTap` / `longPress` needs `cssSelector` (BE-0525): only the web
  backend resolves CSS against the page, so the scenario is rejected before any device work on
  iOS / Android, and inside a `web:` / `app:` block or an interrupt's steps as well.
- a `tag` selector anywhere a selector sits needs `tagSelector` (BE-0577): only the web backend lists
  every visible element by its HTML tag name, so the scenario is rejected before any device work on
  iOS / Android, `within` chains, `expect`, `setup` / `cleanup`, and interrupts included.
- `setPickerValue` needs `pickerWheel` (BE-0356, BE-0480): only the resident-runner XCUITest
  backend (`adjust(toPickerWheelValue:)`) and the adb backend (the resident server's
  `/setPickerValue`, which steps an `android.widget.NumberPicker` one row at a time) land a wheel on
  a named row deterministically, so a scenario setting a wheel's value is rejected up front on every
  other backend.
- `selectPhotos` needs `selectPhotos` (roadmap item): the system photo picker is an OS control that
  only the resident-runner XCUITest backend (`PHPickerViewController`) and adb (Android's photo
  picker) can address, so a scenario using this step is rejected up front on every other backend.
- `select` / `copy` / `paste` need `textSelection` (BE-0280): select-all + clipboard copy and paste
  on the focused field. A backend with no select-all handle raises `UnsupportedAction` and does not
  advertise the token, so a scenario selecting, copying, or pasting is rejected up front. `delete` / `clear` are not gated:
  `delete` actuates `delete_text` (a run of backspaces), which every backend backs, and `clear` only
  *opportunistically* uses `textSelection` (select-all then one backspace) when a backend advertises
  it, falling back to a counted `delete_text` run when it doesn't — so neither ever needs the token.
- a `press` step needs the token for its own key (BE-0527): `press: Escape` needs
  `pressKey.Escape`, so a backend that sends only some keys fails fast for the rest, each missing
  key named. A `press` inside a `web:` block is rejected by location instead, whatever the backend
  declares: the web-view context driver sends no keys, while the backend running the block does.
- a `visual` assertion needs `screenshot`.
- a device-control step needs the capability token for its own operation (BE-0212 split the coarse
  `deviceControl` of BE-0128 into per-operation tokens): `setLocation` needs
  `deviceControl.setLocation`, the clipboard steps need `deviceControl.clipboard`, `push` needs
  `deviceControl.push`, and so on. A backend that backs only part of the family thus passes
  preflight for what it supports and fails fast for the rest, each unsupported step named
  individually. `relaunch` is not here: it is gated by the
  injected relauncher, not `DeviceControl`.
- a `permissions` entry is not gated here: it is a setting applied before the steps, not a step, so
  the BE-0467 settings check (`settings_support.py`) judges each service against the same BE-0276
  token, and honours a target's `runsOn.ignoredSettings` declaration in one place.
- every run needs `query` + `elements` (the baseline read path).

Deliberately **not** gated (an audit of what each construct actually depends on, BE-0082):

- `conditionWait` — the orchestrator implements every wait by polling `query()` / the network
  collector (`orchestrator/waits.py`), so no backend needs the capability; gating it would reject
  scenarios that run fine.
- `network` — the iOS (XCUITest) and Android backends do not advertise `network` (that token means
  *native* observation, which Playwright has), yet they still capture traffic through the app-side
  collector, so a `request` / `event` / `requestSequence` / `responseSchema` assertion or
  `until: { request }` wait runs on them. Gating on the capability would wrongly reject those.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence, Set
from dataclasses import dataclass
from typing import TYPE_CHECKING

from bajutsu.common.capability.version_floors import Axis, FloorMiss, declared_range_problems
from bajutsu.common.drivers import base
from bajutsu.common.scenario import (
    PRESS_KEYS,
    Assertion,
    Interrupt,
    Scenario,
    Step,
    WaitRequest,
    find_css,
    find_tag,
)

if TYPE_CHECKING:
    from bajutsu.common.capability.worker_capability import WorkerCapability
    from bajutsu.common.config import Effective


# A construct the capability set can gate: the capability it needs, a human label, and a
# function that returns every scenario path where the construct appears. One reason per
# occurrence, so the user sees exactly where the unsupported construct lives.
@dataclass(frozen=True)
class _Requirement:
    capability: str
    label: str
    locations: Callable[[Scenario], list[str]]


def _walk_steps(steps: list[Step], prefix: str = "") -> Iterator[tuple[str, Step]]:
    """Every step with its human-readable path, recursing into `if` / `forEach` / `while` / `parallel`.

    Those blocks run at runtime (only `use` is expanded away before the run), so a construct
    nested inside them must still be seen — otherwise the preflight misses it and the run
    fails late, the very thing it exists to prevent.
    """
    for i, step in enumerate(steps):
        path = f"{prefix}step {i + 1}" if not prefix else f"{prefix}[{i}]"
        yield path, step
        if step.if_ is not None:
            yield from _walk_steps(step.if_.then, f"{path} > if > then")
            yield from _walk_steps(step.if_.else_ or [], f"{path} > if > else")
        if step.for_each is not None:
            yield from _walk_steps(step.for_each.steps, f"{path} > forEach")
        if step.while_ is not None:
            yield from _walk_steps(step.while_.steps, f"{path} > while")
        if step.parallel is not None:
            yield from _walk_steps(step.parallel.steps, f"{path} > parallel")
        # `web.steps` and `app.steps` are deliberately not recursed into. A `web:`/`app:` step
        # itself is still walked and gated (its own `_Requirement` fires wherever it sits), but
        # what happens *inside* the block is not separately visible here — a construct needing a
        # capability neither backend today declares only alongside WEBVIEW/APP_CONTEXT does not
        # currently exist, so this is a real but so-far harmless gap, not fixed here (this item
        # keeps it rather than fixing `web:`'s pre-existing one as a drive-by, which is out of its
        # lane). `navigate` (BE-0464) and `openUrl` (BE-0487) are now such constructs;
        # `_deep_step_locations` follows `web:` / `app:` blocks for them alone.


def _walk_scenario(sc: Scenario) -> Iterator[tuple[str, Step]]:
    """Every step the run will execute, across all three phases (BE-0392).

    The lifecycle phases take the full step grammar, so a construct in one needs the same capability
    gate as one in `steps`. Missed here, an unsupported teardown step passes the preflight, a device
    is leased, the whole scenario is driven, and only then does the step fail — and a failing `cleanup`
    rule on an otherwise-passing run *becomes* that run's failure. Late failure after full device
    work is exactly what this module exists to prevent.
    """
    yield from _walk_steps(sc.setup, "setup ")
    yield from _walk_steps(sc.steps)
    for i, rule in enumerate(sc.cleanup):
        yield from _walk_steps(rule.steps, f"cleanup[{i}] ")


def _assertions_with_path(scenario: Scenario) -> Iterator[tuple[str, Assertion]]:
    """Every assertion with its path across the whole step tree.

    Covers the scenario `expect`, each step's `assert`, and every `if` / `while` condition — in the lifecycle
    phases as well as in `steps`.
    """
    for i, a in enumerate(scenario.expect or []):
        yield f"expect[{i}]", a
    for step_path, step in _walk_scenario(scenario):
        for j, a in enumerate(step.assert_ or []):
            yield f"{step_path} > assert[{j}]", a
        if step.if_ is not None:
            yield f"{step_path} > if > condition", step.if_.condition
        if step.while_ is not None:
            yield f"{step_path} > while > condition", step.while_.condition


# The assertion kinds judged against the observed exchanges rather than the screen.
_NETWORK_KINDS = (
    ("request", "request"),
    ("event", "event"),
    ("request_sequence", "requestSequence"),
    ("response_schema", "responseSchema"),
)


def _network_kinds(path: str, a: Assertion) -> Iterator[str]:
    yield from (
        f"{path} ({label})" for field, label in _NETWORK_KINDS if getattr(a, field) is not None
    )


def network_read_locations(sc: Scenario) -> list[str]:
    """Where *sc* reads the observed network: a network assertion or `wait: { until: { request } }`.

    Not a capability requirement, since no backend token says whether a run collects traffic. With
    collection off the exchange list is empty, so a check such as `count: 0` passes unobserved.
    """
    paths = [p for i, a in enumerate(sc.expect or []) for p in _network_kinds(f"expect[{i}]", a)]
    for i, entry in enumerate(sc.interrupts):
        if isinstance(entry, Interrupt):
            paths.extend(_network_kinds(f"interrupts[{i}] condition", entry.condition))
    for path, step, _ in _scoped_steps(sc):
        if step.wait is not None and isinstance(step.wait.until, WaitRequest):
            paths.append(f"{path} (wait until request)")
        for j, a in enumerate(step.assert_ or []):
            paths.extend(_network_kinds(f"{path} > assert[{j}]", a))
        for block, condition in (
            ("if", step.if_.condition if step.if_ is not None else None),
            ("while", step.while_.condition if step.while_ is not None else None),
        ):
            if condition is not None:
                paths.extend(_network_kinds(f"{path} > {block} > condition", condition))
    return paths


def _multi_touch_locations(sc: Scenario) -> list[str]:
    """The paths where a two-finger gesture (pinch/rotate) appears."""
    return [
        path
        for path, step in _walk_scenario(sc)
        if step.pinch is not None or step.rotate is not None
    ]


def _select_option_locations(sc: Scenario) -> list[str]:
    """The paths where a selectOption step appears."""
    return [path for path, step in _walk_scenario(sc) if step.select_option is not None]


def _deep_step_locations(matches: Callable[[Step], bool]) -> Callable[[Scenario], list[str]]:
    """The paths of every step that `matches`, inside `web:` / `app:` blocks and interrupts too.

    `_walk_steps` skips those blocks on purpose, but a URL step nested there would otherwise reach a
    leased device before failing: no backend that runs a block (the iOS WebView context, the
    cross-app context) can open a `navigate` URL (BE-0464), and an `openUrl` inside an `app:` block
    runs on the backend's own driver, whose token decides it (BE-0487). Recursing for these
    constructs alone closes that gap without moving every other construct's failure from run time to
    preflight.
    """

    def found(pairs: Iterator[tuple[str, Step]]) -> Iterator[str]:
        for path, step in pairs:
            if matches(step):
                yield path
            for name, block in (("web", step.web), ("app", step.app)):
                if block is not None:
                    yield from found(_walk_steps(block.steps, f"{path} > {name}"))

    def locations(sc: Scenario) -> list[str]:
        paths = list(found(_walk_scenario(sc)))
        # `_walk_scenario` stops at setup / steps / cleanup; an interrupt's recovery steps run on the
        # leased device too, so a step there has to be caught before the lease as well.
        for i, entry in enumerate(sc.interrupts):
            if isinstance(entry, Interrupt):
                paths.extend(found(_walk_steps(entry.steps, f"interrupts[{i}] ")))
        return paths

    return locations


_navigate_locations = _deep_step_locations(lambda s: s.navigate is not None)


# BE-0525 / BE-0542: a `css` selector may sit in a point action, an action's target, an assertion, a
# `wait`, or a condition, so the check looks at the whole of each step rather than at a list of
# fields that the next position would outgrow. Deep, because the WebView and cross-app contexts
# resolve no CSS either. A step is judged without its nested step lists, which are visited at their
# own paths.
# The fields that hold a nested step list; `_walk_steps` visits those steps at their own paths.
_NESTED_STEPS = frozenset({"steps", "then", "else_"})


def _step_carries_css(step: Step) -> bool:
    return find_css(step, skip=_NESTED_STEPS) is not None


_step_css_locations = _deep_step_locations(_step_carries_css)


def _css_selector_locations(sc: Scenario) -> list[str]:
    paths = _step_css_locations(sc)
    if find_css(sc.expect) is not None:
        paths.append("expect")
    for i, entry in enumerate(sc.interrupts):
        if isinstance(entry, Interrupt) and find_css(entry.condition) is not None:
            paths.append(f"interrupts[{i}] condition")
    return paths


def _step_carries_tag(step: Step) -> bool:
    return find_tag(step, skip=_NESTED_STEPS) is not None


_step_tag_locations = _deep_step_locations(_step_carries_tag)


def _tag_selector_locations(sc: Scenario) -> list[str]:
    """Where a `tag` selector sits: any step (setup and cleanup included), `expect`, or an interrupt (BE-0577)."""
    paths = _step_tag_locations(sc)
    if find_tag(sc.expect) is not None:
        paths.append("expect")
    for i, entry in enumerate(sc.interrupts):
        if isinstance(entry, Interrupt) and find_tag(entry.condition) is not None:
            paths.append(f"interrupts[{i}] condition")
    return paths


_open_url_locations = _deep_step_locations(lambda s: s.open_url is not None)
# Deep, as `navigate` is: no backend that runs a `web:` / `app:` block can fill a file input (BE-0535).
_choose_files_locations = _deep_step_locations(lambda s: s.choose_files is not None)
# Deep for the reason `navigate` is: no backend that runs a `web:` / `app:` block can resize a page.
_set_viewport_locations = _deep_step_locations(lambda s: s.set_viewport is not None)


# Deep, so a wait inside a block or an interrupt's recovery is refused before the lease too
# (BE-0547): no backend falls back to a weaker signal.
_render_settled_locations = _deep_step_locations(
    lambda s: s.wait is not None and s.wait.until == "renderSettled"
)


def _scoped_steps(sc: Scenario) -> Iterator[tuple[str, Step, bool]]:
    """Every step with its path, and whether it sits inside a `web:` block (BE-0527).

    Wider than `_walk_scenario` for `_deep_step_locations`' reason: a step in a `web:` / `app:`
    block or an interrupt's recovery steps would otherwise pass preflight and fail mid-run. A
    `web:` block's steps run on the web-view context, so its flag carries into everything nested.
    """

    def found(pairs: Iterator[tuple[str, Step]], in_web: bool) -> Iterator[tuple[str, Step, bool]]:
        for path, step in pairs:
            yield path, step, in_web
            if step.web is not None:
                yield from found(_walk_steps(step.web.steps, f"{path} > web"), True)
            if step.app is not None:
                yield from found(_walk_steps(step.app.steps, f"{path} > app"), in_web)

    yield from found(_walk_scenario(sc), False)
    for i, entry in enumerate(sc.interrupts):
        if isinstance(entry, Interrupt):
            yield from found(_walk_steps(entry.steps, f"interrupts[{i}] "), False)


def _press_steps(sc: Scenario) -> Iterator[tuple[str, Step, bool]]:
    """Every `press` step with its path, and whether it sits inside a `web:` block (BE-0527)."""
    return ((path, step, in_web) for path, step, in_web in _scoped_steps(sc) if step.press)


def _press_key_locations(key: str) -> Callable[[Scenario], list[str]]:
    """The paths of every `press` of *key* outside a `web:` block, which `_press_in_web` judges."""
    return lambda sc: [
        path
        for path, step, in_web in _press_steps(sc)
        if not in_web and step.press is not None and step.press.key == key
    ]


def _press_in_web(sc: Scenario) -> list[str]:
    """The reasons for every `press` inside a `web:` block, which no backend can run (BE-0527).

    A location rule rather than a token: every backend that runs a `web:` block will declare key
    tokens for its own native driver, so a token check alone would let the step through to the
    web-view context driver, which sends no keys.
    """
    return [
        f"{path}: press inside a web: block (the web-view context sends no keys; move it out of "
        "the block)"
        for path, _, in_web in _press_steps(sc)
        if in_web
    ]


def _gestures_in_web(sc: Scenario) -> list[str]:
    """The reasons for every gesture inside a `web:` block that the web-view context refuses.

    The context driver raises `UnsupportedAction` for these, so the location rule says so before
    the lease instead of mid-block. The driver's raise stays as the backstop for an interrupt's
    recovery step, which fires inside a block the walk cannot see (#3016).
    """
    return [
        f"{path}: {name} inside a web: block (the web-view context cannot perform it; move it "
        "out of the block)"
        for path, step, in_web in _scoped_steps(sc)
        if in_web
        for name, present in (
            ("doubleTap", step.double_tap),
            ("longPress", step.long_press),
            ("swipe", step.swipe),
        )
        if present is not None
    ]


def _condition_paths(step: Step, path: str, matches: Callable[[Assertion], bool]) -> Iterator[str]:
    """The paths of *step*'s `if` / `while` condition when it `matches`."""
    for kind, block in (("if", step.if_), ("while", step.while_)):
        if block is not None and matches(block.condition):
            yield f"{path} > {kind} > condition"


def _deep_assertion_locations(
    matches: Callable[[Assertion], bool],
) -> Callable[[Scenario], list[str]]:
    """The paths of every assertion that `matches`, inside `web:` / `app:` blocks and interrupts too.

    Wider than `_assertions_with_path`, for the reason `_deep_step_locations` gives: it follows `web:`
    / `app:` blocks, whose backends (the iOS WebView context, the cross-app context) run their
    assertions on a context driver, and `interrupts`, whose conditions and recovery steps poll the
    leased device too.
    """

    def found(pairs: Iterator[tuple[str, Step]]) -> Iterator[str]:
        for path, step in pairs:
            for j, a in enumerate(step.assert_ or []):
                if matches(a):
                    yield f"{path} > assert[{j}]"
            yield from _condition_paths(step, path, matches)
            for name, block in (("web", step.web), ("app", step.app)):
                if block is not None:
                    yield from found(_walk_steps(block.steps, f"{path} > {name}"))

    def locations(sc: Scenario) -> list[str]:
        paths = [f"expect[{i}]" for i, a in enumerate(sc.expect or []) if matches(a)]
        paths.extend(found(_walk_scenario(sc)))
        for i, entry in enumerate(sc.interrupts):
            if not isinstance(entry, Interrupt):
                continue
            if matches(entry.condition):
                paths.append(f"interrupts[{i}] > condition")
            paths.extend(found(_walk_steps(entry.steps, f"interrupts[{i}] ")))
        return paths

    return locations


# BE-0466: neither the iOS WebView context nor the cross-app context reads an HTML attribute.
_attribute_locations = _deep_assertion_locations(lambda a: a.attribute is not None)
# BE-0536: only the web backend captures a whole scrollable page, and no context driver does.
_full_page_locations = _deep_assertion_locations(
    lambda a: a.visual is not None and a.visual.full_page
)


def full_page_locations(sc: Scenario) -> list[str]:
    """The paths of every `visual` assertion with `fullPage: true` in *sc* (BE-0536).

    The same scan the preflight gates `fullPageScreenshot` on, so `run`'s refusal of a multi-engine
    run finds exactly the assertions the preflight would.
    """
    return _full_page_locations(sc)


def _text_selection_locations(sc: Scenario) -> list[str]:
    """The paths where a `select`, `copy`, or `paste` step appears (BE-0280).

    `delete` / `clear` are excluded: they actuate `delete_text`, which every backend backs, so they
    need no capability. Select-all, copy, and paste are the clipboard-shortcut trio a backend backs
    together, so they share the `textSelection` capability.
    """
    return [
        path
        for path, step in _walk_scenario(sc)
        if step.select is not None or step.copy_ is not None or step.paste is not None
    ]


def _visual_locations(sc: Scenario) -> list[str]:
    """The paths where a visual assertion appears."""
    return [path for path, a in _assertions_with_path(sc) if a.visual is not None]


# Each device-control operation, paired with the per-operation capability token it needs (BE-0212)
# and a predicate matching the step that triggers it. Clipboard read/write/clear share one token,
# as do background/foreground and the status-bar override/clear pair — operations that always ship
# together. A backend advertises exactly the tokens it can honor, so preflight gates each step on
# its own operation rather than the family as a whole. `relaunch` is not here: it is gated by the
# injected relauncher, not `DeviceControl`.
_DEVICE_CONTROL_OPS: tuple[tuple[str, str, Callable[[Step], bool]], ...] = (
    (base.Capability.DC_SET_LOCATION, "setLocation", lambda s: s.set_location is not None),
    (
        base.Capability.DC_CLIPBOARD,
        "clipboard step",
        lambda s: s.set_clipboard is not None or s.clear_clipboard is not None,
    ),
    (base.Capability.DC_POSTURE, "setPosture", lambda s: s.set_posture is not None),
    (base.Capability.DC_ORIENTATION, "setOrientation", lambda s: s.set_orientation is not None),
    (base.Capability.DC_PUSH, "push", lambda s: s.push is not None),
    (base.Capability.DC_CLEAR_KEYCHAIN, "clearKeychain", lambda s: s.clear_keychain is not None),
    (base.Capability.DC_BACKGROUND, "background", lambda s: s.background is not None),
    (base.Capability.DC_FOREGROUND, "foreground", lambda s: s.foreground is not None),
    (
        base.Capability.DC_STATUS_BAR,
        "status-bar override / clear",
        lambda s: s.override_status_bar is not None or s.clear_status_bar is not None,
    ),
)


def _step_locations(matches: Callable[[Step], bool]) -> Callable[[Scenario], list[str]]:
    """The paths of every step (recursing into `if` / `forEach`) that `matches`."""
    return lambda sc: [path for path, step in _walk_scenario(sc) if matches(step)]


# Capabilities every run needs regardless of which constructs it uses (the baseline read path).
_BASELINE = (base.Capability.QUERY, base.Capability.ELEMENTS)

_REQUIREMENTS = (
    _Requirement(
        base.Capability.MULTI_TOUCH,
        "pinch / rotate (two-finger gesture)",
        _multi_touch_locations,
    ),
    _Requirement(
        base.Capability.SELECT_OPTION,
        "selectOption (web <select> switch; not supported on iOS / Android)",
        _select_option_locations,
    ),
    _Requirement(
        base.Capability.URL_NAVIGATION,
        "navigate (open a URL; web only, not supported on iOS / Android)",
        _navigate_locations,
    ),
    _Requirement(
        base.Capability.CHOOSE_FILES,
        "chooseFiles (fill a file input; web only, not supported on iOS / Android)",
        _choose_files_locations,
    ),
    _Requirement(
        base.Capability.VIEWPORT_RESIZE,
        "setViewport (resize the page; web only, not with a runsOn.browser.emulate device preset)",
        _set_viewport_locations,
    ),
    _Requirement(
        base.Capability.OPEN_URL,
        "openUrl (hand a URL to the OS; iOS and Android only)",
        _open_url_locations,
    ),
    _Requirement(
        base.Capability.ELEMENT_ATTRIBUTE,
        "attribute (read an HTML attribute; web only, not supported on iOS / Android)",
        _attribute_locations,
    ),
    _Requirement(
        base.Capability.FULL_PAGE_SCREENSHOT,
        "visual with fullPage: true (whole-page capture; web only, on a browser kind whose "
        "full-page capture was measured)",
        _full_page_locations,
    ),
    _Requirement(
        base.Capability.CSS_SELECTOR,
        "css selector (address an element by CSS; web only, not supported on iOS / Android)",
        _css_selector_locations,
    ),
    _Requirement(
        base.Capability.TAG_SELECTOR,
        "tag selector (address an element by its HTML tag name; web only, not supported on iOS / Android)",
        _tag_selector_locations,
    ),
    _Requirement(
        base.Capability.RENDER_GRID,
        "wait until renderSettled (the rendered screen; iOS Simulator and Android only)",
        _render_settled_locations,
    ),
    _Requirement(
        base.Capability.PICKER_WHEEL,
        "setPickerValue (picker-wheel value; iOS XCUITest and Android adb only)",
        _step_locations(lambda s: s.set_picker_value is not None),
    ),
    _Requirement(
        base.Capability.SELECT_PHOTOS,
        "selectPhotos (system photo-picker selection; iOS XCUITest and Android only)",
        _step_locations(lambda s: s.select_photos is not None),
    ),
    _Requirement(
        base.Capability.TEXT_SELECTION,
        "select / copy / paste (select-all + clipboard copy/paste; not supported by this backend)",
        _text_selection_locations,
    ),
    *(
        _Requirement(
            base.press_key_capability(key),
            f"press {key} (key press; not supported by this backend)",
            _press_key_locations(key),
        )
        for key in PRESS_KEYS
    ),
    _Requirement(
        base.Capability.SCREENSHOT,
        "visual assertion",
        _visual_locations,
    ),
    _Requirement(
        base.Capability.HANDLE_SYSTEM_ALERT,
        "handleSystemAlert (iOS system-alert tap; iOS XCUITest only)",
        _step_locations(lambda s: s.handle_system_alert is not None),
    ),
    _Requirement(
        base.Capability.APP_CONTEXT,
        "app (cross-app UI control; iOS XCUITest and Android adb)",
        _step_locations(lambda s: s.app is not None),
    ),
    *(
        _Requirement(token, f"{label} (device control)", _step_locations(matches))
        for token, label, matches in _DEVICE_CONTROL_OPS
    ),
)


def steps_for_target(s: Scenario, target: str) -> Scenario:
    """*s* narrowed to the steps and `expect` entries routed to *target* (BE-0428).

    Only what the capability preflight reads is narrowed — a nested `if` / `forEach` body keeps
    whatever it holds, since a nested step carries its own `target` and the preflight walks into it
    anyway; a top-level step naming another target is what has to go, so one backend is never asked
    to justify a construct it will never be handed.

    `None` too: a scenario declaring exactly one target may omit the name on every step and
    `expect` entry, and those still ran against that target — filtering them out would hand the
    preflight an empty scenario and skip BE-0082 for the whole single-declared-target shape.

    A step or `expect` entry omitting `target` under a declared `primaryTarget` belongs to the
    primary alone (BE-0436), so it reads its resolved target rather than falling into `None` and
    being judged against every declared backend.

    `interrupts` is narrowed to the entries *target*'s runner can poll (BE-0466), since the preflight
    now reads their conditions and recovery steps.
    """
    routed = {target, None}
    # An `interrupts` entry omitting `target` follows the primary in force (BE-0447), so it reaches
    # *target* when *target* is the initial primary or any `setPrimaryTarget` destination; an entry
    # naming another target never does, and a web-only condition there must not fail this one.
    primaries = {s.primary_target or (s.target_names[0] if s.target_names else None)}
    primaries.update(st.set_primary_target.target for st in s.steps if st.set_primary_target)
    return s.model_copy(
        update={
            "setup": [st for st in s.setup if st.resolved_target in routed],
            "steps": [st for st in s.steps if st.resolved_target in routed],
            "cleanup": [
                rule.model_copy(
                    update={"steps": [st for st in rule.steps if st.resolved_target in routed]}
                )
                for rule in s.cleanup
            ],
            # The primary in force after the last step, which a `setPrimaryTarget` may have moved.
            "expect": [a for a in s.expect if (a.target or s.final_primary) in routed],
            "interrupts": [
                e
                for e in s.screens
                if e.target == target or (e.target is None and target in primaries)
            ],
        }
    )


def unsupported(
    scenario: Scenario,
    capabilities: Set[str],
    dropped: Mapping[str, FloorMiss] | None = None,
) -> list[str]:
    """The reasons `scenario` can't run on a backend with `capabilities`.

    One reason per unsupported construct occurrence (with its scenario path), empty when it is
    runnable. Pure: no device, no clock, no network. `capabilities` is any set type (the runner
    passes the driver's frozen `CAPABILITIES` directly).

    Args:
        scenario: The scenario to judge.
        capabilities: The set the run's route advertises, after any narrowing.
        dropped: The capabilities the toolchain narrowing removed (`narrow_by_toolchain`, BE-0583).
            A construct needing one is worded with the floor and the version found, so the reader
            learns which tool to update instead of a token to look up.
    """
    reasons = [f"running needs '{cap}'" for cap in _BASELINE if cap not in capabilities]
    for req in _REQUIREMENTS:
        if req.capability not in capabilities:
            miss = dropped.get(req.capability) if dropped is not None else None
            need = f"'{req.capability}'" if miss is None else miss.reason
            reasons.extend(f"{path}: {req.label} needs {need}" for path in req.locations(scenario))
    # No capability set satisfies a location rule, so it fails on every backend alike.
    reasons.extend(_press_in_web(scenario))
    reasons.extend(_gestures_in_web(scenario))
    return reasons


# The axis a platform's device version lives on, and the `runsOn` condition that declares its range.
DEVICE_AXIS: dict[str, tuple[Axis, str]] = {
    "ios": (Axis.IOS, "os"),
    "android": (Axis.ANDROID_API, "apiLevel"),
}


def declared_version_reasons(scenario: Scenario, eff: Effective) -> list[str]:
    """Why *eff*'s declared `runsOn` version range admits a device *scenario* can't use (BE-0583).

    Judged from config alone, before the pool leases a device. The acquired device is checked
    against the same table once it is known.
    """
    axis, key = DEVICE_AXIS.get(eff.platform, (None, ""))
    declared = eff.conditions.get(key)
    if axis is None or not isinstance(declared, str):
        return []
    from bajutsu.common.config import xcuitest_targets_real_device
    from bajutsu.common.devices.runs import condition_path

    return declared_range_problems(
        requirements(scenario),
        axis,
        declared,
        field=condition_path(eff.platform, key),
        real_device=xcuitest_targets_real_device(eff),
    )


def requirements(scenario: Scenario) -> dict[str, list[str]]:
    """Every capability `scenario` needs, mapped to the constructs that need it (BE-0467).

    The positive form of `unsupported`: the same baseline and requirement table, read as "what a
    backend must advertise" rather than "what this backend lacks", so serve's dispatch routes a job by
    exactly the set the run preflight will judge. A baseline capability maps to "running".
    """
    needs: dict[str, list[str]] = {cap: ["running"] for cap in _BASELINE}
    for req in _REQUIREMENTS:
        if locations := req.locations(scenario):
            needs.setdefault(req.capability, []).extend(
                f"{path}: {req.label}" for path in locations
            )
    return needs


def scroll_step_locations(scenario: Scenario) -> list[str]:
    """The paths of every step that scrolls: `scroll`, and `swipe` in its directional form.

    For a target that cannot scroll, which no capability token names: every backend scrolls, and
    one web browser and device mode pair does not.
    """
    return [
        path
        for path, step, _ in _scoped_steps(scenario)
        if step.scroll is not None or (step.swipe is not None and step.swipe.direction is not None)
    ]


def android_status_bar_problems(scenario: Scenario) -> list[str]:
    """Each `overrideStatusBar` value the Android demo mode cannot pin, with its step path (BE-0478).

    The capability token says the adb backend has the step; this says whether one step's values fit.
    `simctl status_bar` fails a step whose value it cannot show, while `am broadcast` reports success
    and System UI ignores the value, so on Android the check has to run before any device work.
    Pure: no device, no clock, no network.
    """
    from bajutsu.common.backend_cli import adb

    problems: list[str] = []
    for path, step in _walk_scenario(scenario):
        osb = step.override_status_bar
        if osb is None:
            continue
        fields: dict[str, str | int | None] = {
            "time": osb.time,
            "battery_level": osb.battery_level,
            "battery_state": osb.battery_state,
            "cellular_bars": osb.cellular_bars,
            "wifi_bars": osb.wifi_bars,
        }
        set_fields = {k: v for k, v in fields.items() if v is not None}
        problems.extend(
            f"{path}: overrideStatusBar {problem}"
            for problem in adb.status_bar_problems(set_fields)
        )
    return problems


# --- The worker capability check (BE-0450) -------------------------------------------------------
#
# `unsupported()` answers "can this driver perform this step?"; the functions below answer "can this
# worker run this driver at all, and with how many targets?" from the worker's `worker.yaml`, the
# driver's host requirement, and the machine's host. They stay pure — no device, no clock — so the
# check sits on the deterministic path (prime directive 1) and needs no Simulator to test.

WORKER_CAPABILITY_PREFIX = "worker-capability-unsupported:"

_HOST_NAMES = {"darwin": "macOS", "linux": "Linux", "windows": "Windows"}


def actuator_unavailable_reason(
    actuator: str,
    worker: WorkerCapability,
    host: str,
    host_os_for: Callable[[str], frozenset[str] | None] | None = None,
) -> str | None:
    """Why *worker* on *host* cannot run *actuator*'s driver, or None when it can (rules 1 and 2).

    Rule 1, the host requirement, applies only to a driver that runs on this host: on a device cloud
    the driver runs on the provider's host, and on an `appium` grid its platform's driver runs on the
    grid's (BE-0452).

    Args:
        actuator: The actuator (driver) name.
        worker: The worker capability in force.
        host: The machine's host operating system (`backends.current_host_os()`).
        host_os_for: The driver host-requirement lookup; `backends.host_os_for` when None.
    """
    if worker.drives_on_host(actuator):
        if host_os_for is None:
            from bajutsu.common.backends import host_os_for as default_host_os_for

            host_os_for = default_host_os_for
        hosts = host_os_for(actuator)
        if hosts is not None and host not in hosts:
            names = " or ".join(_HOST_NAMES.get(h, h) for h in sorted(hosts))
            return f"{actuator} runs only on {names}; this worker runs on {host}"
    if actuator not in worker.drivers:
        return (
            f"{actuator} is not among this worker's drivers ({', '.join(worker.drivers) or 'none'})"
        )
    return None


def filter_actuators(
    actuators: Sequence[str],
    worker: WorkerCapability,
    host: str,
    host_os_for: Callable[[str], frozenset[str] | None] | None = None,
) -> tuple[list[str], list[str]]:
    """Split *actuators* into the ones *worker* can run and the reasons for the ones it cannot.

    An actuator with no driver yet is kept untouched: the worker file cannot name it, and
    `select_actuator` already reports it as planned rather than available.

    Returns:
        The runnable actuators in their original order, and one reason per dropped actuator.
    """
    from bajutsu.common.backends import IMPLEMENTED

    kept: list[str] = []
    reasons: list[str] = []
    for actuator in actuators:
        reason = (
            actuator_unavailable_reason(actuator, worker, host, host_os_for)
            if actuator in IMPLEMENTED
            else None
        )
        if reason is None:
            kept.append(actuator)
        else:
            reasons.append(reason)
    return kept, reasons


def scenario_target_count(scenario: Scenario) -> int:
    """How many targets — and so devices — *scenario* holds at once, summed over every pool."""
    return len(scenario.target_names) or 1


def worker_capability_unsupported(
    scenario: Scenario,
    backends_for: Callable[[str | None], Sequence[str]],
    worker: WorkerCapability,
    host: str,
    host_os_for: Callable[[str], frozenset[str] | None] | None = None,
) -> list[str]:
    """The reasons *worker* on *host* cannot run *scenario*, empty when it can (BE-0450).

    Rules 1 and 2 run once per target the scenario needs: a target fails when none of its
    requested actuators survives the host and `drivers` filter, so a fallback list such as
    `[ios, web]` still passes on Linux. Rule 3 runs once per scenario against `maxTargetsPerJob`.

    Args:
        scenario: The scenario to judge.
        backends_for: The requested backend list (platform tokens or actuator names) for one of
            the scenario's declared targets, or for the run's single resolved target when called
            with None — the effective target configuration with any `--backend` override applied.
        worker: The worker capability in force.
        host: The machine's host operating system.
        host_os_for: The driver host-requirement lookup; `backends.host_os_for` when None.

    Returns:
        One reason per unmet requirement, each naming the driver or the limit; format them for a
        report with `worker_capability_failure`.
    """
    from bajutsu.common.backends import resolve_actuators

    reasons: list[str] = []
    targets: list[str | None] = [*scenario.target_names] or [None]
    for target in targets:
        kept, dropped = filter_actuators(
            resolve_actuators(list(backends_for(target))), worker, host, host_os_for
        )
        if not kept and dropped:
            where = f"target '{target}': " if target is not None else ""
            reasons.append(where + "; ".join(dropped))
    count = scenario_target_count(scenario)
    if worker.max_targets_per_job is not None and count > worker.max_targets_per_job:
        reasons.append(
            f"the scenario declares {count} targets; this worker allows at most "
            f"{worker.max_targets_per_job} per job (maxTargetsPerJob)"
        )
    return reasons


def worker_capability_failure(reasons: Sequence[str]) -> str:
    """The one-line preflight failure for *reasons*, under the fixed prefix tests and readers key on."""
    return f"{WORKER_CAPABILITY_PREFIX} {'; '.join(reasons)}"
