"""Scoped request headers on Firefox, added through a WebDriver BiDi connection (BE-0568).

Firefox has no CDP, and Playwright exposes no public BiDi handle, so this opens a second connection
to the Remote Agent that Firefox starts on a debugging port. BiDi pauses each hop of a redirect on
its own and lets the response stream, so it holds the scope the same way `Fetch` does on Chromium.
Two measured constraints shape the setup: Firefox answers `session.new` only while Playwright keeps
delivering events, and a context that existed when the session subscribed to network events loses
Playwright's script world, so the driver opens its scenario context after `attach`.
"""

from __future__ import annotations

import contextlib
import itertools
import json
import logging
import socket
import threading
from typing import Any
from urllib.parse import urlsplit

from ._request_headers import _DEFAULT_PORTS, RequestHeaderInjector

_logger = logging.getLogger(__name__)

_SETUP_TIMEOUT_S = 20.0


def free_port() -> int:
    """A loopback TCP port nothing listens on, for Firefox's Remote Agent."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class BidiHeaderInjector(RequestHeaderInjector):
    """The BiDi connection and handler that add a context's scoped headers to paused requests."""

    # The driver must open its scenario context after `attach` (see the module docstring).
    replaces_context = True

    def __init__(self, groups: list[Any], base_url: str, port: int) -> None:
        super().__init__(groups, base_url)
        self.port = port
        self._ws: Any = None
        self._ids = itertools.count(1)
        self._waiting: dict[int, threading.Event] = {}
        self._replies: dict[int, dict[str, Any]] = {}
        self._send_lock = threading.Lock()

    def _call(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        i = next(self._ids)
        done = threading.Event()
        self._waiting[i] = done
        with self._send_lock:
            self._ws.send(json.dumps({"id": i, "method": method, "params": params}))
        if not done.wait(_SETUP_TIMEOUT_S):
            self._waiting.pop(i, None)
            raise TimeoutError(f"BiDi {method} got no reply")
        reply = self._replies.pop(i)
        if reply.get("type") == "error":
            raise RuntimeError(f"BiDi {method}: {reply.get('message') or reply.get('error')}")
        return reply.get("result", {})  # type: ignore[no-any-return]

    def _read_loop(self) -> None:
        try:
            for raw in self._ws:
                try:
                    self._dispatch(json.loads(raw))
                except Exception as exc:  # noqa: BLE001  # a dispatch defect must not stop the reader
                    _logger.warning("BiDi message dropped: %s", exc)
        except Exception as exc:  # noqa: BLE001  # the connection closed with the browser
            _logger.debug("BiDi reader ended: %s", exc)

    def _dispatch(self, msg: dict[str, Any]) -> None:
        # `pop` with a default: the caller's timeout removes its own entry on another thread.
        waiting = self._waiting.pop(msg["id"], None) if "id" in msg else None
        if waiting is not None:
            self._replies[msg["id"]] = msg
            waiting.set()
        elif msg.get("method") == "network.beforeRequestSent":
            threading.Thread(target=self._on_blocked, args=(msg["params"],), daemon=True).start()

    def _url_patterns(self) -> list[dict[str, str]]:
        if self._patterns == ["*"]:
            return []
        out: list[dict[str, str]] = []
        for p in self._patterns:
            u = urlsplit(p.removesuffix("/*"))
            if u.hostname is None:
                continue
            entry = {"type": "pattern", "protocol": u.scheme, "hostname": u.hostname}
            # A default port is absent from the request's own URL, so naming it could make the
            # pattern miss; omitting it matches every port, and `_headers_for` still scopes by origin.
            if u.port is not None and u.port != _DEFAULT_PORTS.get(u.scheme):
                entry["port"] = str(u.port)
            if entry not in out:
                out.append(entry)
        return out

    def attach(self, browser: Any, page: Any = None) -> None:  # noqa: ARG002  # the shared signature
        """Open the session and start pausing the scoped requests.

        *page* is any page of *browser*; waiting on it keeps Playwright delivering events while
        Firefox answers the session setup.
        """
        from websockets.sync.client import connect

        self.close()
        self._reset()
        error: list[Exception] = []

        def setup() -> None:
            try:
                self._ws = connect(
                    f"ws://127.0.0.1:{self.port}/session", proxy=None, open_timeout=_SETUP_TIMEOUT_S
                )
                threading.Thread(target=self._read_loop, daemon=True).start()
                self._call("session.new", {"capabilities": {}})
                self._call("session.subscribe", {"events": ["network.beforeRequestSent"]})
                self._call(
                    "network.addIntercept",
                    {"phases": ["beforeRequestSent"], "urlPatterns": self._url_patterns()},
                )
            except Exception as exc:  # noqa: BLE001  # reported on the caller's thread
                error.append(exc)

        worker = threading.Thread(target=setup, daemon=True)
        worker.start()
        while worker.is_alive():
            page.wait_for_timeout(50) if page is not None else worker.join(0.05)
        if error:
            raise RuntimeError(f"could not open the Firefox request interceptor: {error[0]}")

    def close(self) -> None:
        """Drop the connection of a browser that is gone or replaced."""
        ws, self._ws = self._ws, None
        if ws is not None:
            with contextlib.suppress(Exception):
                ws.close()

    def _on_blocked(self, params: dict[str, Any]) -> None:
        if not params.get("isBlocked"):
            return
        req = params["request"]
        url = req["url"]
        added = self._headers_for(url)
        names = {n.lower() for n in added}
        headers = [h for h in req["headers"] if h["name"].lower() not in names]
        headers.extend(
            {"name": k, "value": {"type": "string", "value": v}} for k, v in added.items()
        )
        if added:
            self._injected.setdefault((req["method"].upper(), url), set()).update(added)
        try:
            self._call("network.continueRequest", {"request": req["request"], "headers": headers})
        except Exception as exc:  # noqa: BLE001  # whatever the BiDi call raised, the request must not leave without its header
            if self._ws is None or "no such request" in str(exc).lower():
                return  # the browser or the request is gone
            # Never let a request that should carry a header leave without it.
            self._failures.append(url)
            _logger.warning("could not add request headers to %s: %s", url, exc)
            with contextlib.suppress(Exception):
                self._call("network.failRequest", {"request": req["request"]})
