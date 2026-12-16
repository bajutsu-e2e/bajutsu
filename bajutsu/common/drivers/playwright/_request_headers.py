"""Scoped request headers on Chromium, added through the DevTools `Fetch` domain (BE-0565).

Playwright's route handler cannot hold a scope: continuing a request with headers leaks them to a
redirect target, and fulfilling each hop breaks redirects and event streams. `Fetch` pauses every
hop of a redirect on its own and lets the response stream, so a request outside the scope never
pauses and a hop that leaves the scope carries nothing. One connection on the *browser* (not a
page) also reaches popups, Service Workers, cross-origin frames, and each later context.
"""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlsplit

from bajutsu.common.scenario.models.web_context import WebHeaders, origin_of

_logger = logging.getLogger(__name__)

_DEFAULT_PORTS = {"http": 80, "https": 443}


def _patterns(groups: list[WebHeaders], base_url: str) -> list[str]:
    """The `Fetch` URL patterns that cover every scoped origin; `*` when any group scopes `all`."""
    origins: list[str] = []
    for g in groups:
        if g.scope == "all":
            return ["*"]
        base = origin_of(base_url)
        if base is not None:
            origins.append(base)
        if isinstance(g.scope, list):
            origins.extend(g.scope)
    patterns: list[str] = []
    for origin in dict.fromkeys(origins):
        parts = urlsplit(origin)
        patterns.append(f"{origin}/*")
        # A default port may be spelled out or omitted in the request's URL.
        if parts.port == _DEFAULT_PORTS.get(parts.scheme):
            host = f"[{parts.hostname}]" if ":" in (parts.hostname or "") else parts.hostname
            patterns.append(f"{parts.scheme}://{host}/*")
    return patterns


class RequestHeaderInjector:
    """The CDP connection and handler that add a context's scoped headers to paused requests."""

    def __init__(self, groups: list[WebHeaders], base_url: str) -> None:
        self._groups = groups
        self._base_origin = origin_of(base_url)
        self._patterns = _patterns(groups, base_url)
        self._session: Any = None  # set by `attach`, before the first request can pause
        # What the page cannot see of its own requests: the names added, by method and address.
        self._injected: dict[tuple[str, str], set[str]] = {}
        self._failures: list[str] = []

    # Whether the driver must open its scenario context after `attach` (BE-0568's Firefox path).
    replaces_context = False

    def close(self) -> None:
        """Nothing to release: Playwright owns the CDP session and ends it with the browser."""

    def attach(self, browser: Any, page: Any = None) -> None:  # noqa: ARG002  # the shared signature
        """Open the browser-level connection and start pausing the scoped requests."""
        self._reset()
        self._session = browser.new_browser_cdp_session()
        self._session.on("Fetch.requestPaused", self._on_paused)
        self._session.send(
            "Fetch.enable", {"patterns": [{"urlPattern": p} for p in self._patterns]}
        )

    def _reset(self) -> None:
        """Forget what the previous browser left behind.

        A replacement browser inherits nothing from the one it replaces (BE-0077's relaunch): a
        pending failure names a request of a process that is gone, and a record names an exchange
        this browser will never report.
        """
        self._failures.clear()
        self._injected.clear()

    def injected_names(self, method: str, url: str) -> list[str]:
        """The header names added to the exchange for *method* and *url*, sorted."""
        return sorted(self._injected.get((method.upper(), url), ()))

    def pop_failures(self) -> list[str]:
        """The addresses of requests the handler had to fail, since the last read (consuming)."""
        failures, self._failures = self._failures, []
        return failures

    def _headers_for(self, url: str) -> dict[str, str]:
        origin = origin_of(url)
        if origin is None:
            return {}
        added: dict[str, str] = {}
        for group in self._groups:
            if group.reaches(origin, self._base_origin):
                added.update(group.values)
        return added

    def _on_paused(self, event: dict[str, Any]) -> None:
        request = event["request"]
        url = request["url"]
        added = self._headers_for(url)
        # A page's own header of the same name is replaced, never sent twice.
        names = {n.lower() for n in added}
        headers = [
            {"name": k, "value": v} for k, v in request["headers"].items() if k.lower() not in names
        ]
        headers.extend({"name": k, "value": v} for k, v in added.items())
        session = self._session
        if added:
            self._injected.setdefault((request["method"].upper(), url), set()).update(added)
        try:
            session.send(
                "Fetch.continueRequest", {"requestId": event["requestId"], "headers": headers}
            )
        except Exception as exc:  # noqa: BLE001  # whatever the CDP call raised, the request must not leave without its header
            if "closed" in str(exc).lower():  # the page went away with the request in flight
                return
            # Never let a request that should carry a header leave without it.
            self._failures.append(url)
            _logger.warning("could not add request headers to %s: %s", url, exc)
            try:
                session.send(
                    "Fetch.failRequest", {"requestId": event["requestId"], "errorReason": "Failed"}
                )
            except Exception as fail_exc:  # noqa: BLE001  # last-resort fail of a request already reported as a failure
                _logger.debug("could not fail %s either: %s", url, fail_exc)
