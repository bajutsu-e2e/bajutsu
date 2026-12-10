"""Scoped request headers against a real Chromium and Firefox and two loopback origins (BE-0565, BE-0568).

The handler, the scope, the redirect hop, the idle wait, and a relaunch only mean something against
a browser that really pauses requests, so the `web` marker keeps this out of `make check` and
`web-e2e.yml` runs it.
"""

from __future__ import annotations

import importlib.util
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from bajutsu.common.drivers.playwright import PlaywrightDriver
from bajutsu.common.orchestrator.types.pumping_clock import PumpingClock
from bajutsu.common.scenario.models.web_context import WebContext, WebHeaders

if importlib.util.find_spec("playwright") is None:
    pytest.skip("Playwright (the web extra) is not installed", allow_module_level=True)

pytestmark = pytest.mark.web


class _Origin:
    """A loopback server that echoes the `X-Variant` header it received, and records every hit."""

    def __init__(self, other: str = "") -> None:
        self.hits: list[tuple[str, str | None]] = []
        origin = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_: Any) -> None:
                pass

            def do_GET(self) -> None:
                origin.hits.append((self.path, self.headers.get("X-Variant")))
                if self.path.startswith("/redir"):
                    self.send_response(302)
                    self.send_header("Location", f"{other}/echo?from=redirect")
                    self.end_headers()
                    return
                body = (self.headers.get("X-Variant") or "none").encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def saw(self, path: str) -> bool:
        return any(p.startswith(path) for p, _ in self.hits)

    def received(self, path: str) -> str | None:
        """The `X-Variant` value of the latest hit on *path*; fails if the server never saw one."""
        return next(v for p, v in reversed(self.hits) if p.startswith(path))


@pytest.fixture
def origins() -> Iterator[tuple[_Origin, _Origin]]:
    third = _Origin()
    app = _Origin(other=third.url)
    # The app's redirect points at the third origin, which in turn needs no knowledge of the app.
    yield app, third
    app.server.shutdown()
    third.server.shutdown()


@pytest.fixture(params=["chromium", "firefox"])
def engine(request: pytest.FixtureRequest) -> str:
    """The engines that carry the headers: CDP on Chromium, WebDriver BiDi on Firefox (BE-0568)."""
    return str(request.param)


def _driver(app: _Origin, browser: str = "chromium", **kwargs: Any) -> PlaywrightDriver:
    headers = WebHeaders(values={"X-Variant": "mobile"}, **kwargs)
    return PlaywrightDriver(
        app.url + "/echo", browser=browser, web_context=WebContext(headers=headers)
    )


def _fetch(drv: PlaywrightDriver, url: str) -> str:
    page: Any = drv._page
    return str(page.evaluate("u => fetch(u).then(r => r.text())", url))


def test_the_header_reaches_the_app_but_not_another_origin(
    origins: tuple[_Origin, _Origin], engine: str
) -> None:
    app, third = origins
    drv = _driver(app, engine)
    try:
        drv.navigate()
        assert _fetch(drv, app.url + "/echo?same") == "mobile"
        assert _fetch(drv, third.url + "/echo?cross") == "none"
        assert drv.injected_header_names("GET", app.url + "/echo?same") == ["X-Variant"]
        assert drv.injected_header_names("GET", third.url + "/echo?cross") == []
    finally:
        drv.close()


def test_a_redirect_to_another_origin_carries_no_header(
    origins: tuple[_Origin, _Origin], engine: str
) -> None:
    app, third = origins
    drv = _driver(app, engine)
    try:
        drv.navigate()
        drv.goto(app.url + "/redir")
        assert app.received("/redir") == "mobile"
        assert third.saw("/echo?from=redirect")
        assert third.received("/echo?from=redirect") is None
    finally:
        drv.close()


def test_a_listed_origin_gets_the_header(origins: tuple[_Origin, _Origin], engine: str) -> None:
    app, third = origins
    drv = _driver(app, engine, scope=[third.url])
    try:
        drv.navigate()
        assert _fetch(drv, third.url + "/echo?listed") == "mobile"
    finally:
        drv.close()


def test_a_relaunched_browser_still_sends_the_header(
    origins: tuple[_Origin, _Origin], engine: str
) -> None:
    app, _ = origins
    drv = _driver(app, engine)
    try:
        drv.relaunch()
        drv.navigate()
        assert _fetch(drv, app.url + "/echo?after") == "mobile"
        drv.reset_context()
        assert _fetch(drv, app.url + "/echo?reset") == "mobile"
    finally:
        drv.close()


def test_a_plain_sleep_holds_a_paused_request_and_the_pumping_clock_does_not(
    origins: tuple[_Origin, _Origin],
) -> None:
    app, _ = origins
    drv = _driver(app)
    try:
        drv.navigate()
        page: Any = drv._page
        start = "window.done = undefined; window.t0 = performance.now(); fetch('%s').then(() => window.done = performance.now()); 0"

        # The fetch starts after `evaluate` has returned, inside the sleep: started within it, the
        # pause event can reach the driver before the call's own reply and be continued there.
        late = start.replace(
            "fetch(", "setTimeout(() => { window.started = performance.now(); fetch(", 1
        ).replace(
            ".then(() => window.done = performance.now());",
            ".then(() => window.done = performance.now()); }, 100);",
        )
        page.evaluate(late % (app.url + "/echo?held"))
        time.sleep(0.6)  # no Playwright call runs: the paused request is not continued
        assert not app.saw("/echo?held")
        # The hold above only means something if the request really was in flight by then.
        assert page.evaluate("window.started !== undefined")
        page.wait_for_function("window.done !== undefined")

        class _Real:
            def now(self) -> float:
                return time.monotonic()

            def sleep(self, seconds: float) -> None:
                time.sleep(seconds)

        page.evaluate(start % (app.url + "/echo?pumped"))
        PumpingClock(_Real(), lambda: [drv]).sleep(0.6)
        assert app.received("/echo?pumped") == "mobile"
    finally:
        drv.close()
