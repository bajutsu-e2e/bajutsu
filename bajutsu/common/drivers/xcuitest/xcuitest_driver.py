"""The iOS driver: a resident XCUITest runner behind the common `Driver` seam (BE-0019)."""

from __future__ import annotations

import base64
import json
import logging
import time
import weakref
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlsplit

from bajutsu.common.config.schema.xcuitest_config import DEFAULT_STEP_EXECUTION, StepExecution
from bajutsu.common.devices.os import DeviceOS
from bajutsu.common.drivers import base, tracing
from bajutsu.common.drivers.actuation import Actuation, ActuationLog, Drained
from bajutsu.common.drivers.zorder import ZOrderSource

from ._drain_carry import _DrainCarry
from ._functions import (
    _as_float,
    _await_health,
    _drain_fold,
    _http_transport,
    _is_resolving_read,
    _parse_drain_fold,
    _parse_resolving_drain_fold,
    _parse_tap_drain_fold,
    _resolving_body,
    _tip_is_up,
    _to_element,
)
from ._health_wait import _HealthWait
from ._reply import _Reply
from ._shared import _OK, _TIPKIT_DISMISS_REGION, TouchVerdictSource, TransportFn, UrlSchemeSource
from .paste_menu import COPY_MENU_LABELS, PASTE_MENU_LABELS, SELECT_ALL_MENU_LABELS
from .runner_target import RunnerTarget
from .step_execution import (
    STEP_EXECUTOR_REVISION,
    host_reason,
    read_tap_step,
    resolution_error,
    tap_request,
)
from .xcuitest_channel_error import XcuitestChannelError
from .xcuitest_protocol_error import XcuitestProtocolError
from .xcuitest_route_missing_error import XcuitestRouteMissingError

_logger = logging.getLogger(__name__)

# Every status `/systemAlert/resolve` answers with (BE-0461 Unit 3).
_RESOLVE_STATUSES = frozenset({"answered", "changed", "absent", "unidentified", "pending"})

_STALE = "stale"  # the resolved handle no longer maps to a live element (the screen changed)
_NOT_FOUND = "not-found"  # the runner could not act on the handle (no matching live element)
_NOT_HITTABLE = "not-hittable"  # the element is live but not reachable at its own point right now
# `setPickerValue` only: the wheel was resolved and adjusted, but never showed the requested value —
# it has no such row (BE-0356). Distinct from `_NOT_FOUND`, whose "no actuatable element" message
# names the selector and would misreport a perfectly resolved, live wheel.
_VALUE_NOT_FOUND = "value-not-found"
# `/app/enter` and `/app/leave` only: `activate()` was called but the app never reached
# `.runningForeground` within the runner's bounded poll — a wrong or uninstalled bundle
# id, most often, for `enter_app`.
_NOT_FOREGROUND = "not-foreground"
# `/app/openUrl` only (BE-0487): `open(_:)` raised or recorded a failure, named in the reply's
# `reason`; and the system predates `open(_:)` (iOS 16.4).
_NOT_OPENED = "not-opened"
_UNSUPPORTED = "unsupported"

# The replies the runner folds its interruption drain into after an actuation: `/tap` (BE-0407 Unit
# 6) and the bundled tap of `/scenario` (BE-0409).
_DRAIN_FOLDING_PATHS = frozenset({"/tap", "/scenario"})

# A dropped touch is sent again at most twice (BE-0462).
_MAX_REISSUES = 2
# The discrete touches. A drag or a two-finger gesture may have travelled before its drop, so
# sending it again would add to that travel (BE-0462).
_REISSUABLE_PATHS = frozenset({"/tap", "/systemAlert/tap"})

# Bounded re-resolution retry for a STALE actuation handle (BE-0289), held separate from BE-0207's
# transport retry above even though it starts at the same values: the two loops bound different
# things, so re-tuning one must not silently move the other. The re-query round-trip is the
# condition wait, not a fixed sleep; this backoff only spaces the attempts.
_STALE_MAX_ATTEMPTS = 3
# exponential per retry: 0.5s, 1.0s, … between re-resolve attempts
_STALE_BACKOFF_BASE_SECONDS = 0.5

# `select_photos`'s pre-actuation grid-cell resolution (`_resolve_grid_cell`) is bounded by the
# caller's own `timeout` rather than a fixed attempt count — held as a separate constant from the
# stale-handle retry above even though both are BE-0289-flavored, since the two bound different
# things (a wall-clock budget vs. a handful of post-actuation re-resolutions).
_GRID_CELL_POLL_SECONDS = 0.3

# iOS reports every frame and coordinate in points, so that is the space stamped on this backend's
# actuation records.
_UNIT = "point"
# How long `paste`, `select_all`, and `copy_selection` wait for an edit-menu item to appear, and
# then for it to become hittable; the menu animates in within a second. The same budget bounds each
# condition in turn rather than the second getting a knob of its own, so an item that appears and
# never becomes hittable costs up to twice this (issue #2521).
_EDIT_MENU_TIMEOUT = 5.0
# How long they look for a menu their focusing tap raised before long-pressing for one instead.
_EDIT_MENU_AFTER_TAP = 1.0
# Long enough for iOS to read the press as a long press, which raises the edit menu.
_EDIT_MENU_PRESS = 0.6
# Every label an edit-menu item the driver taps can carry, in any language (see `paste_menu`).
_EDIT_MENU_LABELS = PASTE_MENU_LABELS | SELECT_ALL_MENU_LABELS | COPY_MENU_LABELS
# The trait of the element UIKit draws an edit-menu item's label in, the one counted and tapped. A
# control that shares the label is not the menu's item: an iPad keyboard's shortcut bar shows Copy
# and Paste buttons as soon as a field has a selection, before the menu animates in.
_EDIT_MENU_ITEM_TRAIT = "staticText"


# The `press` keys a Simulator measurement showed reaching the app through the runner's `/pressKey`
# (BE-0527; iOS 27.0, default keyboard setting). The caret keys, Delete, and Tab arrived and changed
# nothing, and Escape found no keyboard focus to type into over a sheet, so they stay undeclared and
# preflight blocks them with a clear error.
IOS_PRESS_KEYS: tuple[str, ...] = ("Enter", "Space", "Backspace")
IOS_PRESS_KEY_CAPABILITIES = frozenset(base.press_key_capability(k) for k in IOS_PRESS_KEYS)


class XcuitestDriver:
    """Driver for the iOS Simulator via a resident XCUITest runner (semantic, identifier-based)."""

    name = "xcuitest"

    # XCUITest needs Xcode, which exists only on macOS, so a worker on any other host cannot run
    # this driver (BE-0450). Read without constructing a driver, like CAPABILITIES.
    HOST_OS: frozenset[str] | None = frozenset({"darwin"})

    # Capabilities: a semantic tap (by handle, no coordinates), native condition waiting, and
    # two-finger gestures. No NETWORK — network evidence comes from
    # the app-side collector (BE-0020 boundary), not the actuator. The whole device-control family
    # (`DEVICE_CONTROL_ALL`) and the permission grants because xcuitest shares the iOS Simulator
    # lifecycle, which wires a real simctl-backed `DeviceControl` for its runs too (BE-0128;
    # per-operation tokens since BE-0212). This is the *static* set; `backends.capabilities_for_run`
    # narrows it at run time in two directions: a real device (`deviceType: device`) drops the
    # simctl-backed capabilities, since simctl reaches only the Simulator (BE-0238) — all but
    # `setLocation`, which this runner's `/location` route sets on any device (BE-0475) — while
    # SELECT_PHOTOS is dropped the other way — present here, removed on an Apple Silicon Simulator
    # specifically. A class constant so the preflight (BE-0082) reads it via backends.capabilities_for
    # without constructing a driver.
    CAPABILITIES = (
        frozenset(
            {
                base.Capability.QUERY,
                base.Capability.ELEMENTS,
                base.Capability.SCREENSHOT,
                # The runner's `/render-grid` (BE-0547); `capabilities_for_route` drops it on a real
                # device, where nothing has measured it.
                base.Capability.RENDER_GRID,
                base.Capability.SEMANTIC_TAP,
                base.Capability.CONDITION_WAIT,
                base.Capability.MULTI_TOUCH,
                base.Capability.TEXT_SELECTION,
                base.Capability.HANDLE_SYSTEM_ALERT,
                base.Capability.PICKER_WHEEL,
                base.Capability.APP_CONTEXT,
                # `/app/openUrl` runs `XCUIApplication.open(_:)`, on a Simulator and a real device
                # alike (BE-0487); an iOS before 16.4 fails at the step, which preflight cannot see.
                base.Capability.OPEN_URL,
                base.Capability.SELECT_PHOTOS,
                base.Capability.HANDLE_TIPKIT_TIP,
                base.Capability.HANDLE_NOTIFICATION_BANNER,
                base.Capability.RESOLVE_ALERTS,
                # Members of a device group share this runner, each retargeting it to its own app
                # (BE-0447); a real device drops it, since nothing installs a second build there.
                base.Capability.DEVICE_GROUP,
            }
        )
        | base.DEVICE_CONTROL_ALL
        # The runner's `/posture` route (BE-0582); a Simulator that is not a foldable fails at run time.
        | {base.Capability.DC_POSTURE}
        # The runner's `/orientation` routes (BE-0585).
        | {base.Capability.DC_ORIENTATION}
        | base.IOS_PERMISSION_CAPABILITIES
        | base.SIMCTL_EVIDENCE_CAPABILITIES
        | IOS_PRESS_KEY_CAPABILITIES
    )

    def __init__(
        self,
        *,
        transport: TransportFn | None = None,
        host: str = "127.0.0.1",
        port: int = 0,
        token: str | None = None,
        runner_alive: Callable[[], bool] | None = None,
        on_stall: Callable[[], None] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        device_os: DeviceOS | None = None,
        is_real_device: bool = False,
        zorder: ZOrderSource | None = None,
        url_schemes: UrlSchemeSource | None = None,
        touch_monitor: TouchVerdictSource | None = None,
        step_execution: StepExecution = DEFAULT_STEP_EXECUTION,
    ) -> None:
        # Whether this drives a real iPhone rather than a Simulator (`runsOn.ios.kind: device`).
        # Read only by `app_crash_signal`, which scopes itself out on one: a real device jetsam-kills
        # a foreground app under memory pressure, so `notRunning` there is not the proof it is on the
        # Simulator — and its crash reports never reach this host to be attached anyway (BE-0424).
        self.is_real_device = is_real_device
        # The parsed OS version of the device this drives (BE-0358), or None when the environment
        # could not name one. Nothing here branches on it yet — it exists so a driver-level failure
        # can name the OS it happened on, and so the first genuinely per-OS decision has one route
        # to read. Set per construction, not per lease, so it follows a mid-run device replacement
        # instead of going stale.
        self.device_os = device_os
        # Judges whether each synthesized touch reached the app (BE-0462); None on a real device,
        # whose log does not reach the host the same way.
        self._touch_monitor = touch_monitor
        # Where a single tap resolves (BE-0409, `step_execution.py`). Whether this runner serves the
        # executor that needs is asked once, on the first tap sent there, and kept.
        self._step_execution = step_execution
        self._runner_executes_taps: bool | None = None
        if transport is not None:
            # A test fake serves both roles: it has no BE-0207 retry to distinguish away.
            self._transport = transport
            self._probe_transport = transport
        else:
            # `runner_alive` lets crash-recovery fail fast on a runner that cannot come back; the
            # environment supplies its liveness check, None keeps BE-0287's recovery. `on_stall` is
            # the environment's diagnostics capture (BE-0361), an observer of the same crash
            # declaration.
            self._transport, self._probe_transport = _http_transport(
                host, port, token=token, runner_alive=runner_alive, on_stall=on_stall
            )
        # Every `/tap` reply's own folded drain (BE-0407 Unit 6) that `drain_interruptions()` has not
        # yet reported, accumulated rather than replaced: the runner drains its store as part of
        # answering *every* `/tap` (`withDrain`, BajutsuKit), so two taps between one caller's drains
        # each contribute genuinely new, non-overlapping data, and neither may be dropped in favor of
        # the other. `carry.is_current` is the separate question of whether this carry is *still the
        # complete answer* — true only while the most recent driver call was that very tap; any other
        # call since (a query, a stale-retry's re-resolution, another actuation) may itself have let
        # something new interrupt, so `drain_interruptions()` must ask the wire and merge it with
        # what is already carried rather than trusting the carry alone. Tracked by wrapping
        # `self._transport` below rather than at each of `tap` / `double_tap` / `long_press` /
        # `tap_point`'s call sites, so every path to `/tap` — present and future — is covered by one
        # rule instead of several copies that could drift apart.
        self._drain_carry = _DrainCarry()
        _channel_transport = self._transport
        carry = (
            self._drain_carry
        )  # captured below instead of `self` — see `_DrainCarry`'s docstring
        driver_ref = weakref.ref(self)  # weak for the same reason

        def _tracking_transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
            reply = _channel_transport(method, path, body)
            # Anything but a read may turn the app, and `viewport()` can follow with no tree read
            # between (a `tapPoint` after a `tap`), so the cached screen size goes here. Dropping it
            # costs a round trip only to a caller that next asks for it.
            if method != "GET" and (driver := driver_ref()) is not None:
                driver.forget_viewport()
            if _is_resolving_read(method, path) or path == "/systemAlert/resolve":
                # A resolving read, and `/systemAlert/resolve` (Unit 3), drain the runner's whole
                # store into the reply, as `/tap` does, so they leave the carry just as current
                # (BE-0461 Unit 2). The flag drops first: a
                # reply that fails to parse has lost its records, and the next drain must then ask
                # the wire rather than trust a carry an earlier tap left current.
                carry.is_current = False
                carry.drained = carry.drained.merged_with(_parse_resolving_drain_fold(reply.raw))
                carry.is_current = True
                return reply
            if path not in _DRAIN_FOLDING_PATHS:
                # This call may itself have let something new interrupt, or (the stale-retry
                # re-resolution case) run *between* the tap the carry describes and its own retry, so
                # the carry can no longer stand alone as the complete answer — but it is not
                # discarded: `drain_interruptions()` still merges it with a fresh wire drain.
                carry.is_current = False
                return reply
            # `withDrain` (BajutsuKit) folds the runner's own drain into *every* `/tap` reply, and
            # `/scenario` folds it after its bundle (BE-0409), whatever its actuation status — a stale or not-hittable tap still ran the fold, since
            # an interruption can land mid-actuation regardless of whether the tap itself lands.
            # `None` (as opposed to a present-but-empty fold) means a runner that predates Unit 6 —
            # nothing to carry, and the wire must still be asked for this tap's own window too.
            fold = _parse_tap_drain_fold(reply.raw)
            if fold is None:
                carry.is_current = False
                return reply
            carry.drained = carry.drained.merged_with(fold)
            carry.is_current = True
            return reply

        self._transport = _tracking_transport
        # BE-0415: one more optional wrap, folded in only when a trace is already open at
        # construction time. `--trace-driver` is a whole-run flag, so a driver built while no trace
        # is open never traces for the rest of its lifetime either (including warm-resident reuse
        # across scenarios) — checked once here instead of per call.
        if tracing.current_trace() is not None:
            _traceable_transport = self._transport

            def _traced_transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
                ctx = tracing.current_trace()
                if ctx is None:
                    return _traceable_transport(method, path, body)
                started_at = time.time()
                t0 = time.perf_counter()
                response: dict[str, Any] | None = None
                try:
                    reply = _traceable_transport(method, path, body)
                    detail: dict[str, Any] = {}
                    if method == "POST":
                        detail["status"] = reply.status
                    if reply.phases_ms:
                        detail["phases_ms"] = reply.phases_ms
                    response = detail or None
                    return reply
                finally:
                    ctx.record(
                        "transport",
                        f"{method} {path}",
                        started_at,
                        time.perf_counter() - t0,
                        response,
                    )

            self._transport = _traced_transport
        # Injectable so the stale re-resolution backoff (BE-0289) adds no wall time under test.
        self._sleep = sleep
        # The device screen size (BE-0326), fetched from the runner on demand and dropped whenever it
        # may have changed: see `forget_viewport`'s callers.
        self._screen: base.Point | None = None
        # What this driver actually actuated, drained per step by the run loop.
        self._actuations = ActuationLog()
        # The titles of the SpringBoard alerts the latest `system_alert_labels` read saw, from that
        # same `/systemAlert/query` reply, so the guard can tell apart two prompts sharing buttons
        # without a second cross-process query (`system_alert_titles`).
        self._alert_titles: list[str] = []
        # The raw `GET /elements` body behind the last query (`base.RawSourceProvider`, the `rawTree`
        # capture kind), kept undecoded: `last_raw_source()` is read only on the rare step that actually
        # requests `rawTree` capture, so decoding here on every query — the common, capture-off case —
        # would be pure waste. None until the first read. No `parsed_input`: unlike adb's resident
        # channel, nothing here narrows the runner's own reply before it becomes `elements`.
        self._raw_bytes: bytes | None = None
        # The reply behind the last tree read, so a resolving read can take its two flags off it.
        self._last_tree_reply: _Reply | None = None
        # The in-app responder that measures `nativeZ` (BE-0355). None when the run allocated no
        # port, or when the app never links BajutsuKit — either way every element keeps `None`.
        self._zorder = zorder
        # The apps of the open `app:` blocks, innermost last (`enter_app` not yet matched by
        # `leave_app`): the app an `openUrl` goes to (BE-0487). While any is open, the z-order
        # responder, which lives in the test target, goes unasked: its positions
        # describe the wrong tree — and asking them hits a suspended process: the queued requests,
        # answered on resume, killed a backgrounded showcase app with SIGPIPE
        # (measured in the BE-0430 misc/ios-home-screen-widget-feasibility.md note).
        self._entered_apps: list[str] = []
        # What the receiving app's build declares as its URL schemes (BE-0487); None when the
        # environment wired no source, which leaves `open_url` with the runner's verdict alone.
        self._url_schemes = url_schemes
        # The app this driver addresses on a runner a device group shares (BE-0447), None while it
        # drives the runner alone. Set by `bind_to_member`, which also turns on the front check.
        self._member_bundle: str | None = None

    def bind_to_member(self, bundle_id: str, target: RunnerTarget) -> None:
        """Address *bundle_id* on a runner other device-group members share (BE-0447).

        Every request first retargets the runner's base app to *bundle_id* when *target* says another
        member was the last to address it — `/app/target`, which activates nothing, so the scenario's
        own `foreground` steps stay the only way the app in front changes. Every read then checks
        that this app is the one in front (`AppNotInFront` otherwise), so no step resolves a selector
        against another member's tree.
        """
        inner = self._transport

        def _member_transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
            # `/health` asks about the runner, not an app, and the crash-recovery layer passes it
            # straight through; a retarget ahead of it would route the probe through recovery.
            if path != "/health" and target.current != bundle_id:
                _post_target(inner, bundle_id)
                target.current = bundle_id
            return inner(method, path, body)

        self._transport = _member_transport
        self._member_bundle = bundle_id

    def retarget(self, bundle_id: str) -> None:
        """Point the runner's base app at *bundle_id*, activating nothing (`/app/target`, BE-0447)."""
        _post_target(self._transport, bundle_id)

    def app_state(self) -> str:
        """The addressed app's process state as the runner reports it (`/app/state`)."""
        return str(self._transport("POST", "/app/state", {}).app_state)

    # --- the channel ---

    def _query_with_handles(
        self, *, apply_native_z: bool = True, path: str = "/elements"
    ) -> tuple[list[base.Element], dict[int, str]]:
        """A snapshot plus a map from each element's object identity to its handle.

        Keyed by `id()` of the returned dicts: `resolve_unique` returns one of these very objects, so
        the resolved element's handle is an O(1) identity lookup — the element is acted on by the
        exact handle the runner minted for it, never re-resolved on the runner side.

        Args:
            apply_native_z: Whether to pay the `/zorder` round trip (BE-0407 Unit 10). `nativeZ` is
                diagnostic only — nothing in selector resolution reads it (`resolve_unique`'s
                `_collapse_identical_duplicates` deliberately omits it) — so a caller that only
                resolves a handle to act on and discards the rest of the tree gains nothing from it.
                `False` for those internal resolutions; `True` (the default) for `query()`, whose
                result reaches evidence and the serve read API.
            path: The tree route, carrying `resolveAlerts` for a resolving read (BE-0461).
        """
        if self._member_bundle is not None and (state := self.app_state()) != "runningForeground":
            # Another member's app holds the screen: raised, never read as an empty tree, so no
            # check can pass on a screen it was not looking at (BE-0447).
            raise base.AppNotInFront(
                f"{self._member_bundle} is not in front (its state is {state}) — bring it up with a "
                "foreground step addressed to its target"
            )
        reply = self._transport("GET", path, None)
        # An app that rotates itself sends no `/orientation`, so a changed tree is the host's only
        # sign of a turn it made unprompted (BE-0326). An unchanged one costs no round trip.
        if reply.raw != self._raw_bytes:
            self.forget_viewport()
        self._raw_bytes = reply.raw
        self._last_tree_reply = reply
        elements, handles = self._parse_elements(reply)
        if apply_native_z:
            self._apply_native_z(elements)
        return elements, handles

    def _apply_native_z(self, elements: list[base.Element]) -> None:
        """Fill each element's `nativeZ` from the app's own reading of where it sits (BE-0355).

        Read here rather than in `_to_element` because the answer comes from a second channel — the
        app itself, not the runner — and must be asked for the same moment this query describes.
        An identifier the runner reports more than once names no single element, so it takes no
        position: the alternative is handing one element another's reading, which is exactly the
        wrong-but-authoritative value this field exists to avoid.
        """
        if self._zorder is None or self._entered_apps:
            return
        with tracing.traced_call("transport", "GET /zorder"):
            positions = self._zorder.positions()
        if not positions:
            return
        seen: dict[str, int] = {}
        for el in elements:
            identifier = el["identifier"]
            if identifier is None:
                continue
            seen[identifier] = seen.get(identifier, 0) + 1
        for el in elements:
            identifier = el["identifier"]
            if identifier is None or seen.get(identifier, 0) != 1:
                continue
            el["nativeZ"] = positions.get(identifier)

    @staticmethod
    def _parse_elements(reply: _Reply) -> tuple[list[base.Element], dict[int, str]]:
        """Turn a runner element reply into elements plus an identity→handle map (BE-0105).

        Shared by the app-tree query (`/elements`) and the SpringBoard alert query
        (`/systemAlert/query`, BE-0316): both mint a handle per element the same way, so both feed
        `resolve_unique` and then act by the exact handle the runner minted.
        """
        elements: list[base.Element] = []
        handles: dict[int, str] = {}
        for item in reply.elements or []:
            handle = item.get("handle")
            if not handle:  # a missing handle is a malformed response, not a coercible empty string
                raise XcuitestChannelError(f"runner returned an element without a handle: {item!r}")
            el = _to_element(item)
            elements.append(el)
            handles[id(el)] = str(handle)
        return elements, handles

    def _resolve_handle(self, sel: base.Selector) -> tuple[str, base.Element]:
        """Resolve *sel* to a unique element Python-side; return its snapshot handle and the element.

        The element travels with the handle so the caller can record what it actuated without paying a
        second `/elements` round trip for the same resolution.

        Raises:
            ElementNotFound: Nothing matched.
            AmbiguousSelector: Several elements matched, with no `index` to disambiguate. Both are
                raised before any actuation request is sent.
        """
        elements, handles = self._query_with_handles(apply_native_z=False)
        el = base.resolve_unique(elements, sel)
        return handles[id(el)], el

    def _actuate(
        self,
        path: str,
        body: Mapping[str, Any],
        sel: base.Selector,
        *,
        gesture: str,
        element: base.Element,
        substitution: str | None = None,
    ) -> None:
        # A `stale` reply means the handle no longer maps to a live element, from one of two
        # pre-actuation points: the runner's `store.lookup` returns `stale` before touching anything
        # when the screen re-snapshotted, or the interaction itself raised an element-resolution
        # failure ("No matches found") that the runner catches and reports as `stale`
        # (Router.onMainCatching). Both precede event synthesis — XCUITest resolves the element, and
        # raises if it is gone, *before* it synthesizes the tap/gesture — so re-issuing cannot
        # double-actuate. Re-query and re-actuate while the same selector still resolves uniquely
        # (BE-0289). Zero/many matches raise ElementNotFound / AmbiguousSelector out of
        # `_resolve_handle` and fail immediately, spending no further attempts.
        request: dict[str, Any] = dict(body)
        attempt = 1
        drops = 0
        while True:
            # Recorded per attempt, before the transport answers: a step that failed to actuate still
            # shows what it aimed at, and a stale-retried gesture shows both the element that went
            # stale and the one that was finally actuated. `points` stays empty — the runner picks the
            # touch point on the far side of the handle, so the driver has no coordinate to state.
            self._actuations.record(
                Actuation(
                    gesture=gesture,
                    via="handle",
                    unit=_UNIT,
                    frame=element["frame"],
                    target=element["identifier"],
                    duration_s=_as_float(body.get("duration")),
                    scale=_as_float(body.get("scale")),
                    radians=_as_float(body.get("radians")),
                    substitution=substitution,
                )
            )
            reply = self._transport("POST", path, request)
            # Stamp the attempt just recorded with the runner's answer, so a stale-retried gesture
            # does not leave several identical records with nothing saying which one landed.
            self._actuations.settle(reply.status == _OK)
            if reply.status == _OK:
                if not self._dropped(reply):
                    return
                drops += 1
                self._raise_unless_reissuable(path, drops, request)
                continue
            if reply.status == _STALE:
                if attempt == _STALE_MAX_ATTEMPTS:
                    raise base.ElementNotFound(f"element vanished (stale handle): {sel!r}")
                if attempt > 1:
                    # The first retry re-queries at once (BE-0407 Unit 12): the re-query below is
                    # itself a wait, on a screen that may already have settled by the time the
                    # `stale` reply came back, so a fixed sleep first only adds wall time. A second
                    # stale in a row is different — the same re-query just failed to catch up once
                    # already — so backoff still applies from here on.
                    self._sleep(_STALE_BACKOFF_BASE_SECONDS * 2 ** (attempt - 1))
                attempt += 1
                request["handle"], element = self._resolve_handle(sel)
                continue
            if reply.status == _NOT_FOUND:
                raise base.ElementNotFound(f"no actuatable element for: {sel!r}")
            if reply.status == _NOT_HITTABLE:
                # Distinct from `_STALE`: the element is live and correctly resolved, but XCTest's own
                # `isHittable` refuses it (covered by another element, or offscreen) — not a race to
                # retry here, so it surfaces once as a tappability failure. Any bounded recovery
                # (a scroll) happens above the driver, in the orchestrator.
                raise base.ElementNotTappable(f"element resolved but not hittable: {sel!r}")
            if reply.status == _VALUE_NOT_FOUND:
                # `setPickerValue` alone returns this, and its request body carries the value, so the
                # failure names what never landed without threading it through every other actuation.
                # A `SelectorError`, like `select_option`'s absent-option raise on the web backend, so
                # the run loop's existing selector-failure handling covers it.
                raise base.ElementNotFound(
                    f"picker wheel has no value {request.get('value')!r}: {sel!r}"
                )
            # Any other status (e.g. an "error" from a 500 / malformed response) is a runner failure,
            # not a test outcome — fail loudly rather than masking it as element-not-found.
            raise XcuitestChannelError(
                f"runner error actuating {path} (status={reply.status}): {sel!r}"
            )

    def _post_touch(self, path: str, body: Mapping[str, Any], *, record: Actuation) -> _Reply:
        """POST a request that synthesizes a touch, re-issuing one the Simulator dropped (BE-0462).

        *record* is the actuation logged once per send, so a re-issue shows beside the drop that
        caused it. A reply that is not `ok` comes back for the caller to read.

        Raises:
            TouchNotDelivered: The touch was dropped and may not, or may no longer, be re-issued.
        """
        drops = 0
        while True:
            # The log stamps the send instant on its own copy, so each send gets its own.
            self._actuations.record(record)
            reply = self._transport("POST", path, body)
            if reply.status != _OK or not self._dropped(reply):
                return reply
            drops += 1
            self._raise_unless_reissuable(path, drops, body)

    def _dropped(self, reply: _Reply) -> bool:
        """Whether the monitor saw this reply's touch dropped, noting the verdict on its record."""
        return self._touch_dropped(reply.synthesis_id)

    def _touch_dropped(self, synthesis_id: str | None) -> bool:
        if self._touch_monitor is None or synthesis_id is None:
            return False
        verdict = self._touch_monitor.verdict(synthesis_id)
        self._actuations.judge(verdict)
        return verdict == "dropped"

    def _raise_unless_reissuable(self, path: str, drops: int, body: Mapping[str, Any]) -> None:
        # The verdict covers a double tap's whole window, so one of its two taps may already have
        # reached the app, and sending it again would act once more (BE-0462).
        multi_tap = int(body.get("taps", 1) or 1) > 1
        # A held finger is delivered before the drop can follow it, so the app's long press may have
        # fired by the time the touch is cancelled (BE-0462).
        held = body.get("duration") is not None
        reissuable = path in _REISSUABLE_PATHS and not multi_tap and not held
        if reissuable and drops <= _MAX_REISSUES:
            _logger.warning("the Simulator dropped the touch of %s; sending it again", path)
            return
        if multi_tap:
            sent = "and a double tap is not sent twice"
        elif held:
            sent = "and a long press is not sent twice"
        elif path in _REISSUABLE_PATHS:
            sent = f"{drops} times in a row"
        else:
            sent = "and a continuous gesture is not sent twice"
        raise base.TouchNotDelivered(
            f"the iOS Simulator dropped this touch ({path}) {sent}: backboardd discarded it before "
            "the app received it (BE-0462)"
        )

    def _confirm(self, drained: base.DrainedInterruptions) -> base.DrainedInterruptions:
        """Mark each answer whose every touch was dropped, so the run never claims it (BE-0462)."""
        monitor = self._touch_monitor
        if monitor is None:
            return drained

        verdict = monitor.verdict  # bound here: the closure below would lose the None narrowing

        def lost(ids: list[str]) -> bool:
            return bool(ids) and all(verdict(i) == "dropped" for i in ids)

        return replace(
            drained,
            unconfirmed_taps=frozenset(
                i for i in range(len(drained.tapped)) if lost(drained.tapped_ids_of(i))
            ),
            unconfirmed_banners=frozenset(
                i for i in range(len(drained.banners)) if lost(drained.banner_ids_of(i))
            ),
        )

    # --- Driver Protocol ---

    def drain_actuations(self) -> Drained:
        """The concrete actuations performed since the last drain (`ActuationReporter`)."""
        return self._actuations.drain()

    def last_raw_source(self) -> base.RawSource | None:
        """The raw `GET /elements` body behind the last query (`base.RawSourceProvider`).

        Decoded here, not at query time: this is read only on the rare step that requests `rawTree`
        capture, so paying the decode on every query — the common, capture-off case — would be waste.
        """
        if self._raw_bytes is None:
            return None
        return base.RawSource(text=self._raw_bytes.decode("utf-8"), suffix=".json")

    def query(self) -> list[base.Element]:
        elements, _ = self._query_with_handles()
        return elements

    def query_resolving(
        self, mode: base.ResolveMode, *, force_check: bool = False
    ) -> base.ResolvingRead:
        """Answer the alert the pushed policy names, then read the tree (BE-0461 Unit 4).

        The records the reply drained already sit in `_drain_carry` (`_tracking_transport`), so the
        drain that consumes them reports each once; they are returned here for the caller to read.
        """
        path = f"/elements?resolveAlerts={mode}" + ("&forceCheck=true" if force_check else "")
        elements, _ = self._query_with_handles(path=path)
        reply = self._last_tree_reply
        assert reply is not None  # set by the read just above
        # Decoded once, with the records checked, so a malformed reply raises the channel error
        # rather than a JSON one; the tree itself is the whole body, so a decode is not free.
        body = _resolving_body(reply.raw)
        drained = _drain_fold(body)
        return base.ResolvingRead(
            elements=elements,
            drained=drained,
            springboard_checked=body.get("springboardChecked") is True,
            withheld=body.get("withheld") is True,
        )

    def resolve_system_alert(self, labels: Sequence[str]) -> base.SystemAlertResolution:
        """Answer the SpringBoard alert by policy while it still offers *labels* (BE-0461 Unit 3).

        Raises:
            XcuitestChannelError: The runner answered with no known status (a build predating the
                route answers 404), or without its records.
        """
        reply = self._transport("POST", "/systemAlert/resolve", {"labels": list(labels)})
        if reply.status not in _RESOLVE_STATUSES:
            raise XcuitestChannelError(
                f"resolving a system alert failed (status={reply.status}); "
                "rebuild the runner (make runner-build)"
            )
        return base.SystemAlertResolution(
            status=cast("base.SystemAlertResolutionStatus", reply.status),
            drained=_parse_resolving_drain_fold(reply.raw),
        )

    def tap(
        self,
        sel: base.Selector,
        *,
        timeout: float | None = None,  # noqa: ARG002  # css only; preflight keeps it off here (BE-0525)
    ) -> None:
        if self._runner_resolves(sel):
            self._tap_on_runner(sel)
            return
        handle, el = self._resolve_handle(sel)
        try:
            self._actuate("/tap", {"handle": handle}, sel, gesture="tap", element=el)
        except base.ElementNotTappable as refused:
            self._recover_refused_tap(sel, el, refused)

    def _recover_refused_tap(
        self, sel: base.Selector, el: base.Element, refused: base.ElementNotTappable
    ) -> None:
        # The runner also refuses a target whose center sits past the screen edge. A scroll fixes
        # that shape, so it goes straight to the orchestrator's recovery: redirecting to a child
        # still visible above the fold would tap a different control than the one the selector
        # named (the redirect is for a container inflated over an on-screen control, BE-0373).
        cx, cy = base.frame_center(el["frame"])
        vw, vh = self.viewport()
        if not (0.0 <= cx <= vw and 0.0 <= cy <= vh):
            raise refused
        self._tap_sole_reachable_descendant(sel, refused)

    def _runner_resolves(self, sel: base.Selector) -> bool:
        """Whether this tap goes to the runner as one `POST /scenario` (BE-0409).

        Decided from the configuration, the driver's own state, and *sel* alone, before anything is
        sent. A device-group member and an open `app:` block stay on the host: the member's front
        check runs on the host's read, and the executor reads the base app's tree alone.
        """
        if self._step_execution != "device":
            return False
        if self._member_bundle is not None or self._entered_apps:
            return False
        if host_reason(sel) is not None:
            return False
        self._require_step_executor()
        return True

    def _require_step_executor(self) -> None:
        """Refuse a runner whose `/scenario` predates the tap this driver sends it.

        Asked once per driver through `GET /health`, which touches no XCUITest state. A crash
        recovery restarts the same build, so the answer holds for the driver's life.

        Raises:
            XcuitestProtocolError: The runner states no `stepExecutor`, or another revision.
        """
        if self._runner_executes_taps is None:
            reply = self._transport("GET", "/health", None)
            try:
                revision = json.loads(reply.raw or b"{}").get("stepExecutor")
            except (json.JSONDecodeError, AttributeError):
                revision = None
            self._runner_executes_taps = revision == STEP_EXECUTOR_REVISION
        if not self._runner_executes_taps:
            raise XcuitestProtocolError(
                "driver.runner.stepExecution: device needs a runner whose /scenario taps as /tap "
                f"does (stepExecutor {STEP_EXECUTOR_REVISION}), and this runner states none; "
                "rebuild it (make runner-build) or set stepExecution: host"
            )

    def _tap_on_runner(self, sel: base.Selector) -> None:
        """`tap` as one `POST /scenario`: the runner resolves *sel* and taps it by its own handle.

        Every outcome raises what `_resolve_handle` and `_actuate` raise for it, with the same
        message, and the stale retry and the drop re-issue run the same loop, each attempt resolving
        afresh on the runner. A refused target takes the same redirect as the host path, which reads
        the tree on the host again.
        """
        request = tap_request(sel)
        attempt = 1
        drops = 0
        while True:
            sent_at = self._actuations.now()
            reply = self._transport("POST", "/scenario", request)
            step = read_tap_step(reply.raw) if reply.status == _OK else None
            if step is None:
                raise XcuitestChannelError(
                    f"runner error actuating /scenario (status={reply.status}): {sel!r}"
                )
            if (refused := resolution_error(step, sel)) is not None:
                raise refused
            el = step.element
            if el is not None:
                # Written once the runner names what it resolved, stamped with the send instant, so
                # the record reads as the host path's written before its `/tap`.
                self._actuations.record(
                    Actuation(
                        gesture="tap",
                        via="handle",
                        unit=_UNIT,
                        frame=el["frame"],
                        target=el["identifier"],
                        at=sent_at,
                    )
                )
                self._actuations.settle(step.status == _OK)
            if step.status == _OK and el is not None:
                if not self._touch_dropped(step.synthesis_id):
                    return
                drops += 1
                self._raise_unless_reissuable("/tap", drops, {})
                continue
            if step.status == _STALE and el is not None:
                if attempt == _STALE_MAX_ATTEMPTS:
                    raise base.ElementNotFound(f"element vanished (stale handle): {sel!r}")
                if attempt > 1:
                    self._sleep(_STALE_BACKOFF_BASE_SECONDS * 2 ** (attempt - 1))
                attempt += 1
                continue
            if step.status == _NOT_FOUND and el is not None:
                raise base.ElementNotFound(f"no actuatable element for: {sel!r}")
            if step.status == _NOT_HITTABLE and el is not None:
                self._recover_refused_tap(
                    sel,
                    el,
                    base.ElementNotTappable(f"element resolved but not hittable: {sel!r}"),
                )
                return
            raise XcuitestChannelError(
                f"runner error actuating /scenario (status={step.status}): {sel!r}"
            )

    def _tap_sole_reachable_descendant(
        self, sel: base.Selector, refused: base.ElementNotTappable
    ) -> None:
        """Tap the one reachable named descendant of a refused target, or re-raise naming the rest.

        iOS can report a container inflated over the control it wraps — a SwiftUI `Stepper` whose
        accessibility element spans its whole form row — and refuse a tap on the container while the
        control inside it is perfectly reachable. Where exactly one named descendant is reachable,
        there is no choice to make and the tap goes there. Where none or several are, there is a
        choice, so this re-raises rather than making it: an author cannot predict which of two
        equally reachable children a driver would pick, and picking one anyway is the guess prime
        directive 2 forbids. The message then names the candidates, so the author can select one
        directly instead of reading "not hittable" about an element plainly on screen.

        Scoped to `tap` on purpose. A long-press or a two-finger gesture redirected to a child is a
        different intent, not the same intent reaching its target.

        Raises:
            ElementNotTappable: Chained from *refused*, so the original refusal stays the cause.
        """
        elements, handles = self._query_with_handles(apply_native_z=False)
        # Re-resolved from a fresh tree rather than reusing the refused element: the refusal may have
        # been the first sign of a screen still settling, and a candidate list read off a stale
        # snapshot could offer an element that has since moved out of the container.
        target = base.resolve_unique(elements, sel)
        candidates = base.redirect_candidates(elements, target)
        if not candidates or len(candidates) > base.MAX_REDIRECT_CANDIDATES:
            raise refused
        # `redirect_candidates` only ever returns named elements, so the identifier is never None
        # here; binding it in the comprehension is what lets the selector below stay typed.
        reachable = [
            (el, name)
            for el in candidates
            if (name := el["identifier"]) is not None and self._is_hittable(handles[id(el)])
        ]
        if len(reachable) != 1:
            named = ", ".join(repr(el["identifier"]) for el in candidates)
            raise base.ElementNotTappable(
                f"element resolved but not hittable: {sel!r} — "
                f"{len(reachable)} of its {len(candidates)} named descendants are reachable "
                f"({named}), so none of them is the one this tap meant"
            ) from refused
        child, child_id = reachable[0]
        # Actuated by the child's own id, not the container's: `_actuate` re-resolves from `sel` on a
        # stale retry, and passing the container's selector would silently undo the redirect there.
        self._actuate(
            "/tap",
            {"handle": handles[id(child)]},
            {"id": child_id},
            gesture="tap",
            element=child,
            substitution="soleHittableDescendant",
        )

    def _is_hittable(self, handle: str) -> bool:
        """Whether the runner reports this handle reachable right now — the probe behind the redirect.

        Unlike `is_tappable`, this takes a handle already resolved from the caller's own snapshot, so
        the two never disagree about which element was asked about. A `stale` or `not-found` reply
        reads as unreachable: the candidate came from the very query this handle did, so either answer
        means the screen moved under the probe and the offer is no longer one to make.
        """
        reply = self._transport("POST", "/isHittable", {"handle": handle})
        if reply.status == _OK:
            return True
        if reply.status in (_STALE, _NOT_FOUND, _NOT_HITTABLE):
            return False
        raise XcuitestChannelError(f"runner error checking isHittable (status={reply.status})")

    def is_tappable(self, sel: base.Selector) -> bool:
        """Whether `sel` resolves to a unique element XCTest's own `isHittable` reports as reachable.

        A pure query, unlike `tap`/`double_tap`/`long_press`: it never actuates and never retries a
        `stale` reply, so a caller (the scroll-recovery loop) can call it repeatedly with no side
        effects, resolving fresh from the current screen every time. Not found means "not tappable"
        (`False`), matching every other backend's convention for a target not yet in the tree, rather
        than propagating; an ambiguous selector still raises `AmbiguousSelector` immediately, since
        occlusion is a different question from selector ambiguity. A `stale` handle (the screen
        changed between resolving and asking) also reads as `False` rather than retried, since the
        caller re-resolves fresh on its own next call. Any other status is a genuine runner/channel
        problem, not a test outcome, and raises loudly (`XcuitestChannelError`) exactly as `_actuate`
        does for the same class of reply, rather than being folded into a misleadingly clean `False`.
        """
        try:
            handle, _el = self._resolve_handle(sel)
        except base.AppNotInFront:
            raise  # another app's screen is never "not tappable here" (BE-0447)
        except base.ElementNotFound:
            return False
        reply = self._transport("POST", "/isHittable", {"handle": handle})
        if reply.status == _OK:
            return True
        if reply.status in (_STALE, _NOT_FOUND, _NOT_HITTABLE):
            return False
        raise XcuitestChannelError(
            f"runner error checking isHittable (status={reply.status}): {sel!r}"
        )

    def double_tap(
        self,
        sel: base.Selector,
        *,
        timeout: float | None = None,  # noqa: ARG002  # css only; preflight keeps it off here (BE-0525)
    ) -> None:
        handle, el = self._resolve_handle(sel)
        self._actuate("/tap", {"handle": handle, "taps": 2}, sel, gesture="doubleTap", element=el)

    def long_press(
        self,
        sel: base.Selector,
        duration: float,
        *,
        timeout: float | None = None,  # noqa: ARG002  # css only; preflight keeps it off here (BE-0525)
    ) -> None:
        handle, el = self._resolve_handle(sel)
        self._actuate(
            "/tap",
            {"handle": handle, "duration": duration},
            sel,
            gesture="longPress",
            element=el,
        )

    def tap_point(self, p: base.Point) -> None:
        # A raw coordinate tap (system alerts and the like), the one path with no element/handle.
        record = Actuation(gesture="tap", via="coordinate", unit=_UNIT, points=(p,))
        reply = self._post_touch("/tap", {"point": [p[0], p[1]]}, record=record)
        if reply.status != _OK:
            raise XcuitestChannelError(f"coordinate tap failed ({reply.status}) at {p}")

    def pinch(self, sel: base.Selector, scale: float) -> None:
        handle, el = self._resolve_handle(sel)
        self._actuate(
            "/gesture",
            {"handle": handle, "kind": "pinch", "scale": scale},
            sel,
            gesture="pinch",
            element=el,
        )

    def rotate(self, sel: base.Selector, radians: float) -> None:
        handle, el = self._resolve_handle(sel)
        self._actuate(
            "/gesture",
            {"handle": handle, "kind": "rotate", "radians": radians},
            sel,
            gesture="rotate",
            element=el,
        )

    def swipe(self, frm: base.Point, to: base.Point) -> None:
        record = Actuation(gesture="swipe", via="coordinate", unit=_UNIT, points=(frm, to))
        body = {"from": [frm[0], frm[1]], "to": [to[0], to[1]]}
        reply = self._post_touch("/swipe", body, record=record)
        if reply.status != _OK:
            raise XcuitestChannelError(f"swipe failed ({reply.status})")

    def viewport(self) -> base.Point:
        # The device screen size from the resident runner (BE-0326). The flattened element tree
        # excludes the app window and can hold buffered off-screen ScrollView children, so
        # `screen_size_from_elements` overshoots the screen — a `scroll` stop condition off that would
        # judge an off-screen center as on-screen and drive the gesture off-screen.
        if self._screen is None:
            reply = self._transport("GET", "/screen", None)
            if reply.status != _OK or reply.size is None:
                raise XcuitestChannelError(f"screen size unavailable ({reply.status})")
            self._screen = reply.size
        return self._screen

    def scroll(self, frm: base.Point, to: base.Point) -> None:
        # A non-inertial scroll (BE-0326): the resident runner's `/scroll` picks a speed the drag's
        # length can stop from (BE-0587), so the scroll view stops where the gesture left it rather
        # than flinging past the target — the contract the `scroll` action's bounded re-query loop
        # relies on. A plain `/swipe` lifts with residual velocity, so iOS carries the content onward.
        record = Actuation(gesture="scroll", via="coordinate", unit=_UNIT, points=(frm, to))
        body = {"from": [frm[0], frm[1]], "to": [to[0], to[1]]}
        reply = self._post_touch("/scroll", body, record=record)
        if reply.status != _OK:
            raise XcuitestChannelError(f"scroll failed ({reply.status})")

    def select_option(self, sel: base.Selector, option: str) -> None:  # noqa: ARG002  # Driver shape
        raise base.UnsupportedAction(
            "selectOption is web-backend-only, for a <select>; iOS has no native <select>"
        )

    def choose_files(self, sel: base.Selector, files: Sequence[base.UploadFile]) -> None:  # noqa: ARG002  # Driver shape
        raise base.UnsupportedAction(
            "chooseFiles is web-backend-only, for a file input; iOS has no file input to fill"
        )

    def read_attributes(
        self,
        reads: Sequence[tuple[base.Selector, str]],  # noqa: ARG002  # Driver shape
    ) -> list[str | None | base.SelectorError]:
        raise base.UnsupportedAction("attribute is web-backend-only; iOS has no HTML attributes")

    def query_css(
        self,
        css: Sequence[str],  # noqa: ARG002  # Driver shape
    ) -> list[list[base.Element] | base.SelectorError]:
        raise base.UnsupportedAction("css is web-only; iOS has no CSS selectors")

    def set_picker_value(self, sel: base.Selector, value: str) -> None:
        # Handle-based like `tap`, not coordinate-based like `swipe` / `drag` (BE-0356): the runner
        # calls `adjust(toPickerWheelValue:)` on the element XCTest already resolved, so the wheel
        # lands on the named row rather than wherever a drag of a guessed distance happens to stop.
        # `value` never reaches the actuation record — like a typed string, it can hold a resolved
        # secret (`drivers/actuation.py`).
        handle, el = self._resolve_handle(sel)
        self._actuate(
            "/setPickerValue",
            {"handle": handle, "value": value},
            sel,
            gesture="setPickerValue",
            element=el,
        )

    def select_photos(self, indices: list[int], *, timeout: float) -> None:
        """Pick the grid cells at `indices` from an open `PHPickerViewController`, then confirm.

        Every cell shares one identifier, `PXGGridLayout-Info`, disambiguated by ordinal `index` —
        the same "nth of multiple matches" mechanism `handle_system_alert` relies on for a
        SpringBoard button no author-assignable identifier ever names. Each is tapped by raw
        coordinate at its resolved frame's exact center (`base.frame_center`), not the ordinary
        handle-based `/tap` every other element uses: measured against this picker's grid, a
        handle-based tap is refused (`ElementNotTappable`) or reports the handle stale, while a
        coordinate tap at the same cell's exact frame center lands and registers the selection —
        a coordinate on the boundary shared with an adjacent cell can register that neighbor
        instead, which is why the exact center, not an arbitrary point in the frame, is used
        (roadmap item). Re-resolved fresh before every tap rather than once for the whole call:
        nothing about this recycled collection view guarantees a cell's frame stays put while an
        earlier index in the same call is still being tapped.

        Resolution is bounded by `timeout` (BE-0289's stale-retry spirit, applied pre-actuation
        rather than post-): observed on-device, a `PXGGridLayout-Info` query right after the
        picker presents can transiently find zero matches even though the grid is already visible
        — the collection view's cells can report as untyped `other` elements for a beat before
        their identifier syncs into the accessibility tree. `_resolve_grid_cell` re-queries until
        the selector resolves or `timeout` elapses, rather than failing on the first empty
        snapshot.
        """
        for i in indices:
            sel: base.Selector = {"id": "PXGGridLayout-Info", "index": i}
            el = self._resolve_grid_cell(sel, timeout=timeout)
            p = base.frame_center(el["frame"])
            record = Actuation(
                gesture="tap",
                via="coordinate",
                unit=_UNIT,
                points=(p,),
                frame=el["frame"],
                target=el["identifier"],
            )
            reply = self._post_touch("/tap", {"point": [p[0], p[1]]}, record=record)
            if reply.status != _OK:
                raise base.ElementNotFound(
                    f"coordinate tap failed (status={reply.status}) at {p} for {sel!r}"
                )
        self._confirm_photo_selection()

    def _resolve_grid_cell(self, sel: base.Selector, *, timeout: float) -> base.Element:
        """Re-query until `sel` resolves to exactly one element, or raise once `timeout` elapses.

        Only a zero-match `ElementNotFound` is retried — the transient case where the cell has not
        synced into the tree yet. An `AmbiguousSelector` (two-or-more matches) is a real,
        non-transient failure (prime directive 2: an ambiguous selector fails immediately rather
        than being retried into a guess) and propagates on the first query.

        The first attempt runs immediately, with no upfront sleep, mirroring `_actuate`'s BE-0289
        stale-retry (the re-query itself is the wait); `_GRID_CELL_POLL_SECONDS` only spaces
        attempts after a miss, capped so the last sleep never overshoots the deadline.
        """
        deadline = time.monotonic() + timeout
        while True:
            elements, _ = self._query_with_handles(apply_native_z=False)
            try:
                return base.resolve_unique(elements, sel)
            except base.ElementNotFound:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise
                self._sleep(min(_GRID_CELL_POLL_SECONDS, remaining))

    def _confirm_photo_selection(self) -> None:
        """Tap the picker's confirm control, resolved structurally rather than by its localized label.

        The picker's dismiss control carries the stable identifier `Cancel`; the confirm control
        carries none, only a label that changes with both locale and iOS version (`Done`, or a
        checkmark glyph on newer releases) — naming it by label would need a per-locale lookup the
        way `handle_system_alert` needs one for SpringBoard. Finding it by elimination inside the
        picker's own navigation bar instead needs no such table: the confirm control's identifier
        *absence*, not its label, is the stable fact.

        A single-selection grid (`selectionLimit == 1`) auto-confirms on the one tap above and
        dismisses the whole picker, so there is no confirm control left to tap — a no-op, not an
        error. Measured on-device (not just against the mocked unit tests below): once the picker
        is gone, the app's own screen can still have its own `navigationBar`-trait element (e.g. a
        `.navigationTitle`), and *that* bar's own non-`Cancel` content (its title text) would
        otherwise satisfy the same elimination this method uses for the picker's bar — mistakenly
        tapping the app's own UI instead of recognizing the picker already closed. So a
        `navigationBar` only counts as the picker's own when *that specific bar* contains a
        `Cancel` control, not merely when some `Cancel` exists anywhere in the snapshot: the single
        `/elements` query behind this method is an immediate, unsynchronized accessibility-tree
        read (`XCUIApplication.snapshot()`, chosen for its cost over the query path that would
        otherwise wait for the app to settle — see `XcuitestElementProvider.swift`), so a snapshot
        taken right after the auto-dismissing tap can land mid-transition, observing the picker's
        still-there `Cancel`-bearing bar *and* the app's own bar at once. Scoping candidates to only
        the bar(s) that themselves hold a `Cancel` keeps the app's own bar out of the count in that
        window too, not just once the picker's bar is fully gone.

        Not routed through `_actuate`: its stale-retry re-resolves from a `Selector`, and this
        control's resolution — elimination, not a field match — has no `Selector` to hand it. A
        static navigation-bar control is not the recycled-cell case that retry exists for (the
        `Cancel` measurement in the roadmap item confirms static chrome actuates fine on the first
        try), so a single query-then-tap, mirroring `handle_system_alert`'s own shape, is enough.
        """
        elements, handles = self._query_with_handles(apply_native_z=False)
        bars = base.find_all(elements, {"traits": ["navigationBar"]})
        cancels = base.find_all(elements, {"id": "Cancel"})
        picker_bars = [
            b for b in bars if any(base.contains(b["frame"], c["frame"]) for c in cancels)
        ]
        if not picker_bars:
            return
        # Containment is reflexive — a bar's own element sits inside its own frame just as its
        # children do — so a picker bar must be excluded from its own candidates by identity, not
        # merely by lacking a `Cancel` identifier (BE-0355's `id(el)` keying, reused). Candidates are
        # scoped to `picker_bars`' own frames specifically, not every `navigationBar` in the
        # snapshot, so the app's own bar never contributes one even while both are present at once.
        picker_bar_ids = {id(b) for b in picker_bars}
        picker_bar_frames = [b["frame"] for b in picker_bars]
        candidates = [
            el
            for el in elements
            if id(el) not in picker_bar_ids
            and el["identifier"] != "Cancel"
            and any(base.contains(frame, el["frame"]) for frame in picker_bar_frames)
        ]
        if len(candidates) != 1:
            raise base.ElementNotFound(
                "could not resolve the picker's confirm control by elimination: "
                f"{len(candidates)} non-Cancel candidate(s) in the navigation bar"
            )
        el = candidates[0]
        record = Actuation(
            gesture="tap", via="handle", unit=_UNIT, frame=el["frame"], target=el["identifier"]
        )
        reply = self._post_touch("/tap", {"handle": handles[id(el)]}, record=record)
        if reply.status != _OK:
            raise base.ElementNotFound(
                f"the picker's confirm control vanished before tap (status={reply.status})"
            )

    def handle_system_alert(self, sel: base.Selector, timeout: float) -> None:  # noqa: ARG002  # Driver shape
        # Query the alert once and tap the button `sel` names (BE-0316). The alert is out-of-process,
        # so the runner queries a second, on-demand `XCUIApplication` for `com.apple.springboard` and
        # mints a handle per alert button, exactly as it does for the app's own tree. Resolution
        # stays Python-side in `resolve_unique`, so the same zero / ambiguous / index discipline
        # every selector follows decides which button is tapped — no screenshot, no vision model.
        #
        # Waiting for the prompt to appear is no longer done here (BE-0406). It is a condition wait,
        # and the orchestrator owns those: `wait_for_system_alert` polls to the step's deadline and
        # drives the reactive guard between reads, which this loop could not — an alert the scenario
        # had declared held the screen for the whole call and the step failed for a prompt it never
        # saw. `timeout` stays on the signature so every backend keeps one shape; every caller now
        # passes zero.
        elements, handles = self._parse_elements(self._transport("POST", "/systemAlert/query", {}))
        buttons, _ = _split_alert_titles(elements)
        if not buttons:
            raise base.ElementNotFound(f"no system alert is showing: {sel!r}")
        el = base.resolve_unique(buttons, sel)
        # Handle-based like every other actuation here, and out of the app's own coordinate space, so
        # no point. `target` is usually unset: a SpringBoard button is addressed by visible label and
        # generally carries no identifier, and the label is a redaction risk the record won't take.
        record = Actuation(
            gesture="systemAlert",
            via="handle",
            unit=_UNIT,
            frame=el["frame"],
            target=el["identifier"],
        )
        reply = self._post_touch("/systemAlert/tap", {"handle": handles[id(el)]}, record=record)
        if reply.status != _OK:
            # The alert vanished between query and tap (dismissed itself, or the button moved off).
            raise base.ElementNotFound(
                f"system alert button vanished before tap (status={reply.status}): {sel!r}"
            )

    def system_alert_labels(self) -> list[str]:
        """The current SpringBoard alert's button labels, or [] when none is up (BE-0315).

        A single, non-blocking read reusing BE-0316's `/systemAlert/query` (the same route
        `handle_system_alert` resolves against) — the reactive guard reads it to decide whether a
        prompt is showing and which button its policy should tap. Unlabeled buttons are dropped:
        the policy resolves by visible label.
        """
        elements, _ = self._parse_elements(self._transport("POST", "/systemAlert/query", {}))
        buttons, self._alert_titles = _split_alert_titles(elements)
        return [label for b in buttons if (label := b["label"])]

    def system_alert_titles(self) -> list[str]:
        """The titles of the alerts the latest `system_alert_labels` read saw, [] when none.

        Read off that same reply rather than queried again, so a caller pairing the two pays one
        round trip. The reactive guard needs it for prompts whose buttons alone cannot tell them
        apart: Local Network and notifications both offer "Allow" / "Don't Allow".
        """
        return list(self._alert_titles)

    def app_crash_signal(self) -> str | None:
        """Whether the app under test has crashed, from `XCUIApplication.state` (BE-0424).

        `notRunning` answers "is it actually gone" directly, which the element tree cannot: an empty
        or unexpected tree is equally consistent with a system alert covering the app or a deliberate
        `background` step, while a backgrounded-but-alive app reports one of the running states here.

        Simulator only. On a real device (`runsOn.ios.kind: device`) the same `notRunning` can
        mean an OS memory-pressure kill instead, and there is no `.ips` report on this host to attach
        anyway — so this answers `None` outright, the same "cannot confirm" a backend with no signal
        at all gives, rather than misreading an OS kill as an app crash.

        A channel error is deliberately *not* swallowed into `None`: it surfaces as the existing
        `XcuitestRunnerCrashError`, a `BackendCrashError`, and propagates into the recovery path that
        already owns it. A route failing right after this step's own selector failure is ordinary
        contention, not evidence the channel is unrelated to this step.
        """
        if self.is_real_device:
            return None
        if self._transport("POST", "/app/state", {}).app_state != "notRunning":
            return None
        return "the app under test is no longer running (XCUIApplication.state == notRunning)"

    def notification_banner_frame(self) -> base.Frame | None:
        """The current foreground notification banner's own frame, or None when none is up (BE-0416).

        A single, non-blocking read against `/notificationBanner/query` — a different SpringBoard
        element than `/systemAlert/query` reads, so it never enumerates an alert as a banner or vice
        versa. The proactive guard (Units 2/3/8) polls this between interactions to clear a banner
        nothing is about to tap; at most one banner ever enumerates (iOS coalesces concurrent ones).
        """
        banners, _ = self._parse_elements(self._transport("POST", "/notificationBanner/query", {}))
        return banners[0]["frame"] if banners else None

    def set_interruption_policy(
        self,
        rules: Sequence[tuple[frozenset[str], str, frozenset[str]]],
        governs: bool,
        *,
        in_tree_rules: Sequence[tuple[frozenset[str], str, frozenset[str]]] = (),
        pacing: base.AlertPacing | None = None,
        scenario_start: bool = False,
    ) -> None:
        """Push the button policy the runner's interruption monitor applies.

        XCUITest resolves an alert that interrupts one of its interactions before synthesizing it,
        and with no monitor registered answers with the alert's own default button — granting a
        permission the scenario may have refused, with nothing in the report. The rules pushed here
        are the ones `AlertGuardConfig` already resolved from the scenario's own `rules`, so the
        choice stays on this side and the runner only applies it. `push_interruption_policy` sends
        only the rules this surface can actually meet: an alert raised inside the application's own
        process never interrupts an XCUITest interaction, so its rules are dropped (BE-0406).

        `governs` is true for any scenario whose system-alert guard is on, independent of whether
        any rule survived that drop — a real declaration filtered down to nothing this surface can
        act on is not the same as no declaration at all, and only the latter should keep the silent
        grant an absent monitor gives (BE-0406 Unit 2b).

        A rule's identifying labels are sent as a sorted list so the request is byte-stable across
        runs — the set is order-free, and a stable body keeps a replayed request comparable.

        The in-tree rules follow the native ones, each marked with its surface (BE-0461): the runner
        matches each surface's rules in the order they arrive, so appending keeps both orders. The
        runner answers them only inside a resolving `/elements`; its interruption monitor never
        matches one.
        """
        body: dict[str, object] = {
            "rules": [
                *(_policy_rule(rule, "native") for rule in rules),
                *(_policy_rule(rule, "inTree") for rule in in_tree_rules),
            ],
            "governs": governs,
        }
        if pacing is not None:
            body |= {
                "pollIntervalSeconds": pacing.poll_interval,
                "retapDelaySeconds": pacing.retap_delay,
                "maxTapsPerShowing": pacing.max_taps,
                "giveUpSeconds": pacing.give_up,
            }
        if scenario_start:
            body["scenarioStart"] = True
        reply = self._transport("POST", "/interruptionPolicy", body)
        if reply.status != _OK:
            # A runner that did not store the policy answers the next interrupting alert with
            # XCUITest's own default button, which is the silent grant this method exists to end —
            # and `_decode` turns a non-200 into a `status="error"` reply rather than raising, so a
            # runner build without this route (a stale `runner-build`, a mixed-version device) would
            # otherwise sail through and leave the store empty with no signal at all. Loud, like
            # every other write here.
            raise XcuitestChannelError(f"setting the interruption policy failed ({reply.status})")

    def drain_interruptions(self) -> base.DrainedInterruptions:
        """What the runner's interruption monitor tapped, declined and swiped away since the last drain.

        Whatever this driver's own `/tap` replies have already carried (`self._drain_carry`,
        BE-0407 Unit 6, accumulated by `_tracking_transport` in `__init__`) is never dropped, only
        ever reported and cleared here — the round trip below is skipped entirely exactly when the
        carry is still current (the most recent driver call was that very tap, so nothing could have
        interrupted since that the fold does not already cover); otherwise the wire is asked too, and
        the two are merged, since the carry may hold something from an earlier tap that a later query
        or retry made "no longer provably current" without making it any less real.
        """
        carry = self._drain_carry
        carried = carry.drained
        # Cleared only once the wire has answered, its fold parsed *and* the monitor judged it (a
        # dead log stream raises there): a drain that raises must leave the carry intact, or whatever
        # it held (a genuinely tapped/declined label the fold already captured) is gone from the
        # driver with nothing left to recover it from — exactly on the failure path where the
        # eventual report needs it most.
        if not carry.is_current:
            reply = self._transport("POST", "/interruptionPolicy/drain", {})
            # Kept on the carry before judging, because the runner has already forgotten it.
            carry.drained = carried.merged_with(_parse_drain_fold(reply.raw))
        confirmed = self._confirm(carry.drained)
        carry.is_current = False
        carry.drained = base.DrainedInterruptions.empty()
        return confirmed

    def dismiss_blocking_tip(self, tree: list[base.Element] | None = None) -> bool:
        """Dismiss a showing TipKit tip via its dismiss region; False when no tip is up.

        A tip is recognized by the dismiss scrim *and* the tip's own container together, so an app's
        own popover — a `confirmationDialog` installs the identical scrim — is left alone.

        Args:
            tree: A snapshot the caller already holds, used only to rule a tip out. Absence is the
                overwhelmingly common case and this is asked on every wait poll, so answering it off
                the caller's tree keeps a guarded wait's query count unchanged. A tip found there is
                still re-queried before acting: a handle is only valid from the snapshot that minted
                it, and *this* driver's `_query_with_handles` is what mints one.

        Returns:
            Whether a tip was found and dismissed.

        Raises:
            AmbiguousSelector: Several nodes claimed the dismiss region — a shape TipKit should never
                produce, so it fails loudly rather than picking one (prime directive 2). The
                container is only ever tested for presence, so several of those are not an error.
        """
        sel: base.Selector = {"id": _TIPKIT_DISMISS_REGION}
        if tree is not None and not _tip_is_up(tree):
            return False
        elements, handles = self._query_with_handles(apply_native_z=False)
        # Re-checked against the fresh tree either way: with no hint this is the only check, and with
        # one the tip may have closed itself in between (a plain False, not an error).
        if not _tip_is_up(elements):
            return False
        el = base.resolve_unique(elements, sel)
        try:
            self._actuate("/tap", {"handle": handles[id(el)]}, sel, gesture="tap", element=el)
        except base.ElementNotFound:
            # The tip closed itself between that snapshot and this tap — TipKit dismisses on its own
            # rules, so the window is a live race rather than a defect. "The tip is gone" is what a
            # caller asked about, so it reads as no dismissal, not as an error: raising here would
            # surface `PopoverDismissRegion` — an identifier no author wrote — as a wait's failure
            # reason, and would overwrite the real reason on the post-failure path. An
            # `AmbiguousSelector` from `resolve_unique` above still propagates.
            return False
        return True

    def back(self) -> None:
        # iOS has no hardware back: tap the OS navigation back button. Reuses `tap` rather than
        # re-issuing the actuate call (BE-0210).
        self.tap({"id": base.OS_BACK_BUTTON})

    def press_key(self, key: str, count: int) -> None:
        # The runner types the key's `XCUIKeyboardKey` on the app, `count` times (BE-0527).
        self._actuations.record(
            Actuation(gesture="pressKey", via="key", unit=_UNIT, key=key, count=count)
        )
        reply = self._transport("POST", "/pressKey", {"key": key, "count": count})
        if reply.status != _OK:
            raise XcuitestChannelError(f"pressKey {key} failed ({reply.status})")

    def goto(self, url: str) -> None:  # noqa: ARG002  # Driver shape
        # An iOS deep link is `openUrl` (BE-0487), not a `navigate` alias.
        raise base.UnsupportedAction("navigate is web-backend-only; iOS uses openUrl")

    def set_viewport(self, width: int, height: int, timeout: float) -> None:  # noqa: ARG002  # Driver shape
        raise base.UnsupportedAction("setViewport is web-backend-only; a device's screen is fixed")

    def open_url(self, url: str) -> None:
        """Hand *url* to the OS for the app the runner addresses, then wait for it in front (BE-0487).

        The runner calls `XCUIApplication.open(_:)` on the top of its app stack — the innermost
        `enter_app`'s, else the app under test — so the URL never goes to whichever app iOS would
        pick. A system dialog the URL raises is left up, for an `interrupts` entry or a
        `handleSystemAlert` step to answer.

        `open(_:)` delivers the URL straight to that app, whether or not the app declares the
        scheme, so a URL no tap on a link could bring there would pass. The declared schemes of the
        app's own build refuse such a URL before it is sent, where the environment can read them.

        Raises:
            SelectorError: The receiving app's build does not declare the URL's scheme, or the
                system refused the URL; the reason is then the runner's own message.
            ElementNotFound: The app never reached the foreground.
            UnsupportedAction: The device runs an iOS before 16.4, which has no `open(_:)`.
            XcuitestChannelError: Any other reply, a runner fault rather than a test outcome.
        """
        self._require_declared_scheme(url)
        self._actuations.record(Actuation(gesture="openUrl", via="url", unit=_UNIT))
        reply = self._transport("POST", "/app/openUrl", {"url": url})
        if reply.status == _OK:
            return
        if reply.status == _NOT_OPENED:
            reason = reply.reason or "the runner gave no reason"
            raise base.SelectorError(f"openUrl: the system did not open the URL: {reason}")
        if reply.status == _NOT_FOREGROUND:
            raise base.ElementNotFound("openUrl: the app did not reach the foreground")
        if reply.status == _UNSUPPORTED:
            raise base.UnsupportedAction("openUrl needs iOS 16.4 or later on the device")
        raise XcuitestChannelError(f"runner error opening a URL (status={reply.status})")

    def set_location(self, lat: float, lon: float) -> None:
        """Simulate the device's location through the runner's `XCUIDevice.location` (BE-0475).

        Reaches a Simulator and a real device alike. On a Simulator the value is device-wide and
        outlives the runner, like `simctl location set`, so the environment clears it per lease.

        Raises:
            UnsupportedAction: The device or the runner's toolchain predates `XCUIDevice.location`.
            XcuitestChannelError: Any other reply: the assignment raised in the runner, or the
                runner build predates the route (`XcuitestRouteMissingError`).
        """
        self._location("POST", {"lat": lat, "lon": lon})

    def clear_location(self) -> None:
        """Stop simulating the device's location, the environment's lease-start reset (BE-0475).

        Raises:
            UnsupportedAction: The device or the runner's toolchain predates `XCUIDevice.location`.
            XcuitestChannelError: Any other reply: the assignment raised in the runner, or the
                runner build predates the route (`XcuitestRouteMissingError`).
        """
        self._location("DELETE", None)

    def _location(self, method: str, body: Mapping[str, Any] | None) -> None:
        reply = self._transport(method, "/location", body)
        if reply.status == _OK:
            return
        if reply.status == _UNSUPPORTED:
            raise base.UnsupportedAction(
                "setLocation needs iOS 16.4 or later on the device and a runner built with "
                "Xcode 16.3 or later"
            )
        verb = "setting" if method == "POST" else "clearing"
        if reply.status == "error" and reply.raw and b"unknown endpoint" in reply.raw:
            raise XcuitestRouteMissingError(
                f"runner error {verb} the location: the runner predates the /location route; "
                "rebuild the runner (make runner-build)"
            )
        raise XcuitestChannelError(f"runner error {verb} the location (status={reply.status})")

    def set_orientation(self, orientation: str) -> base.OrientationReading:
        """Rotate the device through the runner's `XCUIDevice.orientation` (BE-0585).

        Args:
            orientation: One of the four `setOrientation` values.

        Returns:
            What the runner read back after the assignment. The app may not have followed yet.

        Raises:
            XcuitestChannelError: A failed reply, or a runner build that predates the route
                (`XcuitestRouteMissingError`).
        """
        return self._orientation("POST", {"orientation": orientation})

    def get_orientation(self) -> base.OrientationReading:
        """The device orientation and app window size, read through the runner (BE-0585).

        Raises:
            XcuitestChannelError: As for `set_orientation`.
        """
        return self._orientation("GET", None)

    def forget_viewport(self) -> None:
        """Drop the cached screen size, which a rotation swaps, the app's own included (BE-0585)."""
        self._screen = None

    def _orientation(self, method: str, body: Mapping[str, Any] | None) -> base.OrientationReading:
        reply = self._transport(method, "/orientation", body)
        # Dropped on every reply: the rotation can still be running when an earlier one is read.
        self.forget_viewport()
        if reply.status == _OK:
            try:
                raw = json.loads(reply.raw or b"")
                return base.OrientationReading(
                    str(raw["orientation"]),
                    float(raw["width"]),
                    float(raw["height"]),
                    bool(raw.get("foldable", False)),
                    None if (ui := raw.get("interfaceOrientation")) is None else str(ui),
                    bool(raw.get("turnsUpsideDown", False)),
                )
            except (ValueError, KeyError, TypeError) as exc:
                raise XcuitestChannelError(
                    f"runner answered a malformed orientation: {exc}"
                ) from exc
        if reply.status == "error" and reply.raw and b"unknown endpoint" in reply.raw:
            raise XcuitestRouteMissingError(
                "setOrientation failed: the runner predates the /orientation route; "
                "rebuild the runner (make runner-build)"
            )
        reason = reply.reason or f"status={reply.status}"
        raise XcuitestChannelError(f"runner error rotating the device ({reason})")

    def set_posture(self, angle: float) -> float:
        """Pose the hinge of a foldable Simulator through the runner's `XCUIDevice.hinge` (BE-0582).

        Args:
            angle: The hinge angle in degrees, 0 (closed) to 180 (fully open).

        Returns:
            The angle the runner read back after the assignment, in degrees.

        Raises:
            UnsupportedAction: The device has no hinge, its iOS runtime predates the hinge setter
                (iOS 27.3), or the runner's toolchain predates `XCUIHinge`.
            XcuitestChannelError: Any other reply, or a runner build that predates the route
                (`XcuitestRouteMissingError`).
        """
        return self._posture("POST", "/posture", {"angle": angle})

    def get_posture(self) -> float:
        """The hinge angle of a foldable Simulator in degrees, read through the runner (BE-0582).

        Raises:
            UnsupportedAction: As for `set_posture`.
            XcuitestChannelError: As for `set_posture`.
        """
        return self._posture("GET", "/posture", None)

    def set_posture_hid(self, angle: float) -> float:
        """Pose the hinge by sending the HID event Device Hub sends, from inside the Simulator (BE-0582).

        For the runtimes whose `XCUIDevice.hinge` setter is unsupported. A long jump is swept by
        the runner, so the reply can come back before the layout has followed.

        Args:
            angle: The hinge angle in degrees, 0 (closed) to 180 (fully open).

        Returns:
            The angle CoreMotion read back once the event was sent, in degrees.

        Raises:
            UnsupportedAction: The device has no hinge, or the runtime lacks a symbol the private
                interface needs.
            XcuitestChannelError: Any other reply, or a runner build that predates the route
                (`XcuitestRouteMissingError`).
        """
        return self._posture("POST", "/posture/hid", {"angle": angle})

    def get_posture_hid(self) -> float:
        """The hinge angle in degrees as CoreMotion's angle manager reports it (BE-0582).

        Raises:
            UnsupportedAction: As for `set_posture_hid`.
            XcuitestChannelError: As for `set_posture_hid`.
        """
        return self._posture("GET", "/posture/hid", None)

    def _posture(self, method: str, path: str, body: Mapping[str, Any] | None) -> float:
        reply = self._transport(method, path, body)
        if reply.status == _OK:
            try:
                return float(json.loads(reply.raw or b"")["angle"])
            except (ValueError, KeyError, TypeError) as exc:
                raise XcuitestChannelError(f"runner answered a malformed posture: {exc}") from exc
        if reply.status == _UNSUPPORTED:
            needs = (
                "a foldable Simulator on a runtime that exposes the HID events"
                if path == "/posture/hid"
                else "a foldable Simulator on the iOS 27.3 runtime and a runner built with "
                "Xcode 27.3 or later"
            )
            raise base.UnsupportedAction(
                f"setPosture needs {needs}: {reply.reason or 'the runner gave no reason'}"
            )
        if reply.status == "error" and reply.raw and b"unknown endpoint" in reply.raw:
            raise XcuitestRouteMissingError(
                f"runner error posing the hinge: the runner predates the {path} route; "
                "rebuild the runner (make runner-build)"
            )
        reason = reply.reason or f"status={reply.status}"
        raise XcuitestChannelError(f"runner error posing the hinge ({reason})")

    def _require_declared_scheme(self, url: str) -> None:
        # `http` and `https` reach an app through its associated domains, which no `Info.plist`
        # lists, so their absence from the declared schemes proves nothing.
        scheme = urlsplit(url).scheme.lower()
        if self._url_schemes is None or scheme in ("http", "https"):
            return
        bundle_id = self._entered_apps[-1] if self._entered_apps else self._member_bundle
        declared = self._url_schemes(bundle_id)
        if declared is None or scheme in declared:
            return
        # On a real device the build is the configured one, which nothing compared with the device's,
        # so the reason names it: a stale `.app` must not read as a fault of the app.
        source = (
            "; read from the build at subject.path, which may differ from the one on the device"
            if self.is_real_device
            else ""
        )
        raise base.SelectorError(
            f"openUrl: {bundle_id or 'the app under test'} does not declare the URL scheme "
            f"{scheme!r}, so the system would not route the URL to it "
            f"(declared: {', '.join(sorted(declared)) or 'none'}{source})"
        )

    def type_text(self, text: str) -> None:
        # `text` is deliberately absent from the record — not even its length (see `actuation.py`).
        self._actuations.record(Actuation(gesture="typeText", via="focused", unit=_UNIT))
        reply = self._transport("POST", "/type", {"text": text})
        if reply.status != _OK:
            raise XcuitestChannelError(f"type failed ({reply.status})")

    def delete_text(self, count: int) -> None:
        # A run of backspaces on the focused field (BE-0265); XCUIElement types the delete key natively.
        self._actuations.record(Actuation(gesture="deleteText", via="focused", unit=_UNIT))
        reply = self._transport("POST", "/deleteText", {"count": count})
        if reply.status != _OK:
            raise XcuitestChannelError(f"deleteText failed ({reply.status})")

    def select_all(self, sel: base.Selector) -> None:
        # Through the edit menu's Select All, not Cmd+A: Cmd+A stops working on a Simulator once
        # another process writes the pasteboard, until SpringBoard restarts (BE-0493).
        self._select_all(sel, self._edit_menu_label_counts(), "select")

    def copy_selection(self, sel: base.Selector) -> None:
        # Through the edit menu's Copy, not Cmd+C, for the same reason as `select_all`. The menu the
        # `select` step left up is not reused: nothing in a later step can reopen a menu for a
        # selection that still exists, so this selects the field again and taps the Copy item that
        # replaces the Select All one. `select` only ever selects everything, and every step that
        # could change the field ends the selection, so this reproduces the selection it made.
        baseline = self._edit_menu_label_counts()
        self._select_all(sel, baseline, "copy")
        label = self._new_edit_menu_label(
            COPY_MENU_LABELS, baseline, _EDIT_MENU_TIMEOUT, "Copy", lower=False
        )
        if label is None:
            raise base.ElementNotFound(
                f"copy: the menu that replaced Select All showed no new Copy item within "
                f"{_EDIT_MENU_TIMEOUT:g}s (a toolkit that draws its own selection toolbar may offer "
                f"none); edit-menu labels on screen: {self._edit_menu_labels_on_screen()}"
            )
        self._tap_edit_menu_item(label, item="Copy", step="copy")

    def paste(self, sel: base.Selector) -> None:
        # Through the edit menu, not Cmd+V, which pastes nothing from another process's clipboard
        # (see `paste_menu`). Each gesture records its own actuation.
        baseline = self._edit_menu_label_counts()
        label = self._raise_edit_menu_item(sel, PASTE_MENU_LABELS, "Paste", baseline)
        if label is None:
            # A menu an earlier step left up has left by now, so a Paste label still counted in the
            # baseline stayed on screen: app content, which hides the menu's own item from the count.
            stayed = sorted(lb for lb in PASTE_MENU_LABELS if baseline[lb])
            cause = (
                f"a Paste label already on screen before the gesture stayed there ({stayed})"
                if stayed
                else "empty clipboard, or a field that offers no paste"
            )
            raise base.ElementNotFound(
                f"paste: the edit menu showed no new Paste item within "
                f"{_EDIT_MENU_TIMEOUT:g}s ({cause}); edit-menu labels on screen: "
                f"{self._edit_menu_labels_on_screen()}"
            )
        self._tap_edit_menu_item(label, item="Paste", step="paste")

    def _select_all(self, sel: base.Selector, baseline: Counter[str], step: str) -> None:
        label = self._raise_edit_menu_item(sel, SELECT_ALL_MENU_LABELS, "Select All", baseline)
        if label is None:
            raise base.ElementNotFound(
                f"{step}: the edit menu showed no new Select All item within "
                f"{_EDIT_MENU_TIMEOUT:g}s (an empty field offers none); edit-menu labels on "
                f"screen: {self._edit_menu_labels_on_screen()}"
            )
        self._tap_edit_menu_item(label, item="Select All", step=step)

    def _raise_edit_menu_item(
        self,
        sel: base.Selector,
        labels: frozenset[str],
        item: str,
        baseline: Counter[str],
    ) -> str | None:
        """Raise the edit menu on the field `sel` names, and return its new `item` label, if any.

        `baseline` counts the menu-item texts on screen before any touch, so only an item the
        gesture *added* counts as the menu's: app text that carries the same label is never mistaken
        for it, and if it shares the menu's label the final tap resolves ambiguously and fails loudly
        (prime directive 2). A control with the label, such as a keyboard's shortcut button, is
        neither counted nor tapped. The tap also dismisses a menu an earlier step left up, so a
        lingering item is no new one.
        """
        self.tap(sel)
        # A tap on a field that already had focus raises the menu itself, and a further gesture
        # would dismiss it. Otherwise a long press raises it; a second tap would not, since a UIKit
        # text field reads two quick taps as a double-tap. The wait after the tap is the only window
        # in which a lingering menu can leave, so it is the only one that lowers `baseline`.
        label = self._new_edit_menu_label(labels, baseline, _EDIT_MENU_AFTER_TAP, item, lower=True)
        if label is None:
            self.long_press(sel, _EDIT_MENU_PRESS)
            label = self._new_edit_menu_label(
                labels, baseline, _EDIT_MENU_TIMEOUT, item, lower=False
            )
        return label

    def _tap_edit_menu_item(self, label: str, *, item: str, step: str) -> None:
        """Tap the edit-menu item `label` names, once XCTest's own `isHittable` accepts it.

        The menu animates in, so its item is in the accessibility tree a frame or two before it is
        hittable. `tap` treats a not-hittable element as terminal, which is right for a tap the
        orchestrator issued but leaves nothing above a menu the driver itself raised one call
        earlier (issue #2521), so hittability is the condition waited for here rather than the
        existence `_new_edit_menu_label` answers for. A condition wait, never a pause (prime
        directive 2): `is_tappable` resolves fresh each tick and still raises on an ambiguous label.

        Raises:
            ElementNotTappable: The item never became hittable. Said distinctly from the menu
                showing no new item at all, since the two point at different causes.
        """
        refusal: base.ElementNotTappable | None = None
        item_sel: base.Selector = {"label": label, "traits": [_EDIT_MENU_ITEM_TRAIT]}
        for _ in base.deadline_ticks(_EDIT_MENU_TIMEOUT, 0.1, 0.5):
            if not self.is_tappable(item_sel):
                continue
            try:
                self.tap(item_sel)
            except base.ElementNotTappable as exc:
                # The probe and the tap are two round trips, with a whole `/elements` dump between
                # them, so the menu can refuse in that window. That is the same race the probe
                # absorbs, so it is retried to the same deadline rather than surfaced.
                refusal = exc
            else:
                return
        raise base.ElementNotTappable(
            f"{step}: the edit menu's {item} item ({label!r}) never became hittable within "
            f"{_EDIT_MENU_TIMEOUT:g}s (something covering the menu, or a menu that left while the "
            f"wait ran); edit-menu labels on screen: {self._edit_menu_labels_on_screen()}"
        ) from refusal

    def _edit_menu_label_counts(self) -> Counter[str]:
        """How many on-screen menu-item texts carry each edit-menu label the driver taps, right now."""
        return Counter(
            label
            for el in self.query()
            if (label := el["label"]) in _EDIT_MENU_LABELS and _EDIT_MENU_ITEM_TRAIT in el["traits"]
        )

    def _edit_menu_labels_on_screen(self) -> list[str]:
        """The edit-menu labels on screen right now, named in a failure so an unmapped one shows."""
        return sorted(self._edit_menu_label_counts())

    def _new_edit_menu_label(
        self,
        labels: frozenset[str],
        baseline: Counter[str],
        timeout: float,
        item: str,
        *,
        lower: bool,
    ) -> str | None:
        """The one label in `labels` that gained elements over `baseline`, waited for up to `timeout`.

        With `lower`, `baseline` follows each count down as it is observed: an item that leaves — a
        menu an earlier step left up, dismissed by the gesture's tap — would otherwise hide the same
        item in the menu the gesture raises. Outside that window it stays put, so app content that
        drops out of the tree for a moment and comes back is never taken for a new menu item.
        """
        for _ in base.deadline_ticks(timeout, 0.1, 0.5):
            now = self._edit_menu_label_counts()
            if lower:
                for label in list(baseline):
                    baseline[label] = min(baseline[label], now[label])
            added = {label for label in labels if now[label] > baseline[label]}
            if len(added) > 1:
                # Two languages' labels appearing at once leaves no single menu item to choose.
                raise base.AmbiguousSelector(
                    f"{item.lower()}: several {item} labels appeared at once ({sorted(added)})"
                )
            if added:
                return added.pop()
        return None

    def wait_for(self, sel: base.Selector) -> bool:
        """Single-shot: whether `sel` matches the current screen (BE-0118).

        Delegates to the shared `base.default_wait_for` so the four backends share one body; the
        deadline poll lives in `base.wait_until`, so the timeout is honoured identically (BE-0251).
        """
        return base.default_wait_for(self, sel)

    def render_grid(self, cell_points: int) -> base.RenderGrid:
        """The screen's luminance grid, computed by the runner (`base.RenderGridProvider`).

        Raises:
            XcuitestRouteMissingError: The runner build predates `/render-grid`.
            XcuitestChannelError: Any other reply: the capture failed in the runner, or it answered a
                grid that disagrees with itself. Never read as an unchanged screen.
        """
        reply = self._transport("GET", f"/render-grid?cell={cell_points}", None)
        if reply.status != _OK:
            if reply.raw and b"unknown endpoint" in reply.raw:
                raise XcuitestRouteMissingError(
                    "runner error capturing the render grid: the runner predates the /render-grid "
                    "route; rebuild the runner (make runner-build)"
                )
            raise XcuitestChannelError(
                f"runner error capturing the render grid (status={reply.status})"
            )
        try:
            data = json.loads(reply.raw or b"")
            return base.RenderGrid(
                cell_points=cell_points,
                columns=int(data["columns"]),
                rows=int(data["rows"]),
                luma=base64.b64decode(data["luma"], validate=True),
                captured_at=int(data["capturedAt"]),
            )
        except (ValueError, KeyError, TypeError) as exc:
            raise XcuitestChannelError(f"runner answered a malformed render grid: {exc}") from exc

    def render_clock_ms(self) -> int | None:
        """The runner's monotonic clock, the one `render_grid` stamps, or None if it cannot be read."""
        try:
            reply = self._transport("GET", "/clock", None)
            return int(json.loads(reply.raw or b"")["ms"]) if reply.status == _OK else None
        except (XcuitestChannelError, ValueError, KeyError, TypeError):
            return None

    def screenshot(self, path: str) -> None:
        reply = self._transport("GET", "/screenshot", None)
        if reply.status != _OK or reply.png is None:
            # Fail loudly rather than writing an empty / non-PNG artifact on a runner error.
            raise XcuitestChannelError(f"screenshot failed (status={reply.status})")
        with tracing.traced_call("evidence", "write png"):
            Path(path).write_bytes(reply.png)

    def capabilities(self) -> set[str]:
        # Narrowed as `capabilities_for_route("ios-device")` narrows it, so a `scroll` on a real
        # iPhone keeps the screenshot checksum: nothing has measured the grid there (BE-0547).
        if self.is_real_device:
            return set(self.CAPABILITIES - {base.Capability.RENDER_GRID})
        return set(self.CAPABILITIES)

    def enter_app(self, bundle_id: str) -> None:
        """Activate `bundle_id` and make it the target of every following call.

        Never launched by the test target — the runner activates it directly, pushing it onto its
        own app stack — so this works for any installed app, including one the scenario's own
        target has no way to open itself.
        """
        reply = self._transport("POST", "/app/enter", {"bundleId": bundle_id})
        if reply.status == _OK:
            self._entered_apps.append(bundle_id)
            return
        if reply.status == _NOT_FOREGROUND:
            raise base.ElementNotFound(f"app did not reach the foreground: {bundle_id!r}")
        raise XcuitestChannelError(
            f"runner error entering app (status={reply.status}): {bundle_id!r}"
        )

    def leave_app(self) -> None:
        """Leave the most recently entered app and re-activate the one beneath it."""
        try:
            reply = self._transport("POST", "/app/leave", {})
        finally:
            # The runner pops its stack before re-activating what is beneath, so the block is closed
            # whether or not that app then reaches the foreground. A channel fault closes it too: the
            # run loop only logs a failed leave and carries on, and a stuck entry would silence
            # `nativeZ` for the rest of the lease.
            if self._entered_apps:
                self._entered_apps.pop()
        if reply.status == _OK:
            return
        if reply.status == _NOT_FOREGROUND:
            raise base.ElementNotFound("app did not reach the foreground while leaving")
        raise XcuitestChannelError(f"runner error leaving app (status={reply.status})")

    # --- lifecycle ---

    def await_ready(self, timeout: float = 10.0, poll: float = 0.1) -> None:
        """Block until the runner's loopback server answers `GET /health` with `ready`.

        A bounded condition wait: it polls `/health` (no fixed sleep that ignores the condition) and
        fails loudly (`XcuitestChannelError`) on timeout rather than hanging, so "the runner never
        came up" is a clear run failure.
        """
        if _await_health(self._transport, timeout=timeout, poll=poll) is not _HealthWait.READY:
            raise XcuitestChannelError(
                f"xcuitest runner did not come up within {timeout}s (health never ready)"
            )

    def health_ready(self) -> bool:
        """One `GET /health` probe: `True` if the runner answers `ready`, `False` if not up yet (BE-0319).

        A single non-blocking check (a zero-budget `_await_health`: it probes once and returns),
        unlike `await_ready`'s bounded poll loop. Uses `_probe_transport` — the raw, single-attempt
        transport, the same one the crash-recovery health poll uses — rather than `_transport`, whose
        BE-0207 retry would silently turn a "single probe" into up to `_MAX_ATTEMPTS` attempts with
        backoff (over a second) each call; the cold-spawn liveness wait that watches the `xcodebuild`
        process between probes needs each one fast, since it owns its own loop and timing. Reuses the
        driver's one definition of the health-wire contract — the endpoint, the `ready` sentinel, and
        which transport errors read as not-ready — rather than restating it.
        """
        return _await_health(self._probe_transport, timeout=0.0) is _HealthWait.READY


def _post_target(transport: TransportFn, bundle_id: str) -> None:
    """Send `/app/target` for *bundle_id* over *transport*, raising on anything but `ok`."""
    reply = transport("POST", "/app/target", {"bundleId": bundle_id})
    if reply.status != _OK:
        # The runner reports a raised handler as `not-foreground`, its activation fallback; here
        # nothing was activated, so name it as the failure it is.
        raise XcuitestChannelError(
            f"runner could not retarget to {bundle_id!r}: the handler raised (status={reply.status})"
        )


# The identifier the runner gives the one non-button entry it adds per SpringBoard alert to a
# `/systemAlert/query` reply: the alert's own title, as its label. Kept out of every button list, so
# a selector or a position rule only ever counts and resolves real buttons.
_ALERT_TITLE_ID = "bajutsu.systemAlert.title"


def _split_alert_titles(elements: list[base.Element]) -> tuple[list[base.Element], list[str]]:
    """A `/systemAlert/query` reply's buttons, and the titles of the alerts they sit on."""
    buttons = [el for el in elements if el["identifier"] != _ALERT_TITLE_ID]
    titles = [el["label"] for el in elements if el["identifier"] == _ALERT_TITLE_ID and el["label"]]
    return buttons, titles


def _policy_rule(
    rule: tuple[frozenset[str], str, frozenset[str]], surface: str
) -> dict[str, object]:
    """One `/interruptionPolicy` rule entry, its sets sorted so the body is byte-stable."""
    identify, tap, exclude = rule
    return {
        "identify": sorted(identify),
        "tap": tap,
        **({"exclude": sorted(exclude)} if exclude else {}),
        "surface": surface,
    }
