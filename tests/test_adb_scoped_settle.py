"""BE-0550: the adb pre-actuation settle ends on the target and what overlaps it.

A fake resident channel serves a tree whose off-target node moves on every read. Where the device-side
channel will re-resolve the target, the settle may then end after two reads; every other path keeps
the whole-screen comparison.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

import pytest
from _adb_fakes import SteppedClock

import bajutsu.common.drivers.adb.adb_driver as adb_driver_impl
import bajutsu.common.drivers.coordinate_tree as coordinate_tree_impl
from bajutsu.common.drivers import base
from bajutsu.common.drivers.adb import (
    ActOutcome,
    AdbActUnsupported,
    AdbDriver,
    HierarchyRead,
)

SEL: base.Selector = {"id": "t.target"}
_READ_COST_S = 0.4


def _node(ident: str, x: int, y: int, w: int, h: int) -> str:
    return (
        f'<node resource-id="{ident}" class="android.widget.Button" text="" content-desc="" '
        f'enabled="true" bounds="[{x},{y}][{x + w},{y + h}]" />'
    )


def _tree(
    *, ticker_y: int = 0, target_y: int = 100, overlay_y: int | None = None, extra: str = ""
) -> str:
    """A screen with a target, an off-target ticker (x 300+), and optional overlay / extra nodes."""
    overlay = _node("overlay", 0, overlay_y, 200, 50) if overlay_y is not None else ""
    return (
        '<hierarchy rotation="0"><node class="android.widget.FrameLayout" '
        'bounds="[0,0][1080,2400]">'
        f"{_node('t.target', 0, target_y, 200, 100)}{_node('ticker', 300, ticker_y, 100, 50)}"
        f"{overlay}{extra}</node></hierarchy>"
    )


class _Channel:
    """A resident channel whose n-th read is `make(n)`, each costing time on the driver's clock."""

    def __init__(
        self,
        make: Callable[[int], str],
        clock: SteppedClock,
        *,
        settled: bool | None = True,
        moved: tuple[base.Frame, ...] | None = None,
    ) -> None:
        self.make = make
        self.clock = clock
        self.settled = settled
        self.moved = moved  # where an unsettled read moved, as the device names it (BE-0573)
        self.count = 0

    def fetch(self, _since: float | None) -> HierarchyRead:
        self.count += 1
        self.clock.t += _READ_COST_S
        return HierarchyRead(
            self.make(self.count), 1000.0, settled=self.settled, unsettled_frames=self.moved
        )


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> SteppedClock:
    fake = SteppedClock()
    monkeypatch.setattr(adb_driver_impl, "time", fake)
    monkeypatch.setattr(coordinate_tree_impl, "time", fake)
    return fake


def _act(replies: list[ActOutcome | Exception] | None = None) -> Callable[..., ActOutcome]:
    seq = list(replies or [ActOutcome(acted=True, published_mark=None)])
    sent: list[object] = []

    def act(request: object) -> ActOutcome:
        sent.append(request)
        reply = seq.pop(0) if len(seq) > 1 else seq[0]
        if isinstance(reply, Exception):
            raise reply
        return reply

    act.sent = sent  # type: ignore[attr-defined]
    return act


def _driver(
    channel: _Channel,
    *,
    act: Callable[..., ActOutcome] | None = None,
    clock_mark: float | None = 1000.0,
    with_clock: bool = True,
    with_act: bool = True,
    run: Callable[[list[str]], str] | None = None,
) -> AdbDriver:
    return AdbDriver(
        "U",
        run=run or (lambda _args: ""),
        fetch_hierarchy=channel.fetch,
        fetch_clock=(lambda: clock_mark) if with_clock else None,
        act=(act or _act()) if with_act else None,
    )


def _ticking(n: int) -> str:
    return _tree(ticker_y=n * 10)


def test_an_off_target_node_moving_every_read_ends_the_wait_after_two_reads(
    clock: SteppedClock, caplog: pytest.LogCaptureFixture
) -> None:
    channel = _Channel(_ticking, clock)
    driver = _driver(channel)
    with caplog.at_level(logging.WARNING):
        driver._settle(SEL)
    assert channel.count == 2
    assert driver._scoped_exit
    assert "still changing" not in caplog.text


def test_the_whole_screen_settle_still_runs_to_its_budget_on_that_screen(
    clock: SteppedClock, caplog: pytest.LogCaptureFixture
) -> None:
    channel = _Channel(_ticking, clock)
    driver = _driver(channel)
    with caplog.at_level(logging.WARNING):
        driver._settle()
    assert channel.count > 2
    assert not driver._scoped_exit
    assert "still changing" in caplog.text


def test_a_moving_target_takes_no_scoped_exit(
    clock: SteppedClock, caplog: pytest.LogCaptureFixture
) -> None:
    channel = _Channel(lambda n: _tree(target_y=100 + n * 10), clock)
    driver = _driver(channel)
    with caplog.at_level(logging.WARNING):
        driver._settle(SEL)
    assert not driver._scoped_exit
    assert "still changing" in caplog.text


def test_a_moving_node_overlapping_the_target_takes_no_scoped_exit(clock: SteppedClock) -> None:
    channel = _Channel(lambda n: _tree(ticker_y=n * 10, overlay_y=120 + n), clock)
    driver = _driver(channel)
    driver._settle(SEL)
    assert not driver._scoped_exit


def test_a_node_appearing_between_two_reads_defers_the_scoped_exit(clock: SteppedClock) -> None:
    extra = _node("late", 500, 500, 10, 10)
    channel = _Channel(lambda n: _tree(ticker_y=n * 10, extra=extra if n >= 2 else ""), clock)
    driver = _driver(channel)
    driver._settle(SEL)
    # Reads 1 and 2 differ in structure, so the earliest agreeing pair is reads 2 and 3.
    assert channel.count == 3
    assert driver._scoped_exit


def test_two_matches_keep_the_wait_going_and_the_gesture_raises(clock: SteppedClock) -> None:
    twin = _node("t.target", 0, 500, 200, 100)
    channel = _Channel(lambda n: _tree(ticker_y=n * 10, extra=twin), clock)
    driver = _driver(channel)
    driver._settle(SEL)
    assert not driver._scoped_exit
    assert channel.count > 2
    with pytest.raises(base.AmbiguousSelector):
        driver.tap(SEL)


def test_a_scoped_exit_clears_a_key_proven_earlier(clock: SteppedClock) -> None:
    driver = _driver(_Channel(_ticking, clock))
    driver._settled_key = (("t.target", (0.0, 100.0, 200.0, 100.0)),)
    driver._settle(SEL)
    assert driver._scoped_exit
    assert driver._settled_key is None


def test_without_a_device_actuation_channel_the_whole_screen_holds(clock: SteppedClock) -> None:
    channel = _Channel(_ticking, clock)
    _driver(channel, with_act=False)._settle(SEL)
    assert channel.count > 2


def test_a_read_the_device_reports_unsettled_takes_no_scoped_exit(clock: SteppedClock) -> None:
    channel = _Channel(_ticking, clock, settled=False)
    driver = _driver(channel)
    driver._settle(SEL)
    assert not driver._scoped_exit
    assert channel.count > 2


# The ticker's column (x 300-400), where `_ticking` moves it: away from the target at x 0-200.
_TICKER_REGION: tuple[base.Frame, ...] = ((300.0, 0.0, 100.0, 2400.0),)


def test_an_unsettled_read_moving_only_away_from_the_target_ends_the_wait_after_two_reads(
    clock: SteppedClock, caplog: pytest.LogCaptureFixture
) -> None:
    # BE-0573: the device names where it moved, and none of it touches the target.
    channel = _Channel(_ticking, clock, settled=False, moved=_TICKER_REGION)
    driver = _driver(channel)
    with caplog.at_level(logging.WARNING):
        driver._settle(SEL)
    assert channel.count == 2
    assert driver._scoped_exit
    assert "still changing" not in caplog.text


@pytest.mark.parametrize(
    "moved",
    [
        pytest.param(((50.0, 150.0, 10.0, 10.0),), id="inside-the-target"),
        pytest.param(((0.0, 0.0, 1080.0, 2400.0),), id="an-ancestor-covering-it"),
        pytest.param(
            (*_TICKER_REGION, (199.0, 199.0, 5.0, 5.0)), id="one-of-several-at-its-corner"
        ),
    ],
)
def test_an_unsettled_read_moving_over_the_target_takes_no_scoped_exit(
    clock: SteppedClock, moved: tuple[base.Frame, ...]
) -> None:
    channel = _Channel(_ticking, clock, settled=False, moved=moved)
    driver = _driver(channel)
    driver._settle(SEL)
    assert not driver._scoped_exit
    assert channel.count > 2


def test_a_moved_region_only_touching_the_target_edge_does_not_overlap_it(
    clock: SteppedClock,
) -> None:
    # The target spans x 0-200; a rectangle starting at x 200 shares an edge and covers none of it.
    channel = _Channel(_ticking, clock, settled=False, moved=((200.0, 0.0, 100.0, 2400.0),))
    driver = _driver(channel)
    driver._settle(SEL)
    assert driver._scoped_exit


def test_a_settled_read_then_an_unsettled_one_away_from_the_target_ends_the_wait(
    clock: SteppedClock,
) -> None:
    channel = _Channel(_ticking, clock, settled=True, moved=_TICKER_REGION)
    real_fetch = channel.fetch

    def fetch(since: float | None) -> HierarchyRead:
        channel.settled = channel.count == 0  # read 1 settled, read 2 onward unsettled
        return real_fetch(since)

    channel.fetch = fetch  # type: ignore[method-assign,assignment]
    driver = _driver(channel)
    driver._settle(SEL)
    assert channel.count == 2
    assert driver._scoped_exit


def test_unchanged_frames_on_an_unsettled_read_away_from_the_target_end_the_wait(
    clock: SteppedClock,
) -> None:
    # A description elsewhere changing in place: every frame agrees, yet the device cannot settle.
    channel = _Channel(lambda _n: _tree(), clock, settled=False, moved=_TICKER_REGION)
    driver = _driver(channel)
    driver._settle(SEL)
    assert channel.count == 2
    assert driver._scoped_exit


def test_unchanged_frames_on_an_unsettled_read_without_regions_keep_waiting(
    clock: SteppedClock,
) -> None:
    channel = _Channel(lambda _n: _tree(), clock, settled=False)
    driver = _driver(channel)
    driver._settle(SEL)
    assert not driver._scoped_exit
    assert channel.count > 2


def test_unchanged_frames_on_settled_reads_end_through_the_whole_screen_test(
    clock: SteppedClock,
) -> None:
    # That test records the proof of rest the scoped exit does not, so it keeps this case.
    channel = _Channel(lambda _n: _tree(), clock)
    driver = _driver(channel)
    driver._settle(SEL)
    assert channel.count == 2
    assert not driver._scoped_exit
    assert driver._settled_key is not None


def test_without_a_clock_probe_there_is_no_scoped_exit(clock: SteppedClock) -> None:
    channel = _Channel(_ticking, clock)
    _driver(channel, with_clock=False)._settle(SEL)
    assert channel.count > 2


def test_a_clock_probe_answering_none_sends_the_gesture_after_a_whole_screen_settle(
    clock: SteppedClock, caplog: pytest.LogCaptureFixture
) -> None:
    channel = _Channel(_ticking, clock)
    act = _act()
    driver = _driver(channel, act=act, clock_mark=None)
    with caplog.at_level(logging.WARNING, logger="bajutsu.common.drivers.adb"):
        driver.tap(SEL)
    assert driver._clock_answered_none
    assert len(act.sent) == 1  # type: ignore[attr-defined]
    # The whole-screen settle that ran before the send spent its budget on the moving ticker, and
    # the barrier's baseline came from that settle's last read.
    assert "still changing" in caplog.text
    assert driver._catchup is not None
    assert driver._catchup.pre_key == driver._last_stable_key


def test_a_gesture_after_a_none_clock_answer_takes_no_scoped_exit(clock: SteppedClock) -> None:
    channel = _Channel(_ticking, clock)
    driver = _driver(channel)
    driver._clock_answered_none = True
    driver._settle(SEL)
    assert not driver._scoped_exit
    assert channel.count > 2


def test_a_two_finger_gesture_resolves_on_the_whole_screen(clock: SteppedClock) -> None:
    # `pinch` and `rotate` both resolve through `_resolve_frame_and_screen`, which passes no selector.
    channel = _Channel(_ticking, clock)
    driver = _driver(channel)
    driver._resolve_frame_and_screen(SEL)
    assert not driver._scoped_exit
    assert channel.count > 2


def test_a_coordinate_fallback_after_the_device_declines_settles_on_the_whole_screen(
    clock: SteppedClock,
) -> None:
    driver = _driver(_Channel(_ticking, clock), act=_act([AdbActUnsupported("no /act endpoint")]))
    seen: list[base.Selector | None] = []
    original = driver._settle

    def spy(sel: base.Selector | None = None) -> list[base.Element]:
        seen.append(sel)
        return original(sel)

    driver._settle = spy  # type: ignore[method-assign]
    driver.tap(SEL)
    assert seen[0] == SEL
    assert seen[1:] and all(s is None for s in seen[1:])


def test_scrolling_toward_a_target_on_the_coordinate_path_settles_on_the_whole_screen(
    clock: SteppedClock,
) -> None:
    swiped = [False]

    def run(args: list[str]) -> str:
        if "swipe" in args:
            swiped[0] = True
        return ""

    channel = _Channel(
        lambda n: (
            _tree(ticker_y=n * 10)
            if swiped[0]
            else _tree(ticker_y=n * 10).replace("t.target", "other")
        ),
        clock,
    )
    driver = _driver(channel, run=run)
    seen: list[base.Selector | None] = []
    original = driver._settle

    def spy(sel: base.Selector | None = None) -> list[base.Element]:
        seen.append(sel)
        return original(sel)

    driver._settle = spy  # type: ignore[method-assign]
    driver._center_with_element(SEL)
    assert swiped[0]
    assert len(seen) >= 2 and all(s is None for s in seen)


def test_the_whole_screen_re_settle_after_a_none_mark_costs_no_device_attempt(
    clock: SteppedClock,
) -> None:
    # Two stale replies, then a one-off clock fault on the third attempt: the re-settle that fault
    # forces must not take that attempt's place, or the gesture falls back to coordinates unsent.
    marks = iter([1000.0, 1000.0, None, 1000.0, 1000.0])
    stale = ActOutcome(acted=False, published_mark=None)
    acted = ActOutcome(acted=True, published_mark=None)
    act = _act([stale, stale, acted])
    driver = _driver(_Channel(_ticking, clock), act=act)
    driver._fetch_clock = lambda: next(marks)
    driver.tap(SEL)
    assert len(act.sent) == 3  # type: ignore[attr-defined]
    assert driver._clock_answered_none


def test_the_baseline_after_a_none_mark_comes_from_the_whole_screen_settle(
    clock: SteppedClock,
) -> None:
    driver = _driver(_Channel(_ticking, clock), clock_mark=None)
    settled: list[tuple[bool, object]] = []
    original = driver._settle

    def spy(sel: base.Selector | None = None) -> list[base.Element]:
        tree = original(sel)
        settled.append((driver._scoped_exit, driver._last_stable_key))
        return tree

    driver._settle = spy  # type: ignore[method-assign]
    driver.tap(SEL)
    assert [scoped for scoped, _ in settled] == [True, False]
    assert driver._catchup is not None
    assert driver._catchup.pre_key == settled[-1][1]


def test_a_device_gesture_scrolling_toward_its_target_settles_on_the_target_after_the_scroll(
    clock: SteppedClock,
) -> None:
    swiped = [False]

    def run(args: list[str]) -> str:
        if "swipe" in args:
            swiped[0] = True
        return ""

    channel = _Channel(
        lambda n: (
            _tree(ticker_y=n * 10)
            if swiped[0]
            else _tree(ticker_y=n * 10).replace("t.target", "other")
        ),
        clock,
    )
    driver = _driver(channel, run=run)
    seen: list[base.Selector | None] = []
    original = driver._settle

    def spy(sel: base.Selector | None = None) -> list[base.Element]:
        seen.append(sel)
        return original(sel)

    driver._settle = spy  # type: ignore[method-assign]
    driver.tap(SEL)
    assert swiped[0]
    assert seen and all(s == SEL for s in seen)


def test_a_target_without_area_keeps_the_whole_screen_comparison(clock: SteppedClock) -> None:
    # A node with no usable `bounds` parses to the origin frame, which overlaps nothing, so the
    # neighborhood check would pass vacuously and a sliding overlay would go unseen.
    channel = _Channel(
        lambda n: _tree(ticker_y=n * 10).replace(
            'bounds="[0,100][200,200]"', 'bounds="[0,0][0,0]"'
        ),
        clock,
    )
    driver = _driver(channel)
    driver._settle(SEL)
    assert not driver._scoped_exit
    assert channel.count > 2
