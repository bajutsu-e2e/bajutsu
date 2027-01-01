"""Tests for the web (Playwright) network collector — browser-free via a fake page.

The collector turns Playwright request/response events into the same `NetworkExchange` the
`request` assertion already consumes on iOS, and fulfills scenario mocks via `page.route`. It
is exercised through a fake page that records handlers and lets the test fire events, so the
whole module is covered without launching Chromium (the same style as test_playwright).
"""

from __future__ import annotations

from typing import Any

import pytest

from bajutsu.common.assertions import evaluate_one
from bajutsu.common.drivers.web_network import WebNetworkCollector
from bajutsu.common.scenario.models.assertions import Assertion, RequestMatch
from bajutsu.common.scenario.models.mocks import Mock, MockResponse


class _FakeResponse:
    def __init__(self, status: int, headers: dict[str, str] | None = None, body: str = "") -> None:
        self.status = status
        self.headers = headers or {}
        self._body = body

    def text(self) -> str:
        return self._body


class _FakeRequest:
    def __init__(
        self,
        method: str,
        url: str,
        *,
        post_data: str | None = None,
        headers: dict[str, str] | None = None,
        response: _FakeResponse | None = None,
        failure: str | None = None,
    ) -> None:
        self.service_worker: object | None = None
        self.failure = failure
        self.method = method
        self.url = url
        self.post_data = post_data
        self.headers = headers or {}
        self._response = response

    def response(self) -> _FakeResponse | None:
        return self._response


class _FakeRoute:
    def __init__(self, request: _FakeRequest) -> None:
        self.request = request
        self.fulfilled: dict[str, Any] | None = None
        self.continued = False

    def fulfill(self, **kwargs: Any) -> None:
        self.fulfilled = kwargs

    def continue_(self) -> None:
        self.continued = True


class _FakePage:
    def __init__(self) -> None:
        self._handlers: dict[str, list[Any]] = {}
        self._routes: list[Any] = []

    def on(self, event: str, handler: Any) -> None:
        self._handlers.setdefault(event, []).append(handler)

    def route(self, pattern: str, handler: Any) -> None:
        self._routes.append(handler)

    # --- test drivers (simulate Playwright firing events) ---

    def finish(self, request: _FakeRequest) -> None:
        for handler in self._handlers.get("requestfinished", []):
            handler(request)

    def fail(self, request: _FakeRequest) -> None:
        for handler in self._handlers.get("requestfailed", []):
            handler(request)

    def route_request(self, route: _FakeRoute) -> None:
        for handler in self._routes:
            handler(route)


def test_records_a_completed_request_as_an_exchange() -> None:
    page = _FakePage()
    collector = WebNetworkCollector(page)
    page.finish(
        _FakeRequest(
            "GET",
            "https://api.test/items?q=1",
            headers={"Accept": "application/json"},
            response=_FakeResponse(200, {"Content-Type": "application/json"}, body="[]"),
        )
    )
    [ex] = collector.snapshot()
    assert ex.method == "GET"
    assert ex.url == "https://api.test/items?q=1"
    assert ex.path == "/items"  # query stripped, for matching
    assert ex.status == 200
    assert ex.mocked is False


def test_records_a_failed_request_with_its_error() -> None:
    page = _FakePage()
    collector = WebNetworkCollector(page)
    page.fail(_FakeRequest("GET", "https://api.test/down", failure="net::ERR_CONNECTION_REFUSED"))
    [ex] = collector.snapshot()
    assert ex.status is None
    assert ex.path == "/down"
    assert ex.error == "net::ERR_CONNECTION_REFUSED"


@pytest.mark.parametrize(
    "failure", ["net::ERR_ABORTED", "NS_BINDING_ABORTED", "Load request cancelled"]
)
def test_a_request_the_page_aborted_is_not_recorded(failure: str) -> None:
    page = _FakePage()
    collector = WebNetworkCollector(page)
    page.fail(_FakeRequest("GET", "https://api.test/items", failure=failure))
    assert collector.snapshot() == []


def test_a_transfer_failing_after_its_response_keeps_the_status_and_reads_no_body() -> None:
    page = _FakePage()
    collector = WebNetworkCollector(page)
    page.fail(
        _FakeRequest(
            "GET",
            "https://api.test/cut",
            response=_FakeResponse(200, body="partial"),
            failure="net::ERR_CONNECTION_RESET",
        )
    )
    [ex] = collector.snapshot()
    assert (ex.status, ex.response_body, ex.error) == (200, None, "net::ERR_CONNECTION_RESET")


class _FakePwError(Exception):
    """Stands in for a `playwright.sync_api.Error` (the web extra isn't installed in the gate)."""


def test_late_requestfinished_after_target_closed_is_dropped(
    monkeypatch: Any,
) -> None:
    # A `requestfinished` can fire while the page navigates or after the context/browser closes;
    # `response()` then raises a Playwright error (TargetClosedError). The handler must swallow it
    # and record nothing, rather than let it surface as an unhandled error on Playwright's event loop.
    monkeypatch.setattr("bajutsu.common.drivers.playwright._functions._PW_ERRORS", (_FakePwError,))
    page = _FakePage()
    collector = WebNetworkCollector(page)

    class _ClosedRequest(_FakeRequest):
        def response(self) -> _FakeResponse | None:
            raise _FakePwError("Request.response: Target page, context or browser has been closed")

    page.finish(_ClosedRequest("GET", "https://api.test/late"))
    assert collector.snapshot() == []


def test_non_playwright_error_in_on_finished_propagates(monkeypatch: Any) -> None:
    # Only Playwright's own error family is treated as a benign teardown; a genuine bug must fail
    # loudly (prime directive 2) rather than be silently dropped from the collector.
    monkeypatch.setattr("bajutsu.common.drivers.playwright._functions._PW_ERRORS", (_FakePwError,))
    page = _FakePage()
    WebNetworkCollector(page)

    class _BuggyRequest(_FakeRequest):
        def response(self) -> _FakeResponse | None:
            raise ValueError("a real driver bug, not a closed target")

    with pytest.raises(ValueError, match="real driver bug"):
        page.finish(_BuggyRequest("GET", "https://api.test/boom"))


def test_snapshot_timed_and_clear() -> None:
    page = _FakePage()
    collector = WebNetworkCollector(page)
    page.finish(_FakeRequest("GET", "https://api.test/a", response=_FakeResponse(200)))
    assert len(collector.snapshot_timed()) == 1
    assert all(isinstance(t, float) for _, t in collector.snapshot_timed())
    collector.clear()
    assert collector.snapshot() == []


def test_mock_fulfills_a_matching_request_and_marks_it_mocked() -> None:
    page = _FakePage()
    mock = Mock(
        match=RequestMatch(method="POST", urlMatches="api.test/login"),
        respond=MockResponse(status=418, headers={"X-T": "1"}, body="no"),
    )
    collector = WebNetworkCollector(page, mocks=[mock])
    route = _FakeRoute(_FakeRequest("POST", "https://api.test/login", post_data="{}"))
    page.route_request(route)
    assert route.fulfilled is not None
    assert route.fulfilled["status"] == 418
    assert route.continued is False
    # the fulfilled response then completes; the recorded exchange is flagged mocked
    route.request._response = _FakeResponse(418, {"X-T": "1"}, body="no")
    page.finish(route.request)
    [ex] = collector.snapshot()
    assert ex.mocked is True
    assert ex.status == 418


def test_mock_lets_an_unmatched_request_continue() -> None:
    page = _FakePage()
    mock = Mock(match=RequestMatch(path="/login"), respond=MockResponse(status=200))
    collector = WebNetworkCollector(page, mocks=[mock])
    route = _FakeRoute(_FakeRequest("GET", "https://api.test/items"))
    page.route_request(route)
    assert route.continued is True
    assert route.fulfilled is None
    assert collector.snapshot() == []  # a continued request isn't recorded until it finishes


def test_mock_ignores_status_in_the_matcher_like_ios() -> None:
    # `status` does not apply to mock matching (parity with iOS BajutsuKit): a mock that pins a
    # response `status` still matches on its request-side path, rather than never matching because
    # the outgoing request has no status yet.
    page = _FakePage()
    mock = Mock(
        match=RequestMatch(path="/login", status=200),
        respond=MockResponse(status=201),
    )
    WebNetworkCollector(page, mocks=[mock])
    route = _FakeRoute(_FakeRequest("GET", "https://api.test/login"))
    page.route_request(route)
    assert route.fulfilled is not None and route.fulfilled["status"] == 201


def test_mock_honors_delay_ms_before_fulfilling() -> None:
    # delayMs is an author-requested latency injection (implemented on iOS); web honors it too. The
    # wait goes through the page, which keeps delivering events while the response is held.
    waits: list[tuple[float, bool]] = []
    page = _FakePage()
    mock = Mock(match=RequestMatch(path="/slow"), respond=MockResponse(delayMs=50.0))
    route = _FakeRoute(_FakeRequest("GET", "https://api.test/slow"))
    page.wait_for_timeout = lambda ms: waits.append((ms, route.fulfilled is None))  # type: ignore[attr-defined]
    WebNetworkCollector(page, mocks=[mock])
    page.route_request(route)
    assert route.fulfilled is not None
    assert waits == [(50.0, True)]


def test_a_delayed_mock_response_is_dropped_when_the_page_closes(monkeypatch: Any) -> None:
    monkeypatch.setattr("bajutsu.common.drivers.playwright._functions._PW_ERRORS", (_FakePwError,))
    page = _FakePage()

    def closed(ms: float) -> None:
        raise _FakePwError("Page.wait_for_timeout: Target page has been closed")

    page.wait_for_timeout = closed  # type: ignore[attr-defined]
    mock = Mock(match=RequestMatch(path="/slow"), respond=MockResponse(delayMs=50.0))
    route = _FakeRoute(_FakeRequest("GET", "https://api.test/slow"))
    WebNetworkCollector(page, mocks=[mock])
    page.route_request(route)  # must not raise on Playwright's event loop
    assert route.fulfilled is None


def test_a_delayed_mock_fulfil_fault_is_not_swallowed(monkeypatch: Any) -> None:
    # A response that never arrives leaves the page waiting, so the cause has to surface.
    monkeypatch.setattr("bajutsu.common.drivers.playwright._functions._PW_ERRORS", (_FakePwError,))
    page = _FakePage()
    page.wait_for_timeout = lambda ms: None  # type: ignore[attr-defined]
    mock = Mock(match=RequestMatch(path="/slow"), respond=MockResponse(delayMs=50.0))
    route = _FakeRoute(_FakeRequest("GET", "https://api.test/slow"))

    def rejected(**kwargs: Any) -> None:
        raise _FakePwError("Route is already handled!")

    route.fulfill = rejected  # type: ignore[method-assign]
    WebNetworkCollector(page, mocks=[mock])
    with pytest.raises(_FakePwError, match="already handled"):
        page.route_request(route)


def test_request_assertion_passes_over_web_collected_exchanges() -> None:
    # The deterministic `request` assertion runs unchanged over the web collector's snapshot.
    page = _FakePage()
    collector = WebNetworkCollector(page)
    page.finish(_FakeRequest("POST", "https://api.test/login", response=_FakeResponse(200)))
    assertion = Assertion(request=RequestMatch(method="POST", pathMatches="login", count=1))
    result = evaluate_one([], assertion, collector.snapshot())
    assert result.ok is True


class _FailedRequest(_FakeRequest):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.failure = "net::ERR_ABORTED"


def _fail(page: _FakePage, request: _FakeRequest) -> None:
    for handler in page._handlers["requestfailed"]:
        handler(request)


@pytest.mark.parametrize(
    ("method", "response"),
    [
        ("GET", _FakeResponse(204)),
        ("HEAD", _FakeResponse(200)),
        ("GET", _FakeResponse(200, {"content-length": "0"})),
    ],
)
def test_bodiless_response_reported_as_failed_is_recorded(
    method: str, response: _FakeResponse
) -> None:
    page = _FakePage()
    collector = WebNetworkCollector(page)
    _fail(page, _FailedRequest(method, "https://api.test/x", response=response))
    assert [ex.status for ex in collector.snapshot()] == [response.status]


def test_empty_mock_reported_as_failed_is_recorded() -> None:
    page = _FakePage()
    mock = Mock(match=RequestMatch(path="/x"), respond=MockResponse(status=200))
    collector = WebNetworkCollector(page, [mock])
    request = _FailedRequest("POST", "https://api.test/x", response=_FakeResponse(200))
    page.route_request(_FakeRoute(request))
    _fail(page, request)
    [ex] = collector.snapshot()
    assert ex.mocked is True


@pytest.mark.parametrize("response", [None, _FakeResponse(200)])
def test_other_failed_requests_are_not_recorded(response: _FakeResponse | None) -> None:
    page = _FakePage()
    collector = WebNetworkCollector(page)
    _fail(page, _FailedRequest("GET", "https://api.test/x", response=response))
    assert collector.snapshot() == []


@pytest.mark.parametrize("raised", [_FakePwError("closed"), ValueError("a real driver bug")])
def test_an_aborted_request_whose_response_is_unavailable(
    monkeypatch: Any, raised: Exception
) -> None:
    # A closed target drops the event; anything else still fails loudly (prime directive 2).
    monkeypatch.setattr("bajutsu.common.drivers.playwright._functions._PW_ERRORS", (_FakePwError,))
    page = _FakePage()
    collector = WebNetworkCollector(page)

    class _Unavailable(_FailedRequest):
        def response(self) -> _FakeResponse | None:
            raise raised

    request = _Unavailable("GET", "https://api.test/x")
    if isinstance(raised, _FakePwError):
        _fail(page, request)
    else:
        with pytest.raises(ValueError, match="real driver bug"):
            _fail(page, request)
    assert collector.snapshot() == []


def test_a_body_that_cannot_be_read_is_recorded_as_absent() -> None:
    class _Unreadable(_FakeResponse):
        def text(self) -> str:
            raise ValueError("binary body")

    page = _FakePage()
    collector = WebNetworkCollector(page)
    page.finish(_FakeRequest("GET", "https://api.test/bin", response=_Unreadable(200)))
    assert [ex.response_body for ex in collector.snapshot()] == [None]


def test_the_web_collector_has_no_screen_transitions_and_nothing_to_stop() -> None:
    collector = WebNetworkCollector(_FakePage())
    collector.stop()
    assert collector.transitions_snapshot_timed() == []


def test_observes_and_mocks_the_whole_context_when_one_is_given() -> None:
    page, context = _FakePage(), _FakePage()
    mock = Mock.model_validate({"match": {"path": "/api"}, "respond": {"body": "x"}})
    collector = WebNetworkCollector(page, [mock], context=context)
    assert page._handlers == {} and page._routes == []
    context.finish(_FakeRequest("GET", "https://api.test/popup", response=_FakeResponse(200, {})))
    assert [ex.path for ex in collector.snapshot()] == ["/popup"]
    assert len(context._routes) == 1


def test_a_service_worker_request_is_neither_recorded_nor_mocked() -> None:
    page = _FakePage()
    mock = Mock.model_validate({"match": {"path": "/api"}, "respond": {"body": "x"}})
    collector = WebNetworkCollector(page, [mock])
    request = _FakeRequest("GET", "https://api.test/api", response=_FakeResponse(200, {}))
    request.service_worker = object()
    route = _FakeRoute(request)
    page.route_request(route)
    page.finish(request)
    assert route.continued is True and route.fulfilled is None
    assert collector.snapshot() == []
