"""The driver conformance contract (BE-0114): one spec, every backend.

Driver tests were written per backend, so the determinism-core invariants each backend must
uphold were asserted separately (or not at all) for each. This module states those invariants
once, as an executable contract, and runs the *same* test body against every backend — a TCK
(technology compatibility kit) for the `Driver` Protocol.

The contract is the definition a new backend meets: implement `ConformanceHarness` for the
backend, subclass `DriverConformanceContract`, and pytest collects the inherited test bodies
against it. `tests/drivers/test_driver_conformance.py` does this for `FakeDriver` on the fast Linux
gate; the Playwright (web CI) and XCUITest (on-device E2E) harnesses plug into the same
contract without a second spec.

The invariants (grounded in the `Driver` Protocol and `drivers/base`):

* An ambiguous selector (2+ matches) fails rather than acting on the first match.
* A zero-match selector fails rather than reporting success.
* Selector failures share one error type (`SelectorError`), uniform across backends.
* A unique match acts without error.
* `capabilities()` matches observed behavior — the `QUERY` / `ELEMENTS` baseline is declared,
  multi-touch gestures work exactly when `MULTI_TOUCH` is declared (else raise loudly),
  select-all / clipboard copy / paste work exactly when `TEXT_SELECTION` is declared (else raise loudly)
  and, on a harness that can read the device clipboard, the copy actually lands there,
  and a picker wheel is set exactly when `PICKER_WHEEL` is declared (else raise loudly).
* Text editing round-trips on the focused field: typing then deleting reduces the field's
  reported length, on every backend that surfaces the field's value.
* `tap_point` (a raw coordinate tap) focuses the field when aimed at its center — the same
  observable effect as a semantic tap on it — so the alert-dismissal coordinate tap has a
  contract, not just a per-backend command test.
* `wait_for` is a single-shot check of the current screen; the shared `wait_until` loop turns
  it into a condition wait with no fixed sleep.
* A read taken after a content-moving gesture reflects the moved screen, not the tree from before it
  (`the marked-read contract`, BE-0332): the after-scroll read differs from the before-scroll one.
* One `scroll` step leaves consecutive viewports overlapping (BE-0329): the reads before and after
  it share at least one element the region's bounds do not clip. That states the non-inertial
  contract in the only terms a tree can show it — a gesture that flings shares nothing, so it fails
  here rather than carrying a target past the viewport unqueried during a run.

The text-editing and `tap_point` invariants need a real editable field on the screen, so every
conformance screen carries one (`FIELD_ID`) alongside the readiness marker — always present, like
the marker, not seeded per screen. It has a known, queryable frame, so it doubles as the
known-frame element the coordinate-tap invariant aims at.

This module is not collected by pytest itself (no ``test_`` filename, no ``Test`` class name);
it is imported by the per-backend suites.
"""

from __future__ import annotations

import math
import statistics
import time
import uuid
from collections import Counter
from collections.abc import Callable
from typing import Protocol, cast, runtime_checkable

import pytest

from bajutsu.common.drivers import base
from bajutsu.common.orchestrator.actions.handlers.scroll import (
    _AXIS,
    _CHANGE_POLL_S,
    _MIN_STEP_FRACTION,
    _STEP_FRACTION,
    _center_in_viewport,
    _Locator,
    _region_after_step,
    _region_view,
    _resolve_target,
    _step_endpoints,
    _unclipped,
    _viewport,
    scroll_to_target,
)

#: The scroll conformance screen (BE-0326): a scrollable list whose later rows start below the fold.
#: Each backend realizes the same fixed layout — a marker, `SCROLL_ROW_COUNT` rows, and a row taller
#: than the viewport — so the `scroll` action's re-query loop is driven against every real driver's
#: query / scroll / viewport code. The sentinel id is what a harness seeds to ask for this screen
#: (the app renders the fixed layout for it rather than a button carrying that id).
SCROLL_SENTINEL = "conformance.scroll"
SCROLL_ROW_PREFIX = "conformance.scroll.row."
SCROLL_ROW_COUNT = 20
SCROLL_TALL_ID = "conformance.scroll.tall"
SCROLL_FIRST_ROW = f"{SCROLL_ROW_PREFIX}0"
SCROLL_LAST_ROW = f"{SCROLL_ROW_PREFIX}{SCROLL_ROW_COUNT - 1}"

#: How far a scroll step's realized travel may depart from the travel it asked for, as a fraction of
#: the request, before a backend fails the contract (BE-0400). Covers error that scales with the
#: distance — sub-pixel rounding, a scale factor between the driver's points and a backend's own
#: units. On the corrected iOS gesture that part measured zero: every step came back the same fixed
#: 10.0 points short, which `_TRAVEL_SLACK_VIEWPORT_FRACTION` below absorbs, not this. So the whole
#: 10 percent is headroom for a slower or coarser device, and still an order of magnitude under a
#: fling, which ran from +25 percent on a full-size step to +515 percent on a small one.
_TRAVEL_TOLERANCE = 0.10
#: The fixed part of that allowance, as a fraction of the viewport: a per-gesture loss that does not
#: scale with the request. A pan recognizer does not move the content until the finger has travelled
#: its slop, which cost a flat 10.0 points per step on the measured iOS device (a 874-point
#: viewport, so 1.1 percent) and about 87 device pixels on the conformance Android emulator (a
#: 2400-pixel viewport, so 3.6 percent). Expressed against the viewport rather than in the driver's
#: own units, which differ per backend, for the reason `scroll`'s `amount` is a fraction too: one
#: absolute number cannot mean the same thing on a 874-point screen and a 2400-pixel one. Set above
#: the larger of the two, since the constant belongs to each platform and may differ again on a
#: third.
_TRAVEL_SLACK_VIEWPORT_FRACTION = 0.05

#: A step smaller than the loop's own floor, measured because `scroll`'s `amount` reaches below that
#: floor (BE-0400) and because a short drag is where the overshoot this contract rejects appeared
#: first: on the device the item measured, a traversal speed fast enough to fling a 17-point drag
#: nine times over left a 44-point one exact, and a speed faster still left a 109-point one exact.
#: Measuring only at or above the floor would let that boundary move back up unnoticed.
_SUB_FLOOR_STEP_FRACTION = 0.05

#: How often each step beside a speed-band edge, and the full step, is measured (BE-0587). A drag too
#: fast for its length flings on some repeats and not others, down to one in thirty on the measured
#: iOS devices.
#: Five repeats catch a misplaced band; a fling that rare is left to the item's many-repeat sweep.
_BAND_REPEATS = 5

#: A generous scroll bound for the conformance screen — far more steps than reaching the bottom needs.
SCROLL_MAX = 30

#: The editable text field present on every conformance screen (BE-0280), alongside the readiness
#: marker. The text-editing and `tap_point` invariants act on it; each backend's screen realizes it
#: (the iOS `ConformanceView`, the Compose `ConformanceScreen`, the web `_render`, and — for the
#: fast gate — the reactive `FakeDriver` the `FakeConformanceHarness` builds). Its `query()` `value`
#: reflects what has been typed, so the round-trip effect is observable, and its frame is known, so
#: the coordinate tap has a definite center to aim at.
FIELD_ID = "conformance.field"

#: The masked input present on every conformance screen (BE-0331), beside the plain one above. Its
#: whole purpose is that `query()` reports `Trait.SECURE_TEXT_FIELD` for it on every backend: the
#: default that masks such a field's value without configuration is only as portable as the trait
#: underneath it, so a backend that stops deriving the trait from its own source (XCUITest's
#: `secureTextField` type, the web `input[type=password]`, the Android node's `password` flag) fails
#: the suite here rather than silently dropping the masking on that platform alone.
SECURE_FIELD_ID = "conformance.secureField"

#: The obstruction conformance screen: a target genuinely covered by another element at the same
#: point, plus an unobstructed control on the same screen so `is_tappable` is exercised both ways
#: in one place. `obstruction_screen` is optional on `ConformanceHarness` — a harness that cannot
#: yet realize genuine on-screen overlap simply omits it, and the tests that need it skip rather
#: than fail (the same tolerance `with_screen`'s docstring already grants chrome/container elements).
OBSTRUCTION_TARGET_ID = "conformance.obstruction.target"
OBSTRUCTION_COVER_ID = "conformance.obstruction.cover"
OBSTRUCTION_CLEAR_ID = "conformance.obstruction.clear"

#: Two always-present, independently-mirrored tap targets (BE-0339 Unit 6), alongside the field and
#: the marker. Each is a *pair* of elements — a static tap target plus a separate element mirroring
#: its tap count in `value`, starting at "0" — the same split `LogScreen.kt`'s `log.longpress` /
#: `log.longpress.value` and `log.doubletap` / `log.doubletap.value` use, and not a coincidence: the
#: tap target's own identity must stay stable across the tap that resolves and injects it, which a
#: `value` that changes as a *result* of that same tap cannot guarantee. Two pairs, not one, so a tap
#: that lands on the wrong element (a coordinate neighbor a stale resolve happened to hit, the exact
#: shape of the flake this item closes) is observable: tapping A must move only A's count, never B's.
TAP_MIRROR_A_ID = "conformance.tapMirror.a"
TAP_MIRROR_A_VALUE_ID = "conformance.tapMirror.a.value"
TAP_MIRROR_B_ID = "conformance.tapMirror.b"
TAP_MIRROR_B_VALUE_ID = "conformance.tapMirror.b.value"


def field_value(driver: base.Driver) -> str:
    """The current text of the conformance field (empty string when it reports none)."""
    return base.resolve_unique(driver.query(), {"id": FIELD_ID})["value"] or ""


def _field_becomes(
    driver: base.Driver, condition: Callable[[str], bool], timeout: float = 5.0
) -> bool:
    """Whether the conformance field's value comes to satisfy `condition` within `timeout`.

    A condition wait, as a scenario's `wait` would do: on a slow device a single read straight after
    an edit can land before the field publishes it.
    """
    return any(condition(field_value(driver)) for _ in base.deadline_ticks(timeout, 0.1, 0.5))


def _field_shows(driver: base.Driver, text: str, timeout: float = 5.0) -> bool:
    """Whether the conformance field's value comes to contain `text` within `timeout`."""
    return _field_becomes(driver, lambda value: text in value, timeout)


def _clipboard_shows(read: Callable[[], str], text: str, timeout: float = 15.0) -> bool:
    """Whether the device clipboard `read` returns comes to contain `text` within `timeout`.

    A condition wait, like `_field_shows`: the Simulator syncs a copy to the pasteboard the host reads
    asynchronously, so a read straight after `copy_selection()` can still return the previous text.
    """
    return any(text in read() for _ in base.deadline_ticks(timeout, 0.2, 1.0))


def _mirror_value(driver: base.Driver, identifier: str) -> str:
    """The current tap count mirrored at `identifier` (`TAP_MIRROR_A_VALUE_ID` / `_B_VALUE_ID`)."""
    return base.resolve_unique(driver.query(), {"id": identifier})["value"] or "0"


def _field_center(driver: base.Driver) -> base.Point:
    """The center point of the conformance field's known frame, for a coordinate tap."""
    # Route the arithmetic through the shared helper the backends use (BE-0251), not a second copy.
    return base.frame_center(base.resolve_unique(driver.query(), {"id": FIELD_ID})["frame"])


def _rows_in_viewport(driver: base.Driver) -> frozenset[int]:
    """The scroll-row indices whose frame center is currently on-screen, as one read sees them.

    A backend-neutral projection of "which screen the read describes": a native lazy list drops
    off-screen rows from the tree, a retained tree keeps them with out-of-viewport centers, so both
    reduce to the same set of on-screen rows. Comparing this before and after a scroll tells whether
    a read reflects the moved screen or the one from before it.
    """
    els = driver.query()
    viewport = _viewport(driver, els)
    return frozenset(
        i
        for i in range(SCROLL_ROW_COUNT)
        if (row := _resolve_target(els, _Locator(driver, {"id": f"{SCROLL_ROW_PREFIX}{i}"})))
        is not None
        and _center_in_viewport(row["frame"], viewport)
    )


def row_offsets(elements: list[base.Element], bounds: base.Frame, axis: int) -> dict[str, float]:
    """Every unclipped scroll row one read can see, by identifier, at its leading edge on `axis`.

    The rows carry unique identifiers and the list translates rigidly, so a row present in two reads
    gives the region's travel between them directly — no per-backend notion of a scroll offset is
    needed, and a lazy tree that drops rows on either side simply contributes fewer of them. Takes
    the read rather than the driver, so a caller that already holds one does not pay a second full
    snapshot, and so its endpoints and its offsets describe the same screen.

    A row the region's bounds cut off is dropped, the same filter and for the same reason as
    `_region_view`'s: a backend that clips an element to the visible area reports the clipped edge
    *at* the bounds, so such a row reports the same leading edge before and after a step and would
    contribute a travel of zero. At the overlap a step leaves, the shared rows are exactly the ones
    at the edges, so admitting them would measure a correct gesture as falling far short.
    """
    return {
        el["identifier"]: el["frame"][axis]
        for el in elements
        if el["identifier"] is not None
        and el["identifier"].startswith(SCROLL_ROW_PREFIX)
        and _unclipped(el["frame"], bounds, axis)
    }


def _measure_one_step(harness: ConformanceHarness, fraction: float) -> tuple[float, float, float]:
    """One scroll step of `fraction` from the top of the scrollable screen.

    Returns the requested travel, the realized travel, and the viewport's extent along the scroll
    axis — the last because the allowance is stated against the viewport, and reseeding the screen a
    second time to read it would cost a real device two more renders.

    Reads the travel off `row_offsets` rather than any per-backend scroll offset. The screen is
    re-seeded first, so every measurement starts from the top with a full screen of content below
    the step.
    """
    driver = harness.scrollable_screen()
    elements = driver.query()
    viewport = _viewport(driver, elements)
    axis = _AXIS["down"]
    bounds: base.Frame = (0.0, 0.0, viewport[0], viewport[1])
    before_view = _region_view(elements, None, viewport, axis)
    before = row_offsets(elements, bounds, axis)
    frm, dest = _step_endpoints(elements, "down", None, viewport, fraction)
    driver.scroll(frm, dest)
    # Through the loop's own catch-up, as the overlap check does, so a backend whose tree lags its
    # gesture is measured on the settled screen rather than failed for having been read early.
    travel = _row_travel(
        before,
        row_offsets(_region_after_step(driver, before_view, None, viewport, axis), bounds, axis),
    )
    # The catch-up stops at the first read showing *any* motion, and rows entering or leaving the
    # tree count as motion. On a starved Android emulator such a read can still carry the shared
    # rows' pre-gesture bounds, so a step the failure video shows landing measured 0.0 travel
    # (#2197). Keep reading, for up to another `read_lag()` budget, until the rows themselves show
    # travel and two reads agree on it. A backend that truly moved nothing still reads 0 when that
    # budget is spent, and the caller's tolerance rejects it, so the wait cannot hide the defect this
    # case exists to catch.
    lag = driver.read_lag() if isinstance(driver, base.ReadLagProvider) else 0.0
    deadline = time.monotonic() + lag
    previous: float | None = None
    while (not travel or travel != previous) and time.monotonic() < deadline:
        time.sleep(_CHANGE_POLL_S)
        reread = _row_travel(before, row_offsets(driver.query(), bounds, axis))
        if reread is not None:
            previous, travel = travel, reread
    assert travel is not None, (
        f"a step of {fraction} left no row in common, so its travel cannot be measured"
    )
    return abs(dest[axis] - frm[axis]), travel, viewport[axis]


def _realized_travel_steps(harness: ConformanceHarness) -> list[float]:
    """The step fractions the realized-travel case measures, in order, repeats included.

    A backend with one scroll speed is measured once per size. One that changes speed at
    `scroll_band_edge` also gets a step just under the edge and one just over it, as fractions of
    the viewport this device reports, so the lengths hold on every screen size. Those two and the
    full step, the longest drag of the fast band, repeat.
    """
    steps = [_STEP_FRACTION, _MIN_STEP_FRACTION, _SUB_FLOOR_STEP_FRACTION]
    edge: float | None = getattr(harness, "scroll_band_edge", None)
    if edge is None:
        return steps
    driver = harness.scrollable_screen()
    extent = _viewport(driver, driver.query())[_AXIS["down"]]
    beside = [0.9 * edge / extent, 1.05 * edge / extent]
    assert beside[1] < _STEP_FRACTION, (
        f"a {extent:.0f}-unit viewport leaves no step above the {edge:.0f}-unit band edge"
    )
    return steps[1:] + [f for f in (*beside, _STEP_FRACTION) for _ in range(_BAND_REPEATS)]


def _row_travel(before: dict[str, float], after: dict[str, float]) -> float | None:
    """How far the rows two reads share moved between them, or None when they share none.

    Any shared row gives the travel, the list being rigid; the median keeps one mis-reported frame
    from deciding the case.
    """
    shared = before.keys() & after.keys()
    if not shared:
        return None
    return statistics.median_high(before[i] - after[i] for i in shared)


def element(
    *,
    identifier: str | None = None,
    label: str | None = None,
    traits: list[str] | None = None,
    value: str | None = None,
    frame: base.Frame = (0.0, 0.0, 10.0, 10.0),
    native_z: float | None = None,
) -> base.Element:
    """Build one `Element` for a conformance screen — a plain fixture, not a behavior mock."""
    return base.Element(
        identifier=identifier,
        label=label,
        traits=traits if traits is not None else [],
        value=value,
        frame=frame,
        nativeZ=native_z,
    )


def _surfaces_field_value(harness: object) -> bool:
    """Whether the harness claims its backend reports the field's typed `value` (default: it does).

    An explicit claim, not an inference from the observed value: a backend whose `type_text`
    silently types nothing would otherwise look identical to one that cannot show the value, and a
    real regression would skip green. A harness that truly cannot sets `surfaces_field_value = False`.
    """
    return bool(getattr(harness, "surfaces_field_value", True))


@runtime_checkable
class ConformanceHarness(Protocol):
    """A backend's adapter to the contract: hand it a screen, get a driver showing it.

    Each backend realizes a requested screen its own way — `FakeDriver` takes the elements
    directly, a browser renders them, an app presents them — so the contract can drive the real
    driver instance (including any code that bypasses `drivers/base`), not the shared base alone.

    `obstruction_screen(self) -> base.Driver` is a genuinely optional structural extra, deliberately
    left off this `Protocol`'s declared surface rather than given a docstring-only body here: a
    harness whose backend cannot yet realize genuine on-screen overlap simply has no such method,
    and the contract tests that need it check for its presence with `hasattr` and skip, rather than
    fail, when it is absent (the same tolerance `test_delete_text_reduces_the_field_length` already
    grants a backend that cannot surface a field's value). Declaring it here instead — even as a
    docstring-only body — would make it an inherited, concrete method on any harness written as
    `class MyHarness(ConformanceHarness)`, so `hasattr` would read `True` and the skip would never
    fire, even though calling it would just return `None`. When a harness does implement it, it
    should return a driver showing `OBSTRUCTION_TARGET_ID` genuinely covered by
    `OBSTRUCTION_COVER_ID` at the same point, plus an unobstructed `OBSTRUCTION_CLEAR_ID` on the
    same screen.

    `clipboard_text(self) -> str` is optional on the same terms, and for the same `hasattr` reason:
    a harness that can read the device clipboard returns its current text, so the text-selection
    case checks that `copy_selection()` really put the selection there (#2390) rather than only
    that it did not raise. A harness without it keeps the not-raising check alone.

    `surfaces_field_value: bool` is optional too, and defaults to `True`: a backend that cannot report
    the field's typed `value` sets it `False`, and only then do the cases that read it back skip. A
    harness that claims it (the default) fails when typing had no visible effect.

    `scroll_band_edge: float` is optional on the same terms: a backend whose scroll speed changes
    with the drag's length names that length, in the driver's own units, and the realized-travel case
    then measures steps on both sides of it, repeatedly (BE-0587).
    """

    backend: str

    def with_screen(self, elements: list[base.Element]) -> base.Driver:
        """Return a driver whose `query()` reports at least `elements`.

        A real backend may also surface chrome or container elements it was not asked to
        seed (a browser document, an app's navigation bar), so the contract requires the
        seeded elements to be present, not that the screen equals them exactly.
        """

    def scrollable_screen(self) -> base.Driver:
        """Return a driver showing the tall, vertically scrollable screen (BE-0326).

        The screen stacks `SCROLL_ROW_COUNT` rows (`SCROLL_ROW_PREFIX{i}`) and a row taller than the
        viewport (`SCROLL_TALL_ID`) in a container taller than the viewport, so the later rows and the
        tall row start below the fold. A backend that keeps off-screen nodes in its tree (web) or
        models a viewport (fake) reports them off-screen; a native lazy list drops them until scrolled
        to — the `scroll` action's re-query loop reveals the target on either.
        """


class OnDeviceConformanceHarness:
    """Shared base for the on-device harnesses: realize a seeded screen, then wait until it renders.

    The two on-device backends realize a screen differently — the iOS harness writes a spec file the
    app polls, the Android harness re-launches the activity with a new intent extra — but once seeded,
    both wait the same way: poll `query()` until the readiness marker is present, every seeded id is
    present at its full multiplicity, and every dropped id is gone. That condition-backed wait (no
    fixed sleep) is correctness-sensitive — the multiplicity guard is what makes the ambiguous "two
    `dup`s" case real, the gone-set what makes the empty (zero-match) screen real — so it lives here
    once rather than being copied per backend, where it could silently drift and weaken the contract
    on one actuator only. A backend supplies just `_realize(ids)`: how it pushes the spec to the app.

    Carries no `Test` prefix, so pytest never collects it; the per-backend suites subclass it.
    """

    #: Present on every conformance screen, the empty (zero-match) one included, so readiness is a
    #: positive check "conformance mode is active" rather than an inference from an absent tree (which
    #: a transient near-empty tree during a relaunch could meet too early). Mirrors the app-side marker
    #: (iOS `ConformanceView.readyID`, Compose `ConformanceScreen.CONFORMANCE_READY_ID`).
    READY_ID = "conformance.ready"

    def __init__(self, backend: str, driver: base.Driver) -> None:
        self.backend = backend
        self._driver = driver
        self._prev: list[str] = []

    def with_screen(self, elements: list[base.Element]) -> base.Driver:
        ids = [el["identifier"] for el in elements if el["identifier"] is not None]
        self._realize(ids)
        # Ids the previous screen had that this one drops must be gone before we proceed — the marker
        # is always present, so without this the empty (zero-match) screen would "be ready" while the
        # last screen's ids still linger (the app updates ~asynchronously after `_realize`).
        self._await_screen(ids, gone=set(self._prev) - set(ids))
        self._prev = ids
        return self._driver

    def scrollable_screen(self) -> base.Driver:
        # Realize the empty screen first so the app tears down any list a prior test left scrolled:
        # re-seeding the same sentinel would leave that scroll offset in place, and `row.0` might never
        # return. Wait until every scroll row is gone (the list unmounted), then seed the sentinel and
        # wait for a fresh `row.0` at the top. The app renders the fixed scroll layout for the sentinel
        # (a lazy list, so the later rows drop from the a11y tree until scrolled to); the sentinel is
        # not itself a rendered element, so the marker plus the first row is the readiness signal.
        all_rows = {f"{SCROLL_ROW_PREFIX}{i}" for i in range(SCROLL_ROW_COUNT)} | {SCROLL_TALL_ID}
        self._realize([])
        self._await_screen([], gone=all_rows)
        self._realize([SCROLL_SENTINEL])
        self._await_screen([SCROLL_FIRST_ROW], gone=set())
        self._prev = [SCROLL_FIRST_ROW]
        return self._driver

    def _realize(self, ids: list[str]) -> None:
        """Push the seeded identifier set to the app so it re-renders (backend-specific)."""
        raise NotImplementedError

    def _await_screen(
        self, ids: list[str], gone: set[str], timeout: float = 30.0, poll: float = 0.1
    ) -> None:
        # Condition-backed (no fixed sleep): the app re-renders asynchronously after `_realize`, so
        # wait on the observed screen, not a guessed delay. Ready = the conformance-mode marker
        # present, every seeded id present at its full multiplicity, and every dropped id gone.
        # Multiplicity matters for the ambiguous case (two `dup`s): set membership could proceed with
        # only one rendered, so the contract would see a unique match. None identifiers are ignored.
        want = Counter(ids)
        deadline = time.monotonic() + timeout
        while True:
            have = Counter(el["identifier"] for el in self._driver.query() if el["identifier"])
            present = have[self.READY_ID] and all(have[i] >= n for i, n in want.items())
            if present and not any(g in have for g in gone):
                return
            if time.monotonic() >= deadline:
                raise AssertionError(
                    f"conformance screen not ready: want {ids}, gone {sorted(gone)}, saw {sorted(have)}"
                )
            time.sleep(poll)


class DriverConformanceContract:
    """The backend-agnostic contract every `Driver` must satisfy.

    Subclass per backend with a `harness` fixture returning a `ConformanceHarness`; pytest
    collects these inherited test bodies against it. The base class carries no `Test` prefix,
    so pytest never collects it on its own.
    """

    def test_ambiguous_selector_fails_rather_than_acting(self, harness: ConformanceHarness) -> None:
        # Two matches, no way to disambiguate: a single action must fail, not tap the first. Distinct
        # frames make the two genuinely separate elements — a content-identical duplicate (same
        # identifier/label/traits/value/frame) is a different case that `resolve_unique` now collapses
        # instead of flagging ambiguous.
        driver = harness.with_screen(
            [
                element(identifier="dup", frame=(0.0, 0.0, 10.0, 10.0)),
                element(identifier="dup", frame=(0.0, 20.0, 10.0, 10.0)),
            ]
        )
        with pytest.raises(base.AmbiguousSelector):
            driver.tap({"id": "dup"})

    def test_zero_match_fails_rather_than_succeeding(self, harness: ConformanceHarness) -> None:
        driver = harness.with_screen([])
        with pytest.raises(base.ElementNotFound):
            driver.tap({"id": "missing"})

    def test_selector_failures_share_one_error_type(self, harness: ConformanceHarness) -> None:
        # Both failure modes are SelectorError, so a caller catches them uniformly on any backend.
        # Distinct frames, as above: two genuinely separate elements, not a collapsible duplicate.
        ambiguous = harness.with_screen(
            [
                element(identifier="dup", frame=(0.0, 0.0, 10.0, 10.0)),
                element(identifier="dup", frame=(0.0, 20.0, 10.0, 10.0)),
            ]
        )
        with pytest.raises(base.SelectorError):
            ambiguous.tap({"id": "dup"})
        empty = harness.with_screen([])
        with pytest.raises(base.SelectorError):
            empty.tap({"id": "missing"})

    def test_unique_match_acts_without_error(self, harness: ConformanceHarness) -> None:
        driver = harness.with_screen([element(identifier="ok")])
        driver.tap({"id": "ok"})

    def test_label_and_trait_selector_resolves_a_button(self, harness: ConformanceHarness) -> None:
        # A tab bar is reached cross-backend by `{ label, traits: [button] }` (BE-0107 / BE-0223):
        # the trait narrows the label to the tappable control, so a scenario authored once switches
        # tabs on every backend. This pins that resolution path as a contract invariant, not merely
        # an emergent property of the showcase lane. The seed's identifier equals its label so the
        # on-device harness — which renders each seeded id as a labelled button — realizes it too.
        driver = harness.with_screen(
            [element(identifier="Log", label="Log", traits=[base.Trait.BUTTON])]
        )
        driver.tap({"label": "Log", "traits": [base.Trait.BUTTON]})

    def test_query_reports_the_seeded_screen(self, harness: ConformanceHarness) -> None:
        driver = harness.with_screen([element(identifier="a"), element(identifier="b")])
        identifiers = {el["identifier"] for el in driver.query()}
        assert {"a", "b"} <= identifiers

    def test_a_masked_input_reports_the_secure_trait(self, harness: ConformanceHarness) -> None:
        # Redaction masks such a field's value with no configuration (BE-0331), so the default is
        # portable only if every backend derives the trait from its own platform source. Asserting it
        # on `query()` output is what makes "the platform marked this field secret" a contract rather
        # than an iOS-only accident — the plain field beside it must *not* carry the trait, or the
        # default would mask ordinary text everywhere.
        driver = harness.with_screen([])
        elements = driver.query()
        secure = base.resolve_unique(elements, {"id": SECURE_FIELD_ID})
        assert base.Trait.SECURE_TEXT_FIELD in secure["traits"]
        plain = base.resolve_unique(elements, {"id": FIELD_ID})
        assert base.Trait.SECURE_TEXT_FIELD not in plain["traits"]

    def test_native_z_is_absent_or_a_real_measurement(self, harness: ConformanceHarness) -> None:
        # `nativeZ` (BE-0355) is diagnostic only and app-measured: every element carries the field,
        # and a backend reports a number only where the app under test measured one for that element.
        # Everything else is `None` — an honest absence over a value derived from the tree's own
        # document order, which is the wrong-but-authoritative reading this field exists to avoid.
        # Both halves are asserted here because a backend can be on either side of the opt-in: the
        # fake and any app that never links the app-side hook report the absence, while an
        # instrumented app reports positions this pins to real, finite numbers.
        elements = harness.with_screen([element(identifier="a"), element(identifier="b")]).query()
        assert all("nativeZ" in el for el in elements)
        measured = [el["nativeZ"] for el in elements if el["nativeZ"] is not None]
        assert all(isinstance(z, float) and math.isfinite(z) for z in measured)

    def test_baseline_capabilities_are_declared(self, harness: ConformanceHarness) -> None:
        # Every backend must read the screen: the preflight baseline (BE-0082) is QUERY + ELEMENTS.
        driver = harness.with_screen([element(identifier="a")])
        caps = driver.capabilities()
        assert base.Capability.QUERY in caps
        assert base.Capability.ELEMENTS in caps

    def test_multi_touch_capability_matches_behavior(self, harness: ConformanceHarness) -> None:
        # capabilities() is a promise: a MULTI_TOUCH backend performs pinch/rotate, a single-touch
        # one refuses loudly (UnsupportedAction) instead of silently no-op'ing.
        driver = harness.with_screen([element(identifier="g")])
        supports_multi_touch = base.Capability.MULTI_TOUCH in driver.capabilities()
        gestures: tuple[Callable[[], None], ...] = (
            lambda: driver.pinch({"id": "g"}, 2.0),
            lambda: driver.rotate({"id": "g"}, 1.0),
        )
        for gesture in gestures:
            if supports_multi_touch:
                gesture()  # must not raise UnsupportedAction
            else:
                with pytest.raises(base.UnsupportedAction):
                    gesture()

    def test_select_option_capability_matches_behavior(self, harness: ConformanceHarness) -> None:
        # capabilities() is a promise: a SELECT_OPTION backend must not raise UnsupportedAction for
        # select_option (though it may raise SelectorError / other errors — e.g. Playwright's harness
        # renders <div> not <select>, so ElementNotFound is expected and acceptable); a non-supporting
        # backend must raise UnsupportedAction rather than silently no-op'ing (same shape as MULTI_TOUCH).
        driver = harness.with_screen([element(identifier="sel")])
        supports = base.Capability.SELECT_OPTION in driver.capabilities()
        if supports:
            try:
                driver.select_option({"id": "sel"}, "opt")
            except base.UnsupportedAction:
                pytest.fail(
                    "SELECT_OPTION capability declared but select_option raised UnsupportedAction"
                )
            except Exception:
                pass  # SelectorError / ElementNotFound / etc. are acceptable for a non-<select> element
        else:
            with pytest.raises(base.UnsupportedAction):
                driver.select_option({"id": "sel"}, "opt")

    def test_choose_files_capability_matches_behavior(self, harness: ConformanceHarness) -> None:
        # capabilities() is a promise (BE-0535): a CHOOSE_FILES backend must not raise
        # UnsupportedAction (the harness renders no file input, so ElementNotFound or another
        # selector error is acceptable); one without it refuses rather than silently no-op'ing.
        files = [base.UploadFile("a.txt", "text/plain", b"x")]
        driver = harness.with_screen([element(identifier="up")])
        if base.Capability.CHOOSE_FILES in driver.capabilities():
            try:
                driver.choose_files({"id": "up"}, files)
            except base.UnsupportedAction:
                pytest.fail(
                    "CHOOSE_FILES capability declared but choose_files raised UnsupportedAction"
                )
            except Exception:
                pass  # no file input in the harness page: any other failure is acceptable
        else:
            with pytest.raises(base.UnsupportedAction):
                driver.choose_files({"id": "up"}, files)

    def test_url_navigation_capability_matches_behavior(self, harness: ConformanceHarness) -> None:
        # capabilities() is a promise (BE-0464): a URL_NAVIGATION backend loads the URL; one without
        # it refuses with UnsupportedAction rather than silently staying put. `about:blank` is
        # absolute, so it needs no base URL, and the web harness's driver base URL is `about:blank`
        # anyway.
        driver = harness.with_screen([element(identifier="a")])
        if base.Capability.URL_NAVIGATION in driver.capabilities():
            driver.goto("about:blank")
        else:
            with pytest.raises(base.UnsupportedAction):
                driver.goto("about:blank")

    def test_viewport_resize_capability_matches_behavior(self, harness: ConformanceHarness) -> None:
        # capabilities() is a promise (BE-0528): a VIEWPORT_RESIZE backend resizes and returns once
        # the page reports the new size; one without it refuses with UnsupportedAction.
        driver = harness.with_screen([element(identifier="a")])
        if base.Capability.VIEWPORT_RESIZE in driver.capabilities():
            driver.set_viewport(400, 300, 5)
            assert cast(base.ViewportProvider, driver).viewport() == (400.0, 300.0)
        else:
            with pytest.raises(base.UnsupportedAction):
                driver.set_viewport(400, 300, 5)

    def test_element_attribute_capability_matches_behavior(
        self, harness: ConformanceHarness
    ) -> None:
        # capabilities() is a promise (BE-0466): an ELEMENT_ATTRIBUTE backend reads through the same
        # `resolve_unique` a tap uses — a value or None for the resolved element, ElementNotFound
        # for no match — and one without it refuses with UnsupportedAction rather than reading None.
        driver = harness.with_screen([element(identifier="a")])
        if base.Capability.ELEMENT_ATTRIBUTE in driver.capabilities():
            assert _one(driver, {"id": "a"}, "data-bajutsu-unset") is None
            with pytest.raises(base.ElementNotFound):
                _one(driver, {"id": "missing"}, "data-bajutsu-unset")
        else:
            with pytest.raises(base.UnsupportedAction):
                _one(driver, {"id": "a"}, "data-bajutsu-unset")

    def test_picker_wheel_capability_matches_behavior(self, harness: ConformanceHarness) -> None:
        # capabilities() is a promise (BE-0356): a PICKER_WHEEL backend must not raise
        # UnsupportedAction for set_picker_value; one without it must raise rather than silently
        # no-op'ing (the same shape as MULTI_TOUCH / SELECT_OPTION). A supporting backend may still
        # fail some other way — the seeded element is an ordinary one, not a real wheel, and no
        # harness can seed a wheel's rows — so any non-UnsupportedAction error is acceptable, exactly
        # the tolerance `test_select_option_capability_matches_behavior` already grants a non-<select>.
        driver = harness.with_screen(
            [element(identifier="wheel", traits=[base.Trait.PICKER_WHEEL])]
        )
        supports = base.Capability.PICKER_WHEEL in driver.capabilities()
        if supports:
            try:
                driver.set_picker_value({"id": "wheel"}, "opt")
            except base.UnsupportedAction:
                pytest.fail(
                    "PICKER_WHEEL capability declared but set_picker_value raised UnsupportedAction"
                )
            except Exception:
                pass  # not a real wheel / no seeded rows: any other failure is acceptable here
        else:
            with pytest.raises(base.UnsupportedAction):
                driver.set_picker_value({"id": "wheel"}, "opt")

    def test_app_context_capability_matches_behavior(self, harness: ConformanceHarness) -> None:
        # capabilities() is a promise: an APP_CONTEXT backend must not raise
        # UnsupportedAction for enter_app; one without it must raise rather than silently
        # no-op'ing (the same shape as MULTI_TOUCH). Uses a bundle id every iOS Simulator carries
        # (Safari) rather than a fabricated one: activating a bundle id that is not installed at
        # all, while a real app is already foreground, left the real XCUITest runner permanently
        # unresponsive on real hardware (reproduced twice; `POST /app/enter` never returned) rather
        # than reporting `not-foreground` — the handoff never completes because the requested
        # target never comes up to confirm it, and the runner's per-call bounded poll only starts
        # after `.activate()` itself returns. That is a real, standing limitation of `enter_app`
        # with a bad bundle id, not something this contract should risk reproducing in CI; a
        # scenario mistake's failure semantics are covered instead by a fast-suite test against
        # `XcuitestDriver`'s fake transport (`test_enter_app_raises_element_not_found_when_never_foreground`).
        # A harness names its own platform's always-installed app as `other_app` (Settings, on both
        # the Android and the iOS on-device harness); the rest fall back to Safari.
        other_app = getattr(harness, "other_app", "com.apple.mobilesafari")
        driver = harness.with_screen([])
        supports = base.Capability.APP_CONTEXT in driver.capabilities()
        if supports:
            driver.enter_app(other_app)
            driver.leave_app()
        else:
            with pytest.raises(base.UnsupportedAction):
                driver.enter_app(other_app)
            with pytest.raises(base.UnsupportedAction):
                driver.leave_app()

    def test_select_photos_capability_matches_behavior(self, harness: ConformanceHarness) -> None:
        # capabilities() is a promise (BE-0433): a SELECT_PHOTOS backend must not raise
        # UnsupportedAction for select_photos; one without it must raise rather than silently
        # no-op'ing (the same shape as PICKER_WHEEL / SELECT_OPTION). A supporting backend may still
        # fail some other way — the seeded element is an ordinary one, not a real PHPicker grid cell,
        # and no harness can seed a picker's confirm control — so any non-UnsupportedAction error is
        # acceptable, the same tolerance the picker-wheel test above grants a non-wheel element.
        driver = harness.with_screen([element(identifier="PXGGridLayout-Info")])
        supports = base.Capability.SELECT_PHOTOS in driver.capabilities()
        if supports:
            try:
                driver.select_photos([0], timeout=10)
            except base.UnsupportedAction:
                pytest.fail(
                    "SELECT_PHOTOS capability declared but select_photos raised UnsupportedAction"
                )
            except Exception:
                pass  # not a real picker grid: any other failure is acceptable here
        else:
            with pytest.raises(base.UnsupportedAction):
                driver.select_photos([0], timeout=10)

    def test_text_selection_capability_matches_behavior(self, harness: ConformanceHarness) -> None:
        # capabilities() is a promise (BE-0280): a TEXT_SELECTION backend actuates select-all + copy +
        # paste without UnsupportedAction; one without it (a coordinate-only backend) refuses all three loudly rather
        # than silently no-op'ing — the same shape as MULTI_TOUCH. `delete_text` / `type_text` are
        # never gated (every backend backs them), so they must succeed on either side of the branch.
        driver = harness.with_screen([])  # the field is always present; no seeded buttons needed
        driver.tap({"id": FIELD_ID})  # focus the field, as the orchestrator does before editing
        # A fresh token per run, so a clipboard still holding an earlier run's copy cannot pass for
        # this one. Digits only: a soft keyboard's autocapitalization or autocorrect can rewrite
        # letters (iOS capitalizes the first one in an empty field), but leaves a run of digits alone.
        token = f"{uuid.uuid4().int % 10**10:010d}"
        driver.type_text(f"{token}x")
        driver.delete_text(1)  # actuates everywhere, capability-independent; leaves `token` typed
        if base.Capability.TEXT_SELECTION in driver.capabilities():
            driver.select_all({"id": FIELD_ID})  # must not raise
            driver.copy_selection({"id": FIELD_ID})  # must not raise
            # Not raising is not the effect (#2390): a copy that silently does nothing passed here
            # on every lane. Select-all takes the whole field, including text an earlier test left
            # in it, so the clipboard must contain the token rather than equal it.
            if hasattr(harness, "clipboard_text"):
                assert _clipboard_shows(harness.clipboard_text, token), (
                    f"the clipboard never came to contain {token!r}"
                )
            # Paste is the same promise's third chord. Delete the still-active selection first, so
            # a paste that inserts nothing leaves the field without the token instead of passing on
            # the text that was already there. Whether the value is observable is the harness's own
            # claim: inferring it from a read here cannot tell "this backend surfaces no value"
            # apart from "the paste inserted nothing".
            surfaces_value = _surfaces_field_value(harness)
            # `select_all` re-focuses the field itself. The clipboard wait above can run for
            # seconds, and on a loaded CI Simulator the field lost keyboard focus in that time: the
            # backspace below then raised (`deleteText failed (stale)`).
            driver.select_all({"id": FIELD_ID})
            driver.delete_text(1)
            driver.paste({"id": FIELD_ID})  # must not raise
            if surfaces_value:
                assert _field_shows(driver, token), (
                    f"paste left the field at {field_value(driver)!r}"
                )
        else:
            with pytest.raises(base.UnsupportedAction):
                driver.select_all({"id": FIELD_ID})
            with pytest.raises(base.UnsupportedAction):
                driver.copy_selection({"id": FIELD_ID})
            with pytest.raises(base.UnsupportedAction):
                driver.paste({"id": FIELD_ID})

    def test_delete_text_reduces_the_field_length(self, harness: ConformanceHarness) -> None:
        # The round-trip observable effect (BE-0280): typing grows the field, deleting shrinks it.
        # Measured as deltas, not absolutes, so a value left by an earlier test doesn't matter. A
        # backend that declares `surfaces_field_value = False` can't observe the effect, so it skips;
        # one that claims the value (the default) fails when typing shows no effect.
        driver = harness.with_screen([])
        driver.tap({"id": FIELD_ID})
        before = len(field_value(driver))
        driver.type_text("wxyz")
        # Wait for the whole text: a read that caught only part of it would set a bar the deletion
        # cannot get under.
        grew = _field_becomes(driver, lambda value: len(value) >= before + len("wxyz"))
        typed = len(field_value(driver))
        if typed <= before and not _surfaces_field_value(harness):
            pytest.skip("backend does not surface the field value; delete effect not observable")
        assert grew, f"the typing never published in full: the field is at {field_value(driver)!r}"
        driver.delete_text(2)
        assert _field_becomes(driver, lambda value: len(value) < typed), (
            f"the deletion left the field at {field_value(driver)!r}, not shorter than {typed}"
        )

    def test_tap_point_focuses_the_field_like_a_semantic_tap(
        self, harness: ConformanceHarness
    ) -> None:
        # tap_point is a raw coordinate tap (the alert-dismissal path, BE-0269); no lane actuated it
        # under the contract before (BE-0280). Aimed at the field's center, it must focus the field —
        # the same observable effect as a semantic tap on it: typing afterward lands in the field.
        driver = harness.with_screen([element(identifier="elsewhere")])
        # First confirm the field surfaces typed text through the known-good semantic tap, so a
        # backend that declares `surfaces_field_value = False` is skipped here rather than at the
        # coordinate-tap assertion — otherwise a genuinely broken tap_point (field left unfocused,
        # length unchanged from an empty start) would look identical to "value not observable" and
        # be masked. A backend that claims the value fails here instead.
        driver.tap({"id": FIELD_ID})
        # A change from the pre-typing value, not `> 0` or growth: the field keeps text earlier cases
        # left in it, so an absolute bar would pass before the character publishes, and a selection
        # one of them left active makes the typed character replace text, which shrinks the field.
        before = field_value(driver)
        driver.type_text("a")
        grew = _field_becomes(driver, lambda value: value != before)
        baseline = len(field_value(driver))
        if not grew and not _surfaces_field_value(harness):
            pytest.skip("backend does not surface the field value; focus effect not observable")
        assert grew, "the harness claims to surface the field value, but typing showed none"
        # Blur by tapping elsewhere, then re-focus by a raw coordinate tap at the field's center: the
        # coordinate tap must land on the field, so the following character grows it. A tap_point that
        # missed would leave the field unfocused and the length unchanged — a failure, not a skip.
        driver.tap({"id": "elsewhere"})
        driver.tap_point(_field_center(driver))
        driver.type_text("z")
        assert len(field_value(driver)) > baseline

    def test_wait_for_is_single_shot(self, harness: ConformanceHarness) -> None:
        # wait_for reflects the current screen only; the deadline loop lives in wait_until.
        present = harness.with_screen([element(identifier="s")])
        assert present.wait_for({"id": "s"}) is True
        absent = harness.with_screen([])
        assert absent.wait_for({"id": "s"}) is False

    def test_wait_until_is_condition_backed(self, harness: ConformanceHarness) -> None:
        # The shared loop resolves on the condition, not a fixed sleep: poll=0 returns at once.
        present = harness.with_screen([element(identifier="s")])
        assert base.wait_until(present, {"id": "s"}, timeout=0, poll=0) is True
        absent = harness.with_screen([])
        assert base.wait_until(absent, {"id": "s"}, timeout=0, poll=0) is False

    def test_scroll_reveals_an_offscreen_target(self, harness: ConformanceHarness) -> None:
        # The core cross-backend contract (BE-0326): a target below the fold starts off-screen (absent
        # from a lazy tree, or present with an out-of-viewport center), and `scroll` reveals it —
        # `scroll()` is non-inertial and `query()` reports the target on-screen, on every backend.
        driver = harness.scrollable_screen()
        target: base.Selector = {"id": SCROLL_LAST_ROW}
        viewport = _viewport(driver, driver.query())
        initial = _resolve_target(driver.query(), _Locator(driver, target))
        assert initial is None or not _center_in_viewport(initial["frame"], viewport)
        scroll_to_target(driver, target, "down", None, SCROLL_MAX)
        revealed = base.resolve_unique(driver.query(), target)
        assert _center_in_viewport(revealed["frame"], _viewport(driver, driver.query()))

    def test_scroll_reveals_a_target_taller_than_the_viewport(
        self, harness: ConformanceHarness
    ) -> None:
        # A target taller than the viewport still resolves once its *center* is on-screen — the reason
        # the stop condition checks the center, not whole-frame containment (BE-0326). This needs an
        # exact viewport (a tall frame's edges straddle the screen), which every backend now reports.
        driver = harness.scrollable_screen()
        target: base.Selector = {"id": SCROLL_TALL_ID}
        scroll_to_target(driver, target, "down", None, SCROLL_MAX)
        revealed = base.resolve_unique(driver.query(), target)
        assert _center_in_viewport(revealed["frame"], _viewport(driver, driver.query()))

    def test_scroll_fails_when_the_target_is_absent(self, harness: ConformanceHarness) -> None:
        # A target no row carries fails deterministically — the region bottoms out (a scroll stops
        # changing it) or the bound is spent — rather than scrolling forever (BE-0326).
        driver = harness.scrollable_screen()
        with pytest.raises(base.ElementNotFound):
            scroll_to_target(driver, {"id": "conformance.scroll.absent"}, "down", None, SCROLL_MAX)

    def test_one_scroll_step_leaves_an_unclipped_element_shared(
        self, harness: ConformanceHarness
    ) -> None:
        # Every backend's `scroll` is documented as non-inertial, and until BE-0329 nothing checked
        # it. This is that property stated in the only terms a tree can show it: one step leaves
        # consecutive viewports overlapping, so an element neither read's bounds clip survives it.
        # A gesture that flings shares nothing here — and would otherwise carry a target between two
        # of the loop's queries unseen, which is a run-time skip no unit test over `FakeDriver` can
        # catch, since the fake pans exactly as far as it is asked to.
        driver = harness.scrollable_screen()
        elements = driver.query()
        viewport = _viewport(driver, elements)
        axis = _AXIS["down"]
        before = _region_view(elements, None, viewport, axis)
        # One step, not `scroll_to_target`: the loop's own recovery would shrink the fraction and
        # look back on exactly the step this case exists to reject, hiding the fling it is testing
        # for. The read after it goes through the loop's own catch-up (condition-backed, bounded by
        # what the backend declares it may lag), so a late tree fails no backend here.
        frm, dest = _step_endpoints(elements, "down", None, viewport, _STEP_FRACTION)
        driver.scroll(frm, dest)
        after = _region_view(
            _region_after_step(driver, before, None, viewport, axis), None, viewport, axis
        )
        assert before.in_view.keys() & after.in_view.keys()

    def test_one_scroll_step_travels_the_distance_it_was_asked_for(
        self, harness: ConformanceHarness
    ) -> None:
        # The property the overlap check above assumed and nothing measured (BE-0400): a step's
        # realized travel is the travel its endpoints asked for. Until this landed, the iOS gesture
        # traversed every drag at one fixed velocity and lifted with the momentum that velocity
        # implies, so the content flung on past the endpoints — a step asking for 0.05 of the
        # viewport moved 6.15 times that far, and none moved less than about 0.31 of a screen
        # however little it asked for.
        #
        # Measured at three sizes, not one, because the defect was additive: a single large step read
        # only 1.25 times too far, while the floor that number hides is what made `scroll`'s
        # author-chosen `amount` and BE-0329's halving recovery unable to reach the small steps they
        # name. `_MIN_STEP_FRACTION` bounds the loop's own halving but not `amount`, which reaches
        # below it, so the smallest measured size is below the floor too — a backend honoring the
        # three honors what the loop and an author can ask for between them.
        #
        # A backend that changes speed with the drag's length is measured beside that edge too, where
        # a wrong band would fling first (`_realized_travel_steps`).
        #
        # Every size is measured before any is judged, and a failure reports them all. The error
        # this rejects has a shape — additive or proportional, over or under — and one row cannot
        # show it, so a reader diagnosing a red run on a device they do not have would otherwise
        # need a fresh run per step size to see the pattern.
        measured = [
            (fraction, *_measure_one_step(harness, fraction))
            for fraction in _realized_travel_steps(harness)
        ]
        # Every measurement reseeds the same screen, so they all report the same viewport.
        slack = _TRAVEL_SLACK_VIEWPORT_FRACTION * measured[0][3]
        # Two allowances, because two different errors are tolerated and neither is a fraction of the
        # other. `_TRAVEL_SLACK_VIEWPORT_FRACTION` covers a fixed per-gesture loss — a pan
        # recognizer's slop, the distance a finger travels before the content starts following it. It
        # is a fraction of the viewport rather than an absolute distance for the reason `amount`
        # itself is: the driver's units differ per backend (points on iOS, raw pixels on Android),
        # so one absolute number would be generous on one and impossibly tight on another.
        # `_TRAVEL_TOLERANCE` covers error that does scale: sub-pixel rounding, or a scale factor
        # between the driver's units and the backend's own. Together they stay well inside the
        # overshoot this check exists to reject, which ran to +133 points on a 524-point request and
        # +170 on a 109-point one.
        report = "\n".join(
            f"  {fraction:.3f}: asked {requested:.1f}, travelled {realized:.1f}, "
            f"off by {realized - requested:+.1f} (allowed ±{_TRAVEL_TOLERANCE * requested + slack:.1f})"
            for fraction, requested, realized, _ in measured
        )
        assert all(
            abs(realized - requested) <= _TRAVEL_TOLERANCE * requested + slack
            for _, requested, realized, _ in measured
        ), f"a scroll step did not travel what it asked for, at these step sizes:\n{report}"

    def test_a_read_postdates_a_content_moving_gesture(self, harness: ConformanceHarness) -> None:
        # The marked-read contract (BE-0332), observed: a read taken after a gesture that moves the
        # content whole reflects the moved screen, never the tree from before the gesture. On Android
        # the resident reader stamps each read with the device-clock time of the newest accessibility
        # event, and the driver marks the device clock before the gesture, so a settle trusts a read
        # only once its mark postdates the actuation — the ordering that keeps a late tree (the same
        # one `scroll` mistakes for the end of content) from settling a poll on a pre-gesture screen.
        # Asserted as the observable ordering — the read after the scroll differs from the read before
        # it — rather than the driver's internal early-release flag, which is a best-effort signal set
        # only when the mark path fires and is legitimately false when the barrier closes on its
        # budget (a bottomed-out final scroll publishes no event to postdate). A synchronous backend
        # reads the moved screen at once, so the ordering holds there too.
        driver = harness.scrollable_screen()
        before = _rows_in_viewport(driver)
        # A scroll to a row below the fold moves frames wholesale from the top — the exact case a late
        # tree describes from before the gesture — and drives the driver's catch-up barrier.
        scroll_to_target(driver, {"id": SCROLL_LAST_ROW}, "down", None, SCROLL_MAX)
        after = _rows_in_viewport(driver)
        assert after != before

    def test_a_tap_lands_on_the_element_the_selector_named(
        self, harness: ConformanceHarness
    ) -> None:
        # BE-0339 Unit 6: the contract the fast gate cannot otherwise reach — after a gesture, the
        # element that reacted is the element the selector named, never a coordinate neighbor a stale
        # resolve happened to land on (the Motivation section's failure mode: a swipe anchored on a
        # pre-gesture frame, or a tap injected a round trip after the coordinate was computed). Two
        # independently-mirrored targets make a wrong-neighbor tap observable in either direction.
        driver = harness.with_screen([])
        a_before = int(_mirror_value(driver, TAP_MIRROR_A_VALUE_ID))
        b_before = int(_mirror_value(driver, TAP_MIRROR_B_VALUE_ID))
        driver.tap({"id": TAP_MIRROR_A_ID})
        # A bounded condition wait, not one read (no fixed sleep): the accessibility update follows
        # the gesture, and a bare `query()` waits out no barrier — on the dump path it carries no
        # device mark either — so a lone read here can still describe the pre-tap tree and fail a
        # correct tap, exactly the publish lag this item exists to close. Waiting on the exact
        # successor count also rejects a gesture that double-fired.
        assert base.wait_until(
            driver,
            {"id": TAP_MIRROR_A_VALUE_ID, "value": str(a_before + 1)},
            timeout=5.0,
            poll=0.1,
        )
        assert int(_mirror_value(driver, TAP_MIRROR_B_VALUE_ID)) == b_before
        driver.tap({"id": TAP_MIRROR_B_ID})
        assert base.wait_until(
            driver,
            {"id": TAP_MIRROR_B_VALUE_ID, "value": str(b_before + 1)},
            timeout=5.0,
            poll=0.1,
        )
        assert int(_mirror_value(driver, TAP_MIRROR_A_VALUE_ID)) == a_before + 1

    def test_is_tappable_reflects_real_on_screen_occlusion(
        self, harness: ConformanceHarness
    ) -> None:
        # is_tappable is false for a target genuinely covered by another element at its own point,
        # and true for an unobstructed one on the same screen — realized the idiomatic way per
        # backend (native isHittable, a real elementFromPoint hit-test, or the document-order proxy),
        # not merely asserted against the shared base's own geometry helper.
        if not hasattr(harness, "obstruction_screen"):
            pytest.skip("harness does not yet realize a genuine on-screen occlusion")
        driver = harness.obstruction_screen()
        assert driver.is_tappable({"id": OBSTRUCTION_TARGET_ID}) is False
        assert driver.is_tappable({"id": OBSTRUCTION_CLEAR_ID}) is True

    def test_tap_raises_element_not_tappable_when_covered(
        self, harness: ConformanceHarness
    ) -> None:
        if not hasattr(harness, "obstruction_screen"):
            pytest.skip("harness does not yet realize a genuine on-screen occlusion")
        driver = harness.obstruction_screen()
        with pytest.raises(base.ElementNotTappable):
            driver.tap({"id": OBSTRUCTION_TARGET_ID})
        driver.tap({"id": OBSTRUCTION_CLEAR_ID})  # unobstructed — must not raise


def _one(driver: base.Driver, sel: base.Selector, name: str) -> str | None:
    # One pair through the batch read; a selector failure comes back as a value, so re-raise it.
    (result,) = driver.read_attributes([(sel, name)])
    if isinstance(result, base.SelectorError):
        raise result
    return result
