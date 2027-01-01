"""The web driver: Playwright behind the common `Driver` seam."""

from __future__ import annotations

import contextlib
import json
import logging
import shutil
import time
from collections.abc import Callable, Sequence
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import urljoin

from bajutsu.common.backend_cli import simctl
from bajutsu.common.drivers import base
from bajutsu.common.drivers.actuation import Actuation, ActuationLog, Drained
from bajutsu.common.drivers.base import _collapse_identical_duplicates
from bajutsu.common.drivers.dom import (
    DEFAULT_ID_ATTRIBUTES,
    ID_ATTRIBUTES_DEFAULT_JS,
    ID_OF_JS,
    NAME_OF_JS,
    parse_css_attribute_matches,
    parse_css_matches,
    parse_dom,
    parse_dom_with_attributes,
)
from bajutsu.common.evidence import intervals
from bajutsu.common.scenario.models.web_context import WebContext

from . import _full_page
from ._bidi_headers import BidiHeaderInjector, free_port
from ._frame_scope import _FrameScope
from ._functions import (
    _add_cookies,
    _attached_frames,
    _device_context_kwargs,
    _id_args,
    _iframe_elements,
    _iframe_records,
    _is_browser_fault,
    _is_capture_failure,
    _is_context_destroyed,
    _is_main_frame,
    _is_playwright_timeout,
    _nav_reason,
    _page_address,
    _playwright_error_types,
    _rotate_point,
    _size_context_kwargs,
    _start_browser,
    _storage_state_kwargs,
    _wedge_guard,
    attribute_query_script,
    css_attribute_script,
    css_query_script,
    file_input_script,
    query_script,
    tagged_attribute_script,
    tagged_query_script,
)
from ._hit_result import _HitResult
from ._page import _HandlePage, _Page
from ._request_headers import RequestHeaderInjector
from ._shared import Starter

_logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from bajutsu.common.drivers.web_network import WebNetworkCollector
    from bajutsu.common.scenario.models.mocks import Mock

# `getBoundingClientRect` reports CSS pixels, so that is the space stamped on this backend's actuation
# records — a coordinate only means something alongside its unit.
_UNIT = "cssPixel"

# Page events kept per step for evidence.
_PAGE_EVENT_LIMIT = 20

# Issue #2432: a screenshot or a page script issued between a navigating click and the navigation's
# commit never returns or loses its document, while the same call against the new page succeeds. The
# first screenshot attempt is cut short so the race costs seconds, not the 30 s default; the last
# attempt keeps that default, so a genuinely slow capture fails no sooner than it did before, and at
# most one short attempt plus one document wait (10 s) later.
_SHOT_ATTEMPT_TIMEOUTS_MS: tuple[float | None, ...] = (5_000, None)
_QUERY_ATTEMPTS = 3
# A full-page capture's own ladder (BE-0536): the first attempt keeps Playwright's default limit
# instead of the viewport's 5 s cut, which a large page's capture and encode would blow every time.
_FULL_PAGE_ATTEMPT_TIMEOUTS_MS: tuple[float | None, ...] = (None, None)
# How long to wait for the new document between attempts. A load that outlasts it is not an error
# here: the retry itself reports whatever is still wrong. A `wait` step's poll can overrun its own
# deadline by this bound per retry, which is still better than the wedge it replaces.
_DOCUMENT_WAIT_MS = 5_000
# Lets the page run one frame and the task queued behind it, so a navigation an input scheduled (a
# form submit, a click handler assigning `location`) has sent its request before the driver next
# reads the page; the request event then tells the driver to wait for the commit instead of racing it
# (issue #2432). Capped, because a page that never paints (a throttled tab) must not hold the step.
_SETTLE_JS = (
    "new Promise(r => { requestAnimationFrame(() => setTimeout(r, 0)); setTimeout(r, 100); })"
)

# Names whatever `elementFromPoint` hit, the same way for the element check and the `<iframe>` check.
# `idOf` reads the target's id attributes from `idAttrs`, which the enclosing script has in scope.
_DESCRIBE_COVER_JS = (
    f"{ID_OF_JS}"
    "const describe = (node) => {"
    "  const r = node.getBoundingClientRect();"
    "  const testid = idOf(node);"
    "  const cover = testid || (node.tagName.toLowerCase() + (node.id ? '#' + node.id : ''));"
    "  return {ok: false, cover: cover, rect: [r.x, r.y, r.width, r.height], viaLabel: false};"
    "};"
)

# What the browser treats as interactive content inside a `<label>`: a click on one of these runs that
# element's own action and is not forwarded to the label's control, so a hit on it is a cover even
# inside the target's own label (BE-0523). The ARIA roles are kept too: a scripted widget behaves the
# same way to the user, and counting it as a cover can only refuse a tap, never pass a false one.
_INTERACTIVE_SELECTOR = (
    "a[href], button, input, select, textarea, summary, [role=button], [role=link], [role=tab], "
    "[role=menuitem], [role=menuitemcheckbox], [role=menuitemradio], [role=option], "
    "[role=checkbox], [role=radio], [role=switch], [role=combobox], [role=listbox], "
    "[role=slider], [role=spinbutton], [role=textbox], [role=searchbox]"
)

# Whether a point in an `<iframe>`'s owner document lands on that iframe, not on a cover above it.
_HOST_HIT_JS = (
    "(host, [x, y, idAttrs = ['data-testid']]) => {"
    f"{_DESCRIBE_COVER_JS}"
    "if (x < 0 || y < 0 || x >= window.innerWidth || y >= window.innerHeight) "
    "return {ok: true, cover: null, rect: null, offscreen: true};"
    "let hit = document.elementFromPoint(x, y);"
    # `elementFromPoint` stops at a shadow host, so an iframe inside a shadow root (which Playwright's
    # frame tree does list) would always read as covered by its own host without descending.
    "while (hit && hit !== host && hit.shadowRoot) {"
    "  const inner = hit.shadowRoot.elementFromPoint(x, y);"
    "  if (!inner || inner === hit) break;"
    "  hit = inner;"
    "}"
    "if (!hit) return {ok: false, cover: null, rect: null};"
    "return hit === host ? {ok: true, cover: null, rect: null} : describe(hit);"
    "}"
)

# BE-0525: resolve a `css` point-action target against the page itself, in one script, so the count,
# the rect, and the hit check all read the same DOM. An element counts only when it renders: not
# `display: none`, not `visibility: hidden` (the element query's own filter), and with width *and*
# height above zero (stricter than that filter, so the count agrees with Playwright's `visible`,
# which the generated locator filters on). The hit check compares the hit against the matched node
# itself (`target.contains(hit)`): an icon-only target has no name for `_point_hits`'s rect-and-label
# fallback, under which an overlay sized exactly to it would pass. Unlike `_point_hits`, a center
# outside the viewport is not reported as hit: a click there lands on nothing, and a `scroll` step
# cannot name a `css` target to bring it in, so the tap must fail rather than pass having done
# nothing. `reason` tells the failure message which of the three misses it was.
_CSS_RESOLVE_JS = (
    "(sel, idAttrs = ['data-testid']) => {"
    f"{_DESCRIBE_COVER_JS}"
    "let nodes;"
    "try { nodes = document.querySelectorAll(sel); }"
    "catch (e) { return {error: String((e && e.message) || e)}; }"
    "const shown = [];"
    "for (const node of nodes) {"
    "  const s = getComputedStyle(node);"
    "  if (s.display === 'none' || s.visibility === 'hidden') continue;"
    "  const r = node.getBoundingClientRect();"
    "  if (r.width > 0 && r.height > 0) shown.push(node);"
    "}"
    "if (shown.length !== 1) return {count: shown.length};"
    "const target = shown[0];"
    "const r = target.getBoundingClientRect();"
    "const frame = [r.x, r.y, r.width, r.height];"
    "const x = r.x + r.width / 2, y = r.y + r.height / 2;"
    "if (x < 0 || y < 0 || x >= window.innerWidth || y >= window.innerHeight) "
    "return {count: 1, frame: frame, ok: false, reason: 'offscreen', cover: null, rect: null};"
    "if (getComputedStyle(target).pointerEvents === 'none') "
    "return {count: 1, frame: frame, ok: false, reason: 'pointerEvents', cover: null, rect: null};"
    "const hit = document.elementFromPoint(x, y);"
    "if (!hit) return {count: 1, frame: frame, ok: false, reason: 'noHit', cover: null, rect: null};"
    "if (target.contains(hit)) return {count: 1, frame: frame, ok: true, cover: null, rect: null};"
    "return Object.assign({count: 1, frame: frame, reason: 'covered'}, describe(hit));"
    "}"
)

# The driver omits the id-attribute argument for the default list, so each page script's own default
# has to be that list (`QUERY_JS` is guarded the same way in `dom.py`).
assert f"idAttrs = {ID_ATTRIBUTES_DEFAULT_JS}]" in _HOST_HIT_JS
assert f"idAttrs = {ID_ATTRIBUTES_DEFAULT_JS}) => {{" in _CSS_RESOLVE_JS


def _css_miss(result: dict[str, Any]) -> str:
    """Why a single `css` match could not be clicked, as the failure message words it."""
    reason = result.get("reason")
    if reason == "offscreen":
        x, y, w, h = result["frame"]
        return (
            f"its center ({x + w / 2:g}, {y + h / 2:g}) stayed outside the viewport"
            " (scroll the page first)"
        )
    if reason == "pointerEvents":
        return "it has `pointer-events: none`, so a click at its center never reaches it"
    if reason == "noHit":
        return "nothing rendered at its center"
    cover = result.get("cover")
    named = f" ({cover!r} at {tuple(result['rect'])})" if cover is not None else ""
    return f"stayed covered by another element{named}"


# How long a `css` point action waits for its target when the step names no `timeout` (BE-0525).
CSS_TAP_TIMEOUT_DEFAULT_S = 10.0
# The css poll's first and longest gap: short enough that a target appearing mid-wait is tapped
# promptly, capped so a long timeout does not hammer the page.
_CSS_POLL_INIT_S = 0.05
_CSS_POLL_MAX_S = 0.5


# Whether the page reports the requested viewport (BE-0528), the condition `set_viewport` waits on.
_VIEWPORT_IS_JS = "([w, h]) => window.innerWidth === w && window.innerHeight === h"


def _as_tagged_inputs(elements: list[base.Element], sel: base.Selector) -> list[base.Element]:
    """The file-input records as their own tagged mirrors when `sel` names a `tag` (BE-0577).

    Every record is an `<input>`, so the same dicts serve as the page layer and the tagged one, and
    the caller's identity lookup back to the record still holds.
    """
    if not base.selector_has_tag(sel):
        return elements
    for e in elements:
        e["tag"] = "input"
        e["tagOnly"] = True
    return base.TaggedElements(elements)


# Why a scroll is refused on a mobile WebKit target, at preflight and as the driver's backstop.
SCROLL_UNSUPPORTED = (
    "a mobile WebKit context cannot scroll (Playwright refuses the wheel there, and touch "
    "synthesis needs Chromium); use a Chromium-based browser kind or a desktop emulate"
)


class PlaywrightDriver:
    """Driver implementation for the web via Playwright."""

    name = "playwright"
    # Playwright's own `record_video_dir` always writes Matroska/WebM (VP8/VP9), regardless of the
    # target platform — unlike simctl/adb, which produce real ISO base media (mp4). The device pool
    # reads this to reserve the scenario video's artifact under its actual extension (BE-0331).
    video_extension = "webm"

    def __init__(
        self,
        base_url: str,
        *,
        headless: bool = True,
        browser: str = "chromium",
        device_mode: str = "desktop",
        viewport: tuple[int, int] | None = None,
        device_scale_factor: float | None = None,
        id_attributes: Sequence[str] = DEFAULT_ID_ATTRIBUTES,
        page: _Page | None = None,
        starter: Starter | None = None,
        record_video_dir: Path | None = None,
        web_context: WebContext | None = None,
    ) -> None:
        self._base_url = base_url
        # The cookies and storage state every context starts from (BE-0529), kept so a reset or a
        # relaunch re-applies them: a fresh context keeps the identity of the one it replaces.
        self._web_context = web_context
        # The scoped request headers (BE-0565): a CDP handler on the browser, re-attached to every
        # browser this driver starts. None when the context carries no headers.
        groups = web_context.header_groups() if web_context is not None else []
        # Firefox has no CDP, so it takes a BiDi connection on a debugging port (BE-0568).
        self._headers: RequestHeaderInjector | None
        bidi_port: int | None = None
        if not groups:
            self._headers = None
        elif browser == "firefox":
            bidi_port = free_port()
            self._headers = BidiHeaderInjector(groups, base_url, bidi_port)
        else:
            self._headers = RequestHeaderInjector(groups, base_url)
        # Kept so a wedged browser can be relaunched in place (BE-0077): the same starter + headless
        # mode build the replacement process. An explicit `starter` (the test seam) wins; otherwise
        # build one for the requested engine so relaunch() rebuilds the *same* engine (BE-0076) and
        # the *same* device emulation (BE-0228).
        self._headless = headless
        self._browser_kind = browser
        # The HTML attributes that name an element, in priority order (BE-0543): the page query, the
        # hit test, and the cover naming all read the same list, so they cannot disagree on an id.
        self._id_attributes = tuple(id_attributes)
        # Whether `query()` also reads the tagged layer (BE-0577). Set once per scenario by the
        # runner and kept across a page rebind, so a relaunch mid-scenario keeps reading it.
        self._tagged_reads = False
        # Whether the last read left a visible iframe out; `query()` marks the snapshot with it.
        self._unread_iframe = False
        # The device mode (BE-0228) every context is created with; resolved against the live pw's
        # `devices` registry, cached so reset/relaunch re-apply the identical descriptor.
        self._device_mode = device_mode
        self._device_kwargs: dict[str, Any] | None = None
        # The target's explicit size (BE-0528), applied to every context alike, so a reset or a
        # relaunch starts at the target's size rather than wherever a `setViewport` left the page.
        self._size_kwargs = _size_context_kwargs(viewport, device_scale_factor)
        self._starter = (
            starter
            if starter is not None
            else _start_browser(
                browser, device_mode, viewport, device_scale_factor, web_context, bidi_port
            )
        )
        # When set, contexts are created with Playwright's record_video_dir so the whole scenario is
        # filmed (BE-0054); the `video` interval finalizes and collects it. None = no recording.
        self._record_video_dir = record_video_dir
        # time.monotonic() when the current recording context was created, for the runner to anchor
        # step/network report timestamps to instead of scenario_start; None until a recording
        # context exists. Context-creation latency is negligible next to a subprocess spawn's, so
        # this needs no confirmation poll (unlike the simctl/adb interval providers).
        self._video_true_start: float | None = None
        # Every page a recording context opened: Playwright films each one into its own file.
        self._recorded_pages: list[Any] = []
        self._pw: Any = None
        self._browser: Any = None
        self._context: Any = None  # current BrowserContext (web); closed + replaced on each reset
        # What this driver actually actuated, drained per step by the run loop.
        self._actuations = ActuationLog()
        self._cdp: Any = None  # lazily-opened CDP session for multi-touch synthesis
        self._delays_mocks = False  # whether the scenario's mocks hold a response back
        # Deterministic web health / dialog signals the crawl reads (BE-0066): an uncaught JS
        # exception, a 4xx/5xx main-frame navigation, and a JS dialog are all machine facts — no
        # model is consulted. A JS dialog blocks the page until handled, so it is auto-dismissed by
        # a fixed policy and merely recorded. `_bind` clears these buffers and registers the
        # handlers for the current page (a fresh context or a relaunched browser rebinds the same).
        self._page_errors: list[str]
        self._last_nav_status: int | None
        self._dialogs: list[str]
        # Navigation tracking for issue #2432: an input actuation arms `_input_since_read`, and a
        # main-frame navigation request sets `_navigation_pending` until that frame commits.
        self._input_since_read: bool
        self._navigation_pending: bool
        self._page: _Page
        try:
            if page is None:  # not a test injection: start a real browser process
                self._pw, self._browser, self._context, page = self._starter(headless)
                page = self._attach_headers(page)
                # The starter's context has no recording; if a video dir is configured, swap it for a
                # recording context so the very first scenario is filmed too.
                if self._record_video_dir is not None and self._browser is not None:
                    with contextlib.suppress(*_playwright_error_types()):
                        self._context.close()
                    self._context = self._new_context()
                    page = self._context.new_page()
                    self._video_true_start = time.monotonic()
            self._bind(page)
        except BaseException:
            # A half-built driver is unreachable by the caller, so release what it acquired here.
            try:
                self.close()
            except Exception:  # noqa: BLE001  # the start error must stay the one raised
                _logger.warning("closing the browser after a failed start failed", exc_info=True)
            raise

    def _attach_headers(self, page: _Page) -> _Page:
        """Connect the header handler to the browser just started, before its first page loads.

        Returns the page to bind: the starter's own, or a new one when the handler needs the
        scenario's context opened after it (Firefox).
        """
        if self._headers is None or self._browser is None:
            return page
        self._headers.attach(self._browser, page)
        if not self._headers.replaces_context:
            return page
        with contextlib.suppress(*_playwright_error_types()):
            self._context.close()
        self._context = self._new_context()
        return cast(_Page, self._context.new_page())

    def _raise_header_failures(self) -> None:
        """Fail the scenario for a request the header handler could not send with its headers."""
        failed = self._headers.pop_failures() if self._headers is not None else []
        if failed:
            raise RuntimeError(f"could not add subject.context.headers to {failed[0]}")

    def pumps_events(self) -> bool:
        """Whether a pause must go through `idle`: a held request waits on this thread's events.

        Held by the header interceptor, or by a mock still waiting out its `delayMs`.
        """
        return self._headers is not None or self._delays_mocks

    @_wedge_guard
    def idle(self, seconds: float) -> None:
        """Wait *seconds* while still delivering browser events, so paused requests keep moving.

        The synchronous Playwright API delivers events only inside one of its calls, so a plain
        sleep would hold every request the header handler has paused for its whole length.
        """
        # Reached through `cast`: the `_Page` seam stays as narrow as the fakes that satisfy it.
        cast(Any, self._page).wait_for_timeout(seconds * 1000.0)

    def injected_header_names(self, method: str, url: str) -> list[str]:
        """The header names Bajutsu added to the request, which the page's own view never shows."""
        return self._headers.injected_names(method, url) if self._headers is not None else []

    def _new_context(self) -> Any:
        """Open a BrowserContext, recording video into `record_video_dir` when one is configured.

        Every context carries `reduced_motion="reduce"` — the determinism lever (BE-0191 unit 5) that
        collapses the app-under-test's CSS transitions to instant — and the resolved device
        descriptor (BE-0228) or the explicit size (BE-0528), so a fresh context (the crawl's
        `reset_context` erase) keeps the same device rather than falling back to the default. All
        match the starter's context.
        """
        kwargs: dict[str, Any] = {
            "reduced_motion": "reduce",
            **self._resolved_device_kwargs(),
            **self._size_kwargs,
            **_storage_state_kwargs(self._web_context),
        }
        if self._record_video_dir:
            kwargs["record_video_dir"] = str(self._record_video_dir)
        context = self._browser.new_context(**kwargs)
        on = getattr(context, "on", None)  # a minimal injected context has no events
        if self._record_video_dir and on is not None:
            on("page", self._track_page)
        _add_cookies(context, self._web_context)
        return context

    def _track_page(self, page: Any) -> None:
        # A method, not `list.append`: Playwright's sync `on` cannot wrap a builtin.
        self._recorded_pages.append(page)

    def _resolved_device_kwargs(self) -> dict[str, Any]:
        """The device descriptor for the current mode (BE-0228), resolved once against the live pw.

        A preset's descriptor is fixed data, so it is cached: the desktop default resolves to an
        empty mapping without ever touching `playwright.devices`.
        """
        if self._device_kwargs is None:
            self._device_kwargs = _device_context_kwargs(self._pw, self._device_mode)
        return self._device_kwargs

    def _bind(self, page: _Page) -> None:
        """Adopt a freshly created page (a new context, or a relaunched browser) as the live page.

        Clear the consuming health buffers and (re)register the dialog / health handlers on it, so
        the new page starts with a clean signal slate.
        """
        self._page = page
        self._page_errors = []
        self._last_nav_status = None
        self._dialogs = []
        self._page_events: list[str] = []
        self._page_events_omitted = 0
        self._input_since_read = False
        self._navigation_pending = False
        self._cdp = None  # the old CDP session belonged to the previous context; re-open lazily
        self._register_health_handlers()
        # Bound after the context's own page exists, so only a popup or a new tab reaches it.
        on = getattr(self._context, "on", None)
        if on is not None:
            on("page", self._on_new_page)

    def _register_health_handlers(self) -> None:
        on = getattr(self._page, "on", None)
        if on is None:  # a minimal injected page without event support — skip silently
            return
        on("pageerror", self._on_pageerror)
        on("response", self._on_response)
        on("dialog", self._on_dialog)
        on("request", self._on_request)
        on("requestfailed", self._on_request_failed)
        on("framenavigated", self._on_frame_navigated)

    def _on_pageerror(self, error: Any) -> None:
        self._page_errors.append(str(error))
        self._note_page_event(f"uncaught page error: {error}")

    def _note_page_event(self, note: str) -> None:
        # Capped by count, so a page throwing in a loop cannot swell the manifest. A message is
        # never cut: half a secret would slip past the masking.
        if len(self._page_events) < _PAGE_EVENT_LIMIT:
            self._page_events.append(note)
        else:
            self._page_events_omitted += 1

    def _on_new_page(self, page: Any) -> None:
        """Record a popup or new tab in the step's evidence, which the driver does not follow."""
        if page is self._page:  # the context's own page, never a popup
            return
        self._note_page_event(
            f"a new page (popup or tab) opened at {_page_address(page.url)}; "
            "the run keeps driving the original page"
        )
        on = getattr(page, "on", None)
        if on is not None:
            on("dialog", self._on_new_page_dialog)
            on("pageerror", self._on_new_page_error)
            if page.url in ("", "about:blank"):
                self._note_first_address(on)

    def _note_first_address(self, on: Any) -> None:
        # `window.open` then a script navigation reports the popup before it has an address.
        noted = False

        def navigated(frame: Any) -> None:
            nonlocal noted
            if noted or not _is_main_frame(frame) or frame.url in ("", "about:blank"):
                return
            noted = True
            self._note_page_event(f"the new page navigated to {_page_address(frame.url)}")

        on("framenavigated", navigated)

    def _on_new_page_error(self, error: Any) -> None:
        # Not added to `_page_errors`: the crawl's crash signal covers the page it drives.
        self._note_page_event(f"uncaught error on a new page: {error}")

    def _on_new_page_dialog(self, dialog: Any) -> None:
        kind = getattr(dialog, "type", "dialog")
        self._note_page_event(f"JavaScript {kind} dialog on a new page dismissed: {dialog.message}")
        dialog.dismiss()

    def _on_response(self, response: Any) -> None:
        # Only the top-level (main-frame) navigation's status signals a "navigated to an error";
        # subresource responses (images, XHR) and sub-frame (iframe) navigations are noise — an
        # iframe 404 must not be read as the app crashing. Gate to the main frame when Playwright
        # exposes frame info; a minimal injected fake without it keeps the navigation-request check.
        if not response.request.is_navigation_request():
            return
        frame = getattr(response, "frame", None)
        if frame is not None and getattr(frame, "parent_frame", None) is not None:
            return  # a sub-frame navigation, not the top-level document
        self._last_nav_status = int(response.status)
        # A 204 / 205 answer keeps the current document: no commit follows to clear the flag.
        if self._last_nav_status in (204, 205):
            self._navigation_pending = False

    def _on_request(self, request: Any) -> None:
        if request.is_navigation_request() and _is_main_frame(request.frame):
            self._navigation_pending = True

    def _on_request_failed(self, request: Any) -> None:
        # An aborted navigation (a download, a cancelled submit) never commits; nothing to wait for.
        if request.is_navigation_request() and _is_main_frame(request.frame):
            self._navigation_pending = False

    def _on_frame_navigated(self, frame: Any) -> None:
        if _is_main_frame(frame):
            self._navigation_pending = False

    def _on_dialog(self, dialog: Any) -> None:
        self._dialogs.append(str(dialog.message))
        kind = getattr(dialog, "type", "dialog")
        self._note_page_event(f"JavaScript {kind} dialog dismissed: {dialog.message}")
        dialog.dismiss()  # fixed, non-destructive policy (alert→close, confirm→cancel, stay)

    def drain_page_events(self) -> list[str]:
        """New pages, dialogs, and uncaught errors since the last call, for the step's evidence.

        Separate from `pop_dialogs` / `pop_page_errors`, which the crawl consumes.
        """
        events, self._page_events = self._page_events, []
        omitted, self._page_events_omitted = self._page_events_omitted, 0
        if omitted:
            events.append(f"{omitted} more page event(s) omitted")
        return events

    def pop_page_errors(self) -> list[str]:
        """Uncaught JS exceptions seen since the last read (consuming)."""
        errors, self._page_errors = self._page_errors, []
        return errors

    def last_nav_status(self) -> int | None:
        """HTTP status of the most recent main-frame navigation, or None if none yet."""
        return self._last_nav_status

    def pop_dialogs(self) -> list[str]:
        """Messages of JS dialogs auto-handled since the last read (consuming)."""
        dialogs, self._dialogs = self._dialogs, []
        return dialogs

    # --- interval evidence (web equivalents of the simctl video / deviceLog providers) ---

    def driver_interval(
        self,
        kind: str,
        path: Path,
        *,
        subsystem: str | None = None,
        json_path: Path | None = None,
    ) -> intervals.Interval | None:
        """A whole-scenario interval recording for the web backend, or None if unsupported.

        The device pool hands this to the `FileSink` (the driver-supplied interval seam, shared with
        the adb backend) so the same `capture` policy that drives the simctl providers on iOS drives
        Playwright-native ones on web. `deviceLog` streams the
        browser console + uncaught page errors (the os_log analogue); `video` finalizes and
        collects the BrowserContext recording (only when a record dir was configured for this lane).
        """
        del subsystem, json_path  # appTrace alone reads them, and the web has none
        if kind == "deviceLog":
            return self._console_interval(path)
        if kind == "video":
            return self._video_interval(path)
        return None

    def _video_interval(self, path: Path) -> intervals.Interval | None:
        """Finalize the context's video recording into `path` on stop, if recording is enabled."""
        if self._record_video_dir is None:
            return None  # this lane was not asked to record (video not in the capture policy)
        driver = self

        def note_source(source: Path) -> None:
            # A failed move leaves the recording there, so the sink has to know where to delete it.
            interval.source_path = source

        class _VideoCapture:
            def signal(self, sig: int) -> None:  # noqa: ARG002  # Driver shape
                return None

            def wait(self, timeout: float) -> None:  # noqa: ARG002  # Driver shape
                # timeout is unused: Playwright finalizes the context's video synchronously here,
                # with no child process to wait on; the signature matches the intervals.Proc protocol.
                driver._finalize_video(path, note_source)

            def await_stderr(self, needle: str, timeout: float) -> float | None:  # noqa: ARG002  # Driver shape
                # No child process, so no stderr to wait on: this lane stamps `true_start` from
                # `new_page()` instead of confirming a recorder's own start line.
                return None

            def await_stdout(self, timeout: float) -> float | None:  # noqa: ARG002  # Driver shape
                return None

        interval = intervals.Interval(
            kind="video",
            path=path,
            provider=self.name,
            true_start=self._video_true_start,
            # The recording context exists from the same instant the page does, so the stamp that
            # serves as this lane's start proxy is also the span bound `Interval.stop()` measures
            # the finished file's duration against.
            spawned_at=self._video_true_start,
            # Playwright keeps filming until the context closes, and closing it is what `stop()`
            # does — so unlike a subprocess recorder, this recording ends when `stop()` returns.
            stops_when_stop_returns=True,
            _proc=_VideoCapture(),
        )
        return interval

    def _finalize_video(self, target: Path, note_source: Callable[[Path], None]) -> None:
        """Close the context (Playwright writes the file on close), then move the video to `target`.

        Called when the scenario's steps are done, so closing the context early is safe; the later
        `close()` tears down the browser regardless.
        """
        video = getattr(self._page, "video", None)
        if self._context is not None:
            with contextlib.suppress(*_playwright_error_types()):
                self._context.close()
            self._context = None  # finalized; the lease's close() just stops the browser
            self._cdp = None  # its CDP session went with the closed context
            # Its true_start went with it too: a later recording context's Interval must never be
            # built with a stale instant belonging to this one.
            self._video_true_start = None
        source = None if video is None else video.path()
        self._discard_other_recordings(keep=source)
        if source is None:
            return
        # Let a failed move surface (like the iOS interval providers): swallowing it would record a
        # video artifact path that doesn't exist, turning a real problem into a silent one.
        note_source(Path(source))
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(source, str(target))

    def _discard_other_recordings(self, keep: Any) -> None:
        """Delete the recordings of popups and replaced pages, which no artifact ever lists.

        One file at a time: the staging directory is shared with the run's other lanes.
        """
        pages, self._recorded_pages = self._recorded_pages, []
        errors: tuple[type[BaseException], ...] = (OSError, *_playwright_error_types())
        for page in pages:
            video = getattr(page, "video", None)
            if video is None:
                continue
            try:
                # A page torn down before its first frame raises from `path()`.
                if (path := video.path()) == keep:
                    continue
                Path(path).unlink(missing_ok=True)
            except errors as exc:
                # The scenario's own recording still has to be collected.
                _logger.warning("could not delete the stray recording: %s", exc)

    def _console_interval(self, path: Path) -> intervals.Interval:
        """Stream the live page's console messages and uncaught errors to `path` until stopped."""
        sink = path.open("w", encoding="utf-8")
        page = self._page

        def on_console(msg: Any) -> None:
            with contextlib.suppress(Exception):
                sink.write(f"[{msg.type}] {msg.text}\n")

        def on_pageerror(error: Any) -> None:
            with contextlib.suppress(Exception):
                sink.write(f"[pageerror] {error}\n")

        on = getattr(page, "on", None)
        if on is not None:
            on("console", on_console)
            on("pageerror", on_pageerror)

        class _ConsoleCapture:
            def signal(self, sig: int) -> None:  # noqa: ARG002  # Driver shape
                return None

            def wait(self, timeout: float) -> None:  # noqa: ARG002  # Driver shape
                # timeout is unused: detaching listeners is instant (no child process to wait on),
                # but the signature matches the intervals.Proc protocol.
                remove = getattr(page, "remove_listener", None)
                if remove is not None:
                    # Suppress per call so a failure detaching one listener still detaches the other.
                    with contextlib.suppress(Exception):
                        remove("console", on_console)
                    with contextlib.suppress(Exception):
                        remove("pageerror", on_pageerror)
                sink.close()

            def await_stderr(self, needle: str, timeout: float) -> float | None:  # noqa: ARG002  # Driver shape
                # No child process, so no stderr to wait on — and unlike the video capture, this
                # interval carries no `true_start` at all: a console stream has no recorder start.
                return None

            def await_stdout(self, timeout: float) -> float | None:  # noqa: ARG002  # Driver shape
                return None

        return intervals.Interval(
            kind="deviceLog", path=path, provider=self.name, _proc=_ConsoleCapture()
        )

    # --- lifecycle (web equivalents of simctl.Env launch/erase/terminate) ---

    @_wedge_guard
    def navigate(self) -> None:
        """Go to the configured base URL — the `launch` equivalent."""
        self._page.goto(self._base_url)

    @_wedge_guard
    def reset_context(self) -> None:
        """The crawl's clean start (the `erase` equivalent).

        Open a fresh BrowserContext + page — no cookies / storage / history carried across frontier
        visits — then navigate to the base URL. Cheap (no browser-process restart), and it lets a
        `path_to` recorded in one worker's browser replay from the same clean state in another
        (BE-0077). An injected test page has no contexts, so it just re-navigates.
        """
        if self._browser is not None:
            # Discard the current context (its cookies / storage / history) and open a clean one, so
            # at most one context is alive per worker — the per-visit `erase`, not a slow leak.
            if self._context is not None:
                with contextlib.suppress(*_playwright_error_types()):
                    self._context.close()
            self._context = self._new_context()
            self._bind(self._context.new_page())
            if self._record_video_dir:
                self._video_true_start = time.monotonic()
        self.navigate()

    def relaunch(self) -> None:
        """Tear down a wedged browser process and start a fresh one (BE-0077 fault isolation).

        Unlike `reset_context` (a cheap fresh context inside the same browser), this discards the
        whole browser — the unit the crawl hard-kills when a renderer crashes, a page hangs, or a
        navigation times out; the worker's next reset re-navigates the fresh process. A no-op for
        an injected test page (no real browser to relaunch).
        """
        if self._browser is None:  # injected test page — nothing to relaunch
            return
        # Best-effort teardown of the faulted browser before replacing it, each handle on its own:
        # the browser may already be dead (target closed) so closing it can raise — but the Playwright
        # process (`pw`) must still be stopped or it leaks across relaunches, so suppress per handle
        # rather than around one combined close(). Clear the references, then start fresh. The loud
        # failure path is the *new* browser failing to start below, which propagates (a real fault).
        pw_errors = _playwright_error_types()
        for closer in (
            getattr(self._context, "close", None),
            getattr(self._browser, "close", None),
            getattr(self._pw, "stop", None),
        ):
            if closer is not None:
                with contextlib.suppress(*pw_errors):
                    closer()
        self._pw = self._browser = self._context = None
        self._pw, self._browser, self._context, page = self._starter(self._headless)
        page = self._attach_headers(page)
        self._bind(page)

    def close(self) -> None:
        # The browser may already be dead (target closed) by the time the lease ends, the same
        # "expected, not a defect" case `relaunch` above already suppresses per handle — but the
        # `pw` process must still be stopped or it leaks, so each handle gets its own guard rather
        # than one combined try (BE-0342: the pool's end-of-lease teardown now escalates anything
        # this doesn't suppress into a run-failing wiring defect). Clearing the handles afterwards,
        # like `relaunch` does, makes a second call (the caller's own failure path, per
        # `launch_driver`'s contract) a genuine no-op instead of re-entering an already-stopped `pw`
        # — whose failure is a driver-connection error, not a `playwright.sync_api.Error`, so the
        # suppress above wouldn't cover it.
        # `_pw`/`_browser` are always set (or cleared) together — see the constructor and
        # `relaunch` — so this single check also covers `_pw`. Resolved only inside it: an injected
        # test page has nothing to close and must not trigger Playwright's own lazy import (the
        # invariant test_playwright.py's test_importing_module_does_not_load_playwright pins).
        if self._browser is not None:
            pw_errors = _playwright_error_types()
            with contextlib.suppress(*pw_errors):
                self._browser.close()
            with contextlib.suppress(*pw_errors):
                self._pw.stop()
        self._pw = self._browser = self._context = None

    # --- Driver Protocol ---

    @_wedge_guard
    def query(self) -> list[base.Element]:
        self._raise_header_failures()
        scoped = self._scoped_query()
        return self._snapshot(scoped, self._tagged_reads, incomplete=self._unread_iframe)

    def set_tagged_reads(self, on: bool) -> bool:
        previous, self._tagged_reads = self._tagged_reads, on
        return previous

    @staticmethod
    def _snapshot(
        scoped: list[tuple[base.Element, _FrameScope | None]],
        tagged: bool,
        incomplete: bool = False,
    ) -> list[base.Element]:
        """The elements of `scoped`, marked when the tagged layer was read or an iframe was not."""
        elements = [el for el, _ in scoped]
        if incomplete:
            marked = base.IncompleteTaggedElements if tagged else base.IncompleteElements
            return marked(elements)
        return base.TaggedElements(elements) if tagged else elements

    def _main_elements(self, tagged: bool) -> list[tuple[base.Element, _FrameScope | None]]:
        """The main document's elements (`None` scope), with the tagged layer when `tagged`."""
        if tagged:
            got = self._evaluate_across_navigation(tagged_query_script(self._id_attributes))
            if not isinstance(got, dict):
                # An empty read here would let a negated `exists` pass on a read that never happened.
                raise simctl.DeviceError(
                    f"web browser fault: tagged read returned {type(got).__name__}"
                )
            parts = [got.get("records"), got.get("tagged")]
            records: list[Any] = [r for part in parts if isinstance(part, list) for r in part]
        else:
            read = self._evaluate_across_navigation(query_script(self._id_attributes))
            records = read if isinstance(read, list) else []
        return [(el, None) for el in parse_dom(records)]

    def _read_documents(
        self, on_skip: Callable[[], None], tagged: bool
    ) -> list[tuple[base.Element, _FrameScope | None]]:
        """One read of the main document, then of every iframe in it.

        `on_skip` is called when an iframe went unread, or left the page during the read. The latter
        matters even though a removed frame holds nothing: the main document was read while the frame
        was still there, so an element that moved out of it as it closed would be in neither half.
        `_unread_iframe` records whether this read left a visible iframe a transform hides from it.
        """
        present = _attached_frames(self._page)
        main = self._main_elements(tagged)
        unplaced: list[None] = []
        frames = _iframe_elements(
            self._page, self._id_attributes, on_skip, tagged, partial(unplaced.append, None)
        )
        self._unread_iframe = bool(unplaced)
        if any(frame.is_detached() for frame in present):
            on_skip()
        return [*main, *frames]

    def _scoped_query(
        self, on_skip: Callable[[], None] | None = None, tagged: bool | None = None
    ) -> list[tuple[base.Element, _FrameScope | None]]:
        """The main document's elements, then every iframe's, each with the frame it came from.

        `None` is the main document. Iframe elements are already framed in main-page CSS pixels,
        so a selector resolves over one flat snapshot whatever document an element lives in.
        `tagged` (default: the driver's mode) adds each document's tagged layer (BE-0577), read in
        the same page call as the page records so both describe one instant.
        """
        tagged = self._tagged_reads if tagged is None else tagged
        # `on_skip` means the caller handles an unread frame itself (the full-page ladder refuses the
        # capture and retakes it; a tap resolves against what was read), so it opts out of the
        # re-read and the fault below.
        if on_skip is not None:
            return self._read_documents(on_skip, tagged)
        # A frame left unread would let a negated `exists` or a wait-for-gone pass on a read that
        # never happened, so the snapshot is re-read until every frame reads or the attempts run out.
        # Each attempt re-reads the main document too, so both halves describe one document.
        for attempt in range(_QUERY_ATTEMPTS):
            skipped: list[None] = []
            scoped = self._read_documents(partial(skipped.append, None), tagged)
            if not skipped:
                return scoped
            if attempt < _QUERY_ATTEMPTS - 1:
                self._await_document()
                # The main frame's load state is already settled when only an iframe reloaded, so
                # give the page one frame for a remount to land instead of retrying in the same tick.
                with contextlib.suppress(*_playwright_error_types()):
                    self._page.evaluate(_SETTLE_JS)
        raise simctl.DeviceError(
            "web browser fault: an iframe detached or navigated while the tree was read"
        )

    @_wedge_guard
    def query_css(self, css: Sequence[str]) -> list[list[base.Element] | base.SelectorError]:
        # One script resolves every string against one instant, as `read_attributes` reads a block
        # at once (BE-0542). The top document alone: `querySelectorAll` enters neither a shadow root
        # nor an `<iframe>`.
        strings = list(css)
        if not strings:
            return []
        results = self._evaluate_across_navigation(css_query_script(strings, self._id_attributes))
        if not isinstance(results, list):
            # Counting zero here would let a negated `exists` pass on a read that never happened.
            raise simctl.DeviceError(
                f"web browser fault: css read returned {type(results).__name__}"
            )
        return parse_css_matches(results, strings)

    @_wedge_guard
    def read_attributes(
        self, reads: Sequence[tuple[base.Selector, str]]
    ) -> list[str | None | base.SelectorError]:
        # One walk carries every requested attribute beside each record, so a whole block is read
        # from one instant, and each pair resolves by the same `resolve_unique` a tap uses (BE-0466):
        # no window between finding an element and reading it, and no second matching rule. The
        # names reach the script `json.dumps`-encoded, as `_point_hits` encodes its strings.
        names = list(dict.fromkeys(name for _, name in reads))
        # A `css` selector resolves in this same page call (BE-0542): the match and its attribute
        # come from one instant, as a tree selector's do, with no second read in between.
        css = list(dict.fromkeys(sel["css"] for sel, _ in reads if "css" in sel))
        # A `tag` selector reads the tagged layer in the same call (BE-0577), so the match and its
        # attribute come from one instant here too.
        tagged = self._tagged_reads or any(base.selector_has_tag(sel) for sel, _ in reads)
        tagged_records: list[Any] = []
        css_rows: dict[str, list[tuple[base.Element, list[str | None]]] | base.SelectorError] = {}
        if css:
            got = self._evaluate_across_navigation(
                css_attribute_script(names, css, self._id_attributes, tagged)
            )
            if not isinstance(got, dict) or not isinstance(got.get("css"), list):
                # Reading zero matches would let a missing attribute pass for a read that never ran.
                raise simctl.DeviceError(
                    f"web browser fault: css attribute read returned {type(got).__name__}"
                )
            records = got.get("rows")
            extra = got.get("tagged")
            tagged_records = extra if isinstance(extra, list) else []
            css_rows = dict(zip(css, parse_css_attribute_matches(got["css"], css), strict=True))
        elif tagged:
            got = self._evaluate_across_navigation(
                tagged_attribute_script(names, self._id_attributes)
            )
            if not isinstance(got, dict):
                raise simctl.DeviceError(
                    f"web browser fault: tagged attribute read returned {type(got).__name__}"
                )
            records = got.get("records")
            extra = got.get("tagged")
            tagged_records = extra if isinstance(extra, list) else []
        else:
            records = self._evaluate_across_navigation(
                attribute_query_script(names, self._id_attributes)
            )
        rows = parse_dom_with_attributes(
            [*(records if isinstance(records, list) else []), *tagged_records]
        )
        rows += [
            (el, values)
            for el, _, values in _iframe_records(
                self._page, names, self._id_attributes, tagged=tagged
            )
        ]
        elements = [el for el, _ in rows]
        if tagged:
            elements = base.TaggedElements(elements)
        out: list[str | None | base.SelectorError] = []
        for sel, name in reads:
            try:
                if "css" in sel:
                    out.append(
                        _css_attribute_of(css_rows[sel["css"]], sel["css"], names.index(name))
                    )
                else:
                    out.append(_attribute_of(rows, elements, sel, name, names.index(name)))
            except base.SelectorError as e:
                out.append(e)
        return out

    def _record_actuation(self, actuation: Actuation) -> None:
        """Record an input, and arm the navigation check the next page read runs (issue #2432)."""
        self._actuations.record(actuation)
        self._input_since_read = True

    def _settle_navigation(self) -> None:
        """Wait out a navigation the last input started, before reading the page (issue #2432).

        A screenshot or page script issued between a navigation's request and its commit never
        returns or loses its document. So after an input, let the page run one frame, then wait
        for the main frame's commit if a navigation request was seen. Every Playwright error in
        these waits is suppressed (`_await_document` suppresses its own): a failure leaves the read
        itself, and its retries, to report what is wrong.
        """
        if not self._input_since_read:
            return
        self._input_since_read = False
        with contextlib.suppress(*_playwright_error_types()):
            self._page.evaluate(_SETTLE_JS)
        if not self._navigation_pending:
            return
        self._await_commit()

    def _await_commit(self) -> None:
        """Wait, bounded, for a seen main-frame navigation to commit, then for its document."""
        if self._navigation_pending:
            with contextlib.suppress(*_playwright_error_types()):
                self._page.wait_for_event(
                    "framenavigated", predicate=_is_main_frame, timeout=_DOCUMENT_WAIT_MS
                )
            # A navigation that never committed (a 204 response) must not make every later read wait.
            self._navigation_pending = False
        self._await_document()

    def _evaluate_across_navigation(self, expression: str) -> Any:
        """Run a read-only page script, re-running it on the new document if a navigation lands mid-call.

        Only the destroyed-context failure is retried (issue #2432); any other error, a closed page
        included, propagates on the first attempt so `_wedge_guard` reports it as before.
        """
        self._settle_navigation()
        for _ in range(_QUERY_ATTEMPTS - 1):
            try:
                return self._page.evaluate(expression)
            except Exception as exc:
                if not _is_context_destroyed(exc):
                    raise
                self._await_document()
        return self._page.evaluate(expression)

    def _await_document(self) -> None:
        """Wait, bounded, for the current navigation's document to be parsed (issue #2432)."""
        with contextlib.suppress(*_playwright_error_types()):
            self._page.wait_for_load_state("domcontentloaded", timeout=_DOCUMENT_WAIT_MS)

    def _center(self, sel: base.Selector) -> base.Point:
        point, _, _ = self._center_with_element(sel)
        return point

    def _center_with_element(
        self, sel: base.Selector
    ) -> tuple[base.Point, base.Element, _FrameScope | None]:
        """The resolved element's frame center, the element (for the actuation record), and its frame."""
        # A `tag` selector resolves against the tagged layer whatever the driver's mode (BE-0577).
        tagged = self._tagged_reads or base.selector_has_tag(sel)
        # A uniquely resolved element is a valid answer whatever frame went unread, so a tap is not
        # failed by a third-party iframe that reloads; only a negated check needs every frame read.
        scoped = self._scoped_query(on_skip=lambda: None, tagged=tagged)
        el = base.resolve_unique(self._snapshot(scoped, tagged), sel)
        # resolve_unique hands back one of the snapshot's own dicts, so identity finds its frame.
        scope = next(s for e, s in scoped if e is el)
        return base.frame_center(el["frame"]), el, scope

    def _hosts_hit(self, point: base.Point, scope: _FrameScope) -> _HitResult:
        """Whether `point` reaches `scope`'s frame through every enclosing `<iframe>` uncovered."""
        for frame, owner_origin in scope.hosts:
            ox, oy = owner_origin
            host = frame.frame_element()
            try:
                result = host.evaluate(
                    _HOST_HIT_JS, [point[0] - ox, point[1] - oy, *_id_args(self._id_attributes)]
                )
            finally:
                host.dispose()
            if not result["ok"]:
                rect = result["rect"]
                return _HitResult(
                    ok=False,
                    cover=result["cover"],
                    rect=(rect[0] + ox, rect[1] + oy, rect[2], rect[3])
                    if rect is not None
                    else None,
                )
            if result.get("offscreen"):
                return _HitResult(ok=True, cover=None, rect=None, offscreen=True)
        return _HitResult(ok=True, cover=None, rect=None)

    def _point_hits(
        self, point: base.Point, el: base.Element, scope: _FrameScope | None = None
    ) -> _HitResult:
        """Whether `document.elementFromPoint` actually resolves to `el`, not an unrelated cover.

        Generalizes the `elementFromPoint` pattern already used by `select_option` below: walk the
        hit's ancestor chain looking for `el` — by its identifier (the first `driver.idAttributes` attribute it carries, the same rule `QUERY_JS`,
        `bajutsu/common/drivers/dom.py`, reads into `identifier`) when it has one, or, when it does not (an element
        `QUERY_JS` matched by tag/role/`aria-label` instead), by matching bounding rects *and* the
        same accessible name `el["label"]` carries (the tree's own `NAME_OF_JS` rule, run here as the
        same script, so the two cannot disagree about a name). The name check guards against the
        geometry-only ambiguity a rect match alone would have: a transparent click-blocking overlay
        sized to exactly cover a button shares its rect but, unlike the button itself, essentially
        never shares its name. When `el["label"]` is `None` (no accessible name at all), the rect
        match alone is all that is available, the same residual ambiguity `topmost_at_point` accepts
        for an identically-framed pair on the other backends. A hit chain that never reaches `el`
        means an unrelated element genuinely covers the point — named in the returned
        `_HitResult.cover` / `.rect` (by that identifier, else tag plus DOM `id`) the same way
        `base.raise_if_covered` names a cover on the other backends, so a failure message does not
        force reproducing the screen by hand to learn what blocked the tap.

        A hit chain that misses `el` still counts when its nearest enclosing `<label>` is `el`'s own
        (`label.control`), since the browser forwards a click on a label to its control — a styled
        control drawn by its label over a transparent or clipped `input` (BE-0523). The result marks
        that with `via_label`. An interactive element between the hit and the label (a link inside
        it) runs its own action instead, so it stays a cover, as does a label for another control.

        An element read from an iframe (`scope` set) is checked in its own document, at the point
        and frame shifted by the frame's origin, after `_hosts_hit` confirms that each enclosing
        `<iframe>` is itself what the point lands on. A cover's rect is reported in main-page pixels
        either way.

        A point outside the current viewport is a different question this check does not answer:
        `elementFromPoint` returns `null` there regardless of occlusion (`query()`'s frames are
        viewport-relative, BE-0326, so a below-the-fold `el` is resolvable with a point past
        `window.innerHeight`), so occlusion is a question that cannot be answered there at all. The
        point is reported as hit — `ok` stays true, so `is_tappable` never calls an uncovered
        below-the-fold target "covered" — and flagged `offscreen`, which `_center_checked` refuses
        to actuate on rather than clicking where nothing is hit-tested. Bringing such a target into
        view is left to the explicit `scroll` action and to `_tap_with_recovery`'s bounded recovery
        scroll, never to this check.
        """
        ox = oy = 0.0
        if scope is not None:
            hosts = self._hosts_hit(point, scope)
            if not hosts.ok or hosts.offscreen:
                return hosts
            ox, oy = scope.origin
        x, y = point[0] - ox, point[1] - oy
        tx, ty, tw, th = el["frame"]
        tx, ty = tx - ox, ty - oy
        identifier = json.dumps(el["identifier"])
        label = json.dumps(el["label"])
        # A tagged record also pins the element name (BE-0577): a wrapper and the child it wraps
        # share a rect and often a name, so the tag is what tells them apart. A same-tag nested pair
        # still matches by rect alone, the residual ambiguity `topmost_at_point` accepts.
        tag = json.dumps(el.get("tag"))
        script = (
            "(() => {"
            f"{_DESCRIBE_COVER_JS}"
            f"{NAME_OF_JS}"
            f"if ({x} < 0 || {y} < 0 || {x} >= window.innerWidth || {y} >= window.innerHeight) "
            "return {ok: true, cover: null, rect: null, viaLabel: false, offscreen: true};"
            f"const hit = document.elementFromPoint({x}, {y});"
            "if (!hit) return {ok: false, cover: null, rect: null, viaLabel: false};"
            f"const idAttrs = {json.dumps(list(self._id_attributes))};"
            f"const identifier = {identifier};"
            f"const label = {label};"
            f"const tag = {tag};"
            "const isTarget = (node) => {"
            "  if (tag !== null && node.tagName.toLowerCase() !== tag) return false;"
            "  if (identifier !== null) return idOf(node) === identifier;"
            "  const r = node.getBoundingClientRect();"
            f"  const sameRect = Math.abs(r.x - {tx}) < 1 && Math.abs(r.y - {ty}) < 1"
            f"      && Math.abs(r.width - {tw}) < 1 && Math.abs(r.height - {th}) < 1;"
            "  return sameRect && (label === null || nameOf(node) === label);"
            "};"
            "for (let node = hit; node; node = node.parentElement) {"
            "  if (isTarget(node)) return {ok: true, cover: null, rect: null, viaLabel: false};"
            "}"
            # Not on the target's own chain: accept the nearest enclosing <label> whose control is
            # the target, unless an interactive element sits between the hit and that label (BE-0523).
            "for (let node = hit; node; node = node.parentElement) {"
            "  if (node.tagName === 'LABEL') {"
            "    if (node.control && isTarget(node.control)) {"
            "      return {ok: true, cover: null, rect: null, viaLabel: true};"
            "    }"
            "    break;"
            "  }"
            f"  if (node.matches({json.dumps(_INTERACTIVE_SELECTOR)})) break;"
            "}"
            "return describe(hit);"
            "})()"
        )
        # The top-level read rides out a navigation like `query` does (issue #2432): re-run on the
        # new document, the old element's point is reported as covered rather than as a wedge.
        result = (
            self._evaluate_across_navigation(script)
            if scope is None
            else scope.frame.evaluate(script)
        )
        rect = result["rect"]
        return _HitResult(
            ok=result["ok"],
            cover=result["cover"],
            rect=(rect[0] + ox, rect[1] + oy, rect[2], rect[3]) if rect is not None else None,
            via_label=result["viaLabel"],
            offscreen=result.get("offscreen", False),
        )

    @_wedge_guard
    def is_tappable(self, sel: base.Selector) -> bool:
        """Whether `sel` resolves to a unique element that a click at its center would actually hit.

        A pure query: no actuation, so the scroll-recovery loop can call it repeatedly with no side
        effects. Not found means "not tappable" (`False`), matching every other backend's convention
        for a target not yet in the tree; an ambiguous selector still raises `AmbiguousSelector`
        immediately, since occlusion is a different question from selector ambiguity.
        """
        try:
            point, el, scope = self._center_with_element(sel)
        except base.ElementNotFound:
            return False
        return self._point_hits(point, el, scope).ok

    def _center_checked(
        self, sel: base.Selector
    ) -> tuple[base.Point, base.Element, _FrameScope | None, bool]:
        """`_center_with_element`, but raises `ElementNotTappable` when the point does not hit `sel`.

        The one seam `tap` / `double_tap` / `long_press` / `select_option` route through, so the
        check applies once rather than being duplicated at each call site. The last value says the
        point landed on `sel`'s own `<label>` (BE-0523), which each caller records as a substitution.
        """
        point, el, scope = self._center_with_element(sel)
        hit = self._point_hits(point, el, scope)
        if hit.offscreen:
            # A click past the viewport edge lands on nothing yet reports success. Failing loudly
            # lets `_tap_with_recovery`'s bounded scroll bring the target in, as on iOS; a `css`
            # target skips that recovery and fails from `_css_target`'s own poll instead.
            raise base.ElementNotTappable(
                f"element resolved but its center is outside the viewport: {sel!r}"
            )
        if not hit.ok:
            named = f" ({hit.cover!r} at {hit.rect})" if hit.cover is not None else ""
            raise base.ElementNotTappable(
                f"element resolved but covered by another element{named}: {sel!r}"
            )
        return point, el, scope, hit.via_label

    def drain_actuations(self) -> Drained:
        """The concrete actuations performed since the last drain (`ActuationReporter`)."""
        return self._actuations.drain()

    def _log_coordinate(
        self,
        gesture: str,
        point: base.Point,
        el: base.Element,
        *,
        duration_s: float | None = None,
        scale: float | None = None,
        radians: float | None = None,
        via_label: bool = False,
    ) -> None:
        """Record a click / gesture the driver aimed at a point it computed itself."""
        self._record_actuation(
            Actuation(
                gesture=gesture,
                via="coordinate",
                unit=_UNIT,
                points=(point,),
                frame=el["frame"],
                target=el["identifier"],
                duration_s=duration_s,
                scale=scale,
                radians=radians,
                substitution="owningLabel" if via_label else None,
            )
        )

    def _css_target(self, css: str, timeout: float | None) -> tuple[base.Point, base.Element]:
        """Poll until exactly one visible element matches `css` and its center hits it (BE-0525).

        A condition wait standing in for the `wait` a `css` target cannot be named in: zero matches
        keep polling (the target may not have rendered yet), and a covered match keeps polling (a
        toast still animating out delays the tap rather than failing it). Two or more visible
        matches fail at once, per the ambiguity rule. The search covers the top document alone:
        `querySelectorAll` enters neither a shadow root nor an `<iframe>`.

        Returns:
            The target's center and a synthetic element carrying its frame, for the actuation log.

        Raises:
            SelectorError: the browser rejected `css` as an invalid selector.
            AmbiguousSelector: two or more visible elements matched.
            ElementNotFound: no visible element matched before the timeout.
            ElementNotTappable: one element matched, but stayed covered until the timeout.
        """
        bound = CSS_TAP_TIMEOUT_DEFAULT_S if timeout is None else timeout
        args = ", ".join(json.dumps(a) for a in (css, *_id_args(self._id_attributes)))
        script = f"({_CSS_RESOLVE_JS})({args})"
        # The last single match is kept apart: a target that stayed covered and then re-rendered on
        # the final poll is reported as unreachable, not as never found.
        single: dict[str, Any] | None = None
        for _ in base.deadline_ticks(bound, _CSS_POLL_INIT_S, _CSS_POLL_MAX_S):
            result = self._evaluate_across_navigation(script)
            if "error" in result:
                raise base.SelectorError(f"invalid css selector {css!r}: {result['error']}")
            count = result["count"]
            if count > 1:
                raise base.AmbiguousSelector(
                    f"{count} {base.AMBIGUOUS_MATCH_MARKER} css {css!r} (visible elements only)"
                )
            if count == 1 and not result["ok"]:
                single = result
            if count == 1 and result["ok"]:
                x, y, w, h = result["frame"]
                frame: base.Frame = (x, y, w, h)
                el = base.Element(
                    identifier=None, label=None, traits=[], value=None, frame=frame, nativeZ=None
                )
                return base.frame_center(frame), el
        if single is not None:
            raise base.ElementNotTappable(
                f"1 element matched css {css!r} but {_css_miss(single)} for {bound:g}s"
            )
        raise base.ElementNotFound(f"0 visible elements matched css {css!r} within {bound:g}s")

    def _point_target(
        self, sel: base.Selector, timeout: float | None
    ) -> tuple[base.Point, base.Element, bool]:
        """Where a tap / doubleTap / longPress aims: a `css` poll, or the snapshot path.

        The last value says the point landed on `sel`'s own `<label>` (BE-0523); a `css` hit check
        accepts only the matched node itself, so it is never a label substitution.
        """
        if "css" in sel:
            point, el = self._css_target(sel["css"], timeout)
            return point, el, False
        point, el, _, via_label = self._center_checked(sel)
        return point, el, via_label

    @_wedge_guard
    def tap(self, sel: base.Selector, *, timeout: float | None = None) -> None:
        (x, y), el, via_label = self._point_target(sel, timeout)
        self._log_coordinate("tap", (x, y), el, via_label=via_label)
        self._page.mouse.click(x, y)

    @_wedge_guard
    def tap_point(self, p: base.Point) -> None:
        self._record_actuation(Actuation(gesture="tap", via="coordinate", unit=_UNIT, points=(p,)))
        self._page.mouse.click(p[0], p[1])

    @_wedge_guard
    def double_tap(self, sel: base.Selector, *, timeout: float | None = None) -> None:
        (x, y), el, via_label = self._point_target(sel, timeout)
        self._log_coordinate("doubleTap", (x, y), el, via_label=via_label)
        self._page.mouse.dblclick(x, y)

    @_wedge_guard
    def long_press(
        self, sel: base.Selector, duration: float, *, timeout: float | None = None
    ) -> None:
        (x, y), el, via_label = self._point_target(sel, timeout)
        self._log_coordinate("longPress", (x, y), el, duration_s=duration, via_label=via_label)
        self._page.mouse.move(x, y)
        self._page.mouse.down()
        # Released even when the hold raises: a button left down turns every later click into a drag.
        try:
            # A press that triggers a request must not hold it paused for the whole press (BE-0565).
            if self.pumps_events():
                self.idle(duration)
            else:
                time.sleep(duration)
        finally:
            self._page.mouse.up()

    @_wedge_guard
    def swipe(self, frm: base.Point, to: base.Point) -> None:
        self._record_actuation(
            Actuation(gesture="swipe", via="coordinate", unit=_UNIT, points=(frm, to))
        )
        # A literal pointer drag — the coordinate `swipe` form (canvas / map pan) and the `drag`
        # action (a resize divider, a slider thumb). Keyed on input mode like `scroll` (BE-0227): a
        # touch context uses a real touch drag (the pinch/rotate path) so a touch-bound handle
        # responds — a synthesized mouse drag fires no touch listeners; a desktop context uses a raw
        # mouse drag. (The directional "scroll" form does not come here — it goes to `scroll`.)
        if self._has_touch():
            self._touch_drag([frm], [to])
        else:
            self._page.mouse.move(frm[0], frm[1])
            self._page.mouse.down()
            self._page.mouse.move(to[0], to[1])
            self._page.mouse.up()

    @_wedge_guard
    def scroll(self, frm: base.Point, to: base.Point) -> None:
        self._record_actuation(
            Actuation(gesture="scroll", via="coordinate", unit=_UNIT, points=(frm, to))
        )
        # A directional scroll (see base.Driver.scroll). A mouse drag leaves the page inert, so
        # dispatch the primitive that actually scrolls, keyed on the context's input mode (BE-0228): a
        # touch context uses a real single-finger touch drag (the pinch/rotate path, so touch/scroll
        # listeners fire); any other context, a touch one outside Chromium included, wheels at the gesture's start, the delta being the
        # reverse of the travel (frm - to) so the page scrolls the way the gesture points.
        if self._has_touch():
            self._touch_drag([frm], [to])
        else:
            if not self.can_scroll(self._browser_kind, self._device_mode):
                raise base.UnsupportedAction(SCROLL_UNSUPPORTED)
            self._page.mouse.move(frm[0], frm[1])
            self._page.mouse.wheel(frm[0] - to[0], frm[1] - to[1])
        # `wheel` / touch dispatch returns before the compositor applies the scroll, so a `query()`
        # fired immediately after (the `scroll` action re-queries every step) would read the pre-scroll
        # layout and mistake a real scroll for end-of-content. Honor the non-inertial "advance and
        # stop" contract (BE-0326): wait on the paint loop until the scroll position holds steady for
        # two consecutive frames — a condition wait, not a fixed sleep. An instantaneous wheel settles
        # in a few frames; if the page animates the scroll (a JS handler calling smooth `scrollTo`),
        # this waits it out rather than capturing a mid-flight frame a following `tap` would miss. The
        # frame cap keeps a pathological never-settling page from hanging the step.
        self._page.evaluate(
            "() => new Promise(resolve => {"
            "  let last = null, steady = 0, frames = 0;"
            "  const tick = () => {"
            "    const p = window.scrollX + ',' + window.scrollY;"
            "    steady = p === last ? steady + 1 : 0;"
            "    last = p;"
            "    if (steady >= 2 || ++frames >= 30) resolve();"
            "    else requestAnimationFrame(tick);"
            "  };"
            "  requestAnimationFrame(tick);"
            "})"
        )

    @_wedge_guard
    def viewport(self) -> base.Point:
        # The true viewport for the `scroll` stop condition (BE-0326). `query()` reads
        # `getBoundingClientRect`, so frames are viewport-relative and off-screen DOM nodes stay in
        # the tree — `screen_size_from_elements` would overshoot the viewport by the content extent.
        # `window.innerWidth`/`innerHeight` report the real viewport in that same coordinate space.
        size = self._page.evaluate("() => [window.innerWidth, window.innerHeight]")
        return (float(size[0]), float(size[1]))

    def _has_touch(self) -> bool:
        """Whether a gesture goes out as touch input, deciding its primitive (BE-0227).

        Only a Chromium-based kind qualifies: touch is synthesized over a CDP session, which WebKit
        and Firefox do not offer, so their device presets get the wheel and mouse primitives.

        Read from the memoized device descriptor (BE-0228), which is derived from the target's fixed
        `deviceMode` and re-applied identically at every context creation — so it never goes stale
        across a `reset_context` or `relaunch`, unlike a value read back from a live context.
        """
        return self._browser_kind in self.MULTI_TOUCH_KINDS and bool(
            self._resolved_device_kwargs().get("has_touch", False)
        )

    @staticmethod
    def can_scroll(browser: str, device_mode: str) -> bool:
        """Whether a web target can perform a directional scroll at all.

        A mobile WebKit context takes neither primitive: Playwright refuses the wheel there, and
        touch needs a CDP session. Device presets named `Desktop ...` are not mobile.
        """
        return browser != "webkit" or device_mode == "desktop" or device_mode.startswith("Desktop ")

    @_wedge_guard
    def back(self) -> None:
        # The web's "back" is browser history; the platform peer of Android's system back key and
        # iOS's OS back button (BE-0210).
        self._record_actuation(Actuation(gesture="back", via="history", unit=_UNIT))
        self._page.go_back()

    def open_url(self, url: str) -> None:  # noqa: ARG002  # Driver shape
        # A browser loads a URL with `navigate`; `openUrl` hands one to a mobile OS (BE-0487).
        raise base.UnsupportedAction("openUrl is iOS / Android only; the web backend uses navigate")

    @_wedge_guard
    def set_viewport(self, width: int, height: int, timeout: float) -> None:
        """Resize the page, then wait until it reports the new size (BE-0528).

        Playwright resizes at once, but the page's own `innerWidth` / `innerHeight` is the size the
        next step's layout follows, so the wait reads that, bounded by `timeout` seconds. A page that
        never reports it fails the step as a `SelectorError` naming both sizes; any other browser
        error stays a wedge.
        """
        # Through the wrapper, so a page whose router swaps the document on a width change is settled
        # before the next read, as after any other input (issue #2432).
        self._record_actuation(Actuation(gesture="setViewport", via="window", unit=_UNIT))
        self._page.set_viewport_size({"width": width, "height": height})
        try:
            self._page.wait_for_function(
                _VIEWPORT_IS_JS, arg=[width, height], timeout=timeout * 1000
            )
        except _playwright_error_types() as exc:
            # Only the bound running out is the page's answer; a closed or crashed page is a browser
            # fault, which `_wedge_guard` reports as one.
            if not _is_playwright_timeout(exc):
                raise
            got_w, got_h = self.viewport()
            raise base.SelectorError(
                f"setViewport: the page reports {got_w:g}x{got_h:g} after {timeout:g}s, not the "
                f"requested {width}x{height}"
            ) from exc

    @_wedge_guard
    def goto(self, url: str) -> None:
        """Load *url*, resolved against the base URL as a browser resolves a link (BE-0464).

        Returns once the page's `load` event fires; the response status is not read, so a 404 page
        loads and the scenario's next assertion decides. A failure the URL itself causes (a failed
        lookup, a refused connection, a timeout) fails the step as a `SelectorError` rather than
        reaching `_wedge_guard`, which would report an author's typo as a recoverable browser
        fault. A closed or crashed page stays a wedge, since no URL could have loaded there; a
        timeout counts as the URL's, since a scenario run cannot tell a slow server from a hung
        renderer.
        """
        target = urljoin(self._base_url, url)
        # The URL is author data, so the record names only the gesture (`actuation` rule 3).
        self._record_actuation(Actuation(gesture="navigate", via="url", unit=_UNIT))
        try:
            self._page.goto(target)
        except _playwright_error_types() as exc:
            if _is_browser_fault(exc, target):
                # Raised here rather than left to `_wedge_guard`, which embeds `{exc}` whole: the
                # wedge reason has to leave the URL out as the step failure below does.
                raise simctl.DeviceError(f"web browser fault: {_nav_reason(exc, target)}") from exc
            raise base.SelectorError(
                f"navigate could not load the URL: {_nav_reason(exc, target)}"
            ) from exc

    @_wedge_guard
    def pinch(self, sel: base.Selector, scale: float) -> None:
        # Two fingers level on the element's center; `scale` spreads (>1) or closes (<1) their gap.
        (cx, cy, r), el = self._gesture_anchor(sel)
        # The anchor: `gesture_anchor`'s rule plus the frame and the scale determine both contacts.
        self._log_coordinate("pinch", (cx, cy), el, scale=scale)
        start = [(cx - r, cy), (cx + r, cy)]
        end = [(cx - r * scale, cy), (cx + r * scale, cy)]
        self._touch_drag(start, end)

    @_wedge_guard
    def rotate(self, sel: base.Selector, radians: float) -> None:
        # Two fingers level on the center, rotated about it by `radians`.
        (cx, cy, r), el = self._gesture_anchor(sel)
        self._log_coordinate("rotate", (cx, cy), el, radians=radians)
        start = [(cx - r, cy), (cx + r, cy)]
        end = [_rotate_point(p, (cx, cy), radians) for p in start]
        self._touch_drag(start, end)

    def _gesture_anchor(
        self, sel: base.Selector
    ) -> tuple[tuple[float, float, float], base.Element]:
        """The element's center and a finger half-distance for a two-finger gesture (BE-0251).

        The resolved element travels with them so the caller records what it actuated.
        """
        if "css" in sel:
            # The poll's hit check is a tap's; a gesture needs the frame, which the synthetic element carries.
            _, el = self._css_target(sel["css"], None)
        else:
            el = base.resolve_unique(self.query(), sel)
        return base.gesture_anchor(el["frame"]), el

    def _touch_drag(self, start: list[base.Point], end: list[base.Point], steps: int = 5) -> None:
        """Synthesize a touch drag from `start` to `end` via CDP touch events (Chromium).

        One point per finger: two for `pinch` / `rotate`, one for a `scroll` on a touch context
        (BE-0227). Playwright's `mouse` is single-pointer, so touch goes through the DevTools
        protocol's `Input.dispatchTouchEvent` — the same path a real gesture takes, so the page's
        touch / gesture listeners fire, unlike a synthetic DOM event.
        """
        self._dispatch_touch("touchStart", start)
        for k in range(1, steps + 1):
            t = k / steps
            self._dispatch_touch(
                "touchMove",
                [
                    (s[0] + (e[0] - s[0]) * t, s[1] + (e[1] - s[1]) * t)
                    for s, e in zip(start, end, strict=True)
                ],
            )
        self._dispatch_touch("touchEnd", [])

    def _dispatch_touch(self, event_type: str, points: list[base.Point]) -> None:
        self._cdp_session().send(
            "Input.dispatchTouchEvent",
            {
                "type": event_type,
                "touchPoints": [{"x": x, "y": y, "id": i} for i, (x, y) in enumerate(points)],
            },
        )

    def _cdp_session(self) -> Any:
        """The page's Chromium DevTools session, created once and reused for touch synthesis."""
        if self._cdp is None:
            self._cdp = cast(Any, self._page).context.new_cdp_session(self._page)
        return self._cdp

    @_wedge_guard
    def type_text(self, text: str) -> None:
        # The orchestrator taps `into` before this (see _do_type), focusing the field — same
        # contract every backend relies on, so typing always lands in the just-focused element.
        # `text` is deliberately absent from the record — not even its length (see `actuation.py`).
        self._record_actuation(Actuation(gesture="typeText", via="focused", unit=_UNIT))
        self._page.keyboard.type(text)

    @_wedge_guard
    def delete_text(self, count: int) -> None:
        # `count` backspaces on the focused field (BE-0265). `press` per key, since Playwright has no
        # repeat-count on a single press.
        self._record_actuation(Actuation(gesture="deleteText", via="focused", unit=_UNIT))
        for _ in range(count):
            self._page.keyboard.press("Backspace")

    @_wedge_guard
    def select_all(self, sel: base.Selector) -> None:
        # Focus, then select-all (BE-0265). `ControlOrMeta` is Cmd on a macOS host, where Chromium
        # reads Ctrl+A as "caret to line start" and selects nothing (#2390).
        self.tap(sel)
        self._record_actuation(Actuation(gesture="selectAll", via="focused", unit=_UNIT))
        self._page.keyboard.press("ControlOrMeta+a")

    @_wedge_guard
    def copy_selection(self, sel: base.Selector) -> None:  # noqa: ARG002  # Driver shape
        # Copies the active selection to the clipboard (BE-0265); Cmd+C on a macOS host, where Ctrl+C
        # copies nothing (#2390). The selection `select_all` made is still live, so `sel` goes unused.
        self._record_actuation(Actuation(gesture="copy", via="focused", unit=_UNIT))
        self._page.keyboard.press("ControlOrMeta+c")

    @_wedge_guard
    def paste(self, sel: base.Selector) -> None:
        # Focus, then paste the clipboard at the caret; Cmd+V on a macOS host for the same reason as
        # `copy`.
        self.tap(sel)
        self._record_actuation(Actuation(gesture="paste", via="focused", unit=_UNIT))
        self._page.keyboard.press("ControlOrMeta+v")

    @_wedge_guard
    def press_key(self, key: str, count: int) -> None:
        # The vocabulary is Playwright's own key names (BE-0527), so `key` passes through unmapped.
        self._record_actuation(
            Actuation(gesture="pressKey", via="key", unit=_UNIT, key=key, count=count)
        )
        for _ in range(count):
            self._page.keyboard.press(key)

    @_wedge_guard
    def select_option(self, sel: base.Selector, option: str) -> None:
        # A native <select>'s dropdown isn't in the DOM, so a coordinate click can't switch it
        # deterministically. Resolve the <select> through the determinism core (unique match), then
        # locate it at the resolved point — the same coordinate a click would use, keeping matching
        # in resolve_unique rather than Playwright's engine — and set its value, firing `change` so
        # the page's listeners run exactly as for a user selection (BE-0191).
        #
        # JS returns a sentinel string instead of throwing: a JS Error from evaluate() passes
        # through _wedge_guard as a generic simctl.DeviceError (indistinguishable from a browser
        # crash), so the two failure modes — not a <select>, option value absent — are surfaced as
        # sentinel strings and re-raised here as ElementNotFound (a SelectorError) so the run loop
        # can catch them with the same handler as any other selector failure.
        #
        # Resolves through `_center_checked`, not `_center_with_element`: an overlay covering the
        # <select> makes `elementFromPoint` return the overlay below, `closest('select')` come back
        # null, and the old unchecked path raise the factually wrong "not a <select>" — the selector
        # did resolve to a <select>, occlusion is why the point misses it. Checking first raises
        # `ElementNotTappable` naming the actual cover, like every other web tap-family failure.
        if "css" in sel:
            # A `css` <select> resolves on the page, in the top document alone (BE-0542).
            (x, y), el = self._css_target(sel["css"], None)
            scope, via_label = None, False
        else:
            (x, y), el, scope, via_label = self._center_checked(sel)
        # `option` never reaches the record: like a typed string, it can hold a resolved secret.
        self._log_coordinate("selectOption", (x, y), el, via_label=via_label)
        opt = json.dumps(option)
        # Located in the element's own document: `elementFromPoint` in the main one would stop at
        # the `<iframe>`.
        target: Any = self._page if scope is None else scope.frame
        lx, ly = (x, y) if scope is None else (x - scope.origin[0], y - scope.origin[1])
        result = target.evaluate(
            "(() => {"
            f"const el = document.elementFromPoint({lx}, {ly});"
            # A hit on the <select>'s own <label> finds no <select> above it: take the label's
            # control, the element `_center_checked` just accepted the hit for (BE-0523).
            f"const tie = {json.dumps(via_label)} && el && el.closest('label');"
            "const select = tie ? tie.control : el && el.closest('select');"
            "if (!select || select.tagName !== 'SELECT') return 'no-select';"
            "if (select.matches(':disabled')) return 'disabled-select';"
            f"const option = [...select.options].find(o => o.value === {opt});"
            "if (!option) return 'no-option';"
            # `:disabled` also covers an option under a disabled `<optgroup>`.
            "if (option.matches(':disabled')) return 'disabled-option';"
            f"select.value = {opt};"
            # The pair, in the order a user's selection fires them.
            "select.dispatchEvent(new Event('input', {bubbles: true, composed: true}));"
            "select.dispatchEvent(new Event('change', {bubbles: true}));"
            "return 'ok';"
            "})()"
        )
        if result == "no-select":
            raise base.ElementNotFound(f"selectOption: resolved element is not a <select>: {sel!r}")
        if result == "no-option":
            raise base.ElementNotFound(f"selectOption: no option with value {option!r}: {sel!r}")
        if result == "disabled-select":
            raise base.ElementNotFound(f"selectOption: the <select> is disabled: {sel!r}")
        if result == "disabled-option":
            raise base.ElementNotFound(
                f"selectOption: the option with value {option!r} is disabled: {sel!r}"
            )

    @_wedge_guard
    def choose_files(self, sel: base.Selector, files: Sequence[base.UploadFile]) -> None:
        # Resolves through a dedicated query over every `input[type=file]`, hidden ones included: a
        # page often hides the input behind a styled button, and the ordinary tree skips an element
        # with no box. No pointer input is sent, so the occlusion check does not apply. Uniqueness
        # still does (prime directive 2), counted among the file inputs alone, so a selector that is
        # ambiguous for `tap` can be unique here (BE-0535).
        css = sel.get("css")
        query = css if css is not None else "input[type=file]"
        found = self._evaluate_across_navigation(file_input_script(query, self._id_attributes))
        if not isinstance(found, dict):
            raise simctl.DeviceError(
                f"web browser fault: file input read returned {type(found).__name__}"
            )
        if "error" in found:
            raise base.SelectorError(f"invalid css selector {css!r}: {found['error']}")
        records = [r for r in found.get("inputs", []) if isinstance(r, dict)]
        elements = parse_dom(records)
        elements = _as_tagged_inputs(elements, sel)
        if css is not None:
            if len(records) > 1:
                raise base.AmbiguousSelector(
                    f"{len(records)} {base.AMBIGUOUS_MATCH_MARKER} file inputs for css {css!r}"
                )
            if not records:
                raise base.ElementNotFound(f"chooseFiles: css {css!r} matched no file input")
            chosen = records[0]
        else:
            # `resolve_unique` collapses candidates with identical content, which suits a duplicated
            # XCUITest registration but not here: two hidden inputs share an empty frame and value.
            # The query never lists a node twice, so every extra match is a distinct input.
            matches = base.find_all(elements, sel)
            pick = sel.get("index")
            if pick is None and len(matches) > 1:
                raise base.AmbiguousSelector(
                    f"{len(matches)} {base.AMBIGUOUS_MATCH_MARKER} file inputs for {sel!r}; "
                    "add `index` to disambiguate"
                )
            if pick is None:
                el = base.resolve_unique(elements, sel)
            elif -len(matches) <= pick < len(matches):
                el = matches[pick]
            else:
                raise base.ElementNotFound(
                    f"chooseFiles: index {pick} is out of range for {len(matches)} file inputs"
                )
            # `el` is one of the snapshot's own dicts, so identity finds its record.
            chosen = next(r for e, r in zip(elements, records, strict=True) if e is el)
        if len(files) > 1 and not chosen.get("multiple"):
            raise base.SelectorError(
                f"chooseFiles: the file input {sel!r} has no `multiple` attribute, "
                f"but {len(files)} files were given"
            )
        # The handle comes from the same `document.querySelectorAll` the record's index counts, so the
        # two cannot disagree about shadow roots the way Playwright's own selector engine would.
        index = chosen["index"]
        if not isinstance(index, int):
            raise base.ElementNotFound(f"chooseFiles: the file input moved while resolving {sel!r}")
        js = cast(_HandlePage, self._page).evaluate_handle(
            "([s, i]) => document.querySelectorAll(s)[i] ?? null", [query, index]
        )
        try:
            handle = js.as_element()
            if handle is None:
                raise base.ElementNotFound(
                    f"chooseFiles: the file input moved while resolving {sel!r}"
                )
            self._record_actuation(Actuation(gesture="chooseFiles", via="input", unit=_UNIT))
            # Payloads, not paths: the page sees the authored ref's name and the mapped type.
            handle.set_input_files(
                [{"name": f.name, "mimeType": f.mime_type, "buffer": f.data} for f in files]
            )
        finally:
            js.dispose()

    def set_picker_value(self, sel: base.Selector, value: str) -> None:  # noqa: ARG002  # Driver shape
        # The mirror of `select_option`'s iOS/Android refusal (BE-0356): a picker wheel is a native
        # iOS control with no DOM counterpart — a `<select>` is how the web expresses the same intent.
        raise base.UnsupportedAction(
            "setPickerValue drives a native iOS / Android wheel; use selectOption for a web <select>"
        )

    def select_photos(self, indices: list[int], *, timeout: float) -> None:  # noqa: ARG002  # Driver shape
        raise base.UnsupportedAction(
            "selectPhotos drives a native system photo picker (iOS, Android); the web has none"
        )

    def handle_system_alert(self, sel: base.Selector, timeout: float) -> None:  # noqa: ARG002  # Driver shape
        # BE-0316 is an iOS SpringBoard concept: the web backend has no OS-level permission prompt at
        # all, so it never advertises the capability and preflight rejects the step. Mid-run backstop.
        raise base.UnsupportedAction(
            "handleSystemAlert is iOS-only; the web backend has no OS-level permission prompt"
        )

    def enter_app(self, bundle_id: str) -> None:  # noqa: ARG002  # Driver shape
        # app: rests on a native backend's own app switching (XCUITest's activate(), adb's
        # `am start`); a browser has no bundle-id concept to switch to. Preflight rejects the step before any device work; this is the
        # mid-run backstop.
        raise base.UnsupportedAction(
            "app is not supported on the web backend; it has no bundle ids"
        )

    def leave_app(self) -> None:
        raise base.UnsupportedAction(
            "app is not supported on the web backend; it has no bundle ids"
        )

    def system_alert_labels(self) -> list[str]:
        # No OS-level SpringBoard prompt on the web; the reactive guard's native path never runs here.
        return []

    def notification_banner_frame(self) -> base.Frame | None:
        # No OS-level foreground banner on the web; this backend does not advertise
        # HANDLE_NOTIFICATION_BANNER (BE-0416).
        return None

    def dismiss_blocking_tip(self, tree: list[base.Element] | None = None) -> bool:  # noqa: ARG002  # Driver shape
        # TipKit is an iOS framework; this backend does not advertise HANDLE_TIPKIT_TIP. A
        # browser-owned dialog, the nearest web analogue, is already auto-dismissed by `_on_dialog`.
        return False

    @_wedge_guard
    def wait_for(self, sel: base.Selector) -> bool:
        self._raise_header_failures()
        # Single-shot by contract (BE-0118): delegates to the shared base.default_wait_for so the
        # four backends share one body; the deadline poll lives in base.wait_until, so the timeout
        # is honoured on Web exactly as on the other backends (BE-0251).
        return base.default_wait_for(self, sel)

    @_wedge_guard
    def screenshot(self, path: str) -> None:
        self._raise_header_failures()
        self._shoot(path)

    def _shoot(
        self,
        path: str,
        timeouts: tuple[float | None, ...] = _SHOT_ATTEMPT_TIMEOUTS_MS,
        **options: Any,
    ) -> None:
        """Take one capture through the retry ladder, `options` passed to Playwright (BE-0536).

        Retried on a timeout (issue #2432) or a refused capture (issue #2509) only: a closed page or
        crashed renderer is a real wedge and is reported on the first attempt. The retry is the net
        for a navigation the settle step cannot see, such as one a timer or a page script starts.
        The viewport and full-page captures share it, so a fix here reaches both. A full-page capture
        passes its own `timeouts`: the 5 s first cut sized for a viewport would fail a large page on
        every attempt and redo the whole capture.
        """
        self._settle_navigation()
        for timeout in timeouts[:-1]:
            try:
                self._page.screenshot(path=path, timeout=timeout, **options)
            except Exception as exc:
                if _is_playwright_timeout(exc):
                    self._await_document()
                elif _is_capture_failure(exc):
                    # The refusal brackets the commit, so wait out a swap still in flight (the old,
                    # complete document would satisfy the load wait at once), then let the new
                    # document paint.
                    self._await_commit()
                    with contextlib.suppress(*_playwright_error_types()):
                        self._page.evaluate(_SETTLE_JS)
                else:
                    raise
            else:
                return
        self._page.screenshot(path=path, timeout=timeouts[-1], **options)

    @_wedge_guard
    def capture_full_page(self, path: str, *, max_pixels: int) -> base.FullPageCapture:
        """The whole scrollable page, with its element tree mapped into the image (BE-0536).

        Each attempt reads the page, takes the shutter, and reads again: a document or scroll offset
        that moved means the tree no longer describes the image, so the capture retakes, up to
        `_QUERY_ATTEMPTS` times. A context destroyed by a navigation counts the same.
        """
        reason = "the page never held still"
        for _ in range(_QUERY_ATTEMPTS):
            try:
                return self._full_page_attempt(path, max_pixels)
            except _full_page.Refused as refused:
                reason = str(refused)
            except Exception as exc:
                if not _is_context_destroyed(exc):
                    raise
                reason = "the document was replaced while the page was read"
            self._await_document()
        raise base.FullPageCaptureError(
            f"full-page capture failed after {_QUERY_ATTEMPTS} attempts: {reason}"
        )

    def _full_page_attempt(self, path: str, max_pixels: int) -> base.FullPageCapture:
        self._settle_navigation()
        page = self._page
        pre = _full_page.read_state(page)
        frames_pre = _full_page.read_frames(page)
        skipped: list[None] = []
        tagged = self._tagged_reads
        scoped = self._scoped_query(on_skip=lambda: skipped.append(None), tagged=tagged)
        if skipped:
            raise _full_page.Refused("an iframe detached or navigated while the tree was read")
        before = _full_page.read_state(page)
        if _full_page.identity(pre) != _full_page.identity(before):
            raise _full_page.Refused("the page moved while its tree was read")
        frames_before = _full_page.read_frames(page)
        dpr = float(before["dpr"])
        expected = (int(before["sw"] * dpr), int(before["sh"] * dpr))
        if expected[0] * expected[1] > max_pixels:
            raise base.FullPageCaptureError(
                f"the page is {expected[0]}x{expected[1]} pixels ({expected[0] * expected[1]:,}), "
                f"over the full-page capture budget of {max_pixels:,}; assert an `element` or a "
                f"viewport instead"
            )
        self._shoot(path, _FULL_PAGE_ATTEMPT_TIMEOUTS_MS, full_page=True)
        after = _full_page.read_state(page)
        if _full_page.identity(before) != _full_page.identity(after):
            raise _full_page.Refused("the page scrolled or navigated around the shutter")
        # An iframe that moved while the tree was read, or around the shutter, is marked rather than
        # retaken around: an advertising frame that reloads itself would use up every attempt.
        frames_after = _full_page.read_frames(page, strict=False)
        moved = _full_page.changed_frames(frames_pre, frames_before) | _full_page.changed_frames(
            frames_before, frames_after
        )
        sx, sy = float(before["sx"]), float(before["sy"])
        elements = [
            base.ImageElement(
                el,
                _full_page.to_image(el["frame"], sx, sy, dpr),
                unmappable=scope is not None
                and any(id(frame) in moved for frame, _ in scope.hosts),
            )
            for el, scope in scoped
        ]
        return base.FullPageCapture(
            elements=elements,
            expected_size=expected,
            device_pixel_ratio=dpr,
            document_overflow=max(0.0, float(before["sh"] - before["ch"])),
            scrollers=_full_page.hidden_scrollers(before, frames_before, sx, sy, dpr),
            tagged=tagged,
        )

    def network_collector(self, mocks: list[Mock] | None = None) -> WebNetworkCollector:
        """A collector hooked to this driver's page (Playwright sees every request natively).

        Lets the run loop's `request` assertion + network evidence work on web (BE-0054). `mocks` are
        fulfilled in-process. The whole context is observed and mocked, so a popup's requests
        count too. Imported lazily to keep the page private.
        """
        from bajutsu.common.drivers.web_network import WebNetworkCollector

        self._delays_mocks = any(m.respond.delay_ms for m in mocks or [])
        return WebNetworkCollector(
            self._page, mocks, injected=self.injected_header_names, context=self._context
        )

    # Runs anywhere Bajutsu runs (BE-0450): None means no host restriction.
    HOST_OS: frozenset[str] | None = None

    # The browser kinds that keep `fullPageScreenshot` (BE-0536), read by `capabilities_for_run` and
    # `capabilities()`; the static `CAPABILITIES` carries the token for the route. An entry needs the relayout and
    # lazy-load fixture (`tests/test_full_page_web.py`) to show neither on that engine. Chromium,
    # WebKit, and Firefox have been measured; `chrome` and `edge` never join: they run system
    # builds that update outside Playwright, which nothing measures.
    FULL_PAGE_SCREENSHOT_KINDS: frozenset[str] = frozenset({"chromium", "webkit", "firefox"})

    # The browser kinds that keep `multiTouch`: `pinch` and `rotate` synthesize touches through a CDP session,
    # which Playwright provides on Chromium-based browsers only. `chrome` and `edge` are Chromium channels.
    MULTI_TOUCH_KINDS: frozenset[str] = frozenset({"chromium", "chrome", "edge"})

    # Playwright has a genuine semantic click, native auto-waiting, native network observation +
    # stubbing, and (via CDP touch synthesis) two-finger gestures (BE-0054). Class constant so the
    # preflight (BE-0082) reads it via `backends.capabilities_for` without starting a browser.
    CAPABILITIES = frozenset(
        {
            base.Capability.QUERY,
            base.Capability.ELEMENTS,
            base.Capability.SCREENSHOT,
            base.Capability.SEMANTIC_TAP,
            base.Capability.CONDITION_WAIT,
            base.Capability.NETWORK,
            base.Capability.MULTI_TOUCH,
            base.Capability.SELECT_OPTION,
            base.Capability.CHOOSE_FILES,
            base.Capability.TEXT_SELECTION,
            base.Capability.URL_NAVIGATION,
            base.Capability.VIEWPORT_RESIZE,
            base.Capability.ELEMENT_ATTRIBUTE,
            base.Capability.CSS_SELECTOR,
            base.Capability.TAG_SELECTOR,
            # Declared so the `web` route stays routable and a `fullPage` job reaches a worker, whose
            # run preflight refuses it loudly (BE-0536); `FULL_PAGE_SCREENSHOT_KINDS` strips it per kind.
            base.Capability.FULL_PAGE_SCREENSHOT,
            # The context's recording and the browser console (`driver_interval`); no appTrace.
            base.Capability.VIDEO,
            base.Capability.DEVICE_LOG,
            # `keyboard.press` takes every `press` key by its own name (BE-0527).
            *base.PRESS_KEY_CAPABILITIES,
        }
    )

    def capabilities(self) -> set[str]:
        caps = set(self.CAPABILITIES)
        # Narrowed as `capabilities_for_run` narrows a preset target, so the two sets agree (BE-0528).
        if self._device_mode != "desktop":
            caps.discard(base.Capability.VIEWPORT_RESIZE)
        if self._browser_kind not in self.FULL_PAGE_SCREENSHOT_KINDS:
            caps.discard(base.Capability.FULL_PAGE_SCREENSHOT)
        if self._browser_kind not in self.MULTI_TOUCH_KINDS:
            caps.discard(base.Capability.MULTI_TOUCH)
        return caps


def _css_attribute_of(
    matches: list[tuple[base.Element, list[str | None]]] | base.SelectorError,
    css: str,
    column: int,
) -> str | None:
    """The attribute on the one visible element a `css` selector matches (BE-0542).

    Unlike a tree selector, no content-identical twins are collapsed: two visible matches of one CSS
    string are two elements the author must tell apart.
    """
    if isinstance(matches, base.SelectorError):
        raise matches
    if not matches:
        raise base.ElementNotFound(f"0 visible elements matched css {css!r}")
    if len(matches) > 1:
        raise base.AmbiguousSelector(
            f"{len(matches)} {base.AMBIGUOUS_MATCH_MARKER} css {css!r} (visible elements only)"
        )
    values = matches[0][1]
    return values[column] if column < len(values) else None


def _attribute_of(
    rows: list[tuple[base.Element, list[str | None]]],
    elements: list[base.Element],
    sel: base.Selector,
    name: str,
    column: int,
) -> str | None:
    """`name`'s value on the one element `sel` resolves to among `rows` (BE-0466)."""
    el = base.resolve_unique(elements, sel)
    # `resolve_unique` collapses content-identical twins, which compare no attribute; twins that
    # disagree on this one are two elements the read cannot tell apart, so they stay ambiguous.
    values = {
        vals[column] if column < len(vals) else None
        for e, vals in rows
        if len(_collapse_identical_duplicates([el, e])) == 1
    }
    if len(values) > 1:
        raise base.AmbiguousSelector(
            f"content-identical elements matched {sel!r} with different "
            f"{name!r} values — give them a distinguishing id attribute"
        )
    return values.pop()
