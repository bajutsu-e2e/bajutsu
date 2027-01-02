"""The in-memory driver the runner's own tests run against, with no device anywhere."""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence

from bajutsu.common.drivers import base
from bajutsu.common.drivers.actuation import Actuation, ActuationLog, Drained
from bajutsu.common.evidence.network import NetworkExchange

from .fake_network_collector import FakeNetworkCollector

# Hook that mutates state in response to an action: react(driver, kind, arg)
React = Callable[["FakeDriver", str, object], None]

# The fake's seeded frames belong to no real device's space, so the unit it stamps on a record is an
# arbitrary but fixed choice; leaving it empty would make this the one backend whose records cannot be
# read uniformly with the rest.
_UNIT = "point"


class FakeDriver:
    """In-memory Driver implementation backing the runner's tests."""

    name = "fake"

    def __init__(
        self,
        screen: Sequence[base.Element] | None = None,
        react: React | None = None,
        exchanges: Sequence[NetworkExchange] | None = None,
        viewport: base.Point | None = None,
        now: Callable[[], float] = time.monotonic,
    ) -> None:
        self.screen: list[base.Element] = list(screen) if screen is not None else []
        # The web backend's tagged layer (BE-0577): records marked `tagOnly`, appended to the screen
        # while tagged reads are on, or for a selector that names a `tag`. Seeded after construction.
        self.tagged_layer: list[base.Element] = []
        self._tagged_reads = False
        # A minimal scrollable-viewport model (BE-0326): given a `viewport`, `screen` holds elements
        # in content coordinates, `scroll` pans a clamped offset, and `query()` reports frames
        # translated by it — off-screen elements stay in the tree (web-like) with out-of-viewport
        # centers. This makes the `scroll` handler's bounded loop and its center-in-viewport stop
        # condition testable on the fast gate. Left None, the fake is the plain record-and-react
        # driver, and `scroll` only logs the gesture for `react` to script the screen change.
        self._viewport = viewport
        # The size a `set_viewport` last asked for (BE-0528), which `viewport()` then reports. Kept
        # apart from `_viewport`, whose presence switches the fake into its scrollable mode.
        self._resized: base.Point | None = None
        self._scroll_offset: base.Point = (0.0, 0.0)
        # The SpringBoard alert buttons `handle_system_alert` resolves over (BE-0316); tests seed
        # this to stand in for the out-of-process prompt the real backend queries on-device.
        self.system_alert_buttons: list[base.Element] = []
        # What `push_interruption_policy` last handed this backend, and what the runner-side
        # interruption monitor should report having tapped and declined — both inert here, so a
        # test can drive the orchestrator side of that exchange without a Simulator.
        self.interruption_policy: (
            tuple[list[tuple[set[str], str] | tuple[set[str], str, set[str]]], bool] | None
        ) = None
        self.interruptions_to_drain: list[str] = []
        self.interruptions_declined_to_drain: list[list[str]] = []
        # Per seeded tapped label, what the monitor matched its alert by (buttons and title marker).
        self.interruption_alerts_to_drain: list[list[str]] = []
        # Notification banners the runner-side monitor should report having swiped away (BE-0416),
        # seeded the same way and just as inert.
        self.banners_to_drain: list[str] = []
        # The proactive guard's presence query (Units 2/3/8, BE-0416): a test seeds this to stand in
        # for a foreground banner sitting on screen with nothing interacting with it. A subclass
        # overriding `notification_banner_frame` is how a test flips this between polls.
        self.notification_banner: base.Frame | None = None
        # The rows each seeded picker wheel offers `set_picker_value` (BE-0356), keyed by `id()` of
        # the `Element` object in `screen` rather than by its identifier: a multi-component picker's
        # sibling wheels (a year wheel beside a month wheel) carry no identifier of their own — they
        # are told apart by `within` / `traits` / `index` — so an identifier key could not separate
        # them. Seeded after construction, like `system_alert_buttons`.
        self.picker_wheel_options: dict[int, list[str]] = {}
        # The HTML attributes `read_attributes` returns (BE-0466), keyed by `id()` of the `Element`
        # in `screen` for the same reason as `picker_wheel_options`. Seeded after construction.
        self.attributes: dict[int, dict[str, str]] = {}
        # The elements `query_css` returns per CSS string (BE-0542), and the strings it rejects as
        # the browser would. Seeded after construction, like `attributes`.
        self.css_matches: dict[str, list[base.Element]] = {}
        self.invalid_css: set[str] = set()
        # Identifiers of the two nodes `dismiss_blocking_tip` looks for in `screen`: the dismiss
        # region it taps, and the tip container it requires alongside it so an app's own popover —
        # which installs the same region — is left alone. Both are needed for a dismiss, exactly as
        # in the real driver; the real names are the XCUITest driver's business, so a test seeds
        # whatever it put in the tree rather than this fake hardcoding iOS identifiers of its own.
        self.tipkit_dismiss_id: str | None = None
        self.tipkit_container_id: str | None = None
        # The tree `enter_app` swaps `screen` to, keyed by bundle id; a test seeds this to
        # stand in for the foreign app's own tree the real backend reads cross-process. A bundle id
        # never seeded here swaps to an empty screen rather than raising — a test can still assert
        # that dispatch happened without seeding a full foreign tree.
        self.apps: dict[str, list[base.Element]] = {}
        # What `enter_app` pushes and `leave_app` pops: the screen that was active before the block,
        # so nesting (enter A, enter B, leave, leave) restores the *immediate* parent, not always the
        # outermost one — the same LIFO discipline the real backend's Swift-side stack keeps.
        self._app_stack: list[list[base.Element]] = []
        self._react = react
        self.actions: list[tuple[str, object]] = []  # log of performed actions
        # The concrete actuations this driver performed, drained per step by the run loop. The fake
        # chooses its own touch points (its device is memory), so it records real coordinates rather
        # than stubs — which is what lets the deterministic suite assert exact geometry with no device.
        # `now` stamps each record's `at`; a test passes its fake clock's `now` so the stamps share
        # the runner's epoch, the way `time.monotonic` shares `RealClock`'s in production.
        self._actuations = ActuationLog(now=now)
        # When given (even empty), this fake is a network-capable evidence provider (BE-0020): it
        # advertises NETWORK and serves these exchanges via network_collector(). None = no network.
        self._exchanges: list[NetworkExchange] | None = (
            list(exchanges) if exchanges is not None else None
        )

    # --- Driver Protocol ---

    def set_tagged_reads(self, on: bool) -> bool:
        previous, self._tagged_reads = self._tagged_reads, on
        return previous

    def _snapshot(self) -> list[base.Element]:
        """A fresh list over `screen`, the shape every read hands the shared resolver.

        `base.find_all` memoises its identifier index by list identity, which is sound for a real
        driver's per-query list but not for `screen`: a test or `react` callback mutates that list
        in place, and the stale index would hide the change from id lookups.

        The copy stays shallow on purpose: `picker_wheel_options` and `attributes` key on `id()` of
        the element objects, and `raise_if_covered` finds the target in `screen` by identity, so
        copying the elements too would silently turn every coverage check into a no-op.
        """
        return list(self.screen)

    def _resolve(self, sel: base.Selector) -> base.Element:
        """Resolve `sel` over a fresh snapshot, the one read path over the bare `screen`."""
        return base.resolve_unique(self._snapshot(), sel)

    def _view(self, sel: base.Selector | None = None) -> list[base.Element]:
        """The screen, with the tagged layer when reads are tagged or `sel` names a `tag`."""
        if self._tagged_reads or (sel is not None and base.selector_has_tag(sel)):
            return base.TaggedElements([*self.screen, *self.tagged_layer])
        return self._snapshot()

    def query(self) -> list[base.Element]:
        # Whatever `screen` was seeded with is reported back unchanged apart from the scroll
        # translation below — including `nativeZ` (BE-0355), which the fake never invents and never
        # drops, so a test can script a stacking order the fast gate can exercise with no device.
        if self._viewport is None:
            return self._view() if self._tagged_reads else list(self.screen)
        # Scrollable mode: report every element with its frame translated by the scroll offset, so a
        # scrolled-away element keeps its tree entry but reports an out-of-viewport center.
        ox, oy = self._scroll_offset
        return [
            {
                **el,
                "frame": (el["frame"][0] - ox, el["frame"][1] - oy, el["frame"][2], el["frame"][3]),
            }
            for el in self.screen
        ]

    def _check_tappable(self, sel: base.Selector) -> base.Element:
        """Resolve `sel` and raise `ElementNotTappable` if it is covered, per `is_tappable`.

        Shared by `tap` / `double_tap` / `long_press` — a real backend's tap path enforces this
        same check before acting, so a scripted occlusion (seeded in `screen`, or moved into place
        by a `react` callback / driver subclass) must be enforced here too. Without this, the
        orchestrator's `_tap_with_recovery` loop would have nothing to recover from against this
        driver, since only `is_tappable` would ever report the occlusion.
        """
        target = base.resolve_unique(self._view(sel), sel)
        base.raise_if_covered(self.screen, target, sel)
        return target

    def tap(
        self,
        sel: base.Selector,
        *,
        timeout: float | None = None,  # noqa: ARG002  # css only; preflight keeps it off here (BE-0525)
    ) -> None:
        # Like a real semantic tap, require a unique match (ambiguous/not-found -> SelectorError).
        self._log_coordinate("tap", self._check_tappable(sel))
        self._record("tap", sel)

    def is_tappable(self, sel: base.Selector) -> bool:
        # Reuses the same document-order proxy adb uses (`topmost_at_point`), directly over
        # `self.screen` — the same tree `tap` itself resolves against — so the orchestrator's
        # scroll-recovery loop is exercisable on the fast gate without a real device or emulator.
        try:
            target = base.resolve_unique(self._view(sel), sel)
        except base.ElementNotFound:
            return False
        return (
            base.topmost_at_point(self.screen, base.frame_center(target["frame"]), target) is None
        )

    def tap_point(self, p: base.Point) -> None:
        self._actuations.record(Actuation(gesture="tap", via="coordinate", unit=_UNIT, points=(p,)))
        self._record("tap_point", p)

    def double_tap(
        self,
        sel: base.Selector,
        *,
        timeout: float | None = None,  # noqa: ARG002  # css only; preflight keeps it off here (BE-0525)
    ) -> None:
        self._log_coordinate("doubleTap", self._check_tappable(sel))
        self._record("double_tap", sel)

    def long_press(
        self,
        sel: base.Selector,
        duration: float,
        *,
        timeout: float | None = None,  # noqa: ARG002  # css only; preflight keeps it off here (BE-0525)
    ) -> None:
        self._log_coordinate("longPress", self._check_tappable(sel), duration_s=duration)
        self._record("long_press", (sel, duration))

    def swipe(self, frm: base.Point, to: base.Point) -> None:
        self._actuations.record(
            Actuation(gesture="swipe", via="coordinate", unit=_UNIT, points=(frm, to))
        )
        self._record("swipe", (frm, to))

    def scroll(self, frm: base.Point, to: base.Point) -> None:
        # Recorded before the pan: `frm`/`to` are the caller's coordinates, so they are already in the
        # space `query()` reports, and the offset this call is about to move must not shift them.
        self._actuations.record(
            Actuation(gesture="scroll", via="coordinate", unit=_UNIT, points=(frm, to))
        )
        if self._viewport is not None:
            # Pan the offset by the gesture's travel (content moves opposite the finger), clamped to
            # the content bounds — so once the region has bottomed out the offset (and thus every
            # reported frame) stops changing, which is how the handler detects end-of-content.
            vw, vh = self._viewport
            cw = max((el["frame"][0] + el["frame"][2] for el in self.screen), default=0.0)
            ch = max((el["frame"][1] + el["frame"][3] for el in self.screen), default=0.0)
            ox, oy = self._scroll_offset
            ox = min(max(ox + (frm[0] - to[0]), 0.0), max(0.0, cw - vw))
            oy = min(max(oy + (frm[1] - to[1]), 0.0), max(0.0, ch - vh))
            self._scroll_offset = (ox, oy)
        self._record("scroll", (frm, to))

    def viewport(self) -> base.Point:
        # Implements ViewportProvider (BE-0326): in scrollable mode the translated tree's content
        # extent overshoots the viewport (as a web DOM tree does), so report the model's viewport;
        # in plain mode every element is on-screen, so the screen extent *is* the viewport — the
        # same value the handler's `screen_size_from_elements` fallback would compute.
        if self._resized is not None:
            return self._resized
        if self._viewport is not None:
            return self._viewport
        w = max((el["frame"][0] + el["frame"][2] for el in self.screen), default=0.0)
        h = max((el["frame"][1] + el["frame"][3] for el in self.screen), default=0.0)
        return (w, h)

    def back(self) -> None:
        self._actuations.record(Actuation(gesture="back", via="key", unit=_UNIT))
        self._record("back", None)

    def goto(self, url: str) -> None:
        # The URL is author data, so it reaches `actions` (the test's view) but never the
        # actuation record, which carries no author-written string (`actuation` rule 3).
        self._actuations.record(Actuation(gesture="navigate", via="url", unit=_UNIT))
        self._record("goto", url)

    def set_viewport(self, width: int, height: int, timeout: float) -> None:
        # The page reports the new size at once, so the wait the real backend runs is satisfied here.
        self._actuations.record(Actuation(gesture="setViewport", via="window", unit=_UNIT))
        self._resized = (float(width), float(height))
        if self._viewport is not None:
            # Scrollable mode clamps the pan against `_viewport`, so a resize has to move it as
            # well, or `scroll` bottoms out at the old height that `viewport()` no longer reports.
            self._viewport = self._resized
        self._record("set_viewport", (width, height, timeout))

    def open_url(self, url: str) -> None:
        # Kept out of the actuation record for the reason `goto` gives.
        self._actuations.record(Actuation(gesture="openUrl", via="url", unit=_UNIT))
        self._record("open_url", url)

    def pinch(self, sel: base.Selector, scale: float) -> None:
        self._log_coordinate("pinch", self._resolve(sel), scale=scale)
        self._record("pinch", (sel, scale))

    def rotate(self, sel: base.Selector, radians: float) -> None:
        self._log_coordinate("rotate", self._resolve(sel), radians=radians)
        self._record("rotate", (sel, radians))

    def type_text(self, text: str) -> None:
        # `text` is deliberately absent from the record — not even its length (see `actuation.py`).
        self._actuations.record(Actuation(gesture="typeText", via="focused", unit=_UNIT))
        self._record("type", text)

    def delete_text(self, count: int) -> None:
        self._actuations.record(Actuation(gesture="deleteText", via="focused", unit=_UNIT))
        self._record("delete_text", count)

    def select_all(self, sel: base.Selector) -> None:
        self.tap(sel)
        self._actuations.record(Actuation(gesture="selectAll", via="focused", unit=_UNIT))
        self._record("select_all", None)

    def copy_selection(self, sel: base.Selector) -> None:
        self._actuations.record(Actuation(gesture="copy", via="focused", unit=_UNIT))
        # The field is recorded so a test can see `copy` reach the field its `select` named (BE-0493).
        self._record("copy_selection", sel)

    def paste(self, sel: base.Selector) -> None:
        self.tap(sel)
        self._actuations.record(Actuation(gesture="paste", via="focused", unit=_UNIT))
        self._record("paste", sel)

    def press_key(self, key: str, count: int) -> None:
        self._actuations.record(
            Actuation(gesture="pressKey", via="key", unit=_UNIT, key=key, count=count)
        )
        self._record("press_key", (key, count))

    def select_option(self, sel: base.Selector, option: str) -> None:
        # Like a real driver, require a unique match; state changes are scripted via `react`.
        # `option` never reaches the record (it can hold a resolved secret).
        self._log_coordinate("selectOption", self._resolve(sel))
        self._record("select_option", (sel, option))

    def choose_files(self, sel: base.Selector, files: Sequence[base.UploadFile]) -> None:
        # Like a real driver, require a unique match. Only each file's name, type and size reach the
        # record, never its bytes (BE-0535).
        self._resolve(sel)
        self._actuations.record(Actuation(gesture="chooseFiles", via="input", unit=_UNIT))
        self._record("choose_files", (sel, [(f.name, f.mime_type, len(f.data)) for f in files]))

    def query_css(self, css: Sequence[str]) -> list[list[base.Element] | base.SelectorError]:
        # The seeded table answers by CSS string; a string nobody seeded matches nothing. Not
        # recorded: a read is no actuation. A string in `invalid_css` fails as the browser would.
        return [
            base.SelectorError(f"invalid css selector {c!r}: seeded as invalid")
            if c in self.invalid_css
            else list(self.css_matches.get(c, []))
            for c in css
        ]

    def read_attributes(
        self, reads: Sequence[tuple[base.Selector, str]]
    ) -> list[str | None | base.SelectorError]:
        # Resolved like an action (zero / ambiguous fail), then the seeded attributes decide; an
        # element nobody seeded simply has none. Not recorded: a read is no actuation.
        out: list[str | None | base.SelectorError] = []
        for sel, name in reads:
            try:
                if "css" in sel:
                    # A seeded css match is one element, as the web driver's visible match is; two
                    # of one string stay ambiguous, and an element nobody seeded has no attribute.
                    (got,) = self.query_css([sel["css"]])
                    if isinstance(got, base.SelectorError):
                        raise got
                    el = base.only_css_match(got, sel["css"])
                else:
                    el = self._resolve(sel)
            except base.SelectorError as e:
                out.append(e)
                continue
            out.append(self.attributes.get(id(el), {}).get(name))
        return out

    def set_picker_value(self, sel: base.Selector, value: str) -> None:
        # Same resolution discipline as every other action: zero -> ElementNotFound, ambiguous ->
        # AmbiguousSelector, `index` picks the nth. Then the seeded rows decide, because an absent
        # value is the behavior this fake exists to make testable without a Simulator — the real
        # backend can only detect it by reading the wheel's value back (BE-0356).
        wheel = self._resolve(sel)
        options = self.picker_wheel_options.get(id(wheel))
        if options is None:
            # A resolved wheel with no seed is a broken fixture, not an absent value — a stale key
            # (a `react` callback that rebuilt `screen`) would otherwise let an absent-value test
            # pass for the wrong reason. Loud and distinct, so it can never be mistaken for one.
            raise LookupError(
                f"fixture error: no picker_wheel_options seeded for the wheel matching {sel!r}"
            )
        if value not in options:
            raise base.ElementNotFound(f"picker wheel has no value {value!r}: {sel!r}")
        # `value` never reaches the record (it can hold a resolved secret), as with `select_option`.
        self._log_coordinate("setPickerValue", wheel)
        self._record("set_picker_value", (sel, value))

    def select_photos(self, indices: list[int], *, timeout: float) -> None:  # noqa: ARG002  # fake has no wait
        # Same resolution discipline as every other action: zero -> ElementNotFound, ambiguous ->
        # AmbiguousSelector, `index` picks the nth cell among candidates sharing the one identifier
        # every grid cell carries — a fixture screen seeds them under `PXGGridLayout-Info` the same
        # way a real PHPickerViewController grid would.
        for i in indices:
            target = self._resolve({"id": "PXGGridLayout-Info", "index": i})
            self._log_coordinate("selectPhotos", target)
        self._record("select_photos", tuple(indices))

    def handle_system_alert(self, sel: base.Selector, timeout: float) -> None:
        # Resolve `sel` over the seeded alert buttons with the same discipline the real backend uses
        # (BE-0316): zero → ElementNotFound, ambiguous → AmbiguousSelector, `index` picks the nth.
        # One query and no wait, like the real backend since BE-0406 moved that wait to the
        # orchestrator, so a test driving the step here exercises the shape a run actually takes.
        if not self.system_alert_buttons:
            raise base.ElementNotFound(f"no system alert is showing: {sel!r}")
        # A fresh list for the reason `_snapshot` gives: a test edits the seeded buttons in place.
        button = base.resolve_unique(list(self.system_alert_buttons), sel)
        # Handle-based like the real backend, and out of the app's own coordinate space, so no point.
        self._actuations.record(
            Actuation(gesture="systemAlert", via="handle", unit=_UNIT, target=button["identifier"])
        )
        self._record("handle_system_alert", (sel, timeout))

    def enter_app(self, bundle_id: str) -> None:
        """Swap `screen` to the tree seeded for `bundle_id`, empty when none was seeded."""
        self._app_stack.append(self.screen)
        self.screen = list(self.apps.get(bundle_id, []))
        self._record("enter_app", bundle_id)

    def leave_app(self) -> None:
        """Restore the screen `enter_app` swapped away from — a no-op past the seed."""
        if self._app_stack:
            self.screen = self._app_stack.pop()
        self._record("leave_app", None)

    def system_alert_labels(self) -> list[str]:
        return [label for b in self.system_alert_buttons if (label := b["label"])]

    def notification_banner_frame(self) -> base.Frame | None:
        return self.notification_banner

    def set_interruption_policy(
        self,
        rules: Sequence[tuple[frozenset[str], str, frozenset[str]]],
        governs: bool,
        *,
        in_tree_rules: Sequence[tuple[frozenset[str], str, frozenset[str]]] = (),
        pacing: base.AlertPacing | None = None,
        scenario_start: bool = False,
    ) -> None:
        """Record the policy the orchestrator pushed, so a test can assert what the backend was told.

        A rule with no exclusions is recorded as its identifying labels and tap alone, the shape
        nearly every assertion compares against; one with exclusions carries them third.
        """
        self.interruption_policy = (
            [
                (set(identify), tap, set(exclude)) if exclude else (set(identify), tap)
                for identify, tap, exclude in rules
            ],
            governs,
        )
        # Kept apart from `interruption_policy`, whose shape nearly every assertion compares
        # against, so only a test about the in-tree push (BE-0461) reads these.
        self.interruption_in_tree_rules = [
            (set(identify), tap, set(exclude)) for identify, tap, exclude in in_tree_rules
        ]
        self.interruption_pacing = pacing
        self.interruption_scenario_start = scenario_start

    def drain_interruptions(self) -> base.DrainedInterruptions:
        """Hand back (and clear) whatever the three `*_to_drain` lists were seeded with."""
        tapped, self.interruptions_to_drain = list(self.interruptions_to_drain), []
        declined, self.interruptions_declined_to_drain = (
            list(self.interruptions_declined_to_drain),
            [],
        )
        banners, self.banners_to_drain = list(self.banners_to_drain), []
        tapped_alerts, self.interruption_alerts_to_drain = (
            list(self.interruption_alerts_to_drain),
            [],
        )
        return base.DrainedInterruptions(
            tapped=tapped, declined=declined, banners=banners, tapped_alerts=tapped_alerts
        )

    def dismiss_blocking_tip(self, tree: list[base.Element] | None = None) -> bool:
        # Mirrors the real driver: a tip is the region *and* the container together, absence is
        # False, an ambiguous region still raises, and the dismiss goes through `tap` so a `react`
        # callback can script the tip leaving the tree. `tree` rules a tip out without consulting
        # `screen`, the same short-circuit the real driver uses to keep a guarded wait's query count
        # unchanged.
        if self.tipkit_dismiss_id is None:
            return False
        sel: base.Selector = {"id": self.tipkit_dismiss_id}
        if tree is not None and not self._tip_is_up(tree):
            return False
        if not self._tip_is_up(self._snapshot()):
            return False
        self._resolve(sel)
        self.tap(sel)
        return True

    def _tip_is_up(self, tree: list[base.Element]) -> bool:
        """Both seeded identifiers present, the pair the real driver requires before it dismisses."""
        dismiss, container = self.tipkit_dismiss_id, self.tipkit_container_id
        if dismiss is None:
            return False
        if container is None:
            # A seeded region with no container is a broken fixture, not a tip-free screen — the real
            # driver needs the pair, so a silent False would let a "left alone" test pass because the
            # seeding was half-done rather than because the pairing works. Loud, like the picker
            # wheel's own missing-seed above.
            raise LookupError("fixture error: tipkit_dismiss_id seeded without tipkit_container_id")
        return bool(base.find_all(tree, {"id": dismiss})) and bool(
            base.find_all(tree, {"id": container})
        )

    def wait_for(self, sel: base.Selector) -> bool:
        return len(base.find_all(self._view(sel), sel)) >= 1

    def screenshot(self, path: str) -> None:
        self.actions.append(("screenshot", path))

    # Runs anywhere Bajutsu runs (BE-0450): None means no host restriction.
    HOST_OS: frozenset[str] | None = None

    # A deliberately rich set (semanticTap / conditionWait / multiTouch / selectOption) so tests
    # can exercise those paths. Class constant so the preflight (BE-0082) reads it without
    # constructing a driver.
    CAPABILITIES = frozenset(
        {
            base.Capability.QUERY,
            base.Capability.SEMANTIC_TAP,
            base.Capability.CONDITION_WAIT,
            base.Capability.SCREENSHOT,
            base.Capability.ELEMENTS,
            base.Capability.MULTI_TOUCH,
            base.Capability.SELECT_OPTION,
            base.Capability.CHOOSE_FILES,
            base.Capability.URL_NAVIGATION,
            base.Capability.VIEWPORT_RESIZE,
            base.Capability.OPEN_URL,
            base.Capability.ELEMENT_ATTRIBUTE,
            base.Capability.TEXT_SELECTION,
            base.Capability.HANDLE_SYSTEM_ALERT,
            base.Capability.PICKER_WHEEL,
            base.Capability.APP_CONTEXT,
            base.Capability.SELECT_PHOTOS,
            base.Capability.HANDLE_TIPKIT_TIP,
            base.Capability.HANDLE_NOTIFICATION_BANNER,
            base.Capability.DEVICE_GROUP,
            *base.PRESS_KEY_CAPABILITIES,
        }
    )

    def capabilities(self) -> set[str]:
        # A network-seeded fake also advertises NETWORK (instance-level), so it can stand in as a
        # read-only evidence provider; the class constant stays network-free for capabilities_for.
        caps = set(self.CAPABILITIES)
        if self._exchanges is not None:
            caps.add(base.Capability.NETWORK)
        return caps

    def network_collector(self, mocks: list[object] | None = None) -> FakeNetworkCollector:  # noqa: ARG002  # Driver shape
        """A deterministic collector over the seeded exchanges (read-only evidence; BE-0020)."""
        return FakeNetworkCollector(self._exchanges or [])

    def drain_actuations(self) -> Drained:
        """The concrete actuations performed since the last drain (`ActuationReporter`)."""
        return self._actuations.drain()

    # --- internals ---

    def _log_coordinate(
        self,
        gesture: str,
        el: base.Element,
        *,
        duration_s: float | None = None,
        scale: float | None = None,
        radians: float | None = None,
    ) -> None:
        """Record a gesture aimed at `el`, at the point the fake would touch.

        The frame comes from `query()` space — translated by the scroll offset in scrollable mode —
        while resolution runs against the untranslated `self.screen`, so a recorded point means the
        same thing as the coordinates the orchestrator hands `swipe` / `scroll`.
        """
        frame = self._visible_frame(el["frame"])
        self._actuations.record(
            Actuation(
                gesture=gesture,
                via="coordinate",
                unit=_UNIT,
                points=(base.frame_center(frame),),
                frame=frame,
                target=el["identifier"],
                duration_s=duration_s,
                scale=scale,
                radians=radians,
            )
        )

    def _visible_frame(self, frame: base.Frame) -> base.Frame:
        if self._viewport is None:
            return frame
        ox, oy = self._scroll_offset
        x, y, w, h = frame
        return (x - ox, y - oy, w, h)

    def _record(self, kind: str, arg: object) -> None:
        self.actions.append((kind, arg))
        if self._react is not None:
            self._react(self, kind, arg)
