"""`PlaywrightDriver.capture_full_page` against a scripted page (BE-0536).

The fast suite's half of the capture: the retake logic, the budget check, the mapping into image
pixels, and the iframe marks, driven by a page whose reads the test scripts. What a real engine does
with the same reads (placement of fixed elements, relayout, lazy loads) is pinned in
`test_full_page_web.py`, which runs under the `web` marker.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest
from PIL import Image

from bajutsu.common.drivers import base
from bajutsu.common.drivers.dom import QUERY_JS
from bajutsu.common.drivers.playwright import PlaywrightDriver
from bajutsu.common.drivers.playwright import _full_page as fp
from bajutsu.common.drivers.playwright._functions import (
    _FRAME_QUERY_JS,
    _IFRAME_CONTENT_BOX_JS,
)


class _PwError(Exception):
    pass


@pytest.fixture(autouse=True)
def _playwright_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        sys.modules["bajutsu.common.drivers.playwright._functions"], "_PW_ERRORS", (_PwError,)
    )


def _state(**over: Any) -> dict[str, Any]:
    base_state: dict[str, Any] = {
        "href": "http://app.test/",
        "timeOrigin": 1.0,
        "sx": 0,
        "sy": 0,
        "dpr": 1.0,
        "sw": 100,
        "sh": 400,
        "ch": 100,
        "docHidden": 0,
        "scrollers": [],
    }
    return {**base_state, **over}


def _rec(identifier: str, frame: list[float]) -> dict[str, Any]:
    return {
        "identifier": identifier,
        "label": None,
        "traits": [],
        "value": None,
        "frame": frame,
    }


class _Host:
    def __init__(self, box: list[float] | None, faded: bool = False) -> None:
        self.box, self.faded = box, faded

    def evaluate(self, expression: str) -> Any:
        return self.box if expression == _IFRAME_CONTENT_BOX_JS else self.faded

    def dispose(self) -> None:
        pass


class _Child:
    def __init__(
        self,
        records: list[dict[str, Any]],
        host: _Host | Exception,
        state: Callable[[], dict[str, Any]],
        children: list[_Child] | None = None,
    ) -> None:
        self.records, self.host, self.state = records, host, state
        self.child_frames = children or []
        self.detached = False

    def is_detached(self) -> bool:
        return self.detached

    def frame_element(self) -> _Host:
        if isinstance(self.host, Exception):
            raise self.host
        return self.host

    def evaluate(self, expression: str) -> Any:
        if expression == _FRAME_QUERY_JS:
            return {"crossOrigin": False, "records": list(self.records)}
        return self.state()


class _Main:
    def __init__(self, children: list[_Child]) -> None:
        self.child_frames = children


class _Page:
    def __init__(
        self,
        records: list[dict[str, Any]],
        state: Callable[[_Page], dict[str, Any]] | None = None,
        children: list[_Child] | None = None,
    ) -> None:
        self.records = records
        self.state = state or (lambda _: _state())
        self.main_frame = _Main(children or [])
        self.shots = 0
        self.size = (100, 400)
        self.shot_kwargs: list[dict[str, Any]] = []
        self.shot_timeouts: list[float | None] = []
        self.evaluate_errors: list[Exception] = []

    def evaluate(self, expression: str) -> Any:
        if self.evaluate_errors:
            raise self.evaluate_errors.pop(0)
        if expression == fp._STATE_JS:
            return self.state(self)
        if expression == QUERY_JS:
            return list(self.records)
        return None

    def screenshot(self, *, path: str, timeout: float | None = None, **kw: Any) -> None:
        self.shots += 1
        self.shot_timeouts.append(timeout)
        self.shot_kwargs.append(kw)
        Image.new("RGB", self.size).save(path)

    def wait_for_load_state(self, state: str, *, timeout: float | None = None) -> None:
        pass


def _capture(page: _Page, tmp_path: Path, max_pixels: int = 10**9) -> base.FullPageCapture:
    return PlaywrightDriver("http://app.test/", page=cast(Any, page)).capture_full_page(
        str(tmp_path / "p.png"), max_pixels=max_pixels
    )


def test_frames_are_shifted_by_the_scroll_offset_then_scaled_by_the_pixel_ratio(
    tmp_path: Path,
) -> None:
    page = _Page(
        [_rec("a", [10, 20, 30, 40])],
        lambda _: _state(sx=5, sy=100, dpr=2.0, sw=100, sh=400, ch=100),
    )
    cap = _capture(page, tmp_path)
    (el,) = cap.elements
    assert el.frame == ((10 + 5) * 2, (20 + 100) * 2, 60, 80)
    assert not el.unmappable
    assert cap.expected_size == (200, 800) and cap.device_pixel_ratio == 2.0
    assert cap.document_overflow == 300
    assert page.shot_kwargs == [{"full_page": True}]


def test_a_page_over_the_budget_is_refused_before_the_shutter(tmp_path: Path) -> None:
    page = _Page([])
    with pytest.raises(base.FullPageCaptureError, match="capture budget of 1,000"):
        _capture(page, tmp_path, max_pixels=1_000)
    assert page.shots == 0


def test_a_scroll_around_the_shutter_retakes_then_fails_after_the_last_attempt(
    tmp_path: Path,
) -> None:
    page = _Page([], lambda p: _state(sy=100 * p.shots))
    with pytest.raises(base.FullPageCaptureError, match="3 attempts: the page scrolled"):
        _capture(page, tmp_path)
    assert page.shots == 3


def test_one_scroll_around_the_shutter_is_retaken_once(tmp_path: Path) -> None:
    reads = iter([0, 0, 100, 0, 0, 0])  # pre, before, after the shutter, for each attempt
    page = _Page([], lambda _: _state(sy=next(reads)))
    cap = _capture(page, tmp_path)
    assert page.shots == 2 and cap.document_overflow == 300


def test_a_scroll_while_the_tree_is_read_retakes_before_the_shutter(tmp_path: Path) -> None:
    reads = iter([0, 50, 50, 50, 50, 50, 50, 50, 50, 50])
    page = _Page([], lambda _: _state(sy=next(reads)))
    _capture(page, tmp_path)
    assert page.shots == 1


def test_a_destroyed_context_counts_as_a_refused_capture(tmp_path: Path) -> None:
    page = _Page([])
    page.evaluate_errors = [_PwError("Execution context was destroyed, most likely navigation")]
    cap = _capture(page, tmp_path)
    assert cap.elements == [] and page.shots == 1


def test_any_other_page_error_is_not_retried(tmp_path: Path) -> None:
    page = _Page([])
    page.evaluate_errors = [_PwError("Target page, context or browser has been closed")]
    with pytest.raises(Exception, match="browser fault"):
        _capture(page, tmp_path)


def test_a_state_read_that_returns_nothing_fails_after_the_attempts(tmp_path: Path) -> None:
    page = _Page([], lambda _: None)  # type: ignore[arg-type,return-value]
    with pytest.raises(base.FullPageCaptureError, match="returned nothing"):
        _capture(page, tmp_path)


# --- iframes -----------------------------------------------------------------------------------


def test_an_iframe_that_changes_around_the_shutter_marks_its_elements_unmappable(
    tmp_path: Path,
) -> None:
    box = [10.0, 300.0, 80.0, 60.0]
    seen = {"n": 0}

    def inner_state() -> dict[str, Any]:
        seen["n"] += 1
        # Read once for the tree and once before the shutter, then once more after it: moved.
        return _state(timeOrigin=float(seen["n"] // 2))

    deep = _Child([_rec("deep", [1, 1, 5, 5])], _Host([2, 2, 30, 30]), _state)
    child = _Child([_rec("inner", [0, 0, 5, 5])], _Host(box), inner_state, [deep])
    page = _Page([_rec("outer", [0, 0, 5, 5])], children=[child])
    cap = _capture(page, tmp_path)
    marks = {ie.element["identifier"]: ie.unmappable for ie in cap.elements}
    assert marks == {"outer": False, "inner": True, "deep": True}


def test_a_steady_iframe_marks_nothing_and_its_scrollers_count(tmp_path: Path) -> None:
    scroller = {"frame": [0, 10, 50, 50], "hidden": 300, "label": "list"}
    inner = lambda: _state(docHidden=800, scrollers=[scroller])  # noqa: E731
    child = _Child([_rec("inner", [0, 0, 5, 5])], _Host([10, 200, 80, 60]), inner)
    page = _Page([], lambda _: _state(sy=100), children=[child])
    cap = _capture(page, tmp_path)
    assert not cap.elements[0].unmappable
    by_label = {s.label: s for s in cap.scrollers}
    assert by_label["list"].frame == (
        10,
        310,
        50,
        50,
    )  # box (10, 200) + frame (0, 10), shifted by sy=100
    assert by_label["list"].hidden_height == 300
    assert by_label["iframe"].hidden_height == 800
    assert by_label["iframe"].frame == (10, 300, 80, 60)


def test_a_faded_iframe_and_a_zero_area_iframe_do_not_count(tmp_path: Path) -> None:
    tall = lambda: _state(docHidden=800)  # noqa: E731
    faded = _Child([], _Host([0, 0, 50, 50], faded=True), tall)
    zero = _Child([], _Host([0, 0, 0, 0]), tall)
    gone = _Child([], _Host(None), tall)
    page = _Page([], children=[faded, zero, gone])
    cap = _capture(page, tmp_path)
    assert cap.scrollers == [] and page.shots == 1


def test_an_iframe_clipped_outside_its_parent_is_not_on_screen(tmp_path: Path) -> None:
    far = _Child([], _Host([5000, 5000, 10, 10]), lambda: _state(docHidden=800))
    parent = _Child([], _Host([0, 0, 50, 50]), _state, [far])
    page = _Page([], children=[parent])
    assert _capture(page, tmp_path).scrollers == [] and page.shots == 1


def test_a_frame_that_detaches_during_the_tree_read_refuses_the_capture(tmp_path: Path) -> None:
    class _Flaky(_Child):
        calls = 0

        def frame_element(self) -> _Host:
            type(self).calls += 1
            if type(self).calls % 2 == 0:  # the first read (frames) passes; the tree read fails
                raise _PwError("Frame was detached")
            return _Host([0, 0, 50, 50])

    page = _Page([], children=[_Flaky([], _Host([0, 0, 50, 50]), _state)])
    with pytest.raises(base.FullPageCaptureError, match="detached or navigated"):
        _capture(page, tmp_path)
    assert page.shots == 0


def test_an_iframe_removed_during_the_tree_read_costs_one_retake(tmp_path: Path) -> None:
    class _Leaving(_Child):
        def evaluate(self, expression: str) -> Any:
            result = super().evaluate(expression)
            if expression == _FRAME_QUERY_JS:
                self.detached = True
            return result

    child = _Leaving([_rec("ad", [0, 0, 5, 5])], _Host([10, 300, 80, 60]), _state)
    page = _Page([_rec("main", [0, 0, 5, 5])], children=[child])
    capture = _capture(page, tmp_path)
    assert [e.element["identifier"] for e in capture.elements] == ["main"]
    assert page.shots == 1


def test_a_frame_that_detaches_before_the_tree_read_refuses_the_capture(tmp_path: Path) -> None:
    gone = _Child([], _PwError("Frame was detached"), _state)
    page = _Page([], children=[gone])
    with pytest.raises(base.FullPageCaptureError, match="iframe changed while the page was read"):
        _capture(page, tmp_path)
    assert page.shots == 0


def test_a_frame_that_fails_its_own_state_read_refuses_the_capture(tmp_path: Path) -> None:
    def boom() -> dict[str, Any]:
        raise _PwError("Execution context was destroyed")

    page = _Page([], children=[_Child([], _Host([0, 0, 50, 50]), boom)])
    with pytest.raises(base.FullPageCaptureError, match="iframe changed while the page was read"):
        _capture(page, tmp_path)


def test_an_injected_page_without_a_frame_tree_has_no_iframes() -> None:
    assert fp.read_frames(object()) == []


def test_a_frame_that_left_between_the_reads_counts_as_changed() -> None:
    f = object()
    before = [fp.FrameRead(f, (0.0, 0.0), _state(), True, (1.0, 1.0))]
    assert fp.changed_frames(before, []) == {id(f)}
    assert fp.changed_frames(before, before) == set()
    assert fp.identity(_state(href="x")) != fp.identity(_state())


def test_an_iframe_that_reloads_during_the_after_read_is_marked_not_retaken_around(
    tmp_path: Path,
) -> None:
    reads = {"n": 0}

    def reloading() -> dict[str, Any]:
        reads["n"] += 1
        if reads["n"] >= 3:  # the read after the shutter lands in the reload
            raise _PwError("Execution context was destroyed")
        return _state()

    child = _Child([_rec("ad", [0, 0, 5, 5])], _Host([10, 300, 80, 60]), reloading)
    page = _Page([], children=[child])
    cap = _capture(page, tmp_path)
    assert page.shots == 1 and cap.elements[0].unmappable


def test_an_iframe_that_moves_between_the_first_read_and_the_tree_is_marked(
    tmp_path: Path,
) -> None:
    reads = {"n": 0}

    def scrolls_once() -> dict[str, Any]:
        reads["n"] += 1
        return _state(sy=0 if reads["n"] == 1 else 40)

    child = _Child([_rec("framed", [0, 0, 5, 5])], _Host([10, 300, 80, 60]), scrolls_once)
    page = _Page([], children=[child])
    cap = _capture(page, tmp_path)
    assert page.shots == 1 and cap.elements[0].unmappable


def test_a_full_page_shot_does_not_take_the_viewports_five_second_cut(tmp_path: Path) -> None:
    page = _Page([])
    _capture(page, tmp_path)
    assert page.shot_timeouts == [None]


def test_an_off_canvas_top_level_iframe_does_not_count(tmp_path: Path) -> None:
    drawer = _Child([], _Host([-1000, 0, 200, 300]), lambda: _state(docHidden=800))
    page = _Page([], children=[drawer])
    assert _capture(page, tmp_path).scrollers == []
