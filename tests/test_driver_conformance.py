"""Run the driver conformance contract (BE-0114) against the backends the fast gate can drive.

`FakeDriver` needs no Simulator or browser, so its conformance runs here on every PR on Linux.
The Playwright (web CI) and XCUITest (on-device E2E) backends reuse the same contract from
`driver_conformance` under their heavier paths.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from driver_conformance import (
    _BAND_REPEATS,
    FIELD_ID,
    OBSTRUCTION_CLEAR_ID,
    OBSTRUCTION_COVER_ID,
    OBSTRUCTION_TARGET_ID,
    SCROLL_ROW_COUNT,
    SCROLL_ROW_PREFIX,
    SCROLL_TALL_ID,
    SECURE_FIELD_ID,
    TAP_MIRROR_A_ID,
    TAP_MIRROR_A_VALUE_ID,
    TAP_MIRROR_B_ID,
    TAP_MIRROR_B_VALUE_ID,
    ConformanceHarness,
    DriverConformanceContract,
    _clipboard_shows,
    _measure_one_step,
    _realized_travel_steps,
    element,
)

from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver, React

# The scroll conformance screen's geometry on the fake (BE-0326): a 300x800 viewport over content
# taller than it. Rows of `_ROW_H` stack from the top, so the lower rows start below the fold; the
# tall row exceeds the viewport, so only its center — not its whole frame — can land on-screen.
_SCROLL_VIEWPORT: base.Point = (300.0, 800.0)
_ROW_W, _ROW_H = 280.0, 90.0
_TALL_H = 1400.0

# The conformance field's frame on the fake screen: a known, off-origin box so a coordinate tap at
# its center is unambiguous and never coincides with the default (0,0)-origin seeded elements.
_FIELD_FRAME: base.Frame = (0.0, 200.0, 100.0, 40.0)

# The masked field's frame (BE-0331): clear of both the seeded elements and the plain field above,
# so neither the coordinate tap nor the obstruction case ever resolves to it by accident.
_SECURE_FIELD_FRAME: base.Frame = (0.0, 300.0, 100.0, 40.0)


def test_the_picker_wheel_trait_is_the_token_every_wheel_backend_maps_to() -> None:
    # BE-0480: iOS reports a wheel as XCUITest's `pickerWheel` and Android maps `NumberPicker` onto
    # the same token, so one selector addresses a wheel on both. Renaming it on one side would split
    # every shared wheel scenario, so the literal is pinned rather than only referenced.
    assert base.Trait.PICKER_WHEEL == "pickerWheel"
    assert base.Trait.PICKER_WHEEL == base.Capability.PICKER_WHEEL


def _secure_field() -> base.Element:
    return element(
        identifier=SECURE_FIELD_ID,
        value="",
        traits=[base.Trait.SECURE_TEXT_FIELD],
        frame=_SECURE_FIELD_FRAME,
    )


def _mirror(identifier: str, frame: base.Frame) -> base.Element:
    return element(identifier=identifier, value="0", frame=frame)


def _conformance_react(
    field: base.Element,
    mirrors: dict[str, base.Element] | None = None,
    clipboard: dict[str, str] | None = None,
) -> React:
    """Model the conformance field and tap mirrors, so the gate observes real state, not just a log.

    The on-device and web backends surface a live editable field; `FakeDriver` records actions but
    holds no field state, so the round-trip / focus invariants (BE-0280) would be unobservable on
    the fast gate. This `react` gives the fake just enough field behavior — focus follows the last
    tap, typing appends to the focused field, deleting trims its end — to exercise them for real.

    `mirrors` (BE-0339 Unit 6) does the same for the two tap-mirror pairs: maps the *tap target's*
    id to the *separate* element whose `value` mirrors its tap count, incremented only when that
    target is the one tapped — the fake's twin of `LogScreen.kt`'s `log.longpress` /
    `log.longpress.value` split, so "the element that reacted is the element named" is observable
    on the fast gate too.

    `clipboard` (#2390) holds the device clipboard under `"text"`: select-all on the focused field
    selects its whole value, copy puts that selection there, and paste inserts it back into the
    field, so the copy's and paste's effects are checked on the fast gate the way a real backend's
    clipboard and `value` reads check them on-device.
    """
    focused = {"on": False}
    mirrors = mirrors or {}
    clipboard = clipboard if clipboard is not None else {}
    selection: dict[str, str | None] = {"text": None}

    def react(_driver: FakeDriver, kind: str, arg: object) -> None:
        # Select-all is the only selection the fake models, so a live one always spans the field.
        whole_field_selected = selection["text"] is not None
        if kind in ("tap", "tap_point", "type", "delete_text", "paste"):
            selection["text"] = None  # any other edit or focus change drops the selection
        if kind == "tap":
            focused["on"] = isinstance(arg, dict) and arg.get("id") == FIELD_ID
            # `id` may be the both-forms list a real selector carries (BE-0221), not just a plain
            # string — `dict.get` on an unhashable list would raise, so this only looks a mirror up
            # for the plain-string shape and simply misses (no mirror, no crash) for the list one.
            tapped_id = arg.get("id") if isinstance(arg, dict) else None
            if isinstance(tapped_id, str) and (mirror := mirrors.get(tapped_id)) is not None:
                mirror["value"] = str(int(mirror["value"] or "0") + 1)
        elif kind == "tap_point" and isinstance(arg, tuple):
            x, y, w, h = field["frame"]
            px, py = arg
            focused["on"] = x <= px <= x + w and y <= py <= y + h
        elif kind == "type" and focused["on"] and isinstance(arg, str):
            field["value"] = (field["value"] or "") + arg
        elif kind == "delete_text" and focused["on"] and isinstance(arg, int):
            # A backspace with a live selection removes the selection, as on a real field.
            field["value"] = "" if whole_field_selected else (field["value"] or "")[: -arg or None]
        elif kind == "paste" and focused["on"]:
            pasted = clipboard.get("text", "")
            field["value"] = pasted if whole_field_selected else (field["value"] or "") + pasted
        elif kind == "select_all" and focused["on"]:
            selection["text"] = field["value"] or ""
        elif kind == "copy_selection" and selection["text"] is not None:
            clipboard["text"] = selection["text"]

    return react


class FakeConformanceHarness:
    """Realizes a conformance screen as a `FakeDriver` seeded with those elements.

    Every `with_screen` screen also carries the always-present conformance field (BE-0280) and the
    two tap-mirror targets (BE-0339 Unit 6), wired to a `react` that models their state, so the
    text-editing, `tap_point`, and tap-identity invariants are all observable on the fast gate exactly
    as they are against a real field or a real device on-device. `obstruction_screen` below carries
    only the field: no conformance case taps a mirror against it today.
    """

    backend = "fake"

    def __init__(self) -> None:
        # One clipboard per harness, shared across its screens like a device's system clipboard.
        self._clipboard: dict[str, str] = {}

    def with_screen(self, elements: list[base.Element]) -> base.Driver:
        field = element(identifier=FIELD_ID, value="", frame=_FIELD_FRAME)
        tap_a = element(identifier=TAP_MIRROR_A_ID, frame=(0.0, 400.0, 100.0, 40.0))
        value_a = _mirror(TAP_MIRROR_A_VALUE_ID, (0.0, 440.0, 100.0, 20.0))
        tap_b = element(identifier=TAP_MIRROR_B_ID, frame=(0.0, 470.0, 100.0, 40.0))
        value_b = _mirror(TAP_MIRROR_B_VALUE_ID, (0.0, 510.0, 100.0, 20.0))
        return FakeDriver(
            screen=[*elements, field, _secure_field(), tap_a, value_a, tap_b, value_b],
            react=_conformance_react(
                field,
                {TAP_MIRROR_A_ID: value_a, TAP_MIRROR_B_ID: value_b},
                self._clipboard,
            ),
        )

    def clipboard_text(self) -> str:
        return self._clipboard.get("text", "")

    def scrollable_screen(self) -> base.Driver:
        # A FakeDriver in scrollable mode (BE-0326): rows and a taller-than-viewport row in content
        # coordinates, over a fixed viewport. `scroll` pans a clamped offset and `query()` reports
        # frames translated by it, so the lower rows and the tall row start with off-screen centers.
        rows = [
            element(identifier=f"{SCROLL_ROW_PREFIX}{i}", frame=(0.0, i * _ROW_H, _ROW_W, _ROW_H))
            for i in range(SCROLL_ROW_COUNT)
        ]
        tall = element(
            identifier=SCROLL_TALL_ID, frame=(0.0, SCROLL_ROW_COUNT * _ROW_H, _ROW_W, _TALL_H)
        )
        return FakeDriver(screen=[*rows, tall], viewport=_SCROLL_VIEWPORT)

    def obstruction_screen(self) -> base.Driver:
        # `cover` is listed after `target` (document order) and is wider than it (300 vs. 100), so it
        # is neither a subset nor a superset of `target`'s frame — read as a genuine covering
        # element, not a descendant or an ancestor (`topmost_at_point`'s own contract).
        field = element(identifier=FIELD_ID, value="", frame=_FIELD_FRAME)
        target = element(identifier=OBSTRUCTION_TARGET_ID, frame=(0.0, 0.0, 100.0, 20.0))
        cover = element(identifier=OBSTRUCTION_COVER_ID, frame=(0.0, 0.0, 300.0, 15.0))
        clear = element(identifier=OBSTRUCTION_CLEAR_ID, frame=(0.0, 500.0, 100.0, 20.0))
        return FakeDriver(
            screen=[target, cover, clear, field, _secure_field()],
            react=_conformance_react(field),
        )


class TestFakeDriverConformance(DriverConformanceContract):
    @pytest.fixture
    def harness(self) -> ConformanceHarness:
        return FakeConformanceHarness()


class _StaleBoundsDriver(FakeDriver):
    """Answers the first read after a scroll with the pre-scroll bounds, as a starved emulator did.

    That read drops the tall row, so the scroll loop's catch-up sees the tree change and stops at it,
    while every row the two reads share still sits where it was before the gesture (#2197).
    """

    def __init__(self, screen: list[base.Element], *, lag: float) -> None:
        super().__init__(screen=screen, viewport=_SCROLL_VIEWPORT)
        self._lag = lag
        self._stale: list[base.Element] | None = None

    def read_lag(self) -> float:
        return self._lag

    def scroll(self, frm: base.Point, to: base.Point) -> None:
        self._stale = [el for el in super().query() if el["identifier"] != SCROLL_TALL_ID]
        super().scroll(frm, to)

    def query(self) -> list[base.Element]:
        stale, self._stale = self._stale, None
        return stale if stale is not None else super().query()


class _StuckDriver(FakeDriver):
    """A backend whose scroll moves nothing, but which admits its reads may lag."""

    def read_lag(self) -> float:
        return 0.2

    def scroll(self, frm: base.Point, to: base.Point) -> None:
        pass


class _ScreenHarness(FakeConformanceHarness):
    """Hands the fake's scroll screen to a driver built by `make`, so a case controls how it reads."""

    def __init__(self, make: Callable[[list[base.Element]], base.Driver]) -> None:
        super().__init__()  # the inherited `with_screen` / `clipboard_text` need `_clipboard`
        self._make = make

    def scrollable_screen(self) -> base.Driver:
        return self._make(FakeConformanceHarness().scrollable_screen().query())


def test_step_travel_waits_past_a_read_with_pre_gesture_bounds() -> None:
    # The read the catch-up accepted described the moved tree's rows at their old positions; the
    # measurement must read on to the rows' own travel rather than report the step as 0.0 (#2197).
    requested, realized, _ = _measure_one_step(
        _ScreenHarness(lambda screen: _StaleBoundsDriver(screen, lag=1.0)), 0.25
    )
    assert realized == pytest.approx(requested)


def test_step_travel_still_reads_zero_for_a_step_that_moved_nothing() -> None:
    # The wait is bounded by the backend's declared lag, so it cannot turn a genuinely stuck scroll
    # into a pass: the measurement ends at 0.0 and the contract's tolerance rejects it.
    requested, realized, _ = _measure_one_step(
        _ScreenHarness(lambda screen: _StuckDriver(screen=screen, viewport=_SCROLL_VIEWPORT)), 0.25
    )
    assert requested > 0
    assert realized == 0.0


def test_the_clipboard_check_waits_for_a_copy_the_host_reads_late() -> None:
    # The Simulator syncs a copy to the host pasteboard asynchronously, so the first reads after
    # `copy_selection()` can still return the previous text; the check waits for the token instead
    # of failing on the first stale read.
    reads = iter(["old", "old", "123x"])
    assert _clipboard_shows(lambda: next(reads, "123x"), "123", timeout=5.0)


def test_the_clipboard_check_fails_when_the_copy_never_lands() -> None:
    assert not _clipboard_shows(lambda: "old", "123", timeout=0.3)


def test_a_band_edge_adds_repeated_steps_on_both_sides_of_it() -> None:
    # A backend whose speed changes at an edge is measured just under and just over it, and the
    # repeats fall on those two lengths and the full step (BE-0587).
    harness = FakeConformanceHarness()
    plain = _realized_travel_steps(harness)
    assert len(plain) == len(set(plain))

    extent = _SCROLL_VIEWPORT[1]
    edge = extent / 4
    harness.scroll_band_edge = edge  # type: ignore[attr-defined]
    steps = _realized_travel_steps(harness)

    repeated = sorted({f for f in steps if steps.count(f) > 1})
    assert len(repeated) == 3
    assert {steps.count(f) for f in repeated} == {_BAND_REPEATS}
    assert repeated[0] * extent < edge < repeated[1] * extent
    assert set(plain) <= set(steps)


class _TypesNothingDriver(FakeDriver):
    """A backend whose `type_text` silently types nothing — the regression the value probe must catch."""

    def type_text(self, text: str) -> None:
        pass


class _TypesNothingHarness(FakeConformanceHarness):
    def __init__(self, *, surfaces_field_value: bool | None) -> None:
        super().__init__()
        if surfaces_field_value is not None:
            self.surfaces_field_value = surfaces_field_value

    def with_screen(self, elements: list[base.Element]) -> base.Driver:
        fake = super().with_screen(elements)
        assert isinstance(fake, FakeDriver)
        return _TypesNothingDriver(screen=fake.query(), react=fake._react)


@pytest.mark.parametrize(
    "case",
    [
        "test_delete_text_reduces_the_field_length",
        "test_tap_point_focuses_the_field_like_a_semantic_tap",
    ],
)
@pytest.mark.parametrize("claim", [None, True])
def test_a_backend_that_claims_the_field_value_fails_when_typing_has_no_effect(
    case: str, claim: bool | None
) -> None:
    contract = DriverConformanceContract()
    with pytest.raises(AssertionError):
        getattr(contract, case)(_TypesNothingHarness(surfaces_field_value=claim))


@pytest.mark.parametrize(
    "case",
    [
        "test_delete_text_reduces_the_field_length",
        "test_tap_point_focuses_the_field_like_a_semantic_tap",
    ],
)
def test_a_backend_that_declares_no_field_value_skips_those_cases(case: str) -> None:
    contract = DriverConformanceContract()
    with pytest.raises(pytest.skip.Exception):
        getattr(contract, case)(_TypesNothingHarness(surfaces_field_value=False))


class _NoClipboardHarness(_TypesNothingHarness):
    """Hides `clipboard_text`, so the paste step is the one effect check left in the selection case."""

    def __getattribute__(self, name: str) -> object:
        if name == "clipboard_text":
            raise AttributeError(name)
        return super().__getattribute__(name)


def test_the_paste_check_follows_the_harness_claim_when_no_clipboard_is_readable() -> None:
    contract = DriverConformanceContract()
    case = contract.test_text_selection_capability_matches_behavior
    with pytest.raises(AssertionError):
        case(_NoClipboardHarness(surfaces_field_value=True))
    case(_NoClipboardHarness(surfaces_field_value=False))
