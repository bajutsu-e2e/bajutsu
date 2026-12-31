"""The interface every backend sits behind — the seam a platform is a backend through."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from ._shared import Frame, Point
from .element import Element
from .selector import Selector
from .selector_error import SelectorError
from .upload_file import UploadFile


@runtime_checkable
class Driver(Protocol):
    """Common interface for every backend.

    Actions (tap/type/swipe/wait/query) are performed by the actuator only. On a
    backend without semantic tap (a coordinate-only backend), the abstraction resolves the frame
    center via query() / resolve_unique() and taps by coordinates.
    """

    # Backend identifier (e.g. "xcuitest", "fake"). Recorded in the run
    # manifest and shown in the report so a run says which actuator drove it.
    name: str

    def query(self) -> list[Element]: ...
    # `timeout` bounds the wait for a `css` target (BE-0525), which only a backend advertising
    # `cssSelector` resolves; every other backend accepts the keyword and ignores it, since preflight
    # never lets a `css` selector reach it. A snapshot selector ignores it on every backend.
    def tap(self, sel: Selector, *, timeout: float | None = None) -> None: ...
    # Whether `sel` resolves to exactly one element that is actually reachable at its own point —
    # not covered by another on-screen element, or refused by the platform's own hit-test — realized
    # the idiomatic way per backend (iOS: native `isHittable`; web: a `document.elementFromPoint`
    # hit-test; adb: a document-order geometric check, `topmost_at_point` below). A pure query: it
    # never actuates and never scrolls, so `tap` can call it once to guard the actuation and the
    # scroll-recovery loop (`scroll_until_tappable`) can call it again, repeatedly, with no side
    # effects. `resolve_unique`'s own selector-ambiguity contract is unchanged by this — an ambiguous
    # `sel` still raises `AmbiguousSelector` immediately rather than being folded into `False`.
    def is_tappable(self, sel: Selector) -> bool: ...
    def tap_point(self, p: Point) -> None: ...  # raw coordinate tap (system alerts, etc.)
    def double_tap(self, sel: Selector, *, timeout: float | None = None) -> None: ...
    def long_press(
        self, sel: Selector, duration: float, *, timeout: float | None = None
    ) -> None: ...
    def swipe(self, frm: Point, to: Point) -> None: ...
    # A directional scroll gesture — reveal off-screen content by travelling `frm`→`to` (BE-0227).
    # Distinct from `swipe`, which is a raw pointer drag for its own sake (a canvas / map pan / drag
    # handle). Most backends realize a scroll with a real drag, so they delegate `scroll` to `swipe`;
    # the web backend cannot (a mouse drag does not scroll a page), so it dispatches a wheel event
    # (desktop) or a touch drag (touch context) instead. The `swipe` handler routes the directional
    # form here and the coordinate form to `swipe`, so the coordinate form stays a literal drag.
    #
    # The step is non-inertial (BE-0326): content travels with the gesture and stops where it ends,
    # leaving no momentum carry. A fling's post-lift travel depends on scroll physics and frame
    # rate, which makes a target land above the fold on a fast device and below it on a slow one —
    # the non-determinism the `scroll` action removes by re-querying after each bounded step. Web is
    # already non-inertial; adb pans with a long-duration `input swipe`; XCUITest drags at a speed
    # its length can stop from. The `scroll` action's bounded re-query loop relies on this contract,
    # pinned by the driver conformance suite (BE-0114).
    def scroll(self, frm: Point, to: Point) -> None: ...
    # Navigate back one level, each backend using its platform-correct primitive (BE-0210):
    # Android's system back key, iOS's on-screen OS back button, the browser's history.
    def back(self) -> None: ...
    # Load `url` in the current page (BE-0464). `url` is a reference the backend resolves against its
    # own base (the target's `baseUrl`), so an absolute URL passes through unchanged. The caller has
    # already applied the scheme rule (`navigate_url_problem`), as the `navigate` handler does. Only
    # a backend advertising URL_NAVIGATION supports it; the rest raise UnsupportedAction. Named
    # `goto` because `BackendLifecycle.navigate()` already means "open baseUrl".
    def goto(self, url: str) -> None: ...
    # Hand the absolute `url` to the operating system for the app the driver addresses right now —
    # the app under test, or the innermost `enter_app` — and return once that app holds the
    # foreground (BE-0487). The caller has already applied `open_url_problem`. A URL the OS rejects
    # raises SelectorError (a test outcome); a lost device stays the backend's own fault. Only a
    # backend advertising OPEN_URL supports it; the rest raise UnsupportedAction.
    def open_url(self, url: str) -> None: ...
    # Resize the page to `width` x `height` CSS pixels, then return once the page reports that size,
    # waiting at most `timeout` seconds (BE-0528). A page that never reports it raises SelectorError
    # naming both sizes. Only a backend advertising VIEWPORT_RESIZE supports it; the rest raise
    # UnsupportedAction.
    def set_viewport(self, width: int, height: int, timeout: float) -> None: ...
    # Two-finger gestures. scale > 1 zooms in, < 1 zooms out; radians > 0 rotates
    # clockwise. Only backends advertising MULTI_TOUCH support these.
    def pinch(self, sel: Selector, scale: float) -> None: ...
    def rotate(self, sel: Selector, radians: float) -> None: ...
    def type_text(self, text: str) -> None: ...
    # Text-editing primitives (BE-0265). `delete_text` removes `count` characters from the end of the
    # currently focused field (backspace-equivalent; the orchestrator focuses it with a `tap` first,
    # the same contract `type_text` relies on). `select_all` focuses the field `sel` names and
    # selects its whole content; `copy_selection` copies the selection a `select_all` on `sel` made
    # to the clipboard; `paste` focuses the field `sel` names and inserts the clipboard at the caret
    # that tap leaves, replacing any selection. The three take the field's selector and focus it
    # themselves because iOS drives them through the system edit menu, and must read the screen
    # before its own touch to tell the menu's items from app content (BE-0489, BE-0493). A backend
    # that can't select, copy, or paste natively (a single-touch / coordinate-only backend) raises
    # UnsupportedAction rather than faking it, mirroring the multi-touch gestures.
    def delete_text(self, count: int) -> None: ...
    def select_all(self, sel: Selector) -> None: ...
    def copy_selection(self, sel: Selector) -> None: ...
    def paste(self, sel: Selector) -> None: ...
    # Send `key` (a `press` vocabulary name, BE-0527) `count` times to whatever holds focus. The
    # orchestrator taps a `press` step's `into` first, as for `type`. A backend advertises one
    # `pressKey.<Key>` token per key it can send and raises UnsupportedAction for the rest.
    def press_key(self, key: str, count: int) -> None: ...
    # Set a native `<select>` (resolved by `sel`) to the option whose value is `option`, firing the
    # page's `input` then `change` events. A disabled `<select>`, or an option disabled itself or
    # under a disabled `<optgroup>`, raises ElementNotFound rather than being set where a user could
    # not pick it. Web-only: a `<select>` has no native counterpart on iOS / Android, so those
    # backends raise UnsupportedAction (BE-0191).
    def select_option(self, sel: Selector, option: str) -> None: ...
    # Set the files of the `<input type=file>` `sel` resolves to, and fire the page's `input` and
    # `change` events, without opening the OS file dialog (BE-0535). The input may be hidden: no
    # pointer input is sent, so the occlusion check does not apply. Only a backend advertising
    # CHOOSE_FILES supports it; the rest raise UnsupportedAction. An input without `multiple`
    # given two or more files, or an element that is no file input, raises SelectorError.
    def choose_files(self, sel: Selector, files: Sequence[UploadFile]) -> None: ...
    # For each `(sel, name)`, the value of HTML attribute `name` on the element `sel` resolves to
    # (via `resolve_unique`), None when the element has no such attribute, or the SelectorError
    # resolving `sel` raised — returned, not raised, so one bad selector leaves the other reads
    # intact. Every pair comes from one snapshot, so a block's attribute assertions are judged
    # against one instant rather than one read apiece (BE-0466). Web-only: a backend without
    # ELEMENT_ATTRIBUTE raises UnsupportedAction.
    def read_attributes(
        self, reads: Sequence[tuple[Selector, str]]
    ) -> list[str | None | SelectorError]: ...
    # For each CSS string, every visible element the page's own `querySelectorAll` matches, built
    # with the same field rules the tree uses, or the SelectorError the browser gave for a string it
    # rejects (returned, not raised, so one bad string leaves the others intact). Unlike `query`
    # it applies no collection filter, so an element the tree never lists can match (BE-0542). The
    # caller decides what a count means: an action needs one, `exists` and `count` read any.
    # Web-only: a backend without CSS_SELECTOR raises UnsupportedAction.
    def query_css(self, css: Sequence[str]) -> list[list[Element] | SelectorError]: ...
    # Move the picker wheel resolved by `sel` to the row whose value is `value` (BE-0356). A wheel
    # exposes no addressable row, so only a backend that acts on the wheel itself lands on one
    # deterministically: XCUITest's `adjust(toPickerWheelValue:)`, and on Android the resident
    # server's row-by-row accessibility walk of a `NumberPicker` (BE-0480). A backend without the
    # PICKER_WHEEL capability raises UnsupportedAction. A value the wheel does not carry raises ElementNotFound rather than leaving
    # the wheel wherever it happened to stop.
    def set_picker_value(self, sel: Selector, value: str) -> None: ...
    # Pick the grid cells at `indices` from an already-open system photo picker
    # (`PHPickerViewController` on iOS, Android's photo picker on adb), then confirm the selection. A
    # backend without SELECT_PHOTOS raises UnsupportedAction; on XCUITest, `capabilities_for_run` has
    # already dropped the token on an Apple Silicon Simulator, where the grid's cells cannot be tapped reliably (roadmap item) — this method's own
    # actuation assumes that gate already ran.
    def select_photos(self, indices: list[int], *, timeout: float) -> None: ...
    # Tap a button on an out-of-process iOS SpringBoard permission prompt (BE-0316), resolving `sel`
    # (label-based only) against the alert's buttons within `timeout`. A backend without the
    # HANDLE_SYSTEM_ALERT capability raises UnsupportedAction; preflight (capability_preflight.py)
    # rejects the scenario before any device work, so this raise is only the mid-run backstop.
    def handle_system_alert(self, sel: Selector, timeout: float) -> None: ...
    # A single, non-blocking read of the SpringBoard alert's button labels — [] when no alert is up
    # (BE-0315). The reactive system-alert guard polls this to learn whether a prompt is showing
    # and which buttons it offers, then taps a policy-named one via `handle_system_alert`. It shares
    # the HANDLE_SYSTEM_ALERT capability (a backend without it returns []), so it never adds a route
    # of its own — the query is BE-0316's `/systemAlert/query`, read here without the tap.
    def system_alert_labels(self) -> list[str]: ...
    # Dismiss a blocking TipKit tip if one is up; True when one was dismissed, False when none was
    # showing. Which node identifies a tip is the driver's business — the caller gets a boolean, so
    # the orchestrator's guard stays free of any iOS-specific identifier. Gated on
    # HANDLE_TIPKIT_TIP: a backend without it returns False rather than raising, since both callers
    # (the post-failure retry and the mid-wait gate) run opportunistically, where "no tip here" and
    # "this backend has no tips" call for the same no-op. `tree`, when given, is a snapshot the
    # caller already holds: the mid-wait gate asks on every poll tick, so letting it answer "no tip"
    # off the poll's own tree keeps the common case free instead of doubling the wait's query load.
    def dismiss_blocking_tip(self, tree: list[Element] | None = None) -> bool: ...
    # A single, non-blocking read of a foreground notification banner's own frame — `None` when none
    # is showing (BE-0416). Measured to enumerate at most one banner (iOS coalesces concurrent ones),
    # in SpringBoard's own coordinate space. Gated on HANDLE_NOTIFICATION_BANNER: a backend without
    # it returns `None` rather than raising, the same opportunistic no-op `dismiss_blocking_tip`
    # follows, since the proactive sweep that reads this runs on every step regardless of backend.
    def notification_banner_frame(self) -> Frame | None: ...
    # Single-shot by contract (BE-0118): whether `sel` matches the *current* screen,
    # checked once. A backend never loops here — the shared `wait_until` owns the
    # deadline poll, so a caller's timeout means the same real seconds on every backend.
    def wait_for(self, sel: Selector) -> bool: ...
    def screenshot(self, path: str) -> None: ...
    def capabilities(self) -> set[str]: ...
    # Activate the app named by `bundle_id` — installed, and never launched by the test target (a
    # running app is brought forward) — and make it the target of every method above until a matching
    # `leave_app()`. Nests: entering a second app before leaving the first pushes onto
    # it, and `leave_app` pops back to it, not past it. A backend without the APP_CONTEXT
    # capability raises UnsupportedAction; preflight rejects the scenario before any device work,
    # so this raise is only the mid-run backstop, mirroring `handle_system_alert`. `bundle_id`
    # must name an app already installed on the device: an app that is slow to foreground (a cold
    # launch, a permission prompt) raises ElementNotFound once the bounded poll gives up. On
    # XCUITest, a bundle id that is not installed at all is not guaranteed to fail this cleanly —
    # confirmed on real hardware to leave the runner unresponsive instead, because the handoff from
    # the currently-foreground app never completes. Not fixed here; see the roadmap item's own
    # Scope. adb fails a package with no launcher activity cleanly, with ElementNotFound.
    def enter_app(self, bundle_id: str) -> None: ...
    # Leave the most recently entered app and re-activate the one beneath it — the test target
    # itself, if this is the outermost `leave_app()`.
    def leave_app(self) -> None: ...
