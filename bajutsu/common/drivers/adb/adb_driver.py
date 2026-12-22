"""The Android driver: adb plus UI Automator behind the common `Driver` seam."""

from __future__ import annotations

import contextlib
import contextvars
import functools
import logging
import math
import subprocess
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from xml.etree import ElementTree as ET

from bajutsu.common import stall_diagnostics
from bajutsu.common.backend_cli import adb
from bajutsu.common.capability.version_floors import PHOTO_PICKER_MIN_API
from bajutsu.common.drivers import base, tracing
from bajutsu.common.drivers.actuation import Actuation, ActuationLog, Drained
from bajutsu.common.drivers.coordinate_tree import CoordinateTreeDriver, StableKey
from bajutsu.common.drivers.elements import screen_size_from_elements
from bajutsu.common.evidence import intervals

from ._catchup import _Catchup
from ._functions import (
    _parse_wm_density,
    _parse_wm_size,
    elements_with_identities,
    slice_hierarchy_root,
)
from ._shared import NodeIdentity, logger
from .act_outcome import ActOutcome
from .act_request import ActRequest
from .adb_act_uncertain import AdbActUncertain
from .adb_act_unsupported import AdbActUnsupported
from .adb_gesture_rejected import AdbGestureRejected
from .adb_keys_declined import AdbKeysDeclined
from .adb_picker_refused import AdbPickerRefused
from .adb_resident_error import AdbResidentError
from .adb_resident_unreachable import AdbResidentUnreachable
from .channel_recovery import ChannelRecovery
from .heads_up_banner_type import HeadsUpBanner
from .hierarchy_read import HierarchyRead
from .photo_picker import PICKER_PACKAGES, PickerState, read_picker_state

RunFn = Callable[[list[str]], str]


# Takes the mark a read must postdate (BE-0332 Unit 4): the resident server blocks until an
# accessibility event postdates it, then dumps once, rather than re-dumping until two hierarchies
# match. None on a read with no gesture pending (nothing to postdate) and on the dump fallback.
HierarchyFetch = Callable[[float | None], HierarchyRead]

# The device's current clock (`SystemClock.uptimeMillis`), on the same scale as a read's `mark`, so the
# host can take a "before the gesture" mark that a later read must postdate (BE-0332 Unit 3). Returns
# None when the channel cannot answer — the barrier then degrades to its wall-clock budget rather than
# failing a read, never accepting a stale tree in the bargain.
ClockFetch = Callable[[], float | None]


# The screen's luminance grid (BE-0547): the cell edge in device pixels, which the server works in,
# then the same edge in dp, which the returned grid records. Raises `AdbResidentError` on a channel
# fault.
RenderGridFn = Callable[[int, int], base.RenderGrid]


# Perform one gesture on the device, against an element the host already resolved. `acted` is False when
# it answered `stale` — the identity no longer names the same nodes there, so the host re-resolves rather
# than letting a coordinate be guessed. Raises `AdbResidentError` when the channel itself fails, which
# the driver degrades to its own coordinate path.
ActFn = Callable[[ActRequest], ActOutcome]
TypeFn = Callable[[str, float | None], None]
# Types text as key events (BE-0548): the device-clock mark of the field's text change, or None when
# the server saw none.
KeysFn = Callable[[str, float | None], float | None]
# Inject one two-finger gesture on the device: both fingers' start points, then both end points, in the
# tree's pixel space. Raises the `AdbResidentError` family, like `ActFn`.
GestureFn = Callable[
    [tuple[base.Point, base.Point], tuple[base.Point, base.Point]],
    None,
]
# The resident `/setPickerValue` endpoint (BE-0480): the wheel's request and the row to land on.
PickerFn = Callable[[ActRequest, str], ActOutcome]

# Android's `uiautomator` dump reports bounds in raw display pixels, so that is the space stamped on
# this backend's actuation records — a coordinate only means something alongside its unit.
_UNIT = "pixel"
# The three `|`-separated renderings `adb.launch_marker_cmd` prints; `logcat -T`'s is the last.
_MARKER_FIELDS = 3

# `ApplicationExitInfo` — and therefore `dumpsys activity exit-info` — arrived in API 30. Below it
# the corroborating half of BE-0424's crash signal cannot exist, so the probe scopes itself out
# rather than polling for something the device will never report.
_EXIT_INFO_MIN_API = 30

# toybox `pidof` exits 1 when nothing matches, which is the probe's expected answer, not an error.
_PIDOF_NO_MATCH = 1

# How long the exit-info poll waits for `system_server` to record the death `pidof` already reported,
# and how often it re-reads. A condition wait, not a fixed sleep. Only the scenario's *first*
# unconfirmed poll pays the full bound (`_exit_info_exhausted`), and it runs only on a step that has
# already failed.
_EXIT_INFO_TIMEOUT = 5.0
_EXIT_INFO_POLL = 0.25

# How long `enter_app` / `leave_app` wait for the package they started to hold the resumed activity,
# and the backoff between `dumpsys` reads. A condition wait: a warm app returns on the first read, and
# the bound covers a cold start on a contended emulator, where the Android lane already needs a 15s
# floor for ordinary redraws (`E2E_WAIT_FLOOR`) — so the ceiling sits well above it.
_APP_FRONT_TIMEOUT = 30.0
_APP_FRONT_POLL = 0.2
_APP_FRONT_POLL_MAX = 1.0

# The system photo picker (`ACTION_PICK_IMAGES`) is built into Android 13 and later. Android 11 and 12
# get it only through a Google system update, and older versions fall back to a Play services backport
# or the document picker — trees `selectPhotos` has not surveyed, so it refuses below this floor.
# Re-reads of the picker while waiting are spaced by the poll interval.
_PHOTO_PICKER_MIN_API = PHOTO_PICKER_MIN_API
_PHOTO_PICKER_POLL_S = 0.25


# The channel note a lease gets once its reads go through `uiautomator dump`, which reads the active
# window alone and so never sees SystemUI's heads-up window (BE-0496). Public because the showcase's
# evidence check (`scripts/assert_notification_banner_evidence.py`) looks for it in the manifest, to
# fail a run whose guard was off with that cause named rather than as a missing dismissal.
BANNER_GUARD_OFF_NOTE = (
    "notification banner guard off: reads via uiautomator dump cannot see a heads-up notification"
)


def _covers(frame: base.Frame, point: base.Point) -> bool:
    """Whether `point` lies inside `frame`, edges included."""
    return base.contains(frame, (point[0], point[1], 0.0, 0.0))


def _frames_overlap(a: base.Frame, b: base.Frame) -> bool:
    """Whether two `(x, y, w, h)` frames share area; frames that only touch at an edge do not."""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah


def _scoped_agree(a: list[base.Element], b: list[base.Element], sel: base.Selector) -> bool:
    """Whether two reads agree on everything a gesture aimed at `sel` decides from the tree.

    The settle's narrower exit (BE-0550): one unique target with one frame, the same node
    identifiers in the same document order, and an unmoved neighborhood (every node overlapping the
    target, ancestors included). Motion elsewhere on screen decides nothing the Python side reads.
    """
    try:
        target_a = base.resolve_unique(a, sel)
        target_b = base.resolve_unique(b, sel)
    except (base.ElementNotFound, base.AmbiguousSelector):
        return False
    if (target_a["identifier"], target_a["frame"]) != (target_b["identifier"], target_b["frame"]):
        return False
    if [e["identifier"] or "" for e in a] != [e["identifier"] or "" for e in b]:
        return False
    frame = target_a["frame"]
    if frame[2] <= 0.0 or frame[3] <= 0.0:
        # A node with absent or malformed `bounds` parses to the origin frame. It overlaps nothing,
        # not even its own ancestors, so the neighborhood below would pass vacuously.
        return False

    def neighborhood(els: list[base.Element]) -> list[tuple[str, base.Frame]]:
        return sorted(
            (e["identifier"] or "", e["frame"]) for e in els if _frames_overlap(e["frame"], frame)
        )

    return neighborhood(a) == neighborhood(b)


# One settle-poll read as the scoped exit weighs it: the tree, the device's verdict on it, and where
# the device said an unsettled one moved.
_DeviceRead = tuple[list[base.Element], bool | None, tuple[base.Frame, ...] | None]


def _held_still_at(read: _DeviceRead, frame: base.Frame) -> bool:
    """Whether the device proved nothing at `frame` moved across its own two dumps for `read`.

    A settled read proves it for the whole screen. An unsettled one proves it only where the device
    named every moved rectangle and none overlaps `frame` (BE-0573): a node outside them held still,
    and a changed node covering the target, an ancestor included, names a rectangle that overlaps it.
    """
    _tree, settled, moved = read
    if settled is True:
        return True
    return (
        settled is False and moved is not None and not any(_frames_overlap(r, frame) for r in moved)
    )


def _scoped_rest(
    prev: _DeviceRead, cur: _DeviceRead, sel: base.Selector, *, frames_moved: bool
) -> bool:
    """Whether the settle may end on the target-scoped agreement (BE-0550, widened by BE-0573).

    Both reads must agree per `_scoped_agree` and each must have held still at the target on the
    device. Where every frame agreed, the exit is taken only for a read the device marked unsettled:
    any other such pair ends through the whole-screen test, which records a proof of rest this exit
    does not.
    """
    if not frames_moved and cur[1] is not False:
        return False
    if not _scoped_agree(prev[0], cur[0], sel):
        return False
    frame = base.resolve_unique(cur[0], sel)["frame"]
    return _held_still_at(prev, frame) and _held_still_at(cur, frame)


def _has_cell(state: PickerState, *, index: int) -> bool:
    """Whether the picker's grid currently shows cell `index`."""
    return len(state.cells) > index


def _cell_selected(state: PickerState, *, index: int) -> bool:
    """Whether the picker reads cell `index` back as selected (a `selectPhotos` tap landed)."""
    return len(state.cells) > index and state.cells[index].selected


# BE-0415: one wrap per callable, folded in at `__init__` only when a trace is already open
# (`--trace-driver` is a whole-run flag, so a driver built while none is open never traces for the
# rest of its lifetime either — checked once here instead of per call). `_run` becomes a
# `subprocess` record (it shells out); the resident-channel callables become `transport` records.
def _traced_run(run: RunFn) -> RunFn:
    def _wrapped(args: list[str]) -> str:
        ctx = tracing.current_trace()
        if ctx is None:
            return run(args)
        started_at = time.time()
        t0 = time.perf_counter()
        try:
            return run(args)
        finally:
            ctx.record("subprocess", " ".join(args), started_at, time.perf_counter() - t0)

    return _wrapped


def _traced_fetch_hierarchy(fetch: HierarchyFetch) -> HierarchyFetch:
    def _wrapped(deadline: float | None) -> HierarchyRead:
        ctx = tracing.current_trace()
        if ctx is None:
            return fetch(deadline)
        started_at = time.time()
        t0 = time.perf_counter()
        try:
            return fetch(deadline)
        finally:
            ctx.record("transport", "fetch_hierarchy", started_at, time.perf_counter() - t0)

    return _wrapped


def _traced_render_grid(render_grid: RenderGridFn) -> RenderGridFn:
    def _wrapped(cell_px: int, cell_points: int) -> base.RenderGrid:
        ctx = tracing.current_trace()
        if ctx is None:
            return render_grid(cell_px, cell_points)
        started_at = time.time()
        t0 = time.perf_counter()
        try:
            return render_grid(cell_px, cell_points)
        finally:
            ctx.record("transport", "render_grid", started_at, time.perf_counter() - t0)

    return _wrapped


def _traced_fetch_clock(fetch: ClockFetch) -> ClockFetch:
    def _wrapped() -> float | None:
        ctx = tracing.current_trace()
        if ctx is None:
            return fetch()
        started_at = time.time()
        t0 = time.perf_counter()
        try:
            return fetch()
        finally:
            ctx.record("transport", "fetch_clock", started_at, time.perf_counter() - t0)

    return _wrapped


def _traced_act(act: ActFn) -> ActFn:
    def _wrapped(request: ActRequest) -> ActOutcome:
        ctx = tracing.current_trace()
        if ctx is None:
            return act(request)
        started_at = time.time()
        t0 = time.perf_counter()
        outcome: ActOutcome | None = None
        try:
            outcome = act(request)
        finally:
            # `outcome` stays None when `act(request)` raised, so this still records the elapsed
            # time (unlike a raising `act`, which carries no outcome to report a response for).
            response = (
                None
                if outcome is None
                else {"acted": outcome.acted, "published_mark": outcome.published_mark}
            )
            ctx.record("transport", "act", started_at, time.perf_counter() - t0, response)
        return outcome

    return _wrapped


def _traced_picker(set_picker_value: PickerFn) -> PickerFn:
    def _wrapped(request: ActRequest, value: str) -> ActOutcome:
        ctx = tracing.current_trace()
        if ctx is None:
            return set_picker_value(request, value)
        started_at = time.time()
        t0 = time.perf_counter()
        outcome: ActOutcome | None = None
        try:
            outcome = set_picker_value(request, value)
        finally:
            # No value, as with `type`: the row a scenario names can be a resolved secret.
            response = None if outcome is None else {"acted": outcome.acted}
            ctx.record(
                "transport", "setPickerValue", started_at, time.perf_counter() - t0, response
            )
        return outcome

    return _wrapped


def _traced_gesture(gesture: GestureFn) -> GestureFn:
    def _wrapped(start: tuple[base.Point, base.Point], end: tuple[base.Point, base.Point]) -> None:
        ctx = tracing.current_trace()
        if ctx is None:
            gesture(start, end)
            return
        started_at = time.time()
        t0 = time.perf_counter()
        try:
            gesture(start, end)
        finally:
            ctx.record("transport", "gesture", started_at, time.perf_counter() - t0)

    return _wrapped


def _traced_type(type_text: TypeFn) -> TypeFn:
    def _wrapped(text: str, since: float | None) -> None:
        ctx = tracing.current_trace()
        if ctx is None:
            type_text(text, since)
            return
        started_at = time.time()
        t0 = time.perf_counter()
        try:
            type_text(text, since)
        finally:
            # The name and the timing only: a typed value may be a secret.
            ctx.record("transport", "type", started_at, time.perf_counter() - t0)

    return _wrapped


def _traced_keys(press_keys: KeysFn) -> KeysFn:
    def _wrapped(text: str, since: float | None) -> float | None:
        ctx = tracing.current_trace()
        if ctx is None:
            return press_keys(text, since)
        started_at = time.time()
        t0 = time.perf_counter()
        try:
            return press_keys(text, since)
        finally:
            # The name and the timing only: a typed value may be a secret.
            ctx.record("transport", "keys", started_at, time.perf_counter() - t0)

    return _wrapped


# The refusals the server gives before stepping any row, so the cached tree still holds.
_UNMOVED_REFUSALS = frozenset({"not-a-picker-wheel", "picker-immovable", "picker-wheel-ambiguous"})


def _picker_refusal(sel: base.Selector, value: str, exc: AdbPickerRefused) -> str:
    """The step's failure message for one `/setPickerValue` refusal, kept apart per cause."""
    if exc.reason == "not-a-picker-wheel":
        return f"setPickerValue {sel!r}: the element is not an android.widget.NumberPicker ({exc.detail})"
    if exc.reason == "picker-value-absent":
        return f"setPickerValue {sel!r}: the wheel has no row {value!r} ({exc.detail})"
    if exc.reason == "picker-wheel-ambiguous":
        return (
            f"setPickerValue {sel!r}: more than one wheel on the device matches the resolved one; "
            f"narrow the selector's `within` ({exc.detail})"
        )
    if exc.reason == "picker-immovable":
        return (
            f"setPickerValue {sel!r}: the wheel refused to scroll either way, so it is likely "
            f"disabled ({exc.detail})"
        )
    if exc.reason == "picker-walk-exhausted":
        return (
            f"setPickerValue {sel!r}: the walk toward {value!r} ran out of budget before the row "
            f"appeared ({exc.detail})"
        )
    return f"setPickerValue {sel!r}: the resident server could not land the wheel on {value!r} ({exc.detail})"


class AdbDriver(CoordinateTreeDriver):
    """Driver implementation for the Android emulator via adb + UI Automator.

    The transient-empty retry, exponential backoff, stable-key projection, and not-found resolve loop
    live in `CoordinateTreeDriver` (the reusable coordinate-backend core); this class supplies adb's
    own describe (`uiautomator dump` / resident channel + XML), its wall-clock `_settle`, the
    scroll-into-view and `sendevent` paths, and its actuators.
    """

    name = "adb"

    # Settle's wall-clock bound is never replaced by a read count (BE-0245), only paired with a floor
    # of completed reads (BE-0505): a count-based cap alone ties the settle window to how long each
    # read happens to take, so a fast channel's reads could span only a
    # fraction of a second — short enough that a still-moving tree passes as settled and a tap fires on
    # a stale coordinate. Bounding by elapsed time instead keeps the window spanning a real animation
    # whatever the read costs: the loop polls until two consecutive reads share a frame projection, or
    # `_SETTLE_DEADLINE_S` elapses and `_MIN_DEVICE_WAITS` polls have completed. A screen whose key was already proved stable — by `_settle`'s own
    # poll, or by a catch-up dwell-close — still settles in a single read; every other screen polls,
    # including a static one right after an actuation, which clears `_settled_key`. `_SETTLE_POLL_S`
    # is a small non-zero cadence so a fast read does not busy-spin (on the dump path the read
    # dwarfs it).
    # Set comfortably above the slow `uiautomator dump` read so that fallback path still gets several
    # attempts inside the window — the deadline is checked before each read, so a value near the read
    # latency would grant only one extra poll and shrink the settle window too far. A fast resident
    # read simply returns early on stability.
    _SETTLE_DEADLINE_S = 8.0  # ceiling on waiting for the tree to stop moving (spans a fling)
    _SETTLE_POLL_S = 0.1  # inter-read cadence on a fast channel; negligible against the dump read
    # The floor of completed reads under both wall-clock ceilings (`_SETTLE_DEADLINE_S` for the
    # settle poll, `_READ_LAG_S` for the catch-up barrier): each wait ends on the later of the two, so
    # a slow host cannot shrink the number of chances to observe the tree (BE-0505). One more than
    # the three that eight seconds buys at the resident server's 3.5s per-request wait budget.
    _MIN_DEVICE_WAITS = 4
    # How many times `query` reads again while the device says its settle never closed, before it
    # returns the latest tree with a warning (BE-0505).
    _UNSETTLED_REREADS = 3
    # Scroll-into-view (BE-0210): an action target that resolves to nothing in the current viewport
    # is scrolled toward and re-queried a bounded number of times before failing — a condition wait,
    # not a fixed sleep. Direction is always upward (content up, revealing rows below) — the
    # acceptance scenarios all scroll down a list, so this covers the common case. A target above
    # the current viewport exhausts retries and fails deterministically; bidirectional scroll is a
    # follow-up when a scenario needs it.
    _RESOLVE_TIMEOUT_S = 3.0  # the initial no-scroll resolve deadline (rides transient trees)
    _SCROLL_RETRIES = 3  # scroll-and-re-query attempts before a deterministic not-found failure
    _SCROLL_FROM_FRAC = 0.7  # swipe start, as a fraction of screen height
    _SCROLL_TO_FRAC = 0.3  # swipe end (< start ⇒ upward ⇒ content scrolls up)
    # The `scroll` pan's traversal speed, in device pixels per second, and the floor on the duration
    # it implies. A fixed 600 ms duration (what this was until BE-0400) makes the speed depend on the
    # distance asked for, so a large step traverses fast enough that the view stops tracking the whole
    # path: a 1440-pixel request travelled 1153 on the conformance emulator, 20 percent short. Holding
    # the *speed* fixed instead keeps every step size honest. The iOS runner also sets a speed,
    # not a duration, and the value is its short-drag speed, 200 points per second, carried across at
    # the two screens' physical scale. The floor keeps a small step from becoming a flick.
    _SCROLL_SPEED_PX_PER_S = 550
    _SCROLL_MIN_DURATION_MS = 600
    # Ceiling on waiting for a read to catch up with a gesture that already moved the content. One
    # number for one phenomenon, shared by two consumers: `read_lag()` hands it to the `scroll` loop
    # (BE-0326), and `_await_catchup` spends it on the actuator path. Android publishes the
    # accessibility update *after* the gesture has applied, so a read taken in between describes the
    # pre-gesture screen — self-consistently, and for longer than a single retry would ride out.
    #
    # Generous on purpose, because it is only ever spent on a read that still matches the pre-gesture
    # screen: a read that already caught up costs nothing. A gesture whose lag can outlast even this
    # budget (e.g. motion behind an element taller than the viewport) is a distinct case handled by
    # BE-0329's motion decisions, not by widening this ceiling further. On a contended CI emulator the
    # newest read trailed the actuation's device mark by up to 3.3s when a 4s budget ran out, and the
    # gesture that followed resolved from the stale screen and missed — so the ceiling leaves room for
    # that lag. The mark path still closes the barrier as soon as a read postdates the actuation.
    _READ_LAG_S = 8.0
    # How long a changed projection must hold before it counts as caught up (see `_advance_catchup`).
    # Android republishes node bounds one node at a time rather than atomically, so a read taken
    # mid-catch-up can be torn — some frames already new, the rest still pre-gesture — and a dwell
    # requirement rides out that tear rather than closing the barrier on a half-updated tree.
    # Comfortably inside `_READ_LAG_S`, and paid only on a read that was still describing the pre-pan
    # screen.
    _CATCHUP_DWELL_S = 0.5

    def __init__(
        self,
        serial: str,
        run: RunFn = adb.real_run,
        *,
        fetch_hierarchy: HierarchyFetch | None = None,
        fetch_clock: ClockFetch | None = None,
        act: ActFn | None = None,
        type_on_device: TypeFn | None = None,
        keys_on_device: KeysFn | None = None,
        gesture_on_device: GestureFn | None = None,
        set_picker_value: PickerFn | None = None,
        render_grid_on_device: RenderGridFn | None = None,
        channel_recovery: ChannelRecovery | None = None,
        channel_start_failure: str | None = None,
        package: str | None = None,
        api_level: int | None = None,
        launched_at: Callable[[], tuple[float, str] | None] | None = None,
    ) -> None:
        super().__init__()
        # The app under test's package, its device's API level, and a live read of the environment's
        # launch marker — the three inputs BE-0424's crash signal needs. All three default to the
        # value that makes `app_crash_signal` answer "cannot confirm" up front rather than guess:
        # `dumpsys activity exit-info` with no package reports *every* package on the device, so a
        # silent default would confirm another process's crash as this app's, and
        # `ApplicationExitInfo` does not exist below API 30, so polling for it on an older image
        # would time out on every real crash instead of failing closed immediately.
        self._package = package
        self._api_level = api_level
        self._launched_at = launched_at
        # Set once a bounded exit-info poll has ended without a match, so every later probe in the
        # same scenario reads the history once and answers immediately (the same shape as
        # `_act_warned` / `_act_unavailable` below). The first probe is the one racing
        # `system_server`'s reap; a later one — a crash three levels deep, or a failing `cleanup` step —
        # has nothing new to wait out. `run` builds a fresh driver per lease, but `crawl` builds one
        # for the whole walk, which is why `reset_exit_info_poll()` exists to clear it.
        self._exit_info_exhausted = False
        # Whether this driver shares its device with another device-group member (BE-0447): then
        # a read that does not show this driver's own package is another app's tree, never one to
        # resolve a selector against. Off on a device that holds one target, so an ordinary run, the
        # `app:` block, and a system dialog read exactly as before.
        self._front_check = False
        # The packages `app:` blocks entered and have not yet left, innermost last. The app beneath
        # the innermost one — the next entry down, or this driver's own package — is what `leave_app`
        # brings back, and the innermost one is what the front check expects to see.
        self._app_stack: list[str] = []
        self.serial = adb.checked_serial(serial)
        # BE-0415: a driver built while a trace is open times every subprocess call `run` issues and
        # every resident-channel round trip these four callables make. Checked once here, not on
        # every call — see `_traced_run` et al.'s own comment. `_run_text` (below) reads the same
        # ambient trace directly instead, since it is a plain staticmethod with no instance to wrap.
        if tracing.current_trace() is not None:
            run = _traced_run(run)
            if fetch_hierarchy is not None:
                fetch_hierarchy = _traced_fetch_hierarchy(fetch_hierarchy)
            if fetch_clock is not None:
                fetch_clock = _traced_fetch_clock(fetch_clock)
            if act is not None:
                act = _traced_act(act)
            if type_on_device is not None:
                type_on_device = _traced_type(type_on_device)
            if keys_on_device is not None:
                keys_on_device = _traced_keys(keys_on_device)
            if gesture_on_device is not None:
                gesture_on_device = _traced_gesture(gesture_on_device)
            if set_picker_value is not None:
                set_picker_value = _traced_picker(set_picker_value)
            if render_grid_on_device is not None:
                render_grid_on_device = _traced_render_grid(render_grid_on_device)
        self._run = run
        # When set, reads go through the resident channel and fall back to `uiautomator dump` only on
        # failure (BE-0245). Unset (the default) keeps today's dump-every-read behavior exactly.
        self._fetch_hierarchy = fetch_hierarchy
        # The resident channel's device-clock endpoint (BE-0332 Unit 3): read just before a gesture to
        # anchor the read-lag barrier on the device's own clock. None (the dump path, or an older
        # server) leaves the barrier on its wall-clock budget — a slower but equally safe degrade.
        self._fetch_clock = fetch_clock
        # The resident server's actuation endpoint, when the channel offers one. With it, a `tap`
        # resolves its target on the device — bounds read microseconds before the touch, in the warm
        # session — instead of the host computing a coordinate and `adb shell input` injecting it a
        # round trip later. None (the dump path, or an older server) keeps the coordinate actuators,
        # which stay the declared degraded mode rather than a silent second-best.
        self._act_fn = act
        # The resident server's text endpoint, the only route for text `input text` cannot carry.
        self._type_fn = type_on_device
        # The resident server's key-event endpoint (BE-0548), the route for text `input text` can carry
        # while the server is up. Latched off for the lease once the server answers that it lacks the
        # endpoint, so an older server costs one round trip.
        self._keys_fn = keys_on_device
        self._keys_unavailable = False
        # The resident server's two-finger endpoint: the route for `pinch` / `rotate` that needs no
        # root. Latched off for the lease once the server answers that it lacks the endpoint, so an
        # older server costs one round trip rather than one per gesture.
        self._gesture_fn = gesture_on_device
        self._gesture_unavailable = False
        # The resident server's `/render-grid` (BE-0547), the only route to a grid: the dump path has
        # no capture that skips encoding a full image.
        self._render_grid_fn = render_grid_on_device
        # The resident server's wheel endpoint (BE-0480), the step's only route: a coordinate drag
        # cannot promise to stop on a named row, so there is nothing to degrade to.
        self._picker_fn = set_picker_value
        # Set once the server proves it predates `/setPickerValue`. Its own flag, apart from
        # `_act_unavailable`: an older server can still serve `/act`, and taps keep that route.
        self._picker_unavailable = False
        # The device clock as of the latest text entry, on any route. `/type` rewrites the whole
        # field from what it reads, so its read must postdate the text the last entry put there.
        self._text_mark: float | None = None
        # Each element's device-addressable identity, keyed by `id()` of the element dict the last read
        # produced — the same object `resolve_unique` hands back, so a resolved element maps straight to
        # what the device needs. Rebuilt on every read; a stale key simply misses and degrades.
        self._identities: dict[int, NodeIdentity] = {}
        self._last_tree: list[base.Element] = []
        # The raw dump text behind `_last_tree` (`RawSourceProvider`, the `rawTree` capture kind), and
        # the narrowed tree bajutsu actually parsed when narrowing changed something — both set on
        # every `_read_source()` call, and turned into a `RawSource` only by `last_raw_source()`, so a
        # run that never takes the capture never serializes the tree back (BE-0407 unit 23). None
        # until the first read.
        self._raw_reply: str | None = None
        self._parsed_root: ET.Element | None = None
        # The caught-up tree a confirmed gesture's own reply carried (BE-0407 unit 19), waiting for
        # the next `query()` to consume it in place of a read. None whenever there is none — before
        # the first gesture, after that read, and after anything that moves the screen since.
        self._seeded_tree: list[base.Element] | None = None
        # The heads-up notification the last read's SystemUI windows showed (BE-0496). None on the
        # dump fallback, which cannot see those windows, and whenever no heads-up was pinned. Set by
        # every read, so it always describes the same screen as `_last_tree`.
        self._heads_up: HeadsUpBanner | None = None
        # The text of each banner this driver cleared before a gesture, drained per step into the
        # report (`drain_banner_dismissals`).
        self._banner_dismissals: list[str] = []
        # Latches the one note, per lease, that the banner guard is off while reads go through the
        # dump: the fallback already warns that it runs degraded, and this names one more consequence.
        self._banner_guard_off_noted = False
        # `wm density` / 160, cached until `forget_viewport`: a fold lands on a display with its own
        # density, so the cache does not outlive one screen.
        self._display_scale: float | None = None
        # Whether the device has several physical displays, read at the first screenshot.
        self._multi_display: bool | None = None
        self._lit_display: str | None = None
        # What this driver actually actuated, drained per step by the run loop. Android is the one
        # backend with two actuation channels, so the record's `via` is what tells a reader whether a
        # gesture went device-side (`identity`) or fell back to a host coordinate (`coordinate`).
        self._actuations = ActuationLog()
        # Latches the first device-actuation fault so a channel that answers reads but not `/act` — an
        # older server — degrades to coordinates once loudly rather than on every gesture.
        self._act_warned = False
        # Set once the channel proves it cannot serve `/act` (an older server 404s the path). Every
        # later gesture then goes straight to the coordinate path, so the degrade costs one probe for
        # the lease rather than a failed round trip — and a second resolve — on every tap (BE-0234).
        self._act_unavailable = False
        # The two read-side callables, kept so a channel the driver lost can be picked up again: the
        # server outlives a lost connection or comes back from a restart, and a dump taken beside a
        # live server reads an empty tree.
        self._resident_reads = (fetch_hierarchy, fetch_clock)
        self._channel_recovery = channel_recovery
        # Why reads are on the dump path, None while the resident channel serves them. Set from the
        # start when the server never came up for this lease.
        self._channel_loss = channel_start_failure
        # What `_act_unavailable` said before the loss set it: an older server's missing `/act` is
        # still missing after the channel comes back.
        self._act_unavailable_before_loss = False
        # One revive per loss, so every later non-ASCII `type` does not pay a failed start again.
        self._revive_tried = False
        self._channel_notes: list[str] = (
            [
                f"resident server did not start ({channel_start_failure}); reading via uiautomator dump"
            ]
            if channel_start_failure is not None
            else []
        )
        # The device event mark of the most recent read (BE-0332 Unit 3): `SystemClock.uptimeMillis` of
        # the newest accessibility event the resident reader had seen. None on the dump path. Set by
        # `_read_source` on every read, before `_advance_catchup` folds that read into the barrier.
        self._read_mark: float | None = None
        # Whether the device's settle closed on the most recent read (BE-0505). None on the dump path
        # and on an older server, which say nothing; only an explicit False marks a tree unfit.
        self._device_settled: bool | None = None
        # Where the device said that unsettled read moved (BE-0573), or None when it named nothing.
        self._device_moved: tuple[base.Frame, ...] | None = None
        # Each opted-in view's own measured position from the last resident read (BE-0355). Empty on
        # the dump fallback, which carries no such reading.
        self._native_z: dict[str, float] = {}
        # Whether a read has postdated the *current* actuation's device mark (BE-0332 Unit 3). Reset on
        # every actuation and set true only when `_advance_catchup` closes a mark-anchored barrier on a
        # postdating read — never on the dump heuristic, an actuation that armed no mark, or a barrier
        # that timed out. `read_postdates_actuation` reports it. No production caller consults it now —
        # the `extract` poll's early release was withdrawn (see that poll's docstring) — but the
        # conformance suite checks the contract, so the flag stays accurate rather than guessed.
        self._read_ordered = False
        # Latches the first `/clock` fault so a persistently-broken clock endpoint on an otherwise-live
        # channel — which silently forfeits the early release and leaves the lane on its wall-clock
        # budget — is logged once rather than invisibly or on every gesture.
        self._clock_warned = False
        # Latches the first mark-less resident read (see `_read_source`), so a channel that serves
        # hierarchies without the read-mark header says so once rather than degrading invisibly.
        self._mark_warned = False
        # Ditto for a `/act` reply whose two marks contradict each other (see `_seed_from_act`).
        self._seed_mark_warned = False
        # Lazily resolved once for the sendevent double-tap path (BE-0208): whether adbd is root and
        # which node is the touchscreen. `_touch_probed` distinguishes "not yet looked" from "looked,
        # found nothing" so a device with no touchscreen is not re-probed on every double-tap.
        self._is_root: bool | None = None
        self._touch_dev: adb.TouchDevice | None = None
        self._touch_probed = False
        # The true display size (BE-0326), resolved once via `wm size`; the resolution is fixed for a run.
        self._screen: base.Point | None = None
        self._natural_screen: base.Point | None = None
        # The outstanding read-lag barrier for a pan, if any (see `_advance_catchup`). Closed by the
        # first read that shows the pan and holds, so a run whose tree keeps up never waits.
        self._catchup: _Catchup | None = None
        # The last key actually proved to be a rest state — by `_settle`'s own two-consecutive-reads
        # poll, or by `_advance_catchup`'s projection-dwell closing a barrier (also a two-observations
        # -apart proof, just made of the reads a `wait`/`assert` already took). Deliberately separate
        # from `_last_stable_key`, which every `query()` call overwrites regardless of caller: trusting
        # *that* cache on a bare match would let `_settle` skip its poll on the strength of a single
        # unrelated read that never itself proved the tree was at rest — how a still-animating tree
        # got treated as settled in the `gestures` flake this field exists to fix. None until proved,
        # and reset to None whenever a poll runs out its budget without converging.
        self._settled_key: StableKey | None = None
        # Whether the latest `_settle` ended on the narrower, target-scoped agreement (BE-0550) rather
        # than a whole-screen one. `_device_act` reads it to decide whether a mark-less clock probe
        # needs the whole-screen settle back before the send.
        self._scoped_exit = False
        # Latched once the clock probe answered None after a scoped exit (an older resident server):
        # the read-lag barrier then has no device mark to close on, so no later gesture may take the
        # scoped exit, whose baseline key could come from a read mid-animation.
        self._clock_answered_none = False
        # Whether the cached projection still describes the screen. False after anything actuates, so
        # a pan re-reads its catch-up baseline instead of inheriting a pre-actuation one
        # (`_pan_baseline`). Actuators clear it by routing through `_act`, and every read sets it,
        # rather than each actuator clearing it by hand: an actuator added later that reached for
        # `_run` directly would otherwise silently reintroduce a stale baseline. Read-only commands
        # (`screenshot`, `wm size`) stay on `_run`, so they neither clear nor re-set it.
        self._tree_current = False

    def invalidate_settled_cache(self) -> None:
        """Clear every cache `_settle()`/`_pan_baseline` trust (`base.SettledCacheInvalidator`).

        For a change to the screen this driver did not itself actuate. `_act()` and its
        device-side/text-entry equivalents call this for the driver's own gestures.
        But an app relaunch or a crawl reset replaces the screen through `adb.Env` directly — never
        through this driver's actuators — so nothing upstream of this method would otherwise know to
        distrust a key proved on the screen before it. If the relaunched screen's projection happens
        to coincide with that stale key (the common case: a scenario starting and ending on the same
        home screen), `_settle`'s fast path would trust a single read of a screen this driver never
        proved at rest — the same class of bug `_settled_key` exists to close, reached through a door
        outside the driver's own actuators. One method, one place every such caller reaches for,
        rather than each hand-rolling the same three-field reset (which is exactly how the
        `_device_act`/`type_text` gaps this same item fixed were introduced in the first place)
        (BE-0351).
        """
        self._tree_current = False
        self._read_ordered = False
        self._settled_key = None
        # A tree a gesture's own reply carried (BE-0407 unit 19) describes the screen as of that
        # gesture, so anything that moves the screen afterwards retires it for the same reason it
        # retires `_settled_key`. `_device_act` seeds it *after* calling here, which is the only
        # ordering that leaves it alive.
        self._seeded_tree = None

    def _act(self, args: list[str]) -> str:
        """Issue an adb command that changes the screen, marking the cached projection stale.

        Every actuator goes through this rather than `_run` directly, so "did the screen move since the
        last read?" has one owner. `_pan_baseline` needs that answer: a pan whose catch-up baseline
        predates an actuation is worse than no baseline at all, because the first post-pan read moves
        off it and the barrier credits the pan as published. `test_every_actuator_invalidates_the_cached_tree`
        guards the set, so an actuator added later cannot quietly keep using `_run`.

        It also clears `_read_ordered`: a new actuation is one the next read must postdate afresh, so any
        order confirmed for the previous one is stale (BE-0332 Unit 3).

        And it clears `_settled_key`: a key proven stable before this actuation describes a screen this
        actuation may have just changed, so `_settle`'s fast path must not trust a later coincidental
        match against it — the same staleness `_read_ordered` guards against, one cache higher.
        """
        self.invalidate_settled_cache()
        return self._run(args)

    def query(self) -> list[base.Element]:
        """A tree the device did not report as unsettled, read again while it does.

        A tree the device gave up settling may be part old and part new, so a selector resolved against
        it can miss an element that is on screen (BE-0505). Each re-read is itself a condition wait on
        the device's settle. A screen that never settles costs `_UNSETTLED_REREADS` extra reads, then
        the latest tree is returned with a warning.

        Deliberately bounded by a count alone (BE-0505): a clock ceiling would give a slow host fewer
        re-reads, and each read is already bounded by the channel's socket timeout. The cost falls on
        the caller's own timeout: a `wait` evaluates only the tree each call returns, so an element
        that shows up and leaves between two of those on a never-settling screen goes unseen.
        """
        tree = self._read_once()
        for _ in range(self._UNSETTLED_REREADS):
            if self._device_settled is not False:
                return tree
            tree = self._read_once()
        if self._device_settled is False:
            logger.warning(
                "the device could not settle the tree in %d reads; resolving from the latest one",
                self._UNSETTLED_REREADS + 1,
            )
        return tree

    def _read_once(self) -> list[base.Element]:
        """One read, answered from a gesture's own reply when it carried one.

        What the settle poll and the catch-up barrier read through: both already loop, so `query`'s
        re-reads nested inside them would multiply the worst case.

        The device dumps the caught-up tree into the `/act` reply of a gesture whose publish it
        confirmed (BE-0407 unit 19), so the read the host would take next has already happened — a
        whole round trip, measured at 400-600 ms on this backend. It is consumed once and then gone:
        the *next* read after that is a genuine one, and any actuation in between retires it through
        `invalidate_settled_cache`.

        Safe precisely because of what the confirmation says: an accessibility event postdates the
        injection, so this tree cannot be the pre-gesture screen. Where the device could not confirm,
        it sends no tree and nothing is seeded — the driver reads for itself and arms the barrier, as
        it always did.
        """
        seeded, self._seeded_tree = self._seeded_tree, None
        if seeded is not None:
            return seeded
        return super().query()

    def _seed_from_act(self, read: HierarchyRead | None, mark: float | None) -> None:
        """Adopt the caught-up tree a confirmed gesture's reply carried, as if a read had returned it.

        Everything `_describe` does for a read of its own, minus the round trip: the identity map the
        next gesture counts peers against, the raw-dump record the `rawTree` capture reads, and the
        stable-key bookkeeping `_record_tree` keeps.

        What it deliberately does *not* set is `_settled_key`. Even a tree the device reports settled
        proves only that two of its dumps agreed, which a fling can do between two publishes — so
        treating it as proof of rest would let `_settle` take its fast path and perform no confirming
        read at all, on a screen that may still be animating. (A tree the device says it could not
        settle is not adopted at all.)
        That is the same trap `_advance_catchup` refuses when a barrier closes on a device mark, and
        the one `_SETTLE_DEADLINE_S` is wall-clock rather than count-based to avoid. The round trip
        is still saved: `_settle`'s poll consumes the seed as its first read instead of skipping the
        poll.

        The mark is re-checked here rather than taken on trust: the reply already had to carry a
        publish confirmation to get this far, and requiring the tree's own mark to postdate the
        gesture too means a server that mislabelled one header cannot seed a pre-gesture screen.

        A degenerate tree is refused for a different reason. `_read_settled_tree`'s transient-empty
        retry rides out the mid-transition dump this device is known to produce, and a seeded tree
        reaches `query()` without passing through it — so a sparse reply would be handed to a
        selector that the retry would have saved. Refusing it costs the round trip this unit saves
        and nothing else: the driver simply reads, with the retry, as it did before.
        """
        if read is None or read.mark is None:
            return  # the ordinary absence: an older server, or a gesture it could not confirm
        if read.settled is False:
            # The device's own settle gave up on this tree, and a bare `query()` would hand it to a
            # selector unconfirmed. Reading instead costs the one round trip the seed saves.
            logger.debug("device reply's tree never settled; reading again instead of seeding")
            return
        if mark is not None and read.mark <= mark:
            # Not ordinary at all: the reply confirmed a publish *and* carried a tree whose own mark
            # does not postdate the gesture, so the server's two marks disagree. Silence would leave
            # this guard indistinguishable from dead code while it fired on every gesture of a lease.
            if not self._seed_mark_warned:
                self._seed_mark_warned = True
                logger.warning(
                    "resident actuation confirmed a publish but its tree's read mark (%.0f) does "
                    "not postdate the gesture (%.0f); reading instead of seeding",
                    read.mark,
                    mark,
                )
            return
        root = read.root if read.root is not None else slice_hierarchy_root(read.text)
        if self._other_app_in_front(root) is not None:
            # A gesture that opened another member's app carried that app's tree back; reading
            # instead lets the read raise `AppNotInFront` rather than answer from it (BE-0447).
            return
        # `read.native_z`, not `self._native_z`: the reply's own measurements belong to the reply's
        # own tree, and this runs before the driver adopts them.
        els, identities = elements_with_identities(root, read.native_z)
        # `not els` as well as the transient test, which needs a richer tree to have been seen
        # first: an empty seed would answer a selector with nothing at all, and the read it
        # replaced would have retried.
        if not els or self._is_transient_empty(els):
            logger.debug("device reply carried a degenerate tree; reading again instead of seeding")
            return
        self._read_mark = read.mark
        self._device_settled = read.settled
        self._device_moved = read.unsettled_frames
        self._native_z = read.native_z
        self._raw_reply = read.text
        self._parsed_root = read.root if read.narrowed else None
        self._heads_up = read.heads_up
        self._identities = {id(el): ident for el, ident in zip(els, identities, strict=True)}
        self._last_tree = els
        self._record_tree(els)
        self._seeded_tree = els

    def _other_app_in_front(self, root: ET.Element | None) -> list[str] | None:
        """The packages *root* shows when it is not the tree of the app this driver addresses."""
        if not self._front_check or root is None or not self._front_package:
            return None
        shown = sorted({p for n in root.iter() if (p := n.get("package"))})
        # Empty means the tree named no package at all — the mid-transition dump
        # `_read_settled_tree`'s transient-empty retry exists to ride out — so "cannot tell", not
        # "another app": raising here would escape that retry on its first read.
        return None if not shown or self._front_package in shown else shown

    @property
    def api_level(self) -> int | None:
        """The device's API level, or None when the driver was built without one (BE-0583)."""
        return self._api_level

    @property
    def _front_package(self) -> str | None:
        """The package this driver addresses now: the innermost `app:` block's, else its own."""
        return self._app_stack[-1] if self._app_stack else self._package

    def require_front_app(self) -> None:
        """Refuse every read that does not show the app this driver addresses (BE-0447).

        Called once the device holds a second device-group member: the shared resident channel then
        dumps whichever app is in front, and a selector resolved against another member's tree would
        act on an element the step never meant (prime directive 2).
        """
        self._front_check = True

    def _describe(self) -> list[base.Element]:
        # `_read_source` refreshes `_native_z` for this read, so it is read after, never before.
        root = self._read_source()
        if (shown := self._other_app_in_front(root)) is not None:
            # Another member's tree: raised, never returned empty, so no check can pass on it.
            raise base.AppNotInFront(
                f"{self._front_package} is not in front ({', '.join(shown) or 'no app'} is) — bring "
                "it up with a foreground step addressed to its target"
            )
        els, identities = elements_with_identities(root, self._native_z)
        self._identities = {id(el): ident for el, ident in zip(els, identities, strict=True)}
        # The tree the identity map above describes. `_device_act` counts an element's peers against
        # *this* list, never against a tree it captured earlier: `_resolve` re-queries on a transient
        # not-found and `_scroll_into_view` re-settles, so the element it hands back can belong to a
        # later read than the one the caller settled — and the map is rebuilt by every read.
        self._last_tree = els
        return els

    def last_raw_source(self) -> base.RawSource | None:
        """The raw dump behind `_last_tree` (`base.RawSourceProvider`), or None before the first read.

        The `parsed_input` half is serialized here rather than on the read, because this accessor is
        the `rawTree` capture's own seam and nothing else calls it: a run that never takes that
        capture — every run by default — never pays to turn the narrowed tree back into a string
        (BE-0407 unit 23).
        """
        if self._raw_reply is None:
            return None
        parsed_input = (
            ET.tostring(self._parsed_root, encoding="unicode")
            if self._parsed_root is not None
            else None
        )
        return base.RawSource(text=self._raw_reply, suffix=".xml", parsed_input=parsed_input)

    def _read_source(self) -> ET.Element | None:
        """The hierarchy tree to parse: the resident channel when available, else `uiautomator dump`.

        Both sources speak UI Automator's own XML, so the parse behind them is unchanged
        (`elements_with_identities`, BE-0245). A resident-channel failure degrades to the dump
        subprocess with a loud warning —
        never silently, so a slower fallback read stays visible — leaving the backend no worse off
        than the dump-every-read path it replaces. A fault that reaches here has already been through
        the channel's own recovery, so it latches: reads stay on dump without re-logging or re-paying
        the connect timeout, until the server is back up (`_rejoin_live_channel`). The fetch itself
        tears the resident server down on that fault (`ResidentServer._read`), releasing the device's
        single UiAutomation session so the dump fallback is a clean degrade rather than one poisoned
        by a wedged-but-alive server.
        """
        self._rejoin_live_channel()
        if self._fetch_hierarchy is not None:
            # Tell the resident channel which mark to wait past (BE-0332 Unit 4): the pending gesture's
            # actuation mark, so the device blocks until a read postdates it and returns that read in one
            # round trip. None when nothing is pending, so a read that follows no gesture never waits.
            since = self._catchup.actuation_mark if self._catchup is not None else None
            t0 = time.monotonic()
            try:
                read = self._fetch_hierarchy(since)
                self._read_mark = read.mark
                self._device_settled = read.settled
                self._device_moved = read.unsettled_frames
                self._native_z = read.native_z
                logger.debug(
                    "resident read in %.2fs: mark %s, blocked on %s",
                    time.monotonic() - t0,
                    f"{read.mark:.0f}" if read.mark is not None else "none",
                    f"{since:.0f}" if since is not None else "nothing",
                )
                if read.mark is None and not self._mark_warned:
                    # A live channel whose reads carry no `X-Bajutsu-Read-Mark` disables the ordering
                    # test silently: `_advance_catchup`'s mark branch can never be satisfied, so every
                    # mark-armed gesture spends the whole `_READ_LAG_S` budget and closes on the timeout
                    # warning instead. That is slow and, worse, indistinguishable from a healthy run in
                    # the log — the timeout message names the benign case too. Say it once, so "the lane
                    # is on the mark path" stops being an assumption.
                    self._mark_warned = True
                    logger.warning(
                        "resident reads carry no %s header; the read-lag barrier cannot use the "
                        "device mark and every armed gesture will spend its full %.1fs budget",
                        "X-Bajutsu-Read-Mark",
                        self._READ_LAG_S,
                    )
                # `read.text` is the device's own reply, untouched — the primary artifact. The tree
                # bajutsu actually parsed becomes the secondary one (`parsed_input`) only where
                # narrowing changed something, and only if a `rawTree` capture asks for it; see
                # `last_raw_source`.
                self._raw_reply = read.text
                self._parsed_root = read.root if read.narrowed else None
                self._heads_up = read.heads_up
            except AdbResidentError as exc:
                logger.warning(
                    "resident hierarchy read failed (%s); falling back to `uiautomator dump` for "
                    "reads and coordinate injection for gestures until the server is back",
                    exc,
                )
                self._channel_loss = str(exc)
                self._revive_tried = False
                self._channel_notes.append(
                    f"resident channel lost ({exc}); reading via uiautomator dump, "
                    "gestures by coordinate"
                )
                self._fetch_hierarchy = None
                self._fetch_clock = None  # the clock endpoint shares the dead channel
                # Ditto for `/act`: a connection that cannot serve a read cannot serve an actuation
                # either, so this latches the coordinate degrade here rather than leaving `_device_act`
                # to rediscover the same dead channel — and re-warn — on every gesture for the rest of
                # the lease (BE-0339 Unit 4).
                self._act_unavailable_before_loss = self._act_unavailable
                self._act_unavailable = True
                # The read channel is gone rather than momentarily noisy, so this is the moment the
                # state explaining it still exists (BE-0367). Hooked here, at the propagation site,
                # and never on the act path: `AdbActUnsupported` and `AdbActUncertain` fire during
                # perfectly healthy runs, and capturing there would spend this run's cap before a
                # genuine stall could use it. Off unless the operator opted in.
                stall_diagnostics.capture(
                    "resident-read", stall_diagnostics.device_probes(self.serial)
                )
            else:
                # A body the channel could not narrow (garbled, or a null root mid-transition) comes
                # back with no tree; slicing it here yields None too, and the caller's empty-tree
                # degrade applies exactly as it did when this returned that body as text.
                return read.root if read.root is not None else slice_hierarchy_root(read.text)
        # The dump subprocess carries no event mark, so the barrier reverts to its wall-clock budget,
        # and no measured position either, so every element reports the honest absence.
        self._read_mark = None
        self._device_settled = None
        self._device_moved = None
        self._native_z = {}
        self._heads_up = None
        self._note_banner_guard_off()
        t0 = time.monotonic()
        text = self._run(adb.dump_cmd(self.serial))
        logger.debug(
            "dump read in %.2fs (no mark: the barrier is on its wall clock)", time.monotonic() - t0
        )
        self._raw_reply = text
        self._parsed_root = None  # already untouched: no narrowing
        return slice_hierarchy_root(text)

    def _rejoin_live_channel(self) -> None:
        """Go back to the resident channel when the server is up again.

        Another driver of a device group can have revived the server this one lost, and from then on a
        dump here would read an empty tree beside it.
        """
        recovery = self._channel_recovery
        if self._channel_loss is not None and recovery is not None and recovery.live():
            self._restore_channel()

    def _restore_channel(self) -> None:
        self._fetch_hierarchy, self._fetch_clock = self._resident_reads
        self._act_unavailable = self._act_unavailable_before_loss
        self._channel_notes.append(f"resident channel back after: {self._channel_loss}")
        self._channel_loss = None

    def drain_channel_notes(self) -> list[str]:
        """What the read channel did since the last call (`ChannelHealthReporter`)."""
        recovery = self._channel_recovery
        notes = recovery.drain_notes() if recovery is not None else []
        notes += self._channel_notes
        self._channel_notes = []
        return notes

    def channel_degraded(self) -> str | None:
        """Why reads are off the resident channel right now (`ChannelHealthReporter`).

        A server stopped through another driver of a device group counts too: this driver has not read
        since, so it holds no loss of its own, yet its next read would find the server gone.
        """
        if self._channel_loss is not None:
            return self._channel_loss
        recovery = self._channel_recovery
        return "resident server is stopped" if recovery and not recovery.live() else None

    def _record_tree(self, els: list[base.Element]) -> list[base.Element]:
        els = super()._record_tree(els)
        self._tree_current = True  # this read describes the screen as it is now
        self._advance_catchup(els)
        return els

    def _pan_baseline(self) -> StableKey | None:
        """The projection to measure a pan's catch-up against: the screen as it stands right now.

        Read afresh when something has actuated since the last read. A baseline predating that
        actuation already differs from whatever the next read shows, so the first post-pan read would
        move off it, `_advance_catchup` would credit that as the pan being published, and the pan's own
        lag would go unwaited — the fix would silently not apply. The common paths cost nothing extra:
        a directional `swipe` and a `drag` resolve their endpoints from a `query()` in the same step,
        and `_scroll_toward` runs straight after a `_settle`. Only a pan reached with no fresh read
        (the coordinate form `swipe: { from, to }`, or one preceded by a screenshot capture) pays one.

        A pan still waiting to publish is drained first, because re-reading cannot rescue that case: the
        read itself would return the pre-pan screen, so the new baseline would predate the earlier pan
        and the earlier pan's publish would later be mistaken for this one's. Two pans back-to-back is
        not hypothetical — it is the shape of the scenario this fix targets, whose consecutive `swipe`
        steps resolve their endpoints through `query()` and never reach `_settle`, so nothing else
        drains the barrier between them. A single pan pays nothing: `_catchup` is None and
        `_await_catchup` returns at once.
        """
        self._await_catchup()
        if not self._tree_current:
            self.query()
        return self._last_stable_key

    def _capture_mark(self) -> float | None:
        """The device clock (`SystemClock.uptimeMillis`) right now, or None if it cannot be read.

        Taken just before a gesture (BE-0332 Unit 3) so a later read must postdate it — on the device's
        own clock, no host-to-device skew — to count as caught up. None on the dump path (no resident
        clock channel) or an older server without the `/clock` endpoint; the barrier then rests on its
        wall-clock budget, which never accepts a stale read, only waits longer for a fresh one.
        """
        if self._fetch_clock is None:
            return None
        mark = self._fetch_clock()
        if mark is None and not self._clock_warned:
            # The read channel is live (a clock probe was configured) but `/clock` did not answer — an
            # older server without the endpoint, or a one-off fault. The barrier stays correct on its
            # wall-clock budget for each gesture whose mark probe returns None (the probe keeps being
            # attempted on subsequent gestures; this latch only suppresses repeated identical warnings).
            self._clock_warned = True
            logger.warning(
                "resident clock probe returned no mark; read-lag barrier falls back to its "
                "wall-clock budget for gestures where the probe cannot answer"
            )
        return mark

    def _arm_catchup(self, pre_key: StableKey | None, actuation_mark: float | None) -> None:
        """Open a catch-up barrier for the gesture that just fired, anchored on `actuation_mark`.

        Called after the gesture returns, so the budget starts when the content actually stopped. With
        no projection to compare against there is nothing to detect, and nothing is armed. `actuation_mark`
        is the device clock taken before the gesture (BE-0332 Unit 3): when present, `_advance_catchup`
        closes the barrier on the first read that postdates it; when None (the dump path), it falls back
        to the projection-changed-and-dwelt heuristic.
        """
        if pre_key is not None:
            now = time.monotonic()
            self._catchup = _Catchup(
                pre_key, now + self._READ_LAG_S, pre_key, now, actuation_mark, now
            )
            logger.debug(
                "catchup armed: budget %.1fs, %s",
                self._READ_LAG_S,
                (
                    f"device mark {actuation_mark:.0f}"
                    if actuation_mark is not None
                    else f"no mark, dwell {self._CATCHUP_DWELL_S}s on the dump path"
                ),
            )

    def _advance_catchup(self, els: list[base.Element]) -> None:
        """Fold one read into the pending gesture's barrier, closing it once the tree has caught up.

        Runs on **every** read, not only the ones `_await_catchup` issues, so the reads the runner
        already takes between a gesture and the next actuator — a `wait`, an `assert`, a post-step
        capture — close the barrier and a run whose tree keeps up waits for nothing.

        With a device event mark (BE-0332 Unit 3, the resident channel), the answer is exact: the read
        caught up the moment its mark postdates `actuation_mark`. That is a true ordering test — the
        device published an update after the gesture — so it needs no host dwell: the resident reader
        blocks on that same mark (BE-0332 Unit 4, `GET /source?since=`) until it can return a tree the
        gesture has reached. The mark settles *staleness* (the read postdates the gesture); the device
        then closes *tearing* (a dump caught mid-republish) with its own bounded settle before it
        answers, so the two together make the read whole, not merely fresh. A read carrying no mark (the
        channel died back to dump mid-barrier) simply never satisfies it, and the wall-clock deadline in
        `_await_catchup` bounds the wait.

        Without a mark (the `uiautomator dump` fallback), the barrier keeps its earlier heuristic: a
        read counts as caught up only once its projection differs from the pre-gesture one *and* has
        held for `_CATCHUP_DWELL_S`. Differing alone is not enough, because the catch-up is not
        atomic: Android republishes node bounds one node at a time, so a read taken mid-catch-up is
        *torn* (some frames new, the rest still pre-gesture). Closing the barrier on a torn read would
        hand the next actuator a partly-stale tree with no dwell left to ride the tear out, and
        `_settle`'s two-equal-reads poll would accept it — the same failure this fix exists to stop,
        reached by another door. Requiring the dwell is BE-0245's "bound by elapsed time, not read
        count" applied to the catch-up itself. A tear outlasting the dwell would still get through;
        the dwell is sized above the widest one observed, not proven impossible.

        The barrier test ignores a degenerate read: its projection differs from every real one, so
        crediting it would close the barrier on a tree the read path is itself still retrying. It
        still counts toward `_MIN_DEVICE_WAITS`, which measures requests the device answered;
        excluding it would leave `_await_catchup` no exit on a screen that stays degenerate.
        """
        catchup = self._catchup
        if catchup is None:
            return
        catchup.reads += 1
        if self._is_transient_empty(els):
            return
        if catchup.actuation_mark is not None:
            if self._read_mark is not None and self._read_mark > catchup.actuation_mark:
                self._catchup = None
                # Order confirmed by the device, not merely by the barrier going quiet: only this path
                # sets `_read_ordered`, so `read_postdates_actuation` never mistakes a timed-out or
                # dump-heuristic close for a genuine postdate (BE-0332 Unit 3).
                self._read_ordered = True
                logger.debug(
                    "catchup closed by device mark in %.2fs (read %.0f > actuation %.0f)",
                    time.monotonic() - catchup.armed_at,
                    self._read_mark,
                    catchup.actuation_mark,
                )
            return
        key = self._last_stable_key
        now = time.monotonic()
        if key != catchup.key:
            catchup.key, catchup.since = key, now
        if key != catchup.pre_key and now - catchup.since >= self._CATCHUP_DWELL_S:
            self._catchup = None
            # The dwell is itself a two-observations-apart proof of rest (BE-0245's own rationale for
            # requiring it, not just a changed projection) — `_settle`'s fast path may trust a future
            # match against this key without re-polling. The mark-closing branch above sets no such
            # thing: postdating the actuation proves order, not rest, so a still-moving fling would
            # hand `_settle` a premature "proven" key with no dwell to have caught it.
            self._settled_key = key
            logger.debug("catchup closed by projection dwell in %.2fs", now - catchup.armed_at)

    def _catchup_evidence(self, catchup: _Catchup) -> str:
        """Why the barrier below did not close, in the terms of whichever test it was applying.

        The timeout message names two causes it cannot tell apart, and the numbers here are what
        separates them. On the mark path a newest read mark that never passed the actuation mark says
        the device published no accessibility event at all — the gesture moved nothing, or never
        landed. One that passed it would have closed the barrier, so seeing it here at all is the
        finding. On the dump path the projection either moved or it did not.
        """
        if catchup.actuation_mark is None:
            moved = catchup.key != catchup.pre_key
            return f"the projection, which {'moved but never dwelt' if moved else 'never moved'}"
        newest = self._read_mark
        if newest is None:
            return f"device mark {catchup.actuation_mark:.0f}, and no read carried a mark at all"
        return (
            f"device mark {catchup.actuation_mark:.0f}; the newest read was "
            f"{newest:.0f} ({newest - catchup.actuation_mark:+.0f}ms)"
        )

    def _await_catchup(self) -> None:
        """Re-read until the pending actuation shows in the tree, or its lag budget is spent.

        Spent means both `_READ_LAG_S` has passed and `_MIN_DEVICE_WAITS` reads have completed.

        The one thing the two-consecutive-equal-reads settle below cannot do on its own: a lagging
        Android tree is *self-consistently* lagging, so any number of reads agree with each other and
        agree on the pre-actuation frames. What separates a caught-up read from a stale one is
        `_advance_catchup`'s test, which this drives reads until; the wall-clock budget bounds the wait
        when an actuation legitimately changed no frame (a pan already at the end of the content, or a
        tap that only moved a mirrored value — BE-0332 arms the barrier for center-resolving taps too).
        """
        while (catchup := self._catchup) is not None:
            now = time.monotonic()
            if now >= catchup.deadline and catchup.reads >= self._MIN_DEVICE_WAITS:
                # Loudly, not silently: the actuator may be about to resolve a coordinate from a tree
                # that never published the last actuation, which is the failure whose bare `expect`
                # mismatch cost a full artifact investigation to explain. Both causes are named because
                # the driver cannot tell them apart, and the benign one is routine — an actuation that
                # moves no frame (a pan at the end of the content, or a tap that only changes a mirrored
                # value) never differs the projection, so the barrier can only end here. The message
                # names the actuator neutrally because BE-0332 arms this for taps, not only pans;
                # asserting the lag would send an investigator after a bug that never happened.
                logger.warning(
                    "read lag: the last gesture did not show in the tree within %.1fs (%d reads) — "
                    "either the "
                    "tree never published it, or it moved no frame (e.g. a pan already at the end of "
                    "the content, or a tap that changed only a mirrored value). Resolving from the "
                    "current screen. Waited on %s",
                    now - catchup.armed_at,
                    catchup.reads,
                    self._catchup_evidence(catchup),
                )
                self._catchup = None
                return
            time.sleep(self._SETTLE_POLL_S)
            self._read_once()  # `_advance_catchup` closes the barrier once the tree has caught up

    def settled_query(self) -> list[base.Element]:
        """A tree fit to resolve an actuation target from (`base.SettledReadProvider`).

        The driver's own actuators reach `_settle` through `_center`; a directional `swipe` and a
        `drag` resolve their anchor above the driver, so without this seam they would anchor on a
        bare `query()` — the one selector-addressed actuation the catch-up barrier never covered.
        """
        return self._settle()

    def _settle(self, sel: base.Selector | None = None) -> list[base.Element]:
        """Wait until the tree's identifier-frame projection stops changing, or give up.

        Compares (identifier, frame) only — ignoring volatile value/traits/label — so data changes on
        a static screen do not trigger extra polls. The fast path trusts a match against
        `_settled_key`, never against `_last_stable_key` directly — that cache is overwritten by
        every `query()` call regardless of caller (`wait`'s own poll, a bare `assert`, `_pan_baseline`,
        the not-found retry in `_resolve`, ...), so a bare match against it would let a read that
        merely happened to agree with some unrelated single prior read skip the poll, on no stronger
        evidence than coincidence. `_settled_key` is set only where genuine rest was actually proved:
        here, when this method's own poll sees two consecutive reads agree, and in
        `_advance_catchup`, when its projection-dwell closes a barrier — a real two-observations-apart
        proof by the same logic, just reached through the reads a `wait`/`assert` already took rather
        than a poll of this method's own. It is deliberately *not* set when a catch-up barrier closes
        on a device-mark postdate: that proves order (this read is not stale relative to the gesture),
        not rest (the tree stopped moving) — a fling can keep publishing well past the first read that
        postdates the gesture's mark, so trusting that alone would resurrect the very bug this fast
        path exists to avoid. The poll ends on the later of a wall-clock deadline and a floor of
        completed reads (BE-0505), so it spans a real animation whatever the read costs — the resident channel's fast read
        (BE-0245) would otherwise collapse the window and let a still-moving tree pass as settled.

        A pending pan is waited out first (`_await_catchup`), then the stability poll runs as before.
        Both halves are needed: the first gets past a wholly pre-pan tree, and the second gets past
        the *torn* tree that the catch-up passes through — Android republishes node bounds one node at
        a time, so the read that first differs can still carry most of the old frames.

        With `sel` (BE-0550), a gesture the device-side channel will re-resolve may also end the wait
        on `_scoped_agree`: two reads that agree on the target and what overlaps it, whatever moves
        elsewhere. Only where the device re-reads the target's bounds itself, each read held still at
        the target on the device (settled, or unsettled only away from it — BE-0573, `_scoped_rest`),
        and the clock probe can still supply the barrier's mark. Such an exit proves no whole-screen
        rest, so it clears `_settled_key` instead of setting it.
        """
        self._await_catchup()
        self._scoped_exit = False
        scoped = (
            sel is not None
            and self._act_fn is not None
            and not self._act_unavailable
            and self._fetch_clock is not None
            and not self._clock_answered_none
        )
        t0 = time.monotonic()
        tree = self._read_once()
        key = self._last_stable_key
        if (
            self._settled_key is not None
            and key == self._settled_key
            and self._device_settled is not False
        ):
            return tree
        # From here, not from `t0`: the budget is sized for the *polling* reads, so folding the first
        # read into it would cost the ~2.4s dump path a whole attempt — the shrink the constant's own
        # comment warns against. `t0` stays for the elapsed figure the log reports.
        deadline = time.monotonic() + self._SETTLE_DEADLINE_S
        reads = 1
        agreed = False  # whether the last two reads' frames agreed, whatever the device said
        prev: _DeviceRead = (tree, self._device_settled, self._device_moved)
        while time.monotonic() < deadline or reads - 1 < self._MIN_DEVICE_WAITS:
            time.sleep(self._SETTLE_POLL_S)
            tree = self._read_once()
            reads += 1
            new_key = self._last_stable_key
            cur: _DeviceRead = (tree, self._device_settled, self._device_moved)
            if (
                scoped
                and sel is not None
                and _scoped_rest(prev, cur, sel, frames_moved=new_key != key)
            ):
                self._settled_key = None
                self._scoped_exit = True
                logger.debug(
                    "settled for %r after %d reads in %.2fs (target and its neighbors at rest)",
                    sel,
                    reads,
                    time.monotonic() - t0,
                )
                return tree
            prev = cur
            # A tree the device could not settle proves nothing, even when its frames agree.
            agreed = new_key == key
            if agreed and self._device_settled is not False:
                # Proved, not merely observed: this is the first time two consecutive reads have
                # actually agreed, so — unlike `_last_stable_key` — trusting a future match against
                # this key on the fast path above is sound.
                self._settled_key = new_key
                logger.debug("settled after %d reads in %.2fs", reads, time.monotonic() - t0)
                return tree
            key = new_key
        # Louder than the poll's other exits: the actuator about to resolve from this tree is
        # resolving from a screen that was still moving when the budget ran out. Also clears
        # `_settled_key`: the tree never proved stable this round, so a later call must not treat a
        # bare match against whatever it lands on next as already proved either.
        self._settled_key = None
        logger.warning(
            "settle: %s after %d reads in %.1fs; resolving from the latest one",
            "the frames agreed but the device could not settle the tree"
            if agreed
            else "the tree was still changing",
            reads,
            # Measured, not the budget constant: the first read happens before the deadline starts,
            # so on the ~2.4s dump path the constant would undercount the real wait by that much.
            # The success line above reports the same figure, so the two exits are comparable.
            time.monotonic() - t0,
        )
        return tree

    def drain_actuations(self) -> Drained:
        """The concrete actuations performed since the last drain (`ActuationReporter`)."""
        return self._actuations.drain()

    def _log_coordinate(
        self,
        gesture: str,
        point: base.Point,
        el: base.Element,
        *,
        duration_s: float | None = None,
        scale: float | None = None,
        radians: float | None = None,
    ) -> None:
        """Record a host-injected coordinate aimed at an element the driver resolved itself."""
        self._actuations.record(
            Actuation(
                gesture=gesture,
                via="coordinate",
                unit=_UNIT,
                points=(point,),
                frame=el["frame"],
                target=el["identifier"],
                duration_s=duration_s,
                scale=scale,
                radians=radians,
            )
        )

    def _log_identity(self, gesture: str, el: base.Element, duration_ms: int | None) -> None:
        """Record a device-side actuation: the element it named, and no coordinate (the device chose it)."""
        self._actuations.record(
            Actuation(
                gesture=gesture,
                via="identity",
                unit=_UNIT,
                frame=el["frame"],
                target=el["identifier"],
                duration_s=None if duration_ms is None else duration_ms / 1000,
            )
        )

    def _center(self, sel: base.Selector) -> tuple[base.Point, base.Element]:
        """The target's frame center, plus the element it came from (for the actuation record)."""
        frame, el = self._resolve_frame_and_screen(sel)
        return base.frame_center(frame), el

    def _resolve_frame_and_screen(self, sel: base.Selector) -> tuple[base.Frame, base.Element]:
        """The target's frame (in tree pixels) and the resolved element.

        Shared by the center-based actuators (tap / double-tap) and the two-finger gestures (BE-0232),
        which need the frame's size, not just its center — so an occluded `pinch` / `rotate` target
        also raises `ElementNotTappable` here, correctly, though the scroll safety net
        (`_tap_with_recovery`, above the driver) wraps only the tap family in this first slice.
        """
        el, tree = self._resolve_target(sel)
        # The single most useful line when an actuation lands on nothing: the coordinate it is about
        # to touch, and the tree it came from. A frame from a stale read looks entirely ordinary on
        # its own — it is only wrong relative to where the content actually is.
        logger.debug("resolved %r to frame %s of %d elements", sel, el["frame"], len(tree))
        # Document order as a paint-order proxy (`base.topmost_at_point`): correct for Compose's
        # `zIndex` and the ordinary undecorated case on either toolkit; can misjudge a View-based
        # layout that uses `elevation`, which reorders drawing without reordering the accessibility
        # tree (measured on-device during this feature's design spike, not merely theorized).
        return el["frame"], el

    def _resolve_target(
        self, sel: base.Selector, *, scoped: bool = False
    ) -> tuple[base.Element, list[base.Element]]:
        """Settle, resolve `sel` uniquely, and make sure nothing covers it; the element and its tree.

        Shared by both actuation paths, the device-side one (`_device_act`) and the coordinate one
        (`_resolve_frame_and_screen`), so neither can exempt a target from a check the other makes.

        A heads-up notification covering the target's center is swiped away first, and the target
        resolved again on the screen that leaves (BE-0496): `adb shell input` and the device's own
        injection both deliver a touch to the topmost window, which is SystemUI's, so the touch would
        open the notification's app instead. The banner arrives with the read the resolve already
        took, so the check costs no read of its own. The number of banners one gesture clears is
        bounded, so a stream of them fails the step rather than holding it forever.

        `scoped` lets the settle end on the target's own neighborhood (BE-0550). Only `_device_act`
        passes it: the device re-reads the target's bounds before it injects, whereas the coordinate
        path lands a touch on the Python-side frame and keeps the whole-screen proof.
        """
        cleared = 0
        while True:
            tree = self._settle(sel if scoped else None)
            try:
                el, tree = self._resolve(sel, timeout=self._RESOLVE_TIMEOUT_S, initial_tree=tree)
            except base.AppNotInFront:
                # Another app's tree is never "absent here": it must not read as untappable or be
                # scrolled through, so it fails the step by name instead (BE-0447).
                raise
            except base.ElementNotFound:
                # Not in the current viewport — scroll toward it and re-query (BE-0210). An
                # ambiguous match still fails fast: only not-found triggers a scroll, so
                # `resolve_unique`'s AmbiguousSelector propagates unchanged. The settled tree seeds
                # the first scroll so it is oriented on stable frames rather than a fresh (possibly
                # mid-transition) read.
                el, tree = self._scroll_into_view(sel, tree, scoped=scoped)
            center = base.frame_center(el["frame"])
            if self._heads_up is not None and _covers(self._heads_up.frame, center):
                if cleared == self._BANNER_CLEARS_PER_GESTURE:
                    raise base.NotificationBannerBlocking(
                        f"notification banners kept covering {sel!r}: "
                        f"{cleared} cleared, another arrived"
                    )
                self._clear_banner_covering(center)
                cleared += 1
                continue
            base.raise_if_covered(tree, el, sel)
            return el, tree

    def is_tappable(self, sel: base.Selector) -> bool:
        """Whether `sel` resolves to a unique element that is not covered by another.

        Enforces the same document-order proxy `_resolve_frame_and_screen` uses at actuation
        time, but deliberately as its own settled read rather than a call through that method:
        that method's not-found path calls `_scroll_into_view`, which actually scrolls — routing
        this pure query through it would let a single call silently move the screen, which
        `scroll_until_tappable`'s stop predicate (called repeatedly, once per scroll step) would
        then double-count against its own step bound. Not found means "not tappable" (`False`),
        matching every other backend's convention for a target not yet in the tree; an ambiguous
        selector still raises `AmbiguousSelector`, since occlusion is a different question from
        selector ambiguity.

        Never actuates and never has a fixed sleep, so it is safe to call repeatedly with no side
        effects — but it is not a bare single-shot read either: `_settle()` below is a bounded
        catch-up read plus a stability poll (up to `_SETTLE_DEADLINE_S`), and `_resolve` carries its
        own bounded retry (`_RESOLVE_TIMEOUT_S`) for a target that is only momentarily absent. Both
        bounded waits are deliberate, not incidental, so a caller polling this in a loop (the
        recovery path above) pays real, if bounded, time on top of what each scroll step already
        settles for.
        """
        tree = self._settle()
        try:
            el, tree = self._resolve(sel, timeout=self._RESOLVE_TIMEOUT_S, initial_tree=tree)
        except base.AppNotInFront:
            # Another app's tree is never "absent here": it must not read as untappable or be
            # scrolled through, so it fails the step by name instead (BE-0447).
            raise
        except base.ElementNotFound:
            return False
        return base.topmost_at_point(tree, base.frame_center(el["frame"]), el) is None

    def _scroll_into_view(
        self, sel: base.Selector, tree: list[base.Element], *, scoped: bool = False
    ) -> tuple[base.Element, list[base.Element]]:
        """Scroll toward `sel` and re-query, bounded by `_SCROLL_RETRIES`, then fail deterministically.

        A condition wait, not a fixed sleep: each attempt swipes once (default up), then re-reads
        via `_settle` so the scroll's fling has stopped before the tree is resolved (a bare read
        right after the swipe can miss an element still sliding in, over-scrolling past it), and
        retries the unique resolve. A selector that never renders still raises ElementNotFound.

        Returns the tree the resolution succeeded against alongside the element, so a caller that
        also needs the current (post-scroll) screen — not the pre-scroll one it seeded this call
        with — never has to re-query for it.
        """
        for attempt in range(1, self._SCROLL_RETRIES + 1):
            self._scroll_toward(tree)
            tree = self._settle(sel if scoped else None)
            try:
                el = base.resolve_unique(tree, sel)
            except base.ElementNotFound:
                logger.debug(
                    "scroll %d/%d: %r still not in the tree", attempt, self._SCROLL_RETRIES, sel
                )
                continue
            logger.debug(
                "scroll %d/%d brought %r into the tree", attempt, self._SCROLL_RETRIES, sel
            )
            return el, tree
        raise base.ElementNotFound(f"no match (not found even after scrolling): {sel!r}")

    def _scroll_toward(self, tree: list[base.Element]) -> None:
        w, h = screen_size_from_elements(tree)
        if w <= 0 or h <= 0:
            # A degenerate/empty tree gives no screen extent to swipe across; a zero-length or
            # edge-column swipe would be a silent no-op that burns the retry budget and then fails
            # with a misleading "not found after scroll". Fail loudly with the real cause (BE-0210).
            raise base.ElementNotFound(
                "cannot scroll (element tree is empty — UI Automator returned no elements)"
            )
        cx = w / 2
        self.swipe((cx, h * self._SCROLL_FROM_FRAC), (cx, h * self._SCROLL_TO_FRAC))

    def _actuate_centered(self, args: list[str]) -> None:
        """Actuate a command whose target was just resolved, then open a read-lag barrier for it.

        A center-resolving tap can change the layout (open a menu, expand a row, advance a stepper),
        and Android publishes that update a beat after the actuation returns — so without a barrier the
        next actuator's `_settle` accepts the still-pre-tap tree and resolves against stale frames, the
        `gestures` long-press flake (BE-0332 Unit 2). The just-resolved tree is the baseline, so no
        extra read is paid; a tap that moves nothing visible spends the budget exactly as a pan at the
        end of the content does. `tap_point` is deliberately excluded: it resolves no selector, so it
        has no target-from-a-layout to postdate, and arming there would steal a following pan's fresh
        baseline (`_pan_baseline`).

        Precondition: the caller has just resolved its target through `_center*` → `_settle`, which
        both drained any outstanding prior barrier (`_await_catchup`) and populated `_last_stable_key`
        with the layout resolved against. That is why the baseline is `_last_stable_key` directly, not
        a fresh `_pan_baseline()` read — the resolve already paid for both. A center actuator wired here
        without that preceding resolve would leave `_last_stable_key` None and silently arm nothing.
        """
        pre_key = self._last_stable_key
        mark = self._capture_mark()
        # The coordinate the device path exists to avoid computing this far ahead of the touch. Paired
        # with the `resolved … to frame` line above, this is the whole of "where did it actually tap".
        logger.debug("coordinate injection: %s", " ".join(args[-5:]))
        self._act(args)
        self._arm_catchup(pre_key, mark)

    # How many times a `stale` reply is answered by re-resolving before the gesture falls back to the
    # coordinate path. `stale` means the screen moved between the host's resolve and the device's, so a
    # re-read is the fix and usually succeeds at once; a target that keeps moving is a moving target,
    # not a channel fault, so the attempts are few. Mirrors the XCUITest channel's own bound (BE-0289).
    _STALE_MAX_ATTEMPTS = 3
    # The heads-up clearance before a gesture (BE-0496). Sized from Unit 1's measurement on API 33-35
    # emulators: from the dismissing swipe until a read confirmed the banner gone took at most 2.3s,
    # the confirming read included. A swipe that has not cleared it after `_BANNER_RESWIPE_S` is
    # taken as missed (a banner swiped mid-slide) and sent again; `_BANNER_CLEARANCE_S` leaves room
    # for that second swipe's own dismissal. Its own budget, not the orchestrator's 2s sweep wait,
    # which is short because a leftover banner there costs one screenshot, not the step.
    _BANNER_CLEARANCE_S = 6.0
    _BANNER_RESWIPE_S = 2.5
    _BANNER_POLL_S = 0.1
    # How many banners one resolve clears before it fails: a notification storm must not hold a
    # step forever, and three in a row is already far past anything a test device sends. Counted per
    # `_resolve_target` call, so a gesture whose device-side attempt goes stale and resolves again
    # starts a fresh count; each pass is still bounded by its own clearance waits.
    _BANNER_CLEARS_PER_GESTURE = 3

    # Fallback guards, each a distinct reason the coordinate path takes the gesture, inside the
    # bounded stale-retry loop on the actuation path: the count tracks those cases, and a split
    # would change run-path risk (BE-0386).
    def _device_ordinal(
        self, el: base.Element, kind: str, sel: base.Selector
    ) -> tuple[NodeIdentity, int, int] | None:
        """`el`'s identity, its ordinal among the nodes sharing it, and their count; None if unsendable."""
        identity = self._identities.get(id(el))
        if identity is None:
            # A seeded read: this driver never parsed that tree, so it recorded no identity to
            # address the element by. Nothing to send.
            logger.debug("device %s: %r came from an unparsed tree; nothing to send", kind, sel)
            return None
        same = [e for e in self._last_tree if self._identities.get(id(e)) == identity]
        index = next((i for i, e in enumerate(same) if e is el), None)
        if index is None:
            # `el` outlived the read its peers were counted from. Rather than send an ordinal
            # measured against the wrong screen, send nothing.
            logger.debug("device %s: %r outlived the read its peers were counted from", kind, sel)
            return None
        return identity, index, len(same)

    def _landed_on_device(
        self,
        kind: str,
        sel: base.Selector,
        outcome: ActOutcome,
        pre_key: StableKey | None,
        mark: float | None,
    ) -> None:
        """The bookkeeping after the device confirmed it acted: drop the cache, then seed or arm."""
        # The gesture happened on the device, so the cached tree is stale whichever branch
        # follows — the same bookkeeping `_act` does for a coordinate injection.
        self.invalidate_settled_cache()
        if outcome.published_mark is not None and (mark is None or outcome.published_mark > mark):
            # The device followed its own gesture to the accessibility event that published it
            # before answering (BE-0339 Unit 5), so the next read cannot describe the
            # pre-gesture screen and there is nothing left for a barrier to wait out. Skipping
            # it is worth a read: `_settle` would otherwise open with `_await_catchup`'s poll
            # sleep plus a whole extra `query()`, the dominant per-step cost on this backend
            # (BE-0234).
            #
            # The mark is compared, not merely counted. `mark` and `published_mark` are both
            # `SystemClock.uptimeMillis` readings, so the ordering the header claims is
            # checkable here — and a reply whose mark does not actually postdate the gesture
            # (a server that repurposes the header, a value carried over from an earlier
            # injection) would otherwise disable the barrier on the strength of the header
            # merely existing. `mark is None` is the older server with no `/clock` endpoint:
            # nothing to compare against, so the presence of a publish is all there is to go
            # on, exactly as the barrier itself falls back to its wall-clock budget there.
            #
            # The claim is the device's, never this driver's assumption. A first pass at this
            # unit asserted the resident session synchronized with the platform's idle state
            # and stopped arming on that basis; it does not, and a coordinate-resolving
            # follower (`pinch`, `rotate`, a directional `swipe`/`drag` anchor) has no `stale`
            # re-resolve to self-heal with — see BE-0339's Progress log. Only a mark the device
            # actually observed clears the barrier now, so an endpoint that cannot confirm
            # falls through to the branch below rather than being taken at its word.
            logger.debug(
                "device %s on %r: publish confirmed at %.0f; no catchup barrier armed",
                kind,
                sel,
                outcome.published_mark,
            )
            # The same confirmation licenses adopting the tree the reply carried, when it
            # carried one (BE-0407 unit 19) — so the read `_settle` opens with is already done.
            self._seed_from_act(outcome.read, mark)
        else:
            self._arm_catchup(pre_key, mark)

    def _device_act(self, sel: base.Selector, kind: str, duration_ms: int | None = None) -> bool:
        """Perform `kind` on `sel` device-side, or return False to leave it to the coordinate path.

        Resolution stays here: `_resolve_frame_and_screen` settles the tree and `resolve_unique` picks
        the element, so an ambiguous selector still fails immediately and a not-found one still scrolls
        into view — the determinism core is untouched. Only the *coordinate* moves to the device, which
        reads the element's bounds from its own dump microseconds before injecting.

        Returns False on every *infrastructure* reason the device path cannot serve this gesture: no
        channel, an element whose identity this read did not record, a `stale` reply that re-resolving
        did not settle, or a channel fault that injected nothing. The caller then injects a coordinate
        exactly as before, so a device without the endpoint is no worse off than one that never had
        it. Two outcomes still raise, as real test outcomes rather than infrastructure fallbacks:
        `ElementNotTappable` when the resolved target is covered (see below), and `UnsupportedAction`
        when the server's injector refused a gesture that may already have landed partway
        (`AdbGestureRejected`).

        This is the resident channel's own resolution, distinct from `_resolve_frame_and_screen`'s (the
        coordinate-path fallback below): both enforce the same tappability check, since a resident
        channel being available — the common case — must not silently exempt an occluded target from
        it, only the *coordinate* moves to the device.
        """
        if self._act_fn is None or self._act_unavailable:
            return False
        attempts = 0
        while attempts < self._STALE_MAX_ATTEMPTS:
            el, _tree = self._resolve_target(sel, scoped=True)
            ordinal = self._device_ordinal(el, kind, sel)
            if ordinal is None:
                return False
            identity, index, count = ordinal
            if self._act_unavailable:
                # Every read between the entry guard and here — `_settle`, a not-found retry inside
                # `_resolve`, `_scroll_into_view` — goes through `_read_source`, which can itself
                # discover a dead resident channel mid-loop and latch this (BE-0339 Unit 4). One check
                # right before the send, rather than one after each read, covers every such window:
                # nothing between the entry guard and here needs the channel, only the send does. Left
                # unchecked, the request would go out to a connection the driver just tore down, fault,
                # and log a "the channel stays in use" warning that contradicts the latch just set.
                return False
            pre_key = self._last_stable_key
            # Two different marks, conflated into one until BE-0407 unit 16. `since` is what the
            # device's own pre-injection read must postdate — the *previous* gesture's mark, the same
            # value `_read_source` passes — and `mark` anchors the barrier armed for *this* gesture,
            # so it is the clock as of now. Sending `mark` for both asked the device to wait for an
            # event newer than the instant the request was built: on a settled screen no such event
            # can exist, so every gesture spent the server's whole `POSTDATE_BUDGET_MS`. Measured on
            # an API 34 emulator: 2217ms and 2042ms with the fresh mark, 64ms and 62ms with the
            # pending one — the wait is spent before the staleness check, so a `stale` reply paid it
            # too. Nothing is weakened: `_settle` above has already drained any pending barrier, the
            # device still settles its own bounds read, and the value sent is exactly the one the
            # endpoint's contract asks for.
            request = ActRequest(
                kind=kind,
                identity=identity,
                index=index,
                count=count,
                since=self._catchup.actuation_mark if self._catchup is not None else None,
                duration_ms=duration_ms,
            )
            mark = self._capture_mark()
            if mark is None and self._scoped_exit and self._fetch_clock is not None:
                # No device mark, so the barrier this gesture arms closes on a changed key that then
                # holds, and its baseline came from a read that may be mid-animation. Latch the
                # channel off the scoped exit and resolve again on a whole-screen settle (BE-0550).
                self._clock_answered_none = True
                logger.debug(
                    "device %s on %r: no clock mark after a scoped settle; re-settling", kind, sel
                )
                continue  # not a device attempt: nothing was sent, so it costs none
            attempts += 1
            # Recorded per attempt, before the endpoint answers, so a declined or faulted request still
            # shows what it aimed at — and a gesture that then falls back records the coordinate
            # injection after this, in the order the two happened. The device picks the touch point
            # from its own dump, so there is no point to state here; `target` is the *normalized*
            # identifier, never the `NodeIdentity` tuple sent over the wire, whose `content-desc` and
            # `text` components can hold a resolved `${secrets.*}` (see `actuation.py`, rule 3).
            self._log_identity(kind, el, duration_ms)
            try:
                outcome = self._act_fn(request)
            except AdbActUnsupported as exc:
                self._actuations.settle(False)
                # Permanent for this lease: stop probing, so the degrade costs one round trip rather
                # than one per gesture (BE-0234).
                self._act_unavailable = True
                if not self._act_warned:
                    self._act_warned = True
                    logger.warning(
                        "resident actuation unavailable (%s); falling back to coordinate injection, "
                        "which resolves a target a round trip before it is touched",
                        exc,
                    )
                return False
            except AdbActUncertain as exc:
                # The record is deliberately left unsettled here, so `accepted` stays None — "the
                # driver could not tell", the honest reading of a reply that never arrived.
                # The request went out and the device injects before it answers, so a coordinate
                # injection here could be the *second* touch. Treat the gesture as having happened and
                # arm the barrier for it: if it did not, the step's own condition wait fails loudly on
                # a real assertion, where an extra tap could navigate the screen out from under the
                # rest of the scenario. Failing by doing less is the recoverable direction.
                logger.warning(
                    "resident actuation may or may not have landed (%s); continuing as if it did "
                    "rather than injecting a coordinate on top of it",
                    exc,
                )
                self.invalidate_settled_cache()
                self._arm_catchup(pre_key, mark)
                return True
            except AdbGestureRejected as exc:
                # The server's `false` from an injector does not mean nothing reached the screen: a
                # double tap's second tap, a tap's UP, a multi-step swipe, or a timed-out injection
                # can all leave part of the gesture landed, so a coordinate injection could be a
                # second touch. Fail the step, as the two-finger path does, rather than pass a touch
                # the platform refused: Android has no delivery judgment to catch it afterwards.
                self._actuations.settle(False)
                self.invalidate_settled_cache()
                raise base.UnsupportedAction(
                    f"{kind} failed on the resident server: {exc}"
                ) from exc
            except AdbResidentError as exc:
                # A blip on the *act* call specifically — distinct from `_read_source`'s own
                # `AdbResidentError`, which does latch the read channel off until the server is back
                # (BE-0339 Unit 4), because there the failing call *is* the shared connection reads
                # depend on too. This one is scoped to `/act`: a socket write or response glitch on
                # this single request says nothing about whether the next read, or the next act call,
                # will succeed. Degrade this one gesture and keep the channel; latching here would hand
                # every later gesture back to the coordinate path precisely when the device is least
                # settled, on evidence that does not support it.
                self._actuations.settle(False)
                logger.warning(
                    "resident actuation faulted (%s); this gesture falls back to coordinate "
                    "injection, the channel stays in use",
                    exc,
                )
                return False
            self._actuations.settle(outcome.acted)
            if outcome.acted:
                logger.debug(
                    "device %s on %r: identity %r, %d of %d", kind, sel, identity, index, count
                )
                self._landed_on_device(kind, sel, outcome, pre_key, mark)
                return True
            logger.debug("device %s on %r: the device called it stale; re-resolving", kind, sel)
        logger.warning(
            "resident actuation reported the target moved on every attempt; falling back to "
            "coordinate injection for this gesture"
        )
        return False

    def tap(
        self,
        sel: base.Selector,
        *,
        timeout: float | None = None,  # noqa: ARG002  # css only; preflight keeps it off here (BE-0525)
    ) -> None:
        if self._device_act(sel, "tap"):
            return
        (x, y), el = self._center(sel)
        self._log_coordinate("tap", (x, y), el)
        self._actuate_centered(adb.tap_cmd(self.serial, x, y))

    def tap_point(self, p: base.Point) -> None:
        self._clear_banner_at(p)
        self._actuations.record(Actuation(gesture="tap", via="coordinate", unit=_UNIT, points=(p,)))
        self._act(adb.tap_cmd(self.serial, p[0], p[1]))

    def double_tap(
        self,
        sel: base.Selector,
        *,
        timeout: float | None = None,  # noqa: ARG002  # css only; preflight keeps it off here (BE-0525)
    ) -> None:
        # Unlike the other actuators, this one goes to the device for its *timing*, not its
        # coordinate. Every host recipe below leaves the gap between the two taps to something
        # incidental and bets it lands inside the platform's double-tap window; the device builds the
        # `MotionEvent`s itself and states the interval. Two in-process `UiDevice.click` calls were
        # tried first and failed the same way the host recipes do — `click` settles between them — so
        # the endpoint now stamps the events rather than chaining a convenience API (BE-0339).
        if self._device_act(sel, "doubleTap"):
            return
        # adb has no native double-tap. `input tap ; input tap` chains both taps in one round-trip,
        # but each `input` starts a JVM, so the gap still overruns the platform's double-tap window
        # (BE-0210). On a rooted device with a discoverable touchscreen, a raw `sendevent` sequence
        # narrows that gap to five process spawns (BE-0208), though a loaded host can still miss the
        # window and land the touches as two single taps. Both stay as the degraded path for a device
        # with no resident channel.
        point, el = self._center(sel)
        # The tree-space point, not the raw touch-device range `scale_to_touch` maps it into below: the
        # raw range is an artifact of the injection method, and recording it would make two double-taps
        # on the same element look like different coordinates.
        self._log_coordinate("doubleTap", point, el)
        # `input tap` follows the rotation; the raw touchscreen axes do not, so only a display read
        # as unturned takes `sendevent` (BE-0585).
        dev = self._touch_device() if self._rooted() and self._read_rotation() == 0 else None
        if dev is not None:
            # The raw range spans the physical display, so the denominator is the unswapped display
            # size, never the a11y tree's extent nor the rotation-dependent `viewport()`.
            raw_x, raw_y = adb.scale_to_touch(point, self._display_size(), dev)
            cmd = adb.sendevent_double_tap_cmd(self.serial, dev.path, raw_x, raw_y)
        else:
            cmd = adb.double_tap_cmd(self.serial, point[0], point[1])
        self._actuate_centered(cmd)

    def reset_exit_info_poll(self) -> None:
        """Let the next app-crash probe pay the full exit-info bound again (BE-0424).

        A genuinely fresh launch — not "the screen moved" — is what makes waiting on a new
        `system_server` reap worth paying for, so this is deliberately *not* folded into
        `invalidate_settled_cache()`: that method's contract is the screen changing, and this
        driver's own actuators call it on every ordinary gesture, which would clear the latch before
        nearly every probe it exists to bound. Called from `AndroidEnvironment`'s relaunch and crawl
        reset closures instead, right after their own `e.launch(...)`.
        """
        self._exit_info_exhausted = False

    def app_crash_signal(self) -> str | None:
        """Whether the app under test has crashed, from `pidof` corroborated by exit-info (BE-0424).

        An empty `pidof` is necessary but not sufficient: it matches an ordinary process exit and a
        launch that never completed just as well as a crash. `ApplicationExitInfo` supplies the
        platform's own verdict — `CRASH` / `CRASH_NATIVE` rather than `ANR` / `LOW_MEMORY` /
        `USER_REQUESTED` — and the entry's own timestamp rules out a stale one from before this
        launch. Polled rather than read once, because `pidof` reports empty the instant the process
        dies while `system_server` records the exit only after it reaps the death.

        The timestamp is compared against the *device-clock rendering* the launch marker carries, not
        against its epoch: resolving `timestamp=` on the host would run it through the host's
        timezone, so a UTC emulator driven from any other zone would place every fresh crash hours
        before the marker and answer `None` on every real one.

        Answers `None` — the same "cannot confirm" a backend with no signal at all gives — on every
        up-front gap, and on any `adb` failure: an unhandled fault on the first real crash this probe
        is meant to catch would be strictly worse than no answer.
        """
        marker = self._launched_at() if self._launched_at is not None else None
        if self._package is None or marker is None or (self._api_level or 0) < _EXIT_INFO_MIN_API:
            return None
        try:
            if self._run(adb.pidof_cmd(self.serial, self._package)).strip():
                return None  # the app still holds a process, so nothing to confirm
        except subprocess.CalledProcessError as exc:
            # toybox `pidof` exits 1 on no match — the routine, expected outcome — and the default
            # `RunFn` is `check=True`, so this is how "no process" actually arrives. Any other
            # non-zero exit is a genuine failure and cannot confirm anything.
            if exc.returncode != _PIDOF_NO_MATCH or (exc.stdout or "").strip():
                return None
        except OSError:
            return None
        return self._confirm_exit_info(marker[1])

    def _confirm_exit_info(self, launched_at: str) -> str | None:
        """Poll `ApplicationExitInfo` for a crash recorded at or after *launched_at* (BE-0424)."""
        assert self._package is not None
        ticks = (
            iter((None,))
            if self._exit_info_exhausted
            else base.deadline_ticks(_EXIT_INFO_TIMEOUT, _EXIT_INFO_POLL)
        )
        for _ in ticks:
            try:
                text = self._run(adb.exit_info_cmd(self.serial, self._package))
            except (subprocess.CalledProcessError, OSError):
                return None
            newest = adb.newest_exit_info(text)
            if (
                newest is not None
                and newest[0] in adb.EXIT_INFO_CRASH_REASONS
                and newest[1] >= launched_at  # both are the device's own '%Y-%m-%d %H:%M:%S'
            ):
                return f"the app under test exited with {newest[0]} at {newest[1]}"
        self._exit_info_exhausted = True
        return None

    def _rooted(self) -> bool:
        """Whether adbd runs as root (`id -u` is 0), cached — a precondition for `sendevent`."""
        if self._is_root is None:
            try:
                self._is_root = self._run(adb.id_u_cmd(self.serial)).strip() == "0"
            except (subprocess.CalledProcessError, OSError):
                self._is_root = False
        return self._is_root

    def _touch_device(self) -> adb.TouchDevice | None:
        """The touchscreen node from `getevent -lp`, probed once and cached (None if none / failure)."""
        if not self._touch_probed:
            self._touch_probed = True
            try:
                self._touch_dev = adb.parse_touch_device(
                    self._run(adb.getevent_probe_cmd(self.serial))
                )
            except (subprocess.CalledProcessError, OSError):
                self._touch_dev = None
        return self._touch_dev

    def long_press(
        self,
        sel: base.Selector,
        duration: float,
        *,
        timeout: float | None = None,  # noqa: ARG002  # css only; preflight keeps it off here (BE-0525)
    ) -> None:
        ms = round(duration * 1000)
        if self._device_act(sel, "longPress", duration_ms=ms):
            return
        # `input` has no press-and-hold, so a zero-length swipe with a duration acts as a long press.
        (x, y), el = self._center(sel)
        self._log_coordinate("longPress", (x, y), el, duration_s=duration)
        self._actuate_centered(adb.swipe_cmd(self.serial, x, y, x, y, ms))

    def swipe(self, frm: base.Point, to: base.Point) -> None:
        self._clear_banner_at(frm, to)
        pre_key = self._pan_baseline()
        mark = self._capture_mark()
        self._actuations.record(
            Actuation(gesture="swipe", via="coordinate", unit=_UNIT, points=(frm, to))
        )
        self._act(adb.swipe_cmd(self.serial, frm[0], frm[1], to[0], to[1]))
        self._arm_catchup(pre_key, mark)

    def viewport(self) -> base.Point:
        # The true display size in raw pixels (BE-0326). A lazy list (RecyclerView / LazyColumn) keeps
        # a few buffered rows either side of the viewport in the a11y tree, so
        # `screen_size_from_elements` overshoots the screen and the `scroll` stop condition would
        # misjudge an off-screen center as on-screen; `wm size` reports the real display. Cached: the
        # resolution is fixed for a run, and `setOrientation` drops the cache (`forget_viewport`).
        if self._screen is None:
            w, h = self._display_size()
            # `wm size` keeps the natural orientation, while the tree's bounds follow the applied
            # rotation, which an app locked to landscape turns even with no step asking (BE-0585).
            self._screen = (h, w) if (self._read_rotation() or 0) % 2 else (w, h)
        return self._screen

    def _display_size(self) -> base.Point:
        """The display size as `wm size` reports it, in the natural orientation, cached.

        The raw touch axes stay natural whatever the rotation, so the `sendevent` paths scale against
        this, not `viewport()` (whose rotation swap can be stale after an app turns the display).
        """
        if self._natural_screen is None:
            self._natural_screen = _parse_wm_size(self._run(adb.wm_size_cmd(self.serial)))
        return self._natural_screen

    def _read_rotation(self) -> int | None:
        """The applied rotation in quarter turns, or None when the dump cannot be read."""
        try:
            return adb.Env(self.serial, run=self._run).display_rotation().rotation
        except adb.DeviceTimeout:
            raise  # a wedged host is a device fault, not a verdict on this step
        except adb.DeviceError as exc:
            # A level whose dump this cannot parse keeps the natural size, as before BE-0585: failing
            # here would stop every scroll, including in runs that never rotate.
            logger.debug("reading the display rotation failed: %s", exc)
            return None

    def forget_viewport(self) -> None:
        """Drop the cached display size and scale: a rotation or a fold changes them (BE-0585)."""
        self._screen = None
        self._natural_screen = None
        self._display_scale = None

    def read_lag(self) -> float:
        # How long a read may describe the screen as it was before the last gesture (BE-0326). Android
        # publishes the accessibility update *after* the scroll has moved the content, so a `query()`
        # taken in between can return the pre-scroll tree even though the content already moved.
        # `waitForIdle` alone does not close that window (BE-0245) — the queue looks idle before the
        # update lands — so the `scroll` loop is told to keep re-reading rather than call the first
        # unchanged read the end of content. This budget is the ceiling for reads that carry no device
        # mark (the `uiautomator dump` fallback); the resident channel now closes the window exactly
        # with the mark (BE-0332 Unit 4). Only ever spent on a region that looks stopped, never on a
        # step that landed.
        return self._READ_LAG_S

    def read_postdates_actuation(self) -> bool:
        """Whether a read has postdated the last actuation's device mark (BE-0332 Unit 3).

        True only once `_advance_catchup` has closed a mark-anchored barrier on a read whose event mark
        postdates the mark taken before the gesture — a positive confirmation from the device, reset by
        the next actuation. It is deliberately *not* `self._catchup is None`: that would also read true
        when the barrier timed out on a tree that never caught up, when it closed on the dump-path
        heuristic (no mark to confirm order), or when the actuation armed no barrier at all (`type_text`,
        `back`, `tap_point`, the dump path).

        **No production caller reads this today.** The `extract` poll used to, releasing early on a
        confirmed order, until that release was found to accept a stale value: the mark says an
        accessibility event postdates the gesture, not that the property being copied out has been
        republished (`_settle_extract_read` says why at length). The driver's own catch-up barrier is
        the remaining ordering consumer, and it reads `_read_mark` directly in `_advance_catchup` rather
        than through here. Narrowing that barrier (BE-0339 Unit 5) has since landed without needing this
        seam either: a gesture whose publish the device confirmed arms no barrier at all, so it never
        sets `_read_ordered`. Nothing checks the flag either — the conformance suite's marked-read case
        (`driver_conformance.py::test_a_read_postdates_a_content_moving_gesture`) deliberately asserts
        the observable ordering instead, because this flag is legitimately false whenever a barrier
        closes on its budget. So the protocol stays declared for the `ReadOrderProvider` contract
        alone: a live contract with neither a live caller nor a test, kept because retiring it is a
        decision about the contract rather than about this driver.
        """
        return self._read_ordered

    def scroll(self, frm: base.Point, to: base.Point) -> None:
        # A non-inertial pan (BE-0326): `input swipe` over a longer duration than the default drag
        # keeps the list moving with the finger and stopping when the gesture ends, so the scroll
        # leaves no fling momentum. A short swipe over the same distance flings — its post-lift
        # travel varies by device, which is exactly the non-determinism the `scroll` action removes.
        self._clear_banner_at(frm, to)
        pre_key = self._pan_baseline()
        mark = self._capture_mark()
        duration_ms = self._scroll_duration_ms(frm, to)
        self._actuations.record(
            Actuation(
                gesture="scroll",
                via="coordinate",
                unit=_UNIT,
                points=(frm, to),
                duration_s=duration_ms / 1000,
            )
        )
        self._act(adb.swipe_cmd(self.serial, frm[0], frm[1], to[0], to[1], duration_ms))
        self._arm_catchup(pre_key, mark)

    def _scroll_duration_ms(self, frm: base.Point, to: base.Point) -> int:
        """How long this pan should take, so its speed is the same whatever distance it covers."""
        distance = math.hypot(to[0] - frm[0], to[1] - frm[1])
        return max(
            self._SCROLL_MIN_DURATION_MS,
            round(distance / self._SCROLL_SPEED_PX_PER_S * 1000),
        )

    def back(self) -> None:
        # The true system back: a KEYCODE_BACK key event. Android has no on-screen "back" element to
        # tap (unlike iOS's OS back button), so this is a key event, not a coordinate — BE-0210.
        self._actuations.record(Actuation(gesture="back", via="key", unit=_UNIT))
        self._act(adb.keyevent_cmd(self.serial, adb.KEYCODE_BACK))

    def open_url(self, url: str) -> None:
        """Hand *url* to the app the driver addresses as a `VIEW` intent, then wait for it in front.

        The app is the innermost `app:` block's, or the app under test (`_front_package`), so the
        intent is scoped and never raises the chooser (BE-0487). `--activity-single-top` lets an
        activity on top of its task receive a URL equal to the one that started the task, through
        `onNewIntent`. The verdict comes from `am start`'s output, never its exit status; the
        foreground wait cannot stand in for it, since the receiving app is usually in front already.

        Raises:
            UnsupportedAction: The driver addresses no app to scope the intent to.
            SelectorError: Android did not deliver the intent — the reason is `am start`'s own line.
            ElementNotFound: The app never reached the foreground after accepting the intent.
            DeviceError: adb itself failed (device offline, not found).
        """
        package = self._front_package
        if package is None:
            # An unscoped intent could raise the chooser, so fail closed rather than send one.
            raise base.UnsupportedAction("openUrl: the driver addresses no app to hand the URL to")
        self._actuations.record(Actuation(gesture="openUrl", via="url", unit=_UNIT))
        try:
            problem = adb.send_view_intent(
                self._act, adb.view_intent_cmd(self.serial, url, package, single_top=True)
            )
        except subprocess.CalledProcessError as exc:
            raise adb.device_error(exc) from exc
        if problem is not None:
            raise base.SelectorError(f"openUrl: {package} did not receive the URL: {problem}")
        self._await_front(package)

    def press_key(self, key: str, count: int) -> None:
        # `count` presses of the key's code in one `input keyevent` call, like `delete_text` (BE-0527).
        code = adb.PRESS_KEYCODES.get(key)
        if code is None:
            raise base.UnsupportedAction(f"press {key} has no Android key code")
        self._actuations.record(
            Actuation(gesture="pressKey", via="key", unit=_UNIT, key=key, count=count)
        )
        # Armed only with a device clock, as `select_all` is: a key may change nothing on screen (a
        # Tab between unlabelled fields, an Escape with nothing to close), and on the dump path the
        # barrier could then end only by spending its whole budget.
        tap = self._catchup
        marked = self._fetch_clock is not None and (tap is None or tap.actuation_mark is not None)
        pre_key = self._pan_baseline() if marked else None
        mark = self._capture_mark()
        self._act(adb.keyevents_cmd(self.serial, [code] * count))
        if mark is not None:
            self._arm_catchup(pre_key, mark)

    def goto(self, url: str) -> None:  # noqa: ARG002  # Driver shape
        # An Android intent is `openUrl` (BE-0487), not a `navigate` alias.
        raise base.UnsupportedAction("navigate is web-backend-only; Android uses openUrl")

    def set_viewport(self, width: int, height: int, timeout: float) -> None:  # noqa: ARG002  # Driver shape
        raise base.UnsupportedAction("setViewport is web-backend-only; a device's screen is fixed")

    def pinch(self, sel: base.Selector, scale: float) -> None:
        # Two contacts spread from / close to the target centre by `scale`, driven as a raw two-slot
        # `sendevent` sweep (BE-0232) — the machinery the double-tap established, one slot to two.
        self._two_finger_gesture(
            sel,
            "pinch",
            lambda c, half: adb.pinch_contacts(c, half, scale),
            scale=scale,
        )

    def rotate(self, sel: base.Selector, radians: float) -> None:
        # Two contacts sweep a diameter of the target through `radians` about its centre (BE-0232).
        self._two_finger_gesture(
            sel,
            "rotate",
            lambda c, half: adb.rotate_contacts(c, half, radians),
            radians=radians,
        )

    def _two_finger_gesture(
        self,
        sel: base.Selector,
        action: str,
        contacts: Callable[
            [base.Point, float], tuple[tuple[base.Point, base.Point], tuple[base.Point, base.Point]]
        ],
        *,
        scale: float | None = None,
        radians: float | None = None,
    ) -> None:
        """Drive a two-finger gesture: resolve the target, then inject both contacts.

        Two routes, in order. The resident server injects through `UiAutomation` and needs no root;
        the raw two-slot `sendevent` sweep (BE-0232) needs root and a discoverable touchscreen, and
        stands in only when the server is absent, lacks the endpoint, or could not be reached before
        the request went out — the cases where nothing was injected.
        There is no single-touch approximation of two fingers, so a device with neither route fails
        loudly with an `UnsupportedAction` naming both preconditions — never a degraded gesture.
        """
        server = self._gesture_server_usable()
        if not server and not self._rooted():
            raise base.UnsupportedAction(self._no_two_finger_route(action))
        frame, el = self._resolve_frame_and_screen(sel)
        # gesture_anchor keeps both fingers (and a ~2x pinch-out) inside the target (BE-0251).
        cx, cy, half = base.gesture_anchor(frame)
        if half <= 0:
            # A zero-size frame collapses both contacts onto the centre — a zero-travel sequence the
            # platform reads as a tap, not a gesture, so the mirrored value never flips and the wait
            # times out with a misleading cause. Fail loudly with the real one, as `_scroll_toward`
            # does for a degenerate screen extent (BE-0232).
            raise base.UnsupportedAction(
                f"{action} not possible (the target's frame is degenerate; cannot place a "
                f"two-finger contact): {sel!r}"
            )
        start, end = contacts((cx, cy), half)
        # A zoom or a rotation moves every frame on screen just as a pan does, so it carries the same
        # publish lag and takes the same catch-up barrier. `_resolve_frame_and_screen` above already
        # read the tree, so the baseline costs nothing here.
        pre_key = self._pan_baseline()
        mark = self._capture_mark()
        # Re-checked, not reused: the reads above can lose the resident channel and latch it off, and
        # a request sent now would go to a connection the driver just tore down (as `_device_act`
        # guards right before its own send).
        server = server and self._gesture_server_usable()
        if server and self._gesture_on_server(action, (cx, cy), el, start, end, scale, radians):
            self._arm_catchup(pre_key, mark)
            return
        if not self._rooted():
            raise base.UnsupportedAction(self._no_two_finger_route(action))
        if self._read_rotation() != 0:
            # The raw touchscreen axes stay natural, so a scaled point would land elsewhere. An
            # unreadable rotation refuses too, rather than guess a point (BE-0585).
            raise base.UnsupportedAction(
                f"{action} not possible on a rotated or unreadable display without the resident "
                "gesture server "
                "(sendevent maps points against the natural touchscreen axes)"
            )
        dev = self._touch_device()
        if dev is None:
            raise base.UnsupportedAction(
                f"{action} not possible (no touchscreen node found in getevent — cannot fire a "
                "two-finger contact)"
            )
        # Against the display, not the tree's extent: the raw range spans the whole physical screen.
        screen = self._display_size()
        raw_start = (
            adb.scale_to_touch(start[0], screen, dev),
            adb.scale_to_touch(start[1], screen, dev),
        )
        raw_end = (adb.scale_to_touch(end[0], screen, dev), adb.scale_to_touch(end[1], screen, dev))
        # The anchor in tree space, not the raw touch-device range: `gesture_anchor`'s rule plus the
        # frame and the scale/rotation fully determine the two contacts from it, and the raw range is
        # an artifact of the injection method (as it is for the sendevent double-tap).
        self._log_coordinate(action, (cx, cy), el, scale=scale, radians=radians)
        self._act(adb.sendevent_gesture_cmd(self.serial, dev.path, raw_start, raw_end))
        self._arm_catchup(pre_key, mark)

    def _gesture_server_usable(self) -> bool:
        """Whether the resident server's two-finger endpoint is worth asking on this lease."""
        # `_act_unavailable` also latches when the read channel is lost, and a connection that cannot
        # serve a read cannot serve a gesture either.
        return (
            self._gesture_fn is not None
            and not self._gesture_unavailable
            and not self._act_unavailable
        )

    @staticmethod
    def _no_two_finger_route(action: str) -> str:
        return (
            f"{action} needs the resident UI Automator server (rebuild it with `make -C "
            "BajutsuAndroidUIAutomatorServer build`) or a rooted device for the `sendevent` sweep; "
            "neither is available, and a two-finger gesture has no single-touch fallback"
        )

    def _gesture_on_server(
        self,
        action: str,
        anchor: base.Point,
        el: base.Element,
        start: tuple[base.Point, base.Point],
        end: tuple[base.Point, base.Point],
        scale: float | None,
        radians: float | None,
    ) -> bool:
        """Inject on the resident server; False when nothing was injected and `sendevent` may follow.

        Only the faults that injected nothing fall through: an older server's `404`, and a channel that
        could not be reached before the request went out. A rejection or a lost reply may already
        have put a finger on the screen, so a second gesture on top of it is ruled out: a rejection
        fails the step, and a lost reply is taken as landed, as `_device_act` takes one.
        """
        assert self._gesture_fn is not None  # `_gesture_server_usable` checked it
        self._actuations.record(
            Actuation(
                gesture=action,
                via="resident",
                unit=_UNIT,
                points=(anchor,),
                frame=el["frame"],
                target=el["identifier"],
                scale=scale,
                radians=radians,
            )
        )
        try:
            self._gesture_fn(start, end)
        except AdbActUnsupported as exc:
            self._actuations.settle(False)
            self._gesture_unavailable = True
            logger.warning(
                "resident two-finger gesture unavailable (%s); a rooted device falls back to the "
                "sendevent sweep",
                exc,
            )
            return False
        except AdbActUncertain as exc:
            logger.warning(
                "resident two-finger gesture may or may not have landed (%s); continuing as if it "
                "did rather than injecting a second gesture on top of it",
                exc,
            )
        except AdbGestureRejected as exc:
            self._actuations.settle(False)
            # Some of the gesture may have landed, so the cached tree can no longer be trusted.
            self.invalidate_settled_cache()
            raise base.UnsupportedAction(f"{action} failed on the resident server: {exc}") from exc
        except AdbResidentError as exc:
            # Nothing left the host. Like `_device_act`'s own blip, this degrades the one gesture and
            # keeps the channel: the next gesture asks the server again.
            self._actuations.settle(False)
            logger.warning(
                "resident two-finger gesture unreachable (%s); a rooted device falls back to the "
                "sendevent sweep",
                exc,
            )
            return False
        else:
            self._actuations.settle(True)
        self.invalidate_settled_cache()
        return True

    def select_option(self, sel: base.Selector, option: str) -> None:  # noqa: ARG002  # Driver shape
        raise base.UnsupportedAction(
            "selectOption is web-backend-only, for a <select>; Android has no native <select>"
        )

    def choose_files(self, sel: base.Selector, files: Sequence[base.UploadFile]) -> None:  # noqa: ARG002  # Driver shape
        raise base.UnsupportedAction(
            "chooseFiles is web-backend-only, for a file input; Android has no file input to fill"
        )

    def read_attributes(
        self,
        reads: Sequence[tuple[base.Selector, str]],  # noqa: ARG002  # Driver shape
    ) -> list[str | None | base.SelectorError]:
        raise base.UnsupportedAction(
            "attribute is web-backend-only; Android has no HTML attributes"
        )

    def query_css(
        self,
        css: Sequence[str],  # noqa: ARG002  # Driver shape
    ) -> list[list[base.Element] | base.SelectorError]:
        raise base.UnsupportedAction("css is web-only; Android has no CSS selectors")

    def set_picker_value(self, sel: base.Selector, value: str) -> None:
        """Walk the `NumberPicker` `sel` resolves to the row showing `value`, on the device (BE-0480).

        Resolution is `_device_act`'s: the settled tree, `resolve_unique`, scroll-into-view on no
        match, and the same bounded re-resolve on a stale reply. The device then steps the wheel one
        row at a time and reads each row back. There is no coordinate fallback, because a drag cannot
        promise to stop on the row: every route the endpoint cannot serve fails the step instead.

        Raises:
            UnsupportedAction: the resident channel is not serving this lease, or its server predates
                `/setPickerValue`.
            ElementNotFound: the element is not a wheel, the wheel holds no such row, its walk ran out
                of budget, its reply was lost mid-walk, or the target kept moving.
        """
        if self._picker_fn is None or self._act_unavailable or self._picker_unavailable:
            raise base.UnsupportedAction(self._picker_unavailable_reason())
        unsendable = False
        for _ in range(self._STALE_MAX_ATTEMPTS):
            tree = self._settle()
            try:
                el, tree = self._resolve(sel, timeout=self._RESOLVE_TIMEOUT_S, initial_tree=tree)
            except base.AppNotInFront:
                raise
            except base.ElementNotFound:
                el, tree = self._scroll_into_view(sel, tree)
            # A covered wheel cannot be scrolled by a user, and iOS acts through a hittable element,
            # so the accessibility walk must not reach under an overlay either.
            base.raise_if_covered(tree, el, sel)
            ordinal = self._device_ordinal(el, "setPickerValue", sel)
            if ordinal is None:
                # A tree this driver did not parse (a seed) names no identity; a fresh read does.
                unsendable = True
                self.invalidate_settled_cache()
                continue
            unsendable = False
            if self._act_unavailable:
                # A read inside the loop found the channel dead (see `_device_act`).
                raise base.UnsupportedAction(self._picker_unavailable_reason())
            identity, index, count = ordinal
            request = ActRequest(
                kind="setPickerValue",
                identity=identity,
                index=index,
                count=count,
                since=self._catchup.actuation_mark if self._catchup is not None else None,
                duration_ms=None,
            )
            pre_key = self._last_stable_key
            mark = self._capture_mark()
            self._log_identity("setPickerValue", el, None)
            if self._send_picker(request, value, sel, pre_key, mark):
                return
            logger.debug("setPickerValue on %r: the device called it stale; re-resolving", sel)
        if unsendable:
            raise base.ElementNotFound(
                f"setPickerValue {sel!r}: the wheel resolved from a read the device cannot address "
                "(a seeded or superseded tree); there is no coordinate path to fall back to"
            )
        raise base.ElementNotFound(
            f"setPickerValue {sel!r}: the device answered stale {self._STALE_MAX_ATTEMPTS} times, "
            "so the wheel kept moving between the host's resolve and the device's; there is no "
            "coordinate path to fall back to"
        )

    def _send_picker(
        self,
        request: ActRequest,
        value: str,
        sel: base.Selector,
        pre_key: StableKey | None,
        mark: float | None,
    ) -> bool:
        """Send one `/setPickerValue`; True when the wheel landed, False on a stale reply."""
        assert self._picker_fn is not None
        try:
            outcome = self._picker_fn(request, value)
        except AdbActUnsupported as exc:
            self._actuations.settle(False)
            self._picker_unavailable = True
            raise base.UnsupportedAction(
                f"{exc}: the deployed resident server predates /setPickerValue; rebuild it with "
                "`make -C BajutsuAndroidUIAutomatorServer build`"
            ) from exc
        except AdbActUncertain as exc:
            # The wheel may have moved, so the screen is not the one cached. Unlike a tap, the step
            # cannot continue as if landed: a half-walked wheel shows the wrong value.
            self.invalidate_settled_cache()
            self._arm_catchup(pre_key, mark)
            raise base.ElementNotFound(
                f"setPickerValue {sel!r}: the resident server may have moved the wheel but did not "
                f"confirm it reached {value!r} ({exc})"
            ) from exc
        except AdbPickerRefused as exc:
            self._actuations.settle(False)
            if exc.reason not in _UNMOVED_REFUSALS:
                # A refused walk still stepped rows on the way.
                self.invalidate_settled_cache()
                self._arm_catchup(pre_key, mark)
            raise base.ElementNotFound(_picker_refusal(sel, value, exc)) from exc
        except AdbResidentError as exc:
            # Raised before anything was sent, so the wheel is untouched.
            self._actuations.settle(False)
            raise base.UnsupportedAction(
                f"setPickerValue needs the resident UI Automator server, which could not be "
                f"reached ({exc}); a coordinate drag cannot promise to stop on the row"
            ) from exc
        self._actuations.settle(outcome.acted)
        if not outcome.acted:
            return False
        self._landed_on_device("setPickerValue", sel, outcome, pre_key, mark)
        return True

    def _picker_unavailable_reason(self) -> str:
        if self._picker_unavailable:
            return (
                "setPickerValue needs /setPickerValue, which the deployed resident server predates; "
                "rebuild it with `make -C BajutsuAndroidUIAutomatorServer build`"
            )
        return (
            "setPickerValue needs the resident UI Automator server, which is not serving this "
            "lease; a coordinate drag cannot promise to stop on the row"
        )

    def select_photos(self, indices: list[int], *, timeout: float) -> None:
        """Pick the grid cells at `indices` from the open system photo picker, then confirm.

        Every control is found by its resource id within the picker's own packages, never by its
        localized text (`photo_picker`). Each phase is a condition wait bounded by `timeout`: the grid
        holding enough cells and two reads agreeing on them (the seed's media scan publishes after
        launch), each tapped cell reading back selected, the confirm button, and finally the picker
        gone so the next step reads the app's own screen. Cells beyond the visible grid fail rather
        than scroll: a scroll would make an ordinal depend on how far the grid moved.

        An API level below 33 refuses up front: the picker is built in from Android 13, and what an
        older device shows instead (a system-update copy, a Play services backport, or the document
        picker) is unsurveyed. An unknown API level (a driver built without one) proceeds, and a
        missing picker then fails on the grid wait.
        """
        if self._api_level is not None and self._api_level < _PHOTO_PICKER_MIN_API:
            raise base.UnsupportedAction(
                f"selectPhotos needs the system photo picker (API {_PHOTO_PICKER_MIN_API}+); this "
                f"device is API {self._api_level}"
            )
        deadline = time.monotonic() + timeout
        state = self._await_picker_grid(max(indices) + 1, deadline)
        if not state.multi_select and len(indices) > 1:
            raise base.ElementNotFound(
                f"the photo picker allows one image, but selectPhotos named {len(indices)} indices"
            )
        self._await_picker_focus(deadline)
        for i in indices:
            if len(state.cells) <= i:
                # The read that confirmed the previous pick can catch the grid mid-rebind (the sheet
                # grows on a first pick), so a later index is waited for rather than indexed blind.
                state = self._await_picker(
                    functools.partial(_has_cell, index=i), deadline, f"photo picker cell {i}"
                )
            frame = state.cells[i].frame
            point = base.frame_center(frame)
            self._actuations.record(
                Actuation(
                    gesture="tap",
                    via="coordinate",
                    unit=_UNIT,
                    points=(point,),
                    frame=frame,
                    target=f"photo picker cell {i}",
                )
            )
            self._act(adb.tap_cmd(self.serial, point[0], point[1]))
            if state.multi_select:
                state = self._await_picker(
                    functools.partial(_cell_selected, index=i),
                    deadline,
                    f"photo picker cell {i} to read back selected",
                )
        if state.multi_select:
            add = self._await_picker(
                lambda s: s.add_button is not None, deadline, "the photo picker's add button"
            ).add_button
            if add is None:  # unreachable past the wait; narrows the type for mypy
                raise base.ElementNotFound("the photo picker's add button vanished")
            point = base.frame_center(add)
            self._actuations.record(
                Actuation(
                    gesture="tap",
                    via="coordinate",
                    unit=_UNIT,
                    points=(point,),
                    frame=add,
                    target="button_add",
                )
            )
            self._act(adb.tap_cmd(self.serial, point[0], point[1]))
        self._await_picker(lambda s: not s.present, deadline, "the photo picker to close")

    def _await_picker_grid(self, needed: int, deadline: float) -> PickerState:
        """Wait for a grid of at least `needed` cells that two consecutive reads agree on."""
        previous: tuple[base.Frame, ...] | None = None
        while True:
            state = read_picker_state(self._read_source())
            frames = tuple(c.frame for c in state.cells)
            if len(frames) >= needed and frames == previous:
                return state
            previous = frames
            if time.monotonic() >= deadline:
                shown = f"{len(frames)} cell(s)" if state.present else "no photo picker"
                raise base.ElementNotFound(
                    f"selectPhotos needs {needed} photo picker cell(s) on screen; found {shown}"
                )
            time.sleep(_PHOTO_PICKER_POLL_S)

    def _await_picker_focus(self, deadline: float) -> None:
        """Wait until the picker's own window holds input focus, so a coordinate tap reaches it.

        The tree shows the picker as soon as its window attaches, while input can still go to the app
        beneath it: on-device, a cell tap taken then landed on the app's own button under the cell.
        """
        while True:
            focused = self._run(adb.focused_window_cmd(self.serial))
            if any(pkg in focused for pkg in PICKER_PACKAGES):
                return
            if time.monotonic() >= deadline:
                raise base.ElementNotFound(
                    f"the photo picker never took input focus ({focused.strip() or 'no window'})"
                )
            time.sleep(_PHOTO_PICKER_POLL_S)

    def _await_picker(
        self, ready: Callable[[PickerState], bool], deadline: float, what: str
    ) -> PickerState:
        """Re-read the picker until `ready` holds, or fail naming `what` at `deadline`."""
        while True:
            state = read_picker_state(self._read_source())
            if ready(state):
                return state
            if time.monotonic() >= deadline:
                raise base.ElementNotFound(f"timed out waiting for {what}")
            time.sleep(_PHOTO_PICKER_POLL_S)

    def handle_system_alert(self, sel: base.Selector, timeout: float) -> None:  # noqa: ARG002  # Driver shape
        # BE-0316 is iOS-only: Android surfaces a system permission dialog in the topmost-window
        # dump, so an ordinary `tap` already reaches it. Preflight rejects the step before any device
        # work (adb never advertises HANDLE_SYSTEM_ALERT); this is the mid-run backstop.
        raise base.UnsupportedAction(
            "handleSystemAlert is iOS-only; Android's system dialogs are reachable with an "
            "ordinary tap"
        )

    def enter_app(self, bundle_id: str) -> None:
        """Bring the installed package `bundle_id` to the front and address it until `leave_app`.

        UI Automator already reads whichever app's window is in front, so entering is only the
        launch: the package's launcher activity is started and the call returns once that package
        holds the resumed activity. A running app's task that the same bare `am start -n` started
        (as bajutsu starts the app under test and every app it enters) is brought forward, clearing
        nothing; an app whose task the launcher started may get a fresh launcher activity on top
        instead. The app under test keeps its process meanwhile, so neither the crash probe nor the
        exit poll reads the handoff as the app exiting.

        Raises:
            ElementNotFound: `bundle_id` has no launcher activity, or never reached the front.
            DeviceError: adb itself failed (device offline, launch rejected).
        """
        self._bring_forward(bundle_id)
        self._app_stack.append(bundle_id)

    def leave_app(self) -> None:
        """Leave the innermost entered app and bring back the one beneath it.

        Raises:
            ElementNotFound: The app beneath never reached the front again.
            UnsupportedAction: No `app:` block is open, or the driver has no package to return to.
        """
        if not self._app_stack:
            raise base.UnsupportedAction("leave_app without a matching enter_app")
        # Popped before bringing the app beneath forward, as the iOS runner does: the block is closed
        # whether or not that app then reaches the front, and the run loop only logs a failed leave.
        self._app_stack.pop()
        beneath = self._front_package
        if beneath is None:
            raise base.UnsupportedAction("app: the driver knows no app under test to return to")
        self._bring_forward(beneath)

    def _bring_forward(self, package: str) -> None:
        """Start *package*'s launcher activity, then wait until it holds the resumed activity."""
        try:
            component = adb.launcher_component(
                self._run(adb.resolve_activity_cmd(self.serial, package))
            )
            if component is None:
                raise base.ElementNotFound(
                    f"app: no launcher activity for {package!r} (is it installed?)"
                )
            # The same `am start -n` the `foreground` step and the launch use, so an app whose task
            # that same bare intent started (the app under test, every app entered here) finds its
            # root intent unchanged and resumes on the screen it left — unless its launcher activity
            # is `singleTask` / `singleInstance` (or sets `clearTaskOnLaunch`), where the system
            # destroys whatever the task pushed above it and the app comes back at its root.
            # A task the launcher started may get a fresh launcher activity on top instead.
            self._act(adb.launch_cmd(self.serial, component))
        except subprocess.CalledProcessError as exc:
            raise adb.device_error(exc) from exc
        self._await_front(package)

    def _await_front(self, package: str) -> None:
        """Wait until *package* holds the resumed activity, within the `app:` block's bound."""
        last_error = ""
        for _ in base.deadline_ticks(_APP_FRONT_TIMEOUT, _APP_FRONT_POLL, _APP_FRONT_POLL_MAX):
            try:
                resumed = adb.resumed_packages(self._run(adb.resumed_activities_cmd(self.serial)))
            except adb.DeviceTimeout:
                raise  # a wedged host is a device fault, not a verdict on this step
            except (subprocess.CalledProcessError, OSError, adb.DeviceError) as exc:
                # One unreadable dump mid-transition is not an answer either way; keep polling, and
                # name the last fault if the wait runs out.
                last_error = f" (last read failed: {exc})"
                continue
            if package in resumed:
                # The screen changed under the driver without one of its own gestures.
                self.invalidate_settled_cache()
                return
            last_error = ""
        raise base.ElementNotFound(
            f"app did not reach the foreground within {_APP_FRONT_TIMEOUT:g}s: "
            f"{package!r}{last_error}"
        )

    def system_alert_labels(self) -> list[str]:
        # No SpringBoard on Android; the reactive guard's native path never runs here (BE-0315).
        return []

    def notification_banner_frame(self) -> base.Frame | None:
        """The heads-up notification's frame, from a fresh resident read or a pending post-gesture tree.

        A heads-up notification lives in SystemUI's own window, which the app's tree never carries;
        the resident read sees it in the same dump and keeps it beside the tree (`narrowed_root`).
        A fresh read, or the post-gesture tree a device-side gesture's reply carried while that tree
        still waits for the next read (`_seeded_tree`, as fresh as a read) (BE-0496). Never the
        cached tree: the orchestrator polls this between swipes and sleeps that actuate nothing, so
        a cached answer would keep reporting a banner that left, or miss one that arrived. Unit 1
        measured a read at about 45 ms on a still screen, cheap enough for the sweep's
        once-per-interval cadence. The checks before a gesture answer from the tree in hand instead:
        a selector path reads `_heads_up` straight from the resolve that has just read, and a
        literal coordinate gesture goes through `_banner_frame`, which reads only once an actuation
        has retired that tree.

        None on the `uiautomator dump` fallback, which reads the active window alone and so can never
        see one; the guard is off there, as the channel notes say, and no read is spent finding that
        out.
        """
        if self._fetch_hierarchy is None:
            self._note_banner_guard_off()
            return None
        return self._read_banner_frame()

    def _banner_frame(self) -> base.Frame | None:
        """The banner as the current tree saw it, read afresh only once an actuation retired that tree."""
        if self._fetch_hierarchy is None:
            self._note_banner_guard_off()
            return None
        if self._tree_current:
            return self._heads_up.frame if self._heads_up is not None else None
        return self._read_banner_frame()

    def _read_banner_frame(self) -> base.Frame | None:
        if self._seeded_tree is not None:
            # A device-side gesture's own reply carried a post-gesture tree, and its banner with it
            # (`_seed_from_act`): already as fresh as a read, and the next `query()` still needs it.
            return self._heads_up.frame if self._heads_up is not None else None
        # Cleared first, so a read that fails before it records a banner cannot leave the previous
        # one standing.
        self._heads_up = None
        with contextlib.suppress(base.AppNotInFront):
            # The read sets `_heads_up` before it judges whose tree it is, so even another member's
            # app in front leaves the banner known.
            self.query()
        return self._heads_up.frame if self._heads_up is not None else None

    def display_scale(self) -> float:
        """Raw pixels per density-independent pixel (`base.DisplayScaleProvider`), from `wm density`.

        The banner swipe's distances were measured in iOS points, and a dp spans nearly the same
        physical length, so this is what turns them into this backend's raw-pixel coordinates.
        Cached: the density is fixed for a run.
        """
        if self._display_scale is None:
            self._display_scale = _parse_wm_density(self._run(adb.wm_density_cmd(self.serial)))
        return self._display_scale

    def drain_banner_dismissals(self) -> list[str]:
        """The banners cleared before a gesture since the last call (`base.BannerDismissalReporter`)."""
        drained, self._banner_dismissals = self._banner_dismissals, []
        return drained

    def _note_banner_guard_off(self) -> None:
        """Say once per lease that a read path blind to SystemUI has switched the banner guard off.

        A channel note as well as a log line, because the note reaches the run's manifest: a run whose
        guard was off must be told apart from one that met no banner (BE-0496 Unit 6). The line is a
        warning when the resident channel was lost or failed to start, and informational when the
        lease never had one: a run that opted out of the server, or never built it, chose the dump on
        purpose and would otherwise be warned on every lease.
        """
        if self._banner_guard_off_noted:
            return
        self._banner_guard_off_noted = True
        level = logging.WARNING if self._channel_loss is not None else logging.INFO
        logger.log(level, BANNER_GUARD_OFF_NOTE)
        self._channel_notes.append(BANNER_GUARD_OFF_NOTE)

    def _clear_banner_at(self, point: base.Point, to: base.Point | None = None) -> None:
        """Clear a heads-up notification covering a literal gesture's `point` before it lands.

        The coordinate gestures resolve no selector, so they bring no read of their own; the frame
        comes from `_banner_frame`, which reads only when the tree has gone stale. A swipe
        that starts on the banner and ends at or above its top edge is the dismissal flick itself —
        the orchestrator's own sweep, or a scenario swiping the banner on purpose — so it is delivered
        as asked rather than cleared first, which would leave it to land on whatever lay beneath.
        """
        frame = self._banner_frame()
        if frame is None or not _covers(frame, point):
            return
        if to is not None and to[1] <= frame[1]:
            return
        self._clear_banner_covering(point)

    def _clear_banner_covering(self, point: base.Point) -> bool:
        """Swipe away the heads-up notification the last read showed over `point`, and confirm it.

        Returns False at once when no banner covers the point. Otherwise the banner is swiped upward
        by the same scaled distances the orchestrator's sweep uses, and reads poll until it no longer
        covers the point; True then, since the screen under it may have moved and the caller resolves
        again. A banner still sliding in has no settled frame (`notification_banner_swipe_points`
        returns None) and is read again rather than swiped. One that survives its swipe past the time
        a measured dismissal takes is swiped again.

        Unlike the orchestrator's sweep, this never proceeds with the banner still there: the sweep
        protects a screenshot, where a leftover banner costs one image, while here the banner would
        take the touch and open the notification's app. So the wait running out raises
        `NotificationBannerBlocking`, naming the banner, and the step fails on it rather than later on
        a screen it never meant to reach. The swipe goes straight to the device, not through `swipe`,
        whose own check would otherwise judge the dismissal flick a gesture to clear the way for.
        """
        banner = self._heads_up
        if banner is None or not _covers(banner.frame, point):
            return False
        text = banner.text
        deadline = time.monotonic() + self._BANNER_CLEARANCE_S
        swiped_at: float | None = None
        while True:
            banner = self._heads_up
            if banner is None or not _covers(banner.frame, point):
                if swiped_at is not None:
                    self._banner_dismissals.append(text)
                return True
            now = time.monotonic()
            if now >= deadline:
                raise base.NotificationBannerBlocking(
                    f"a notification banner ({banner.text or 'no text'}) covered the gesture's "
                    f"point {point} and did not clear within {self._BANNER_CLEARANCE_S:.0f}s"
                )
            points = (
                base.notification_banner_swipe_points(banner.frame, self.display_scale())
                if swiped_at is None or now - swiped_at >= self._BANNER_RESWIPE_S
                else None
            )
            if points is not None:
                frm, to = points
                self._actuations.record(
                    Actuation(gesture="swipe", via="coordinate", unit=_UNIT, points=(frm, to))
                )
                self._act(adb.swipe_cmd(self.serial, frm[0], frm[1], to[0], to[1]))
                swiped_at = time.monotonic()
                text = banner.text or text
            else:
                time.sleep(self._BANNER_POLL_S)
            self.query()
            if self._fetch_hierarchy is None:
                # The read fell back to `uiautomator dump`, which cannot see SystemUI: no banner on it
                # means "cannot tell", not "gone", and the touch must not go out on that guess.
                raise base.NotificationBannerBlocking(
                    "cannot confirm that a notification banner over the gesture's point cleared: "
                    "reads fell back to uiautomator dump, which cannot see it"
                )

    def dismiss_blocking_tip(self, tree: list[base.Element] | None = None) -> bool:  # noqa: ARG002  # Driver shape
        # TipKit is an iOS framework. Android's nearest equivalents (`TooltipCompat`, Compose
        # Material3 tooltips) are per-app widgets with no shared tree shape, so they stay BE-0314
        # `interrupts` territory rather than a built-in guard.
        return False

    def type_text(self, text: str) -> None:
        # `text` is deliberately absent from the record — not even its length (see `actuation.py`).
        self._actuations.record(Actuation(gesture="typeText", via="focused", unit=_UNIT))
        # Both `adb` routes feed the text over stdin or a request body, never on the argv, so a secret /
        # OTP never lands in a process command line where `ps` could read it (BE-0155). Neither goes
        # through `_act`, so invalidate by hand: the input may have just changed the screen.
        self.invalidate_settled_cache()
        can_type = adb.input_text_can_type(text)
        if not can_type or self._keys_route_offered():
            # Before the marks below, so a revived channel's clock anchors this entry.
            self._revive_channel_for_text()
        since = self._text_mark
        self._text_mark = self._capture_mark()
        if not can_type:
            self._type_through_server(text, since)
        elif not self._type_as_keys(text, since):
            # Routed through a class-level attribute so tests can patch it.
            self._run_text(adb.shell_cmd(self.serial), adb.text_script(text))

    def _keys_route_offered(self) -> bool:
        return self._keys_fn is not None and not self._keys_unavailable

    def _type_as_keys(self, text: str, since: float | None) -> bool:
        """Type `text` through the resident server's key events (BE-0548).

        Returns False only where nothing can have been typed and `input text` can enter it instead:
        no server on this lease, one without `/keys`, a request that never went out, or a focused node
        that is not editable. Any other refusal the device answered fails the step, since some keys may
        already be in the field, or `input text` would meet the same missing focus or character map.
        """
        if self._keys_fn is None or self._keys_unavailable or self._channel_loss is not None:
            return False
        mark = self._text_mark  # the clock as of this entry, taken just before it
        try:
            published = self._keys_fn(text, self._text_since(since))
        except AdbActUnsupported as exc:
            self._keys_unavailable = True
            logger.warning("%s; typing with `adb shell input text` for this lease", exc)
            return False
        except (AdbResidentUnreachable, AdbKeysDeclined) as exc:
            logger.warning("%s; typing with `adb shell input text`", exc)
            return False
        except AdbActUncertain as exc:
            self._warn_text_uncertain(exc)
            published = None
        except AdbResidentError as exc:
            raise base.UnsupportedAction(str(exc)) from exc
        if published is None or (mark is not None and published <= mark):
            # Unconfirmed: wait for a read that postdates the entry, as after a pan. The mark decides
            # that, so the last read's projection stands in rather than spending a read on a baseline,
            # and an empty one where nothing has read yet, which `_arm_catchup` would otherwise skip.
            self._arm_catchup(self._last_stable_key or (), mark)
        return True

    def _text_since(self, since: float | None) -> float | None:
        """The mark the server's read of the focused field must postdate."""
        # The `into` tap may be newer than the last entry, and its barrier's mark is the later bound.
        tap = self._catchup.actuation_mark if self._catchup is not None else None
        return max((mark for mark in (since, tap) if mark is not None), default=None)

    @staticmethod
    def _warn_text_uncertain(exc: AdbActUncertain) -> None:
        # The same call `_device_act` makes on a lost reply: resending could enter the text twice,
        # while a text that never arrived fails the scenario's own assertion.
        logger.warning(
            "resident text entry may or may not have landed (%s); continuing as if it did", exc
        )

    def _revive_channel_for_text(self) -> None:
        """Bring a lost channel back for a text entry the server serves, rather than lose it to the loss.

        The dump path can read and tap, so nothing else needs the server badly enough to wait for a
        start. A failed revive leaves 7-bit text to `input text` and other text to
        `_type_through_server`'s own refusal. Asks the server
        rather than this driver's own loss, because another driver of a device group can have stopped
        the server since this one last read.
        """
        recovery = self._channel_recovery
        if recovery is None:
            return
        if not recovery.live() and (self._revive_tried or not self._try_revive(recovery)):
            return
        if self._channel_loss is not None:
            self._restore_channel()

    def _try_revive(self, recovery: ChannelRecovery) -> bool:
        revived = recovery.revive()
        # A server that came back can be lost again, and then it deserves another try.
        self._revive_tried = not revived
        return revived

    def _type_through_server(self, text: str, since: float | None) -> None:
        """Enter text `input text` cannot carry through the resident server, or fail the step.

        There is no second route to degrade to, so every refusal fails loudly here (prime directive
        2) rather than leaving the field untouched for a later assertion to puzzle over.
        """
        if self._type_fn is None or self._act_unavailable:
            raise base.UnsupportedAction(
                "this text needs the resident UI Automator server, which is not running on this "
                "lease: `input text` can only enter ASCII"
            )
        try:
            self._type_fn(text, self._text_since(since))
        except AdbActUnsupported as exc:
            raise base.UnsupportedAction(
                f"{exc}; rebuild it with `make -C BajutsuAndroidUIAutomatorServer build`"
            ) from exc
        except AdbActUncertain as exc:
            self._warn_text_uncertain(exc)
        except AdbResidentError as exc:
            raise base.UnsupportedAction(str(exc)) from exc

    @staticmethod
    def _run_text(cmd: list[str], script: str) -> None:
        # BE-0415: reads the ambient trace directly (this is a plain staticmethod, so it has no
        # instance to be wrapped through at construction time like `_run`/`_fetch_hierarchy`/etc.).
        ctx = tracing.current_trace()
        if ctx is None:
            adb.bounded_run(cmd, input=script)
            return
        started_at = time.time()
        t0 = time.perf_counter()
        try:
            adb.bounded_run(cmd, input=script)
        finally:
            ctx.record("subprocess", " ".join(cmd), started_at, time.perf_counter() - t0)

    def delete_text(self, count: int) -> None:
        # `count` backspaces (KEYCODE_DEL) in one `input keyevent` call. The orchestrator focuses the
        # field first, so the deletes land in it (BE-0265).
        self._actuations.record(Actuation(gesture="deleteText", via="focused", unit=_UNIT))
        # Armed like a pan: the deletion only shows in a field's `value` (#2388), and a lagging tree
        # would otherwise answer the next read — `clear`'s remaining-text check, a `value` assertion —
        # with the pre-delete text (BE-0332's read lag, seen on the adb conformance lane).
        pre_key = self._pan_baseline()
        mark = self._capture_mark()
        self._act(adb.keyevents_cmd(self.serial, [adb.KEYCODE_DEL] * count))
        self._arm_catchup(pre_key, mark)

    def select_all(self, sel: base.Selector) -> None:
        # Focus, then Ctrl+A selects the field's whole content (BE-0265).
        self.tap(sel)
        # Armed like `delete_text`, so `copy_selection` waits for the tree to publish after the chord: `input`
        # returns before the app handles it, and a Compose field drops a copy that reaches it before
        # the selection is recomposed (#2522). Only with a device clock: a selection moves no frame,
        # so on the dump path the barrier could end only by spending its whole budget. A chord that
        # selects nothing (an empty field) may publish nothing and spend that budget, with a warning.
        self._actuations.record(Actuation(gesture="selectAll", via="focused", unit=_UNIT))
        # A markless barrier is the focusing tap's, when the clock did not answer: don't wait it out.
        tap = self._catchup
        marked = self._fetch_clock is not None and (tap is None or tap.actuation_mark is not None)
        pre_key = self._pan_baseline() if marked else None
        mark = self._capture_mark()
        self._act(adb.keycombination_cmd(self.serial, [adb.KEYCODE_CTRL_LEFT, adb.KEYCODE_A]))
        if mark is not None:
            self._arm_catchup(pre_key, mark)

    def copy_selection(self, sel: base.Selector) -> None:  # noqa: ARG002  # Driver shape
        # Ctrl+C copies the selection `select_all` left live, read back by the `clipboard` assertion.
        # Wait out its barrier first: a copy that outruns the selection is dropped silently (#2522).
        # A markless barrier is the focusing tap's, which a selection cannot close either.
        if self._catchup is not None and self._catchup.actuation_mark is not None:
            self._await_catchup()
        self._actuations.record(Actuation(gesture="copy", via="focused", unit=_UNIT))
        self._act(adb.keycombination_cmd(self.serial, [adb.KEYCODE_CTRL_LEFT, adb.KEYCODE_C]))

    def paste(self, sel: base.Selector) -> None:
        self.tap(sel)
        # Ctrl+V pastes the clipboard at the caret. Armed like `delete_text`: the insertion only shows
        # in the field's `value`, which a lagging tree would otherwise answer with the pre-paste text.
        self._actuations.record(Actuation(gesture="paste", via="focused", unit=_UNIT))
        pre_key = self._pan_baseline()
        mark = self._capture_mark()
        self._act(adb.keycombination_cmd(self.serial, [adb.KEYCODE_CTRL_LEFT, adb.KEYCODE_V]))
        self._arm_catchup(pre_key, mark)

    def render_grid(self, cell_points: int) -> base.RenderGrid:
        """The screen's luminance grid, with cells `cell_points` dp on a side (`RenderGridProvider`).

        Raises:
            UnsupportedAction: This lease has no resident server, or the server did not answer. A
                grid that cannot be taken fails the step rather than reading as an unchanged screen.
        """
        if self._render_grid_fn is None:
            raise base.UnsupportedAction(
                "the rendered screen needs the resident server's /render-grid, which this lease "
                "does not have"
            )
        cell_px = base.cell_edge(cell_points, self.display_scale())
        try:
            return self._render_grid_fn(cell_px, cell_points)
        except AdbResidentError as exc:
            raise base.UnsupportedAction(f"resident render grid failed: {exc}") from exc

    def render_clock_ms(self) -> int | None:
        """The clock `render_grid` stamps its captures with, or None if it cannot be read."""
        mark = self._capture_mark()
        return None if mark is None else int(mark)

    def screenshot(self, path: str) -> None:
        adb.Env(self.serial, run=self._run).screenshot(path, self._capture_display())

    def _capture_display(self) -> str | None:
        """The lit display's id on a device with several, else None for `screencap`'s default.

        Without an id, `screencap` on a two-display foldable can capture the unlit screen, or print
        a warning ahead of the PNG (BE-0584). So a device with several always gets an id: while
        none or both read as lit, the last lit one.
        """
        if self._multi_display is False:
            return None
        try:
            displays = adb.Env(self.serial, run=self._run).display_devices()
        except adb.DeviceTimeout:
            raise  # a wedged host is a device fault, not a verdict on this step
        except (subprocess.CalledProcessError, OSError, adb.DeviceError) as exc:
            logger.debug("listing the displays failed: %s", exc)
            return self._lit_display
        if not displays:
            logger.debug("`dumpsys display` named no physical display")
            return self._lit_display
        self._multi_display = len(displays) > 1
        if len(displays) <= 1:
            return None
        lit = [display for display, on in displays.items() if on]
        if len(lit) == 1 or self._lit_display not in displays:
            self._lit_display = (lit or list(displays))[0]
        return self._lit_display

    def screenshot_in_background(self, path: str) -> Callable[[], None]:
        """Start `screenshot` on a worker thread; the returned join waits for the PNG to land.

        `base.BackgroundScreenshotProvider`'s side of the overlap. It runs the very same `screenshot`
        rather than a second `screencap` call of its own, so the binary-capture seam
        (`adb.Env._run_capture`) a test patches is still the one path pixels take.

        Nothing here needs a lock: `screenshot` builds a throwaway `adb.Env` and shells out, reading
        `self.serial` and `self._run` and touching no mutable driver state — unlike every other call
        on this driver, which is why the overlap is safe on this backend alone. A failure crosses the
        thread boundary and is re-raised, unchanged, out of the join, so the caller fails exactly as it
        would have; the thread is a daemon so a caller that dies before joining cannot wedge the
        interpreter on it.

        BE-0415: records its own `subprocess` entry from inside the thread, rather than relying on
        `TracingDriver`'s generic per-call wrap. That wrap can only time the call it wraps — here,
        starting the thread and returning `join`, which takes microseconds — not the actual
        `screencap` capture, which happens afterwards, overlapped with the rest of the same step. The
        thread also runs inside a copy of the *calling* thread's `contextvars.Context`: a bare
        `threading.Thread` starts its target in a fresh, empty context, so `tracing.current_trace()`
        would otherwise see no open trace here even while one is open on the caller's thread.
        """
        failure: list[Exception] = []

        def run() -> None:
            ctx = tracing.current_trace()
            started_at = time.time()
            t0 = time.perf_counter()
            try:
                self.screenshot(path)
            except Exception as exc:  # noqa: BLE001  # carried across the thread boundary and re-raised by `join`
                # Deliberately broad, and not a swallow: whatever the synchronous `screenshot` would
                # have raised is carried across the thread boundary and re-raised verbatim by `join`.
                failure.append(exc)
            finally:
                if ctx is not None:
                    ctx.record(
                        "subprocess",
                        "screenshot_in_background",
                        started_at,
                        time.perf_counter() - t0,
                    )

        thread = threading.Thread(
            target=contextvars.copy_context().run,
            args=(run,),
            name="bajutsu-adb-screenshot",
            daemon=True,
        )
        thread.start()

        def join() -> None:
            # `screenshot` makes two bounded adb calls in series: `_capture_display`'s
            # `dumpsys display`, then `screencap`. So the join waits out both deadlines plus a grace
            # period that lets the inner error cross over first. A thread still alive after that is
            # stuck where no deadline reaches, so name the fault instead of blocking the step.
            thread.join(2 * adb.ADB_TIMEOUT_S + 5.0)
            if thread.is_alive():
                raise adb.DeviceTimeout("screenshot_in_background: the capture did not finish")
            if failure:
                raise failure[0]

        return join

    def driver_interval(
        self,
        kind: str,
        path: Path,
        *,
        subsystem: str | None = None,
        json_path: Path | None = None,
    ) -> intervals.Interval | None:
        """A whole-scenario interval recording via adb, or None for an unsupported kind.

        The device pool hands this to the `FileSink` so the same backend-independent `capture` policy
        that drives the simctl providers on iOS drives the adb ones here — Android is not `simctl`, so
        it routes through this driver-supplied seam rather than the sink's simctl path (the iOS backend,
        which has no such method, leaves the seam None and takes the simctl path). `video` records via
        `screenrecord` (pulled off the device on stop); `deviceLog` streams `logcat`; `appTrace`
        streams `logcat` filtered to the *subsystem* tag and parses it into *json_path* on stop
        (BE-0478), and needs both.
        """
        if kind == "video":
            # Unreachable through the device pool today — `AndroidEnvironment` always prestarts
            # (`records_video_up_front` is True), so the sink adopts that running interval instead of
            # reaching this on-demand path. Confirmed anyway, for a caller that reaches this driver
            # directly: an on-demand start deserves the same true_start confirmation the prestarted
            # path gets, not a silent regression to the pre-fix drift.
            return intervals.start_screenrecord(
                self.serial, path, run=self._run, confirm_started=True
            )
        if kind == "deviceLog":
            return intervals.start_logcat(self.serial, path)
        if kind == "appTrace" and subsystem and json_path is not None:
            return intervals.start_logcat_app_trace(
                self.serial, path, json_path, subsystem, self._device_now()
            )
        return None

    def _device_now(self) -> str | None:
        """The device clock now, in `logcat -T`'s rendering; None when it cannot be read.

        The device decides which log lines precede the stream, so host clock skew cannot drop a real
        line or keep a stale one (BE-0478). The same one-read rendering the launch marker uses.
        """
        try:
            out = self._run(adb.launch_marker_cmd(self.serial)).strip()
        except (subprocess.CalledProcessError, OSError) as exc:
            logger.warning("appTrace: could not read the clock of %s (%s)", self.serial, exc)
            return None
        fields = out.split("|")
        if len(fields) != _MARKER_FIELDS:
            logger.warning("appTrace: unexpected clock reply from %s: %r", self.serial, out)
            return None
        return fields[-1]

    # Runs anywhere Bajutsu runs (BE-0450): None means no host restriction.
    HOST_OS: frozenset[str] | None = None

    # No semantic tap and no native network monitoring — the lean end of the capability model.
    # Of the device-control family it advertises all but `clearKeychain` (Android has no keychain):
    # `setLocation` over the emulator console on a local emulator (BE-0211) and through the app's
    # in-app receiver elsewhere (BE-0481), `clipboard` and `push` over an ordered `am broadcast` to the
    # app's in-app receivers (BajutsuAndroid, BE-0233 / BE-0498; adb declares them because the backend
    # can drive them given a cooperating app), `background` over the
    # Home key, and the status-bar pair over the System UI demo mode (BE-0478). The
    # per-operation tokens (BE-0212) let it declare exactly that subset, so preflight admits those
    # steps and fails the rest fast. A class constant so the preflight (BE-0082) reads it via
    # `backends.capabilities_for` with no device. `multiTouch` is declared statically here too, so
    # `gestures_multitouch` is admitted on adb; the rooted-device precondition for the two-finger
    # `sendevent` sweep is enforced at actuation time (`_two_finger_gesture`), not in the set, so on a
    # non-rooted device the gesture step fails fast with a clear `UnsupportedAction` (BE-0232).
    # `network` is deliberately NOT declared here even though adb captures traffic (BE-0283): that
    # token means *native* driver observation (only Playwright has it), and `capability_preflight`
    # leaves `network` ungated precisely because the app-side collector satisfies it without a backend
    # advertising it — the same accommodation the iOS backend relies on. Declaring it would wrongly claim native
    # observation and is not needed for a `request` assertion to run on adb.
    CAPABILITIES = (
        frozenset(
            {
                base.Capability.QUERY,
                base.Capability.ELEMENTS,
                base.Capability.SCREENSHOT,
                # Through the resident server's `/render-grid` (BE-0547); without the channel the call
                # raises UnsupportedAction.
                base.Capability.RENDER_GRID,
                base.Capability.MULTI_TOUCH,
                base.Capability.TEXT_SELECTION,
                # Through the resident server's `/setPickerValue` (BE-0480); without the channel the
                # step raises UnsupportedAction rather than dragging the wheel.
                base.Capability.PICKER_WHEEL,
                base.Capability.DC_SET_LOCATION,
                base.Capability.DC_CLIPBOARD,
                # BajutsuAndroid's push receiver, given an app that calls `startPush` (BE-0498).
                base.Capability.DC_PUSH,
                # `am start` brings a member's app to the front, launching it when it is not running;
                # and the shared resident channel lets members of a device group share one device
                # (BE-0447).
                base.Capability.DC_FOREGROUND,
                base.Capability.DEVICE_GROUP,
                base.Capability.DC_BACKGROUND,
                base.Capability.DC_STATUS_BAR,
                # `settings put system user_rotation` on an emulator (BE-0585); `capabilities_for_run`
                # drops it for a physical device.
                base.Capability.DC_ORIENTATION,
                # The console's hinge sensor on a foldable emulator (BE-0584); a physical device
                # has no console, so its route drops this.
                base.Capability.DC_POSTURE,
                # `am start` brings another installed package forward and UI Automator reads whichever
                # window is in front, so the `app:` step needs nothing from the app under test.
                base.Capability.APP_CONTEXT,
                # `am start` hands a `VIEW` intent to the addressed app mid-scenario (BE-0487).
                base.Capability.OPEN_URL,
                # The system photo picker by resource id. Its API 33 floor is checked when the step
                # runs, as `multiTouch`'s root requirement is, since preflight reads this set with no
                # device.
                base.Capability.SELECT_PHOTOS,
                # `screenrecord`, `logcat`, and a tag-filtered `logcat` for appTrace (`driver_interval`).
                base.Capability.VIDEO,
                base.Capability.DEVICE_LOG,
                base.Capability.APP_TRACE,
                # A heads-up notification read from the resident dump's SystemUI windows, swiped away
                # by the orchestrator's sweep and before any gesture it covers (BE-0496). Declared on
                # the dump fallback too, where the frame reads None: a capability that flipped
                # mid-lease would break the static parity table.
                base.Capability.HANDLE_NOTIFICATION_BANNER,
            }
        )
        | base.ANDROID_PERMISSION_CAPABILITIES
        # `input keyevent` reaches every `press` key (BE-0527).
        | base.PRESS_KEY_CAPABILITIES
    )

    def capabilities(self) -> set[str]:
        return set(self.CAPABILITIES)
