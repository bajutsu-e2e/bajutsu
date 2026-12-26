"""Tests for WebContextDriver — the driver wrapper that resolves against DOM elements."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext

import pytest

from bajutsu.common.drivers import base
from bajutsu.common.drivers.webview import WebContextDriver


class FakeBridge:
    """Fake bridge returning canned elements and recording taps/types."""

    def __init__(self, elements: list[base.Element]) -> None:
        self._elements = elements
        self.tapped: list[tuple[str, base.Point]] = []
        self.typed: list[tuple[str, str]] = []
        self.scrolled: list[tuple[str, str]] = []

    def session(self, webview_id: str, frame: base.Frame) -> AbstractContextManager[None]:
        return nullcontext()

    def query_dom(self, webview_id: str) -> list[base.Element]:
        return self._elements

    def tap_element(self, webview_id: str, point: base.Point) -> None:
        self.tapped.append((webview_id, point))

    def type_text(self, webview_id: str, text: str) -> None:
        self.typed.append((webview_id, text))

    def scroll_to(self, webview_id: str, element_id: str) -> None:
        self.scrolled.append((webview_id, element_id))
        # A fresh list, like a real bridge's next query: frames are viewport-relative, so a scroll
        # shifts the target's frame.
        moved: list[base.Element] = []
        for el in self._elements:
            if self.scroll_target_y is not None and el["identifier"] == element_id:
                x, _y, w, h = el["frame"]
                moved.append({**el, "frame": (x, self.scroll_target_y, w, h)})
            else:
                moved.append(el)
        self._elements = moved

    scroll_target_y: float | None = None


def _el(identifier: str, frame: base.Frame = (10.0, 20.0, 100.0, 40.0)) -> base.Element:
    return {
        "identifier": identifier,
        "label": None,
        "value": None,
        "traits": [],
        "frame": frame,
        "nativeZ": None,
    }


def test_query_returns_dom_elements() -> None:
    elements = [_el("btn-ok"), _el("btn-cancel")]
    bridge = FakeBridge(elements)
    driver = WebContextDriver(bridge=bridge, webview_id="checkout.wv")
    assert driver.query() == elements


def test_tap_resolves_and_dispatches() -> None:
    elements = [_el("place-order", frame=(10.0, 20.0, 100.0, 40.0))]
    bridge = FakeBridge(elements)
    driver = WebContextDriver(bridge=bridge, webview_id="checkout.wv")
    driver.tap({"id": "place-order"})
    assert len(bridge.tapped) == 1
    wv_id, point = bridge.tapped[0]
    assert wv_id == "checkout.wv"
    assert point == (60.0, 40.0)  # center of (10, 20, 100, 40)


def test_tap_ambiguous_fails() -> None:
    # Distinct frames: two different DOM elements sharing a duplicate id, not a content-identical
    # duplicate (which resolve_unique now collapses rather than flags ambiguous).
    elements = [
        _el("dup", frame=(10.0, 20.0, 100.0, 40.0)),
        _el("dup", frame=(10.0, 80.0, 100.0, 40.0)),
    ]
    bridge = FakeBridge(elements)
    driver = WebContextDriver(bridge=bridge, webview_id="wv")
    with pytest.raises(base.AmbiguousSelector):
        driver.tap({"id": "dup"})


def test_tap_not_found_fails() -> None:
    bridge = FakeBridge([])
    driver = WebContextDriver(bridge=bridge, webview_id="wv")
    with pytest.raises(base.ElementNotFound):
        driver.tap({"id": "missing"})


def test_is_tappable_true_when_the_selector_resolves() -> None:
    # The bridge protocol has no point-based hit-test (unlike the native web backend's
    # `document.elementFromPoint`), so a resolved element is always tappable here — the
    # documented, deliberate first-slice limitation, not an oversight.
    elements = [_el("place-order")]
    bridge = FakeBridge(elements)
    driver = WebContextDriver(bridge=bridge, webview_id="wv")
    assert driver.is_tappable({"id": "place-order"}) is True


def test_is_tappable_false_when_the_selector_does_not_resolve() -> None:
    bridge = FakeBridge([])
    driver = WebContextDriver(bridge=bridge, webview_id="wv")
    assert driver.is_tappable({"id": "missing"}) is False


def test_is_tappable_propagates_ambiguous_selector() -> None:
    elements = [
        _el("dup", frame=(10.0, 20.0, 100.0, 40.0)),
        _el("dup", frame=(10.0, 80.0, 100.0, 40.0)),
    ]
    bridge = FakeBridge(elements)
    driver = WebContextDriver(bridge=bridge, webview_id="wv")
    with pytest.raises(base.AmbiguousSelector):
        driver.is_tappable({"id": "dup"})


def test_unsupported_actions_raise() -> None:
    bridge = FakeBridge([])
    driver = WebContextDriver(bridge=bridge, webview_id="wv")
    with pytest.raises(base.UnsupportedAction):
        driver.swipe((0, 0), (100, 100))
    with pytest.raises(base.UnsupportedAction):
        driver.scroll((0, 0), (100, 100))
    with pytest.raises(base.UnsupportedAction):
        driver.pinch({"id": "x"}, 2.0)
    with pytest.raises(base.UnsupportedAction):
        driver.rotate({"id": "x"}, 1.0)
    with pytest.raises(base.UnsupportedAction):
        driver.select_option({"id": "x"}, "midnight")
    with pytest.raises(base.UnsupportedAction):
        driver.select_photos([0], timeout=10)  # PHPickerViewController is an iOS system control
    with pytest.raises(base.UnsupportedAction):
        driver.back()  # BE-0210: back is unsupported in the web context (first slice)
    with pytest.raises(base.UnsupportedAction):
        driver.delete_text(1)  # BE-0265: text-editing steps unsupported in the web context yet
    with pytest.raises(base.UnsupportedAction):
        driver.select_all({"id": "f"})
    with pytest.raises(base.UnsupportedAction):
        driver.copy_selection({"id": "f"})
    with pytest.raises(base.UnsupportedAction):
        driver.paste({"id": "f"})
    with pytest.raises(base.UnsupportedAction):
        driver.enter_app("com.example")  # no bundle-id concept in a WebView DOM context
    with pytest.raises(base.UnsupportedAction):
        driver.leave_app()


def test_capabilities_include_webview() -> None:
    bridge = FakeBridge([])
    driver = WebContextDriver(bridge=bridge, webview_id="wv")
    caps = driver.capabilities()
    assert base.Capability.WEBVIEW in caps
    assert base.Capability.QUERY in caps


def test_notification_banner_frame_is_none() -> None:
    # A WebView DOM context sees no SpringBoard banner layer; nothing to report here (BE-0416).
    driver = WebContextDriver(bridge=FakeBridge([]), webview_id="wv")
    assert base.Capability.HANDLE_NOTIFICATION_BANNER not in driver.capabilities()
    assert driver.notification_banner_frame() is None


def test_other_unsupported_gestures_raise() -> None:
    driver = WebContextDriver(bridge=FakeBridge([]), webview_id="wv")
    calls: list[Callable[[], object]] = [
        lambda: driver.long_press({"id": "x"}, 1.0),
        lambda: driver.goto("https://example.com"),
        lambda: driver.set_viewport(100, 100, 1.0),
        lambda: driver.open_url("https://example.com"),
        lambda: driver.press_key("a", 1),
        lambda: driver.handle_system_alert({"id": "x"}, 1.0),
        lambda: driver.screenshot("/tmp/x.png"),
    ]
    for call in calls:
        with pytest.raises(base.UnsupportedAction):
            call()


def test_double_tap_is_unsupported() -> None:
    elements = [_el("btn", frame=(0.0, 0.0, 80.0, 40.0))]
    bridge = FakeBridge(elements)
    driver = WebContextDriver(bridge=bridge, webview_id="wv")
    with pytest.raises(base.UnsupportedAction):
        driver.double_tap({"id": "btn"})
    assert bridge.tapped == []


def test_wait_for_is_single_shot() -> None:
    # BE-0118: single-shot check of the current DOM; the deadline poll lives in base.wait_until.
    present = WebContextDriver(bridge=FakeBridge([_el("loaded")]), webview_id="wv")
    assert present.wait_for({"id": "loaded"})
    absent = WebContextDriver(bridge=FakeBridge([]), webview_id="wv")
    assert not absent.wait_for({"id": "missing"})


def test_wait_until_polls_webview_until_the_element_appears() -> None:
    # The DOM is empty on the first read, then the element renders: wait_until must keep
    # polling the WebView's single-shot wait_for.
    class LateBridge(FakeBridge):
        def __init__(self, appear_after: int) -> None:
            super().__init__([_el("loaded")])
            self._appear_after = appear_after
            self._reads = 0

        def query_dom(self, webview_id: str) -> list[base.Element]:
            self._reads += 1
            return self._elements if self._reads > self._appear_after else []

    driver = WebContextDriver(bridge=LateBridge(appear_after=2), webview_id="wv")
    assert base.wait_until(driver, {"id": "loaded"}, timeout=1.0, poll=0) is True


def test_type_text_dispatches() -> None:
    bridge = FakeBridge([])
    driver = WebContextDriver(bridge=bridge, webview_id="wv")
    driver.type_text("hello@example.com")
    assert bridge.typed == [("wv", "hello@example.com")]


def test_scroll_to_before_tap() -> None:
    elements = [_el("below-fold", frame=(10.0, 2000.0, 100.0, 40.0))]
    bridge = FakeBridge(elements)
    bridge.scroll_target_y = 400.0
    driver = WebContextDriver(bridge=bridge, webview_id="wv")
    driver.tap({"id": "below-fold"})
    assert len(bridge.scrolled) == 1
    assert bridge.scrolled[0] == ("wv", "below-fold")
    # The tap lands on the post-scroll frame center, not the stale pre-scroll one.
    assert bridge.tapped == [("wv", (60.0, 420.0))]
    # And the record names the frame that point came from, not the one resolved before the scroll.
    scroll, tap = driver.drain_actuations().records
    assert scroll.gesture == "scroll"
    assert tap.points == ((60.0, 420.0),)
    assert tap.frame == (10.0, 400.0, 100.0, 40.0)


def test_tap_fails_when_scroll_rebinds_selector() -> None:
    class _Rebind(FakeBridge):
        def scroll_to(self, webview_id: str, element_id: str) -> None:
            super().scroll_to(webview_id, element_id)
            self._elements = [{**_el("row-b"), "label": "row"}]

    bridge = _Rebind([{**_el("row-a"), "label": "row"}])
    driver = WebContextDriver(bridge=bridge, webview_id="wv")
    with pytest.raises(base.ElementNotFound, match="row-b"):
        driver.tap({"label": "row"})
    assert bridge.tapped == []
