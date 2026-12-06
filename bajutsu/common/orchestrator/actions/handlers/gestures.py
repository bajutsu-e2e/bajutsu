"""Gesture and text-entry handlers: tap, double-tap, long-press, type, swipe, pinch, rotate."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path, PurePosixPath

from bajutsu.common.drivers import base
from bajutsu.common.drivers.elements import screen_size
from bajutsu.common.orchestrator.actions._registry import _handler
from bajutsu.common.orchestrator.actions.handlers._gesture_math import _scroll_gesture
from bajutsu.common.orchestrator.actions.handlers.scroll import scroll_until_tappable
from bajutsu.common.orchestrator.css_target import resolve_element
from bajutsu.common.orchestrator.types import RealClock
from bajutsu.common.orchestrator.waits import wait_for_system_alert
from bajutsu.common.run_meta.object_store import content_type_for
from bajutsu.common.scenario import Step, SystemAlertRole

# The recovery scroll's step bound: small, well under `scroll`'s own default of 15, for the first
# direction tried below. A later direction gets a multiple of this bound, since it must first undo
# the offset its predecessors left behind before it can make any net progress of its own. This is a
# safety net for the common case (a transient overlay, a sticky header/footer settling out of the
# way) — not a search. An author who already knows a target needs scrolling in a specific direction,
# through a specific container, still writes the explicit `scroll` action; this net only insures
# against the obstruction the author did not expect.
_TAP_RECOVERY_MAX_SCROLLS = 3

# Tried in this order: `down` first, since a bottom-anchored obstruction (a toast, a snackbar, a
# sticky footer) is the more common case, then `up` as a fallback for a top-anchored one (a sticky
# header) that `down` alone cannot clear — `down`'s content motion moves the target *toward* the top
# of the screen, so it drives a target stuck under a header further underneath it, never out.
_TAP_RECOVERY_DIRECTIONS = ("down", "up")


def _tap_with_recovery(
    actuate: Callable[[], None], driver: base.Driver, sel: base.Selector
) -> None:
    """Call `actuate()`; on `ElementNotTappable`, try a bounded scroll in each direction, then retry once.

    `scroll_until_tappable` (not `scroll_to_target`) is the reason this recovery does anything at
    all: an occluded target's frame center is already inside the viewport — that is exactly why it
    is occluded rather than off-screen — so a stop condition of mere on-screen presence would return
    immediately without a single scroll step.

    A single fixed direction cannot clear every obstruction: `down` (content moving toward the top
    of the screen) clears a bottom-anchored cover but drives a target under a top-anchored one
    further underneath it. `_TAP_RECOVERY_DIRECTIONS` tries `down`, then — only once `down` is
    exhausted without success — `up`. `up` starts from the offset `down`'s own steps left behind, so
    it needs to retrace that ground before it can make any net progress of its own; each direction's
    bound is therefore `_TAP_RECOVERY_MAX_SCROLLS * (i + 1)` rather than a flat, independent bound.
    The first direction to make `sel` tappable wins and the actuation is retried immediately. This is
    still a bounded safety net, not a search in an author-chosen direction: an author who already
    knows a target needs scrolling through a specific container still writes the explicit `scroll`
    action.

    Any failure along the recovery path — both directions' scroll bounds exhausted while still not
    tappable, or the retried `actuate()` finding the target still not tappable — surfaces as a single
    `ElementNotTappable`. The first attempt's own exception (which names what covered the target,
    via `base.raise_if_covered`) is interpolated into that message rather than dropped, so the
    fact a CI log needs to avoid reproducing the screen by hand survives; the last direction's scroll
    failure that triggered the recovery is chained (`raise … from`) alongside it. It never falls back
    to the misleading `ElementNotFound` a scroll timeout would otherwise raise (BE-0349).
    """
    if "css" in sel:
        # The recovery re-resolves through the element snapshot, which cannot evaluate `css`; the
        # driver's own bounded poll for one uncovered visible match stands in for it (BE-0525).
        actuate()
        return
    try:
        actuate()
    except base.ElementNotTappable as obstruction_exc:
        obstruction = obstruction_exc
    else:
        return
    exhausted: Exception | None = None
    for i, direction in enumerate(_TAP_RECOVERY_DIRECTIONS):
        # A later direction starts from the offset its predecessors left behind, so it has to undo
        # those steps before it makes any net progress of its own — hence the widened bound.
        try:
            scroll_until_tappable(driver, sel, direction, None, _TAP_RECOVERY_MAX_SCROLLS * (i + 1))
        except base.AppNotInFront:
            raise  # another app took the screen: no other direction can recover that (BE-0447)
        except base.ElementNotFound as exc:
            exhausted = exc
            continue
        try:
            actuate()
        except base.ElementNotTappable as exc:
            # The retry raced: the cover re-settled between the stop check and the actuation.
            # Keep the newer, more accurate obstruction and let the next direction try.
            obstruction = exc
            exhausted = base.ElementNotTappable(
                f"scroll: {sel!r} became tappable but was covered again on the retry"
            )
            continue
        return
    assert exhausted is not None
    raise base.ElementNotTappable(
        f"still not tappable after a bounded scroll attempt: {obstruction}"
    ) from exhausted


def _point_action(
    css: Callable[[float | None], None],
    plain: Callable[[], None],
    driver: base.Driver,
    sel: base.Selector,
    timeout: float | None,
) -> None:
    """Run a tap / doubleTap / longPress, with the scroll recovery only for a snapshot selector.

    The recovery re-resolves its target through the element snapshot, which cannot evaluate `css`
    (BE-0525). A `css` target instead waits inside the driver, bounded by the step's `timeout`,
    until exactly one visible match is uncovered, so it goes straight to the actuation. The schema
    allows `timeout` only beside `css`, so `plain` actuates a snapshot selector without the keyword.
    """
    if "css" in sel:
        css(timeout)
    else:
        _tap_with_recovery(plain, driver, sel)


def _require_multi_touch(driver: base.Driver, action: str) -> None:
    """Fail clearly before a two-finger gesture if the actuator can't do multi-touch
    (e.g. a single-touch backend), rather than emitting a single-touch approximation that silently passes."""
    if base.Capability.MULTI_TOUCH not in driver.capabilities():
        raise base.UnsupportedAction(
            f"{action} requires a multi-touch capable backend; this backend supports single touch only"
        )


@_handler("tap")
def _do_tap(driver: base.Driver, step: Step, _r: object, _c: object, _b: object) -> None:
    assert step.tap is not None
    sel = step.tap.as_selector()
    _point_action(
        lambda t: driver.tap(sel, timeout=t),
        lambda: driver.tap(sel),
        driver,
        sel,
        step.tap.timeout,
    )


@_handler("tap_point")
def _do_tap_point(driver: base.Driver, step: Step, _r: object, _c: object, _b: object) -> None:
    assert step.tap_point is not None
    # Scale the normalized [0,1] point by the one screen-size definition every coordinate tap shares
    # — the alert guard's and the crawl's replay included.
    w, h = screen_size(driver)
    driver.tap_point((step.tap_point.x * w, step.tap_point.y * h))


@_handler("double_tap")
def _do_double_tap(driver: base.Driver, step: Step, _r: object, _c: object, _b: object) -> None:
    assert step.double_tap is not None
    sel = step.double_tap.as_selector()
    _point_action(
        lambda t: driver.double_tap(sel, timeout=t),
        lambda: driver.double_tap(sel),
        driver,
        sel,
        step.double_tap.timeout,
    )


@_handler("long_press")
def _do_long_press(driver: base.Driver, step: Step, _r: object, _c: object, _b: object) -> None:
    assert step.long_press is not None
    sel = step.long_press.sel.as_selector()
    duration = step.long_press.duration
    timeout = step.long_press.sel.timeout
    _point_action(
        lambda t: driver.long_press(sel, duration, timeout=t),
        lambda: driver.long_press(sel, duration),
        driver,
        sel,
        timeout,
    )


@_handler("type")
def _do_type(driver: base.Driver, step: Step, _r: object, _c: object, _b: object) -> None:
    assert step.type is not None
    if step.type.into is not None:
        sel = step.type.into.as_selector()
        _tap_with_recovery(lambda: driver.tap(sel), driver, sel)
    driver.type_text(step.type.text)


@_handler("press")
def _do_press(driver: base.Driver, step: Step, _r: object, _c: object, _b: object) -> None:
    assert step.press is not None
    # Focus `into` first, as `type` does; the key's effect is left to a later assertion (BE-0527).
    if step.press.into is not None:
        sel = step.press.into.as_selector()
        _tap_with_recovery(lambda: driver.tap(sel), driver, sel)
    driver.press_key(step.press.key, step.press.count)


@_handler("select_option")
def _do_select_option(driver: base.Driver, step: Step, _r: object, _c: object, _b: object) -> None:
    assert step.select_option is not None
    driver.select_option(step.select_option.sel.as_selector(), step.select_option.option)


def _upload_file(ref: str, path: Path | None) -> base.UploadFile:
    """One fixture as the page sees it: the authored ref's base name, its extension's type, its bytes.

    Raises:
        SelectorError: The step never passed through the loader's resolver, or the read failed. The
            message names the authored ref, never the resolved path (BE-0535).
    """
    if path is None:
        raise base.SelectorError(
            f"chooseFiles: fixture {ref!r} was not resolved when the scenario loaded, so no file "
            "is read"
        )
    try:
        data = path.read_bytes()
    except OSError as e:
        # The OS error quotes the path, so only its kind is kept.
        raise base.SelectorError(
            f"chooseFiles: cannot read fixture {ref!r} ({type(e).__name__})"
        ) from None
    name = PurePosixPath(ref).name
    return base.UploadFile(name=name, mime_type=content_type_for(name), data=data)


@_handler("choose_files")
def _do_choose_files(driver: base.Driver, step: Step, _r: object, _c: object, _b: object) -> None:
    assert step.choose_files is not None
    choose = step.choose_files
    resolved = choose.resolved_files
    files = [
        _upload_file(ref, resolved[i] if i < len(resolved) else None)
        for i, ref in enumerate(choose.files)
    ]
    # No capability guard here: preflight rejects a CHOOSE_FILES-less backend before any device work,
    # and the driver's own UnsupportedAction is the mid-run backstop (mirrors select_option).
    driver.choose_files(choose.into.as_selector(), files)


@_handler("set_picker_value")
def _do_set_picker_value(
    driver: base.Driver, step: Step, _r: object, _c: object, _b: object
) -> None:
    assert step.set_picker_value is not None
    # No capability guard here: preflight rejects a PICKER_WHEEL-less backend before any device work,
    # and the driver's own UnsupportedAction is the mid-run backstop (mirrors select_option).
    driver.set_picker_value(step.set_picker_value.sel.as_selector(), step.set_picker_value.value)


@_handler("select_photos")
def _do_select_photos(driver: base.Driver, step: Step, _r: object, _c: object, _b: object) -> None:
    assert step.select_photos is not None
    # No capability guard here: preflight rejects a SELECT_PHOTOS-less backend — including an Apple
    # Silicon Simulator, which `capabilities_for_run` narrows the token away from — before any device
    # work, and the driver's own UnsupportedAction is the mid-run backstop (mirrors select_option /
    # set_picker_value).
    driver.select_photos(step.select_photos.indices, timeout=step.select_photos.timeout)


@_handler("clear")
def _do_clear(driver: base.Driver, step: Step, _r: object, _c: object, _b: object) -> None:
    assert step.clear is not None
    sel = step.clear.into.as_selector()
    # The `value` read only decides whether there's anything to clear (BE-0265) — nothing to delete
    # on an empty field.
    current = resolve_element(driver, sel, driver.query())["value"] or ""
    selects = bool(current) and base.Capability.TEXT_SELECTION in driver.capabilities()
    if not selects:
        # The counted backspace run below acts on whichever field has focus, so focus this one.
        _tap_with_recovery(lambda: driver.tap(sel), driver, sel)
    if not current:
        return
    if selects:
        # Select the field's whole content, then backspace once: a backspace with an active
        # selection removes the selection, so this is correct regardless of where the focusing tap
        # actually lands the caret — unlike backspacing `len(current)` times, which assumed the tap
        # moves the caret to the end (a caret placed mid-string could leave a remainder undeleted).
        # `select_all` focuses the field itself: on iOS a separate focusing tap would already raise
        # the edit menu it drives (BE-0493).
        _tap_with_recovery(lambda: driver.select_all(sel), driver, sel)
        driver.delete_text(1)
        # The select-all's effect is unverifiable from here and a chord the platform maps elsewhere
        # would leave the field all but untouched, so confirm and finish with the counted run rather
        # than reporting a success that deleted one character.
        remaining = resolve_element(driver, sel, driver.query())["value"] or ""
        if remaining:
            driver.delete_text(len(remaining))
    else:
        # No select-all handle: fall back to the length-counted backspace run.
        driver.delete_text(len(current))


@_handler("delete")
def _do_delete(driver: base.Driver, step: Step, _r: object, _c: object, _b: object) -> None:
    assert step.delete is not None
    sel = step.delete.into.as_selector()
    _tap_with_recovery(lambda: driver.tap(sel), driver, sel)
    driver.delete_text(step.delete.count)


@_handler("select")
def _do_select(driver: base.Driver, step: Step, _r: object, _c: object, _b: object) -> None:
    assert step.select is not None
    # `mode` is always "all" for now (BE-0265). The driver focuses the field itself, like `paste`: on
    # iOS a separate focusing tap would raise the edit menu before the driver counts its labels
    # (BE-0493).
    sel = step.select.into.as_selector()
    _tap_with_recovery(lambda: driver.select_all(sel), driver, sel)


@_handler("paste")
def _do_paste(driver: base.Driver, step: Step, _r: object, _c: object, _b: object) -> None:
    assert step.paste is not None
    # The driver focuses the field itself: iOS must read the screen before that tap to tell the edit
    # menu it raises from app content. A focusing tap that is not tappable fails before anything is
    # pasted, so the recovery's retry of the whole paste is safe. A `value` assertion checks the outcome.
    sel = step.paste.into.as_selector()
    _tap_with_recovery(lambda: driver.paste(sel), driver, sel)


def _directional_endpoints(
    driver: base.Driver, sel: base.Selector, direction: str, amount: float | None
) -> tuple[base.Point, base.Point]:
    """Resolve `sel` and compute the `(from, to)` a directional gesture on it travels.

    Shared by `swipe` (which scrolls the result) and `drag` (which pointer-drags it) — the endpoint
    math is identical; only what the driver does with them differs.

    The read is the driver's actuation-grade one where it offers a distinct one
    (`SettledReadProvider`), because this is the only selector-addressed actuation whose target is
    resolved above the driver: `tap` and the rest hand the driver a selector, so the driver settles
    the tree itself, while this hands it two coordinates it can no longer trace back to an element.
    On Android a bare read taken shortly after a gesture still describes the pre-gesture screen, so
    two consecutive directional swipes would anchor the second one on the first one's starting
    frames. A backend that does not implement the protocol keeps its single `query()` unchanged.
    """
    elements = (
        driver.settled_query() if isinstance(driver, base.SettledReadProvider) else driver.query()
    )
    el = resolve_element(driver, sel, elements)
    return _scroll_gesture(
        base.frame_center(el["frame"]), direction, amount, screen_size(driver, elements)
    )


@_handler("swipe")
def _do_swipe(driver: base.Driver, step: Step, _r: object, _c: object, _b: object) -> None:
    assert step.swipe is not None
    sw = step.swipe
    if sw.from_ is not None and sw.to is not None:
        # Coordinate form: a literal pointer drag (canvas / map pan / drag handle), realized as-is.
        driver.swipe(sw.from_, sw.to)
    elif sw.on is not None and sw.direction is not None:
        # Directional form means "scroll": route to `driver.scroll`, so the web backend can realize
        # it as a real scroll (wheel / touch) rather than a page-inert mouse drag (BE-0227). To drag
        # a grabbed element (a resize handle) in a direction instead, use the `drag` action.
        frm, to = _directional_endpoints(driver, sw.on.as_selector(), sw.direction, sw.amount)
        driver.scroll(frm, to)


@_handler("drag")
def _do_drag(driver: base.Driver, step: Step, _r: object, _c: object, _b: object) -> None:
    assert step.drag is not None
    d = step.drag
    # A real pointer drag of the element in a direction (BE-0227): same endpoints as a directional
    # swipe, but `driver.swipe` (an actual drag) — so on web the grabbed element moves, where a
    # directional swipe would only wheel-scroll the page.
    frm, to = _directional_endpoints(driver, d.on.as_selector(), d.direction, d.amount)
    driver.swipe(frm, to)


@_handler("pinch")
def _do_pinch(driver: base.Driver, step: Step, _r: object, _c: object, _b: object) -> None:
    assert step.pinch is not None
    _require_multi_touch(driver, "pinch")
    driver.pinch(step.pinch.sel.as_selector(), step.pinch.scale)


@_handler("rotate")
def _do_rotate(driver: base.Driver, step: Step, _r: object, _c: object, _b: object) -> None:
    assert step.rotate is not None
    _require_multi_touch(driver, "rotate")
    driver.rotate(step.rotate.sel.as_selector(), step.rotate.radians)


def handle_system_alert_selector(step: Step) -> base.Selector | SystemAlertRole:
    """The button a `handleSystemAlert` step names, for whoever runs its wait.

    A selector where the step carries one, or where the run's locale resolved `prompt`/`choice`
    through the label table (BE-0320). Otherwise the prompt's position rule (BE-0445), which names
    the button on the live alert without knowing the language it is drawn in — the case of a locale
    the table does not cover, and of a caller that supplies no locale at all (`record`'s replay).

    Raises:
        base.UnsupportedAction: the step carries the `prompt`/`choice` form for a prompt with no
            position rule, and no locale resolved it — the label it needs is unknowable from the
            step alone, so fail loudly rather than skip a tap.
    """
    hsa = step.handle_system_alert
    assert hsa is not None
    if hsa.sel is not None:
        return hsa.sel.as_selector()
    role = hsa.role()
    if role is None:
        raise base.UnsupportedAction(
            "handleSystemAlert prompt/choice needs the run's locale to resolve its button label; "
            "this caller does not supply one — name the button with sel.label instead (BE-0320)"
        )
    return role


@_handler("handle_system_alert")
def _do_handle_system_alert(
    driver: base.Driver, step: Step, _r: object, _c: object, _b: object
) -> None:
    # Tap an iOS SpringBoard permission prompt deterministically (BE-0316). Preflight has already
    # rejected the step on any backend without HANDLE_SYSTEM_ALERT; the driver raises UnsupportedAction
    # as the mid-run backstop, so no extra capability guard is needed here (mirrors select_option).
    #
    # This is the registry's entry point, which `record`'s replay dispatches through. The run loop
    # does not come here: it runs the same wait from `_run_step_body` so the step can be given the
    # scenario's reactive guard (BE-0406), which the handler signature carries no room for. The wait
    # itself is the one below either way, so both paths keep the same condition-wait semantics.
    assert step.handle_system_alert is not None
    ok, reason = wait_for_system_alert(
        driver,
        handle_system_alert_selector(step),
        step.handle_system_alert.timeout,
        RealClock(),
    )
    if not ok:
        raise base.ElementNotFound(reason)
