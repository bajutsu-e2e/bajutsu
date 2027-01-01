"""Web network observation — the Playwright-side collector and mock stubbing.

The iOS path ([`network.py`](network.py)) observes traffic out-of-process: the app POSTs each
exchange to an HTTP receiver. The web has it natively — Playwright sees every request the page
makes — so this collector hooks the browser context's `requestfinished` and `requestfailed` events
(every page in it, popups included) into the
*same* `NetworkExchange` model and satisfies the same `Collector` protocol, so the `request`
assertion, evidence writer, and run loop drive web traffic unchanged.

Mocks (`scenario.mocks`) are fulfilled in-process via the context's `route`: a matching outgoing request
gets the canned response (no live server) instead of going out, and is recorded with
`mocked=True`. Matching reuses the deterministic request matcher, so a mock matches exactly what
a `request` assertion would. No model is consulted anywhere — prime directive #1 holds.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from bajutsu.common.assertions import match_request
from bajutsu.common.evidence.network import NetworkExchange, ScreenTransition
from bajutsu.common.evidence.redaction import PLACEHOLDER

if TYPE_CHECKING:
    from bajutsu.common.scenario.models.assertions import RequestMatch
    from bajutsu.common.scenario.models.mocks import Mock, MockResponse

_logger = logging.getLogger(__name__)

# The failure texts of a request the page itself cancelled: Chromium, Firefox, WebKit.
ABORTED_FAILURE_PATTERN = "ERR_ABORTED|NS_BINDING_ABORTED|cancelled"


class WebNetworkCollector:
    """Collects the browser context's network exchanges and fulfills mocks, satisfying `Collector`.

    Holds each exchange with the monotonic time it completed (like `NetworkCollector`), so the
    report can place it on the scenario timeline. Unlike the iOS collector — whose HTTP-server
    thread races the run loop and so needs a lock — Playwright's sync events fire on the run
    thread, so there is no concurrent reader and no lock is needed.
    """

    def __init__(
        self,
        page: Any,
        mocks: list[Mock] | None = None,
        now: Callable[[], float] = time.monotonic,
        injected: Callable[[str, str], list[str]] | None = None,
        context: Any = None,
    ) -> None:
        self._items: list[tuple[NetworkExchange, float]] = []
        self._now = now
        self._page = page
        self._mocks = mocks or []
        # The header names the driver added to a request, by method and address (BE-0565).
        self._injected = injected
        # Requests fulfilled from a mock, by identity, so `requestfinished` records them as mocked.
        self._mocked: set[int] = set()
        # Those of them whose mock sends no body, which no response header reveals afterwards.
        self._mocked_empty: set[int] = set()
        # The context also covers popups and new tabs; an injected test page has no context.
        source = page if context is None else context
        source.on("requestfinished", self._on_finished)
        source.on("requestfailed", self._on_failed)
        if self._mocks:
            source.route("**/*", self._on_route)

    # --- Collector protocol ---

    def snapshot(self) -> list[NetworkExchange]:
        return [ex for ex, _ in self._items]

    def snapshot_timed(self) -> list[tuple[NetworkExchange, float]]:
        return list(self._items)

    def transitions_snapshot_timed(self) -> list[tuple[ScreenTransition, float]]:
        # Web has no screen-transition observer (BE-0310 is iOS-only); the readiness gate and the
        # `settled` wait fall back to tree-diff polling here, same as before this item.
        return []

    def clear(self) -> None:
        self._items.clear()
        self._mocked.clear()
        self._mocked_empty.clear()

    def stop(self) -> None:
        # Handlers live on the browser context; closing the driver disposes it, so there is nothing to tear
        # down here. Defined to satisfy the protocol (the iOS collector stops an HTTP server).
        pass

    # --- Playwright event handlers ---

    def _on_finished(self, request: Any) -> None:
        self._record(request)

    def _on_failed(self, request: Any) -> None:
        """Keep a request that got no complete response (refused, reset).

        A request the page aborted is dropped: whether the cancel beats the transport is a race, so
        counting it would let a `request` assertion's verdict change between runs. A bodiless
        response the page never reads ends the same way in Chromium, and that one is complete.
        It is recorded even if the page did cancel it: with nothing left to transfer, a cancel
        after the headers is a cancel after completion, which keeps any request recorded.
        """
        error = request.failure or "request failed"
        if re.search(ABORTED_FAILURE_PATTERN, error) is None:
            self._record(request, error=error)
        elif error == "net::ERR_ABORTED" and self._is_bodiless(request):
            self._record(request)

    def _is_bodiless(self, request: Any) -> bool:
        """Whether a response arrived with nothing left to transfer."""
        response = _response_or_gone(request)
        if response is _TARGET_GONE:
            return False
        return response is not None and (
            request.method == "HEAD"
            or response.status in (204, 205, 304)
            or dict(response.headers or {}).get("content-length") == "0"
            or id(request) in self._mocked_empty
        )

    def _record(self, request: Any, error: str | None = None) -> None:
        if _from_service_worker(request):
            return
        response = _response_or_gone(request)
        if response is _TARGET_GONE:
            return
        mocked = id(request) in self._mocked
        fields = _request_fields(request)
        # A mocked request never left the browser, so it carries nothing Bajutsu added.
        names = self._injected(request.method, request.url) if self._injected and not mocked else []
        if names:
            fields["requestHeaders"] = {
                **fields["requestHeaders"],
                **dict.fromkeys(names, PLACEHOLDER),
            }
            fields["injectedHeaders"] = names
        exchange = NetworkExchange(
            **fields,
            status=response.status if response is not None else None,
            responseHeaders=dict(response.headers or {}) if response is not None else {},
            # A failed transfer has no complete body to read.
            responseBody=None if error is not None else _body(response),
            mocked=mocked,
            error=error,
        )
        self._items.append((exchange, self._now()))

    def _on_route(self, route: Any) -> None:
        request = route.request
        if _from_service_worker(request):
            route.continue_()
            return
        probe = NetworkExchange(**_request_fields(request))
        for mock in self._mocks:
            if _mock_matches(probe, mock.match):
                self._mocked.add(id(request))
                if not mock.respond.body:
                    self._mocked_empty.add(id(request))
                if mock.respond.delay_ms:
                    self._fulfill_later(route, mock.respond)
                else:
                    _fulfill(route, mock.respond)
                return
        route.continue_()

    def _fulfill_later(self, route: Any, respond: MockResponse) -> None:
        """Answer *route* once its `delayMs` has passed, without holding up other events.

        An author-requested latency (part of the mock DSL), not a synchronization wait.
        `wait_for_timeout` yields to Playwright's event loop, where a `time.sleep` would stall it:
        the page keeps running and each delayed response has its own deadline. Events arrive only
        inside a Playwright call, so the driver reports `pumps_events` while a mock has a delay.
        """
        from bajutsu.common.drivers.playwright import _playwright_error_types

        try:
            self._page.wait_for_timeout(respond.delay_ms)
        except _playwright_error_types() as exc:
            # The page closed before the response was due.
            _logger.debug("delayed mock response not delivered: %s", exc, exc_info=True)
            return
        # Outside the `try`: a fulfil fault leaves the page waiting, so it must surface.
        _fulfill(route, respond)


def _from_service_worker(request: Any) -> bool:
    """Whether a Service Worker made the request, which only the context-wide events report.

    Counting it would record a page request the worker forwards twice.
    """
    return getattr(request, "service_worker", None) is not None


_TARGET_GONE = object()


def _response_or_gone(request: Any) -> Any:
    """The request's response, `None` when it has none, `_TARGET_GONE` for a late event.

    A `requestfinished` / `requestfailed` can still fire while the page is navigating or after the
    context/browser has closed; `response()` then raises a Playwright error (e.g. TargetClosedError),
    and there is no exchange to observe. Narrowed to Playwright's own error family (the recognition
    `_wedge_guard` uses) so a genuine bug still fails loudly (prime directive 2).
    """
    try:
        return request.response()
    except Exception as exc:
        from bajutsu.common.drivers.playwright import _playwright_error_types

        if not isinstance(exc, _playwright_error_types()):
            raise
        _logger.debug("request.response() unavailable (target closing?): %s", exc, exc_info=True)
        return _TARGET_GONE


def _fulfill(route: Any, respond: MockResponse) -> None:
    route.fulfill(status=respond.status, headers=respond.headers, body=respond.body or "")


def _mock_matches(probe: NetworkExchange, match: RequestMatch) -> bool:
    """Whether an outgoing request matches a mock, on its **request-side** fields only.

    `status` / `count` don't apply to mock matching (the iOS BajutsuKit matcher ignores them), so
    they are stripped first — otherwise a mock with `status` set would never match here (the probe
    has no status yet) and behave differently than on iOS. The loader refuses a mock `match` with
    no request-side criterion (`Mock`), so one that would match every request never reaches here.
    """
    request_side = match.model_copy(update={"status": None, "count": None})
    return match_request(probe, request_side)


def _request_fields(request: Any) -> dict[str, Any]:
    """The request-side `NetworkExchange` fields, shared by observation and mock matching."""
    return {
        "method": request.method,
        "url": request.url,
        "path": urlparse(request.url).path,
        "requestHeaders": dict(request.headers or {}),
        "requestBody": request.post_data,
    }


def _body(response: Any) -> str | None:
    """The response body as text, best-effort (a body may be unavailable or binary)."""
    if response is None:
        return None
    try:
        return str(response.text())
    except Exception as exc:  # noqa: BLE001  # a body Playwright cannot read is routine and recorded as absent
        # Debug, not warning: a missing/binary body is routine. The log keeps a real driver
        # fault distinguishable from "no body" instead of both vanishing into None.
        _logger.debug("response body unavailable: %s", exc, exc_info=True)
        return None
