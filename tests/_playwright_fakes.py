"""A fake Playwright page (and its iframes) for driving `PlaywrightDriver` without a browser."""

from __future__ import annotations

from typing import Any

import pytest

from bajutsu.common.drivers.dom import QUERY_JS
from bajutsu.common.drivers.playwright import PlaywrightDriver
from bajutsu.common.drivers.playwright import _functions as playwright_functions
from bajutsu.common.drivers.playwright._functions import _FRAME_QUERY_JS


def element_record(**kw: Any) -> dict[str, Any]:
    rec: dict[str, Any] = {
        "identifier": None,
        "role": None,
        "label": None,
        "value": None,
        "disabled": False,
        "selected": False,
        "frame": [0, 0, 0, 0],
    }
    rec.update(kw)
    return rec


class FakeMouse:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []

    def click(self, x: float, y: float) -> None:
        self.calls.append(("click", x, y))

    def dblclick(self, x: float, y: float) -> None:
        self.calls.append(("dblclick", x, y))

    def move(self, x: float, y: float) -> None:
        self.calls.append(("move", x, y))

    def down(self) -> None:
        self.calls.append(("down",))

    def up(self) -> None:
        self.calls.append(("up",))

    def wheel(self, delta_x: float, delta_y: float) -> None:
        self.calls.append(("wheel", delta_x, delta_y))


class FakeKeyboard:
    def __init__(self) -> None:
        self.typed: list[str] = []
        self.pressed: list[str] = []

    def type(self, text: str) -> None:
        self.typed.append(text)

    def press(self, key: str) -> None:
        self.pressed.append(key)


class FakeCDP:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []

    def send(self, method: str, params: Any) -> None:
        self.calls.append((method, params))


class FakeBrowserContext:
    def __init__(self, cdp: FakeCDP) -> None:
        self._cdp = cdp

    def new_cdp_session(self, page: Any) -> FakeCDP:
        return self._cdp


class FakePage:
    def __init__(self, records: list[dict[str, Any]]) -> None:
        self._records = records
        self.mouse = FakeMouse()
        self.keyboard = FakeKeyboard()
        self.goto_url: str | None = None
        self.went_back = False
        self.shot: str | None = None
        self._handlers: dict[str, list[Any]] = {}
        self.cdp = FakeCDP()
        self.context = FakeBrowserContext(self.cdp)
        self.evaluated: list[str] = []  # every evaluate() expression, for asserting non-query JS
        # Optional queue of return values for non-query evaluate() calls. Each pop() serves one
        # non-query call; once empty, non-query calls return None (simulating undefined JS return).
        self.evaluate_returns: list[Any] = []
        self.load_waits: list[str] = []  # every wait_for_load_state() state, in call order

    def evaluate(self, expression: str) -> Any:
        self.evaluated.append(expression)
        if expression == QUERY_JS:
            return list(self._records)
        if self.evaluate_returns:
            return self.evaluate_returns.pop(0)
        return list(self._records)

    def goto(self, url: str) -> object:
        self.goto_url = url
        return None

    def go_back(self) -> object:
        self.went_back = True
        return None

    def set_viewport_size(self, viewport_size: dict[str, int]) -> None:
        pass

    def wait_for_function(
        self, expression: str, *, arg: Any = None, timeout: float | None = None
    ) -> object:
        return None

    def screenshot(self, *, path: str, timeout: float | None = None) -> object:
        self.shot = path
        return None

    def wait_for_load_state(self, state: str, *, timeout: float | None = None) -> object:
        self.load_waits.append(state)
        return None

    def wait_for_event(self, event: str, *, predicate: Any, timeout: float) -> object:
        raise NotImplementedError("only a page that fires a navigation request is waited on")

    def on(self, event: str, handler: Any) -> None:
        self._handlers.setdefault(event, []).append(handler)

    def remove_listener(self, event: str, handler: Any) -> None:
        handlers = self._handlers.get(event, [])
        if handler in handlers:
            handlers.remove(handler)

    def fire(self, event: str, arg: Any) -> None:
        for handler in self._handlers.get(event, []):
            handler(arg)


def fake_page_driver(records: list[dict[str, Any]]) -> tuple[PlaywrightDriver, FakePage]:
    page = FakePage(records)
    return PlaywrightDriver("http://app.test/index.html", page=page), page


HIT_OK = {"ok": True, "cover": None, "rect": None, "viaLabel": False}


class FakeIframeHost:
    """An `<iframe>` element handle: its content box, and the hit verdict at a point on it."""

    def __init__(self, box: list[float] | str | None, hit: dict[str, Any] | None = None) -> None:
        self._box = box
        self._hit = hit if hit is not None else HIT_OK
        self.hit_points: list[list[float]] = []
        self.disposed = 0

    def dispose(self) -> None:
        self.disposed += 1

    def evaluate(self, expression: str, arg: Any = None) -> Any:
        if arg is None:
            return self._box
        self.hit_points.append(arg)
        return self._hit


class FakeChildFrame:
    def __init__(
        self,
        records: list[dict[str, Any]],
        host: FakeIframeHost,
        children: list[FakeChildFrame] | None = None,
        *,
        cross_origin: bool = False,
    ) -> None:
        self._records = records
        self._host = host
        self._cross_origin = cross_origin
        self.child_frames = children or []
        self.detached = False
        self.evaluated: list[str] = []
        self.evaluate_returns: list[Any] = []

    def is_detached(self) -> bool:
        return self.detached

    def frame_element(self) -> FakeIframeHost:
        return self._host

    def evaluate(self, expression: str) -> Any:
        if expression == _FRAME_QUERY_JS:
            return {"crossOrigin": self._cross_origin, "records": list(self._records)}
        self.evaluated.append(expression)
        return self.evaluate_returns.pop(0)


class FakeMainFrame:
    def __init__(self, children: list[FakeChildFrame]) -> None:
        self.child_frames = children


class FramedPage(FakePage):
    def __init__(self, records: list[dict[str, Any]], children: list[FakeChildFrame]) -> None:
        super().__init__(records)
        self.main_frame = FakeMainFrame(children)


def framed_page_driver(
    records: list[dict[str, Any]], children: list[FakeChildFrame]
) -> tuple[PlaywrightDriver, FramedPage]:
    page = FramedPage(records, children)
    return PlaywrightDriver("http://app.test/index.html", page=page), page


def use_playwright_errors(
    monkeypatch: pytest.MonkeyPatch, errors: tuple[type[BaseException], ...] | None
) -> None:
    """Stand *errors* in for Playwright's exception types; None makes the driver load them again."""
    monkeypatch.setattr(playwright_functions, "_PW_ERRORS", errors)
