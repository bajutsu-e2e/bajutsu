"""The driver wrapper that resolves selectors against a WebView's DOM, not the native tree."""

from __future__ import annotations

from collections.abc import Mapping
from typing import ClassVar

from bajutsu.common.drivers.actuation import Actuation, ActuationLog, Drained
from bajutsu.common.drivers.base import (
    Capability,
    Element,
    ElementNotFound,
    Point,
    Selector,
    UnsupportedOperations,
    find_all,
    resolve_unique,
)

from .dom_source import DomSource

# A WebView reports its DOM rects in CSS pixels, in the WebView's own coordinate space rather than the
# device screen's — so a recorded point is read against the WebView, not against a device screenshot.
_UNIT = "cssPixel"


class WebContextDriver(UnsupportedOperations):
    """Driver wrapper that resolves selectors against a WebView's DOM instead of the native tree.

    Created by the run loop when entering a ``web`` block; delegates query/tap to the bridge and
    rejects actions the first slice does not support (swipe, type, pinch, rotate).
    """

    # `system_alert_labels` keeps the empty default:
    # A WebView DOM context sees no SpringBoard alert layer; the reactive native path never runs.
    # `notification_banner_frame` keeps the empty default:
    # A WebView DOM context sees no SpringBoard banner layer either; nothing to report here.
    # `dismiss_blocking_tip` keeps the empty default:
    # A TipKit tip is native UIKit, outside the DOM this context sees; nothing to dismiss here.
    UNSUPPORTED: ClassVar[Mapping[str, str]] = {
        # The bridge has no double-click primitive; a single tap here would be recorded as a double
        # tap and miss `dblclick` handlers, so refuse like the other unsupported gestures.
        "double_tap": "double_tap is not supported in web context (first slice)",
        "long_press": "long_press is not supported in web context (first slice)",
        "swipe": "swipe is not supported in web context (first slice)",
        "scroll": "scroll is not supported in web context (first slice)",
        "back": "back is not supported in web context (first slice)",
        "goto": "navigate is not supported in web context (first slice)",
        # An embedded WebView takes the size of the native view around it, which no step resizes.
        "set_viewport": "setViewport is not supported in web context",
        # The scenario model already refuses an `openUrl` inside `web:`; this reaches only an
        # interrupt's recovery step that fired mid-block (BE-0487).
        "open_url": "openUrl is not supported in web context",
        "pinch": "pinch is not supported in web context (first slice)",
        "rotate": "rotate is not supported in web context (first slice)",
        "delete_text": "delete/clear is not supported in web context (first slice)",
        "select_all": "select is not supported in web context (first slice)",
        "copy_selection": "copy is not supported in web context (first slice)",
        "paste": "paste is not supported in web context (first slice)",
        # Preflight already refuses a `press` inside `web:`; this reaches only an interrupt's
        # recovery step that fired mid-block (BE-0527).
        "press_key": "press is not supported in web context",
        "select_option": "selectOption is not supported in web context (first slice)",
        "choose_files": "chooseFiles is not supported in web context",
        # The BajutsuKit bridge carries no attribute read yet; BE-0466 leaves it to a later slice.
        "read_attributes": "attribute is not supported in web context (first slice)",
        "query_css": "css is not supported in web context (BE-0542)",
        "set_picker_value": "setPickerValue drives a native iOS / Android wheel; a DOM has no picker wheel",
        "select_photos": "selectPhotos drives the native system photo picker; a DOM has no photo picker",
        # BE-0316 taps an iOS SpringBoard prompt; a WebView DOM context has no OS-level alert, and
        # only the resident-runner XCUITest backend declares the capability, so this never runs.
        "handle_system_alert": "handleSystemAlert is iOS-only; not supported in web context",
        # app: rests on the native backend's own app switching; a WebView's DOM context has no
        # bundle-id concept to switch to, and only the native (XCUITest / adb) backends declare
        # APP_CONTEXT, so this never runs.
        "enter_app": "app is not supported in web context",
        "leave_app": "app is not supported in web context",
        "screenshot": "screenshot is not supported in web context (first slice)",
    }

    name = "webview"

    def __init__(self, bridge: DomSource, webview_id: str) -> None:
        self._bridge = bridge
        self._webview_id = webview_id
        # What this driver actually actuated, drained per step by the run loop. The bridge takes a
        # point, so this driver chooses its own coordinates — in the WebView's own space, not the
        # device screen's.
        self._actuations = ActuationLog()

    def drain_actuations(self) -> Drained:
        """The concrete actuations performed since the last drain (`ActuationReporter`)."""
        return self._actuations.drain()

    def query(self) -> list[Element]:
        return self._bridge.query_dom(self._webview_id)

    def _center(self, sel: Selector) -> Point:
        el = resolve_unique(self.query(), sel)
        x, y, w, h = el["frame"]
        return (x + w / 2, y + h / 2)

    def _log_coordinate(self, gesture: str, point: Point, el: Element) -> None:
        """Record a gesture at a point this driver computed and handed the bridge."""
        self._actuations.record(
            Actuation(
                gesture=gesture,
                via="coordinate",
                unit=_UNIT,
                points=(point,),
                frame=el["frame"],
                target=el["identifier"],
            )
        )

    def is_tappable(self, sel: Selector) -> bool:
        # The bridge protocol (`DomSource`) exposes no point-based hit-test, unlike the native web
        # backend's `document.elementFromPoint` — a WebView-internal occlusion check is out of scope
        # for this first slice, matching its other not-yet-supported gestures. Resolved-but-uncheckable
        # counts as tappable, keeping today's behavior (no check) rather than silently disabling this
        # driver's tap; unresolved still counts as not tappable, like every other backend.
        try:
            resolve_unique(self.query(), sel)
        except ElementNotFound:
            return False
        return True

    def tap(
        self,
        sel: Selector,
        *,
        timeout: float | None = None,  # noqa: ARG002  # css only; preflight keeps it off here (BE-0525)
    ) -> None:
        el = resolve_unique(self.query(), sel)
        eid = el.get("identifier")
        if eid:
            # Recorded as its own actuation: it moves the page's content, which the evidence has to
            # show even though the point below is resolved after the scroll lands. The bridge
            # scrolls by element, not by coordinate, so there is no point to state.
            self._actuations.record(
                Actuation(gesture="scroll", via="bridge", unit=_UNIT, target=eid)
            )
            self._bridge.scroll_to(self._webview_id, eid)
            # Frames are viewport-relative, so the scroll just made `el["frame"]` stale: re-resolve
            # to tap where the element is now, not where it was.
            el = resolve_unique(self.query(), sel)
            if el.get("identifier") != eid:
                # An `index` selector can bind another node once the scroll changes the candidate
                # set; tapping it would actuate on an element nothing scrolled into view.
                raise ElementNotFound(
                    f"web: {sel} resolved to {el.get('identifier')!r} after scrolling {eid!r} into"
                    " view; the page changed under the scroll"
                )
        x, y, w, h = el["frame"]
        point = (x + w / 2, y + h / 2)
        self._log_coordinate("tap", point, el)
        self._bridge.tap_element(self._webview_id, point)

    def tap_point(self, p: Point) -> None:
        self._actuations.record(Actuation(gesture="tap", via="coordinate", unit=_UNIT, points=(p,)))
        self._bridge.tap_element(self._webview_id, p)

    def type_text(self, text: str) -> None:
        # `text` is deliberately absent from the record — not even its length (see `actuation.py`).
        self._actuations.record(Actuation(gesture="typeText", via="focused", unit=_UNIT))
        self._bridge.type_text(self._webview_id, text)

    def wait_for(self, sel: Selector) -> bool:
        """Single-shot: whether `sel` matches the WebView's current DOM (BE-0118).

        The deadline poll lives in the shared `base.wait_until`, so the timeout is honoured
        identically on every backend.
        """
        return bool(find_all(self.query(), sel))

    def capabilities(self) -> set[str]:
        return {Capability.QUERY, Capability.WEBVIEW}
