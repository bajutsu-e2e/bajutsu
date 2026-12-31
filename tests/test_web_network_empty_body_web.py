"""Chromium's event for a bodiless response the page never reads, which only a browser shows."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from bajutsu.common.drivers.web_network import WebNetworkCollector
from bajutsu.common.scenario.models.assertions import RequestMatch
from bajutsu.common.scenario.models.mocks import Mock, MockResponse


@pytest.fixture
def page() -> Iterator[Any]:
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        yield browser.new_page()
        browser.close()


@pytest.mark.web
def test_unread_empty_mock_is_recorded(page: Any) -> None:
    mocks = [
        Mock(match=RequestMatch(path="/empty"), respond=MockResponse(status=200)),
        Mock(match=RequestMatch(path="/none"), respond=MockResponse(status=204)),
    ]
    collector = WebNetworkCollector(page, mocks)
    # Registered last so it answers the document ahead of the collector's own route.
    page.route("**/", lambda route: route.fulfill(content_type="text/html", body="<p>app</p>"))
    page.goto("http://app.test/")
    page.evaluate("async () => { await fetch('/empty'); await fetch('/none') }")
    deadline = 50
    while not {"/empty", "/none"} <= {ex.path for ex in collector.snapshot()} and deadline:
        page.wait_for_timeout(100)  # delivers events; a condition poll, not a settle pause
        deadline -= 1
    got = {ex.path: (ex.status, ex.mocked) for ex in collector.snapshot()}
    assert got["/empty"] == (200, True)
    assert got["/none"] == (204, True)
