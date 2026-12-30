"""A web start that fails part way releases the browser it acquired.

A leaked sync Playwright keeps an event loop on the lane's thread, so every later start on that
thread fails. The real-browser test carries the `web` marker; the rest use fakes and run in the gate.
"""

from __future__ import annotations

import importlib.util
import socket
from typing import Any

import pytest

from bajutsu.common import backends
from bajutsu.common.config import Effective, load_config, resolve
from bajutsu.common.config.preconditions import ResolvedPreconditions
from bajutsu.common.drivers.playwright import PlaywrightDriver, _Started
from bajutsu.common.drivers.playwright import _functions as pw_functions
from bajutsu.common.platform_lifecycle import WebEnvironment


def _eff(url: str) -> Effective:
    text = f"targets:\n  t:\n    platform: web\n    subject: {{url: '{url}'}}\n"
    return resolve(load_config(text), "t")


class _Closable:
    def __init__(self) -> None:
        self.closed = 0

    def close(self) -> None:
        self.closed += 1

    stop = close


def test_a_failed_navigation_closes_the_driver(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Driver(_Closable):
        def navigate(self) -> None:
            raise RuntimeError("unreachable")

    driver = _Driver()
    monkeypatch.setattr(backends, "make_driver", lambda *_a, **_k: driver)

    with pytest.raises(RuntimeError, match="unreachable"):
        WebEnvironment("playwright").start(_eff("http://app.test/"), ResolvedPreconditions())

    assert driver.closed == 1


def test_a_failing_close_keeps_the_start_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Driver:
        def navigate(self) -> None:
            raise RuntimeError("unreachable")

        def close(self) -> None:
            raise RuntimeError("close failed")

    monkeypatch.setattr(backends, "make_driver", lambda *_a, **_k: _Driver())

    with pytest.raises(RuntimeError, match="unreachable"):
        WebEnvironment("playwright").start(_eff("http://app.test/"), ResolvedPreconditions())


def test_a_failed_constructor_releases_the_started_browser() -> None:
    pw, browser = _Closable(), _Closable()

    class _Page:
        def on(self, _event: str, _handler: Any) -> None:
            raise RuntimeError("cannot bind")

    with pytest.raises(RuntimeError, match="cannot bind"):
        PlaywrightDriver(
            "http://app.test/",
            starter=lambda _h: _Started(pw, browser, _Closable(), _Page()),  # type: ignore[arg-type]
        )

    assert (browser.closed, pw.closed) == (1, 1)


@pytest.mark.skipif(importlib.util.find_spec("playwright") is None, reason="needs the web extra")
def test_a_failing_close_in_the_constructor_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    class _Broken(_Closable):
        def stop(self) -> None:
            raise RuntimeError("stop failed")

    class _Page:
        def on(self, _event: str, _handler: Any) -> None:
            raise RuntimeError("cannot bind")

    with pytest.raises(RuntimeError, match="cannot bind"):
        PlaywrightDriver(
            "http://app.test/",
            starter=lambda _h: _Started(_Broken(), _Closable(), _Closable(), _Page()),  # type: ignore[arg-type]
        )

    assert "closing the browser after a failed start failed" in caplog.text


def test_a_failed_launch_stops_playwright(monkeypatch: pytest.MonkeyPatch) -> None:
    pw = _Closable()

    class _Engine:
        def launch(self, **_kwargs: Any) -> Any:
            raise RuntimeError("no executable")

    pw.chromium = _Engine()  # type: ignore[attr-defined]

    class _Manager:
        def start(self) -> _Closable:
            return pw

    monkeypatch.setattr("playwright.sync_api.sync_playwright", _Manager)

    with pytest.raises(RuntimeError, match="no executable"):
        pw_functions._start_browser("chromium")(True)

    assert pw.closed == 1


@pytest.mark.web
def test_a_good_start_succeeds_after_an_unreachable_one() -> None:
    env = WebEnvironment("playwright")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        closed_port = s.getsockname()[1]
    with pytest.raises(Exception, match="ERR_CONNECTION_REFUSED"):
        env.start(_eff(f"http://127.0.0.1:{closed_port}/"), ResolvedPreconditions())

    eff = _eff("data:text/html,<button>ok</button>")
    driver = env.start(eff, ResolvedPreconditions())
    try:
        assert driver.query()
    finally:
        env.teardown(driver, eff)
