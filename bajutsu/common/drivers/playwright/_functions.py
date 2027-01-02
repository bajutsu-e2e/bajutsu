"""Start a browser, normalize the DOM into elements, and synthesize gestures on the page."""

from __future__ import annotations

import contextlib
import functools
import json
import math
import re
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import urlsplit

from bajutsu.common.devices import errors as device_errors
from bajutsu.common.devices.browsers import browser_launch
from bajutsu.common.devices.errors import PreconditionError
from bajutsu.common.drivers import base
from bajutsu.common.drivers.dom import (
    ATTRIBUTE_QUERY_JS,
    CSS_QUERY_JS,
    DEFAULT_ID_ATTRIBUTES,
    FILE_INPUT_QUERY_JS,
    QUERY_JS,
    TAGGED_ATTRIBUTE_QUERY_JS,
    TAGGED_QUERY_JS,
    parse_dom_with_attributes,
)
from bajutsu.common.scenario.models.web_context import WebContext

from ._frame_scope import _FrameScope
from ._page import _Page
from ._shared import Starter
from ._started import _Started

if TYPE_CHECKING:
    from .playwright_driver import PlaywrightDriver


# Playwright's error types, imported lazily and cached so the heavy dep stays off the default path
# (an empty tuple when the web extra isn't installed — there is then no real browser to wedge).
# `Error` is the base of every Playwright browser-side failure (TimeoutError is one of its
# subclasses); the crawl deliberately treats the whole family as recoverable lane faults — a Tier-1
# discovery tool isolates and relaunches a bad lane rather than aborting, and the worker's
# retire-after-N counter bounds the cost if a lane never heals. Narrowing to specific subclasses
# would risk an unlisted wedge type aborting the crawl instead.
_PW_ERRORS: tuple[type[BaseException], ...] | None = None


def _rotate_point(p: base.Point, center: base.Point, radians: float) -> base.Point:
    """Rotate point `p` about `center` by `radians` (for two-finger rotate synthesis)."""
    dx, dy = p[0] - center[0], p[1] - center[1]
    cos, sin = math.cos(radians), math.sin(radians)
    return (center[0] + dx * cos - dy * sin, center[1] + dx * sin + dy * cos)


def _device_context_kwargs(pw: Any, device_mode: str) -> dict[str, Any]:
    """Resolve a web target's device mode (BE-0228) to `new_context` kwargs.

    "desktop" (the default) is a plain context with no emulation, so the mapping is empty and today's
    behaviour is unchanged — `playwright.devices` is never consulted. Any other value is a Playwright
    device preset name whose descriptor (viewport / device_scale_factor / is_mobile / has_touch /
    user_agent) spreads straight into `new_context`. An unknown name fails loudly here, at driver
    start before any scenario step runs, rather than silently driving the desktop layout.
    """
    if device_mode == "desktop":
        return {}
    try:
        descriptor = pw.devices[device_mode]
    except KeyError:
        # Only the lookup is guarded: a KeyError raised while *copying* the descriptor below would be
        # a real fault, not a bad name, and must not be mislabelled as an unknown preset.
        raise ValueError(
            f"unknown runsOn.browser.emulate {device_mode!r}: use 'desktop' or a Playwright device preset name "
            "(e.g. 'iPhone 13'); see playwright.devices for the full list"
        ) from None
    return dict(descriptor)


def _size_context_kwargs(
    viewport: tuple[int, int] | None, device_scale_factor: float | None
) -> dict[str, Any]:
    """A target's explicit size (BE-0528) as `new_context` kwargs; none for a key left unset.

    Only the two screen fields are set, so the user agent, `is_mobile`, and `has_touch` keep their
    desktop values. Config load refuses either beside a preset, so the two never both answer.
    """
    out: dict[str, Any] = {}
    if viewport is not None:
        out["viewport"] = {"width": viewport[0], "height": viewport[1]}
    if device_scale_factor is not None:
        out["device_scale_factor"] = device_scale_factor
    return out


def _storage_state_kwargs(web_context: WebContext | None) -> dict[str, Any]:
    """The `storage_state` option of `new_context` for a context block that names a file (BE-0529)."""
    if web_context is None or web_context.storage_state is None:
        return {}
    return {"storage_state": web_context.storage_state}


def _add_cookies(context: Any, web_context: WebContext | None) -> None:
    """Overlay the block's cookies on a fresh context, after any storage state it started from.

    A value that still holds a `${...}` token was never resolved (the token names nothing the run
    provides), so the scenario fails here rather than sending the literal token to the app as a
    session. A cookie the browser itself refuses fails the same way. The message names the cookie
    and never its value.
    """
    if web_context is None or not web_context.cookies:
        return
    for c in web_context.cookies:
        if "${" in c.value or "${" in (c.domain or ""):
            raise PreconditionError(
                f"cookie {c.name!r} still holds an unresolved ${{...}} token: "
                "its value is not a secret or hook output this run provides"
            )
        cookie: dict[str, Any] = {
            "name": c.name,
            "value": c.value,
            "path": c.path,
            "secure": c.secure,
            "httpOnly": c.http_only,
        }
        if c.domain is not None:
            cookie["domain"] = c.domain
        if c.same_site is not None:
            cookie["sameSite"] = c.same_site
        if c.expires is not None:
            cookie["expires"] = c.expires
        # One at a time, so a refusal names its cookie.
        try:
            context.add_cookies([cookie])
        except _playwright_error_types() as exc:
            # A closed, crashed, or hung browser judged nothing: leave it to be reported as that.
            if _is_browser_fault(exc, "") or type(exc).__name__ == "TimeoutError":
                raise
            # The browser's own message is dropped: nothing bounds what it quotes.
            raise PreconditionError(
                f"the browser refused cookie {c.name!r}: check its name, value, domain, path, "
                "expires, secure, and sameSite"
            ) from None


def _start_browser(
    kind: str,
    device_mode: str = "desktop",
    viewport: tuple[int, int] | None = None,
    device_scale_factor: float | None = None,
    web_context: WebContext | None = None,
    bidi_port: int | None = None,
) -> Starter:  # pragma: no cover - needs a browser
    """A `Starter` that launches the browser a `runsOn.browser.kind` names (BE-0076, BE-0468).

    Each engine is reached the same way — `getattr(pw, engine)` — so firefox / webkit launch through
    the identical path that was hard-wired to Chromium, and Chrome / Edge are chromium on a channel.
    A fresh context is the `erase` equivalent (no cookies / storage carried over). `device_mode`
    emulates a phone (BE-0228); desktop is unchanged. `viewport` and `device_scale_factor` size a
    desktop context (BE-0528). Playwright is imported lazily so the default path stays free.
    """
    engine, channel = browser_launch(kind)

    def start(headless: bool) -> _Started:
        from playwright.sync_api import sync_playwright

        pw = sync_playwright().start()
        try:
            # A headed run adds a small slow-motion so a human can actually follow each action; headless
            # (the default / CI) stays at full speed.
            browser = getattr(pw, engine).launch(
                headless=headless,
                slow_mo=0 if headless else 250,
                **_channel(channel),
                **_bidi(bidi_port),
            )
            # reduced_motion="reduce" is the determinism lever (BE-0191 unit 5): CSS transitions the app
            # under test may run (e.g. the serve UI's own themable motion, dogfooded in demos/serve-ui/)
            # collapse to instant, so condition-wait assertions never race an animation and an element is
            # never briefly duplicated mid-transition. Motion is a look, never part of the verdict. The
            # device descriptor (BE-0228) rides alongside it, empty for the desktop default.
            context = browser.new_context(
                reduced_motion="reduce",
                **_device_context_kwargs(pw, device_mode),
                **_size_context_kwargs(viewport, device_scale_factor),
                **_storage_state_kwargs(web_context),
            )
            _add_cookies(context, web_context)
            page = context.new_page()
            # cast bridges playwright's real Page to our structural _Page: mypy only sees the real type
            # when the web extra is installed, and a bare type-ignore comment would be flagged unused when
            # it isn't (so it can't satisfy both environments — the cast does).
            return _Started(pw, browser, context, cast(_Page, page))
        except BaseException:
            # Stopping Playwright also ends the browser it launched; a live Playwright would leave
            # an event loop on this thread and make every later start fail.
            with contextlib.suppress(Exception):
                pw.stop()
            raise

    return start


def _bidi(port: int | None) -> dict[str, Any]:
    """The Firefox launch keywords that open the Remote Agent for the header interceptor (BE-0568)."""
    if port is None:
        return {}
    return {"args": [f"--remote-debugging-port={port}"]}


def _channel(channel: str | None) -> dict[str, str]:
    """The `launch` keyword for an installed browser's channel; none for a bundled engine."""
    return {"channel": channel} if channel is not None else {}


def _playwright_error_types() -> tuple[type[BaseException], ...]:
    global _PW_ERRORS  # noqa: PLW0603  # memoizes the optional import once per process
    if _PW_ERRORS is None:
        try:
            from playwright.sync_api import Error
            from playwright.sync_api import TimeoutError as _Timeout

            _PW_ERRORS = (Error, _Timeout)
        except ImportError:
            _PW_ERRORS = ()
    return _PW_ERRORS


# What `_IFRAME_CONTENT_BOX_JS` answers for an iframe that is drawn but cannot be placed.
_UNTRANSLATABLE = "untranslatable"

# An `<iframe>`'s content box — where its document's (0, 0) sits — in its owner document's viewport,
# or null when the iframe is not rendered. Border and padding are inside the bounding rect but outside
# the child viewport, so both are stepped over. Any transform but a pure translation on the iframe or an
# ancestor (a zoomed device preview, a mirrored or rotated frame) yields `_UNTRANSLATABLE`: the child's rects
# are untransformed, so offsetting them by the iframe's origin would aim a click somewhere else with no
# error. Not reading it fails loudly. A size-preserving one (`rotate(180deg)`, `scaleX(-1)`) leaves the
# bounding rect's size unchanged, so the transform itself is read up the ancestor chain, across shadow
# roots; the size comparison still catches `zoom`, which no transform property reports.
_IFRAME_CONTENT_BOX_JS = """
(el) => {
  const style = getComputedStyle(el);
  if (style.display === 'none' || style.visibility === 'hidden') return null;
  // Nothing of it is drawn (a `display: none` ancestor, a zero size, `scale(0)`), so nothing is lost
  // by not reading it; a transform on a drawn iframe is a different answer, checked below.
  const r = el.getBoundingClientRect();
  const pl = parseFloat(style.paddingLeft) || 0, pt = parseFloat(style.paddingTop) || 0;
  const pr = parseFloat(style.paddingRight) || 0, pb = parseFloat(style.paddingBottom) || 0;
  if (r.width <= 0 || r.height <= 0
      || el.clientWidth - pl - pr <= 0 || el.clientHeight - pt - pb <= 0) return null;
  const up = (n) => n.parentElement
    || (n.getRootNode() instanceof ShadowRoot ? n.getRootNode().host : null);
  for (let n = el; n; n = up(n)) {
    const s = getComputedStyle(n);
    // An identity `scale: 1` / `rotate: 0deg` (what Tailwind's `scale-100` / `rotate-0` compile to)
    // computes to a string other than 'none' yet moves nothing, so the value itself is checked.
    if (s.rotate && s.rotate !== 'none' && parseFloat(s.rotate.split(' ').pop()) !== 0) {
      return 'untranslatable';
    }
    if (s.scale && s.scale !== 'none' && s.scale.split(' ').some((v) => parseFloat(v) !== 1)) {
      return 'untranslatable';
    }
    if (s.transform && s.transform !== 'none') {
      const m = new DOMMatrixReadOnly(s.transform);
      if (m.a !== 1 || m.b !== 0 || m.c !== 0 || m.d !== 1 || !m.is2D) return 'untranslatable';
    }
  }
  if (Math.abs(r.width - el.offsetWidth) > 0.5 || Math.abs(r.height - el.offsetHeight) > 0.5) {
    return 'untranslatable';
  }
  return [r.x + el.clientLeft + pl, r.y + el.clientTop + pt,
          el.clientWidth - pl - pr, el.clientHeight - pt - pb];
}
"""
# The script returns the sentinel as a literal on four paths, so keep the spellings in step.
assert _IFRAME_CONTENT_BOX_JS.count(f"'{_UNTRANSLATABLE}'") == 4


# A child frame's records, plus whether it is cross-origin to the top page. Reaching into
# `window.top.document` throws across an origin boundary, which also tells two opaque origins apart
# (a `data:` iframe in an `about:blank` page): both report `location.origin` as the string "null".
# The one probe every frame script shares, so the tagged variant cannot drift from the untagged ones.
_CROSS_ORIGIN_PROBE = """  let crossOrigin = false;
  try { void window.top.document; } catch (e) { crossOrigin = true; }"""

_FRAME_QUERY_JS = f"""
(idAttrs) => {{
{_CROSS_ORIGIN_PROBE}
  return {{crossOrigin, records: ({QUERY_JS})(idAttrs)}};
}}
"""

# `_FRAME_QUERY_JS` reading the named attributes per record (BE-0466), for `_iframe_records`.
_FRAME_ATTRIBUTE_QUERY_JS = f"""
(attrs, idAttrs) => {{
{_CROSS_ORIGIN_PROBE}
  return {{crossOrigin, records: ({ATTRIBUTE_QUERY_JS})(attrs, idAttrs)}};
}}
"""


def _frame_script(attributes: list[str] | None, tagged: bool, id_attributes: Sequence[str]) -> str:
    """The script that reads one child frame: its records, and whether it is cross-origin.

    Reaching into `window.top.document` throws across an origin boundary, which also tells two opaque
    origins apart (a `data:` iframe in an `about:blank` page): both report `location.origin` as the
    string "null". `attributes` reads each record's named attributes too (BE-0466), and `tagged` adds
    the tagged layer's records under `tagged` (BE-0577).
    """
    ids = _id_args(id_attributes)
    if not tagged:
        if attributes is None:
            return _call_script(_FRAME_QUERY_JS, *ids) if ids else _FRAME_QUERY_JS
        return _call_script(_FRAME_ATTRIBUTE_QUERY_JS, attributes, *ids)
    page_fn, tagged_fn = (
        (QUERY_JS, TAGGED_QUERY_JS)
        if attributes is None
        else (ATTRIBUTE_QUERY_JS, TAGGED_ATTRIBUTE_QUERY_JS)
    )
    args = ", ".join(json.dumps(a) for a in (*(() if attributes is None else (attributes,)), *ids))
    tagged_part = f", tagged: ({tagged_fn})({args})"
    return f"""() => {{
{_CROSS_ORIGIN_PROBE}
  return {{crossOrigin, records: ({page_fn})({args}){tagged_part}}};
}}"""


def _call_script(fn: str, *args: Any) -> str:
    """`fn`, a function expression, as a script that calls it with `args` (JSON-encoded)."""
    return f"() => ({fn})({', '.join(json.dumps(a) for a in args)})"


def _id_args(id_attributes: Sequence[str]) -> tuple[list[str], ...]:
    """The trailing script arguments that select the id attributes: none for the default list.

    The page scripts default to `data-testid` themselves, so a target that never set `idAttributes`
    sends the very script it always did (BE-0543).
    """
    return () if tuple(id_attributes) == DEFAULT_ID_ATTRIBUTES else (list(id_attributes),)


def query_script(id_attributes: Sequence[str]) -> str:
    """The expression that reads the main document's elements under `id_attributes`."""
    extra = _id_args(id_attributes)
    return _call_script(QUERY_JS, *extra) if extra else QUERY_JS


def tagged_query_script(id_attributes: Sequence[str]) -> str:
    """The expression that reads the main document's page records and its tagged layer at once (BE-0577)."""
    args = ", ".join(json.dumps(a) for a in _id_args(id_attributes))
    return f"() => ({{records: ({QUERY_JS})({args}), tagged: ({TAGGED_QUERY_JS})({args})}})"


def tagged_attribute_script(names: list[str], id_attributes: Sequence[str]) -> str:
    """`tagged_query_script` reading each of `names` per record, from one instant (BE-0577)."""
    args = ", ".join(json.dumps(a) for a in (names, *_id_args(id_attributes)))
    return (
        f"() => ({{records: ({ATTRIBUTE_QUERY_JS})({args}),"
        f" tagged: ({TAGGED_ATTRIBUTE_QUERY_JS})({args})}})"
    )


def attribute_query_script(names: list[str], id_attributes: Sequence[str]) -> str:
    """The expression that reads the main document's elements with each of `names` (BE-0466)."""
    return _call_script(ATTRIBUTE_QUERY_JS, names, *_id_args(id_attributes))


def css_query_script(css: Sequence[str], id_attributes: Sequence[str]) -> str:
    """The expression that resolves each `css` string against the main document (BE-0542)."""
    return _call_script(CSS_QUERY_JS, list(css), *_id_args(id_attributes))


def file_input_script(selector: str, id_attributes: Sequence[str]) -> str:
    """The expression that lists the file inputs *selector* matches in the main document (BE-0535)."""
    return _call_script(FILE_INPUT_QUERY_JS, selector, *_id_args(id_attributes))


def css_attribute_script(
    names: list[str], css: Sequence[str], id_attributes: Sequence[str], tagged: bool = False
) -> str:
    """One expression that reads the tree's attributes and each `css` match's, from one instant (BE-0542).

    An `attribute` assertion resolves a `css` selector in the very page call that reads the
    attribute, so no navigation or re-render can fall between finding the element and reading it.
    The id attributes are always passed explicitly here: the css script takes `attrs` after them.
    `tagged` adds the tagged layer's records under `tagged`, for a block that mixes a `tag` selector
    with a `css` one (BE-0577).
    """
    ids = list(id_attributes)
    row_args = ", ".join(json.dumps(a) for a in (names, *_id_args(id_attributes)))
    tagged_part = f", tagged: ({TAGGED_ATTRIBUTE_QUERY_JS})({row_args})" if tagged else ""
    return (
        "() => ({rows: ("
        + ATTRIBUTE_QUERY_JS
        + ")("
        + row_args
        + ")"
        + tagged_part
        + ", css: ("
        + CSS_QUERY_JS
        + ")("
        + ", ".join(json.dumps(a) for a in (list(css), ids, names))
        + ")})"
    )


def _intersect(a: base.Frame, b: base.Frame | None) -> base.Frame | None:
    """The overlap of two rects, `a` itself when `b` is unbounded, or None when they do not meet.

    Touching edges do not meet: a row starting exactly at an iframe's bottom edge is not on screen.
    A rect with a zero side (a hairline rule) still meets whatever it lies inside.
    """
    if b is None:
        return a
    x, y = max(a[0], b[0]), max(a[1], b[1])
    right, bottom = min(a[0] + a[2], b[0] + b[2]), min(a[1] + a[3], b[1] + b[3])
    if right < x or bottom < y or (right == x and a[2] > 0) or (bottom == y and a[3] > 0):
        return None
    return (x, y, right - x, bottom - y)


def _attached_children(frame: Any) -> list[Any]:
    """`frame`'s child frames that are still in the page.

    Playwright's Python client never takes a removed `<iframe>` out of its parent's `child_frames`; it
    only marks the frame detached. Reading one fails for as long as the page lives, so it has to be
    told apart from a live frame whose read failed.
    """
    return [child for child in frame.child_frames if not child.is_detached()]


def _attached_frames(page: _Page) -> list[Any]:
    """Every `<iframe>`'s frame in the page now, nested ones included."""
    main = getattr(page, "main_frame", None)
    if main is None:
        return []
    out: list[Any] = []
    pending = _attached_children(main)
    while pending:
        frame = pending.pop()
        out.append(frame)
        pending += _attached_children(frame)
    return out


def _iframe_elements(
    page: _Page,
    id_attributes: Sequence[str] = DEFAULT_ID_ATTRIBUTES,
    on_skip: Callable[[], None] | None = None,
    tagged: bool = False,
    on_untranslatable: Callable[[], None] | None = None,
) -> list[tuple[base.Element, _FrameScope]]:
    """Every iframe's elements (nested ones included), framed in main-page CSS pixels."""
    records = _iframe_records(page, None, id_attributes, on_skip, tagged, on_untranslatable)
    return [(el, scope) for el, scope, _ in records]


def _content_box(
    frame: Any, on_untranslatable: Callable[[], None] | None = None
) -> list[float] | None:
    """`frame`'s content box in its owner's viewport, or None when there is nothing to read.

    A handle pins its DOM node until disposed, and `query()` is what condition waits poll, so the
    box is read and the handle released at once.
    """
    host = frame.frame_element()
    try:
        box = host.evaluate(_IFRAME_CONTENT_BOX_JS)
    finally:
        host.dispose()
    if box == _UNTRANSLATABLE and on_untranslatable is not None:
        on_untranslatable()
    return box if isinstance(box, list) else None


def _iframe_records(
    page: _Page,
    attributes: list[str] | None = None,
    id_attributes: Sequence[str] = DEFAULT_ID_ATTRIBUTES,
    on_skip: Callable[[], None] | None = None,
    tagged: bool = False,
    on_untranslatable: Callable[[], None] | None = None,
) -> list[tuple[base.Element, _FrameScope, list[str | None]]]:
    """Every iframe's elements, each with its frame and the `attributes` read for it (BE-0466).

    `attributes` None reads none, and every third member is empty. `tagged` adds each frame's tagged
    layer after its page records (BE-0577), clipped and framed the same way.

    Walks Playwright's frame tree rather than `contentDocument` from page JS, so a cross-origin
    iframe — out of reach of the parent's script — is read too, its elements marked
    `crossOriginFrame`. An element scrolled or clipped
    outside any enclosing iframe's box is not on screen and is left out; one outside the main
    viewport is kept, the same as a main-document element (BE-0326). A frame already removed from the
    page has no content to read, so it is left out without a word. A frame that detaches or
    navigates mid-read is skipped: its content is not observable in this snapshot. `on_skip` is
    called once per such detached or navigated frame, so the caller can refuse or re-read a tree that
    left one unread (BE-0536); `query()` re-reads and then fails rather than return it.
    `on_untranslatable` is called once per visible iframe a transform keeps from being placed, which
    no re-read can fix; `query()` marks the snapshot incomplete. An injected page without a frame
    tree yields nothing.
    """
    main = getattr(page, "main_frame", None)
    if main is None:
        return []
    out: list[tuple[base.Element, _FrameScope, list[str | None]]] = []
    script = _frame_script(attributes, tagged, id_attributes)

    def walk(
        frame: Any,
        origin: base.Point,
        clip: base.Frame | None,
        hosts: tuple[tuple[Any, base.Point], ...],
    ) -> None:
        for child in _attached_children(frame):
            try:
                box = _content_box(child, on_untranslatable)
                if not box or box[2] <= 0 or box[3] <= 0:
                    continue
                child_origin = (origin[0] + box[0], origin[1] + box[1])
                child_clip = _intersect((*child_origin, box[2], box[3]), clip)
                if child_clip is None:
                    continue
                result = child.evaluate(script)
            except _playwright_error_types():
                if on_skip is not None:
                    on_skip()
                continue
            scope = _FrameScope(child, child_origin, (*hosts, (child, origin)))
            records = result.get("records") if isinstance(result, dict) else None
            cross_origin = isinstance(result, dict) and result.get("crossOrigin") is True
            tagged_records = result.get("tagged") if isinstance(result, dict) else None
            both = [
                *(records if isinstance(records, list) else []),
                *(tagged_records if isinstance(tagged_records, list) else []),
            ]
            for el, value in parse_dom_with_attributes(both):
                x, y, w, h = el["frame"]
                shifted = (x + child_origin[0], y + child_origin[1], w, h)
                if _intersect(shifted, child_clip) is None:
                    continue
                el["frame"] = shifted
                if cross_origin:
                    el["crossOriginFrame"] = True
                out.append((el, scope, value))
            walk(child, child_origin, child_clip, scope.hosts)

    walk(main, (0.0, 0.0), None, ())
    return out


def _wedge_guard[F: Callable[..., Any]](method: F) -> F:
    """Turn a browser-side failure into the "lane wedged" `device_errors.DeviceError` signal (BE-0077).

    A renderer crash, a hung page, a navigation timeout — any Playwright error from a page operation —
    re-raises as `device_errors.DeviceError`. Only the crawl recovers from it: a pool worker isolates the
    wedge (handing its frontier entry back and relaunching the browser) instead of sinking the crawl.
    On the `run` path it is a device fault that fails the scenario, so the message does not call it
    recoverable (issue #2509). Selection failures (`base.SelectorError`) and an obstructed-target
    failure (`base.ElementNotTappable`) are not wedges and pass through unchanged, as do real bugs
    (any non-Playwright exception).
    """

    @functools.wraps(method)
    def wrapper(self: PlaywrightDriver, *args: Any, **kwargs: Any) -> Any:
        try:
            return method(self, *args, **kwargs)
        except (base.SelectorError, base.ElementNotTappable):
            raise
        except Exception as exc:
            if isinstance(exc, _playwright_error_types()):
                raise device_errors.DeviceError(f"web browser fault: {exc}") from exc
            raise

    return cast(F, wrapper)


def _is_browser_fault(exc: BaseException, target: str) -> bool:
    """Whether *exc* says the page is gone or crashed — a browser fault, not a bad URL (BE-0464).

    Playwright raises `TargetClosedError` for a closed page, but exports the class only from its
    private `_impl` package, so it is matched by name across the error's class hierarchy. A renderer
    crash has no class of its own: its message ("Page crashed", "...because page crashed!") is the
    only signal, read with *target* removed so a URL path like `/page-crashed` cannot fake one.
    """
    if any(cls.__name__ == "TargetClosedError" for cls in type(exc).__mro__):
        return True
    return "page crashed" in str(exc).replace(target, "").lower()


def _is_context_destroyed(exc: BaseException) -> bool:
    """Whether *exc* is an `evaluate` that lost its document to a navigation mid-call (issue #2432).

    The old document's execution context is torn down when a navigation commits, so a script running
    across that instant fails with this message; the same script against the new document succeeds.
    Playwright gives the failure no class of its own, so the message is the only signal.
    """
    return isinstance(exc, _playwright_error_types()) and (
        "execution context was destroyed" in str(exc).lower()
    )


def _is_capture_failure(exc: BaseException) -> bool:
    """Whether *exc* is Chromium refusing a screenshot while a navigation swaps the page (issue #2509).

    A capture issued a few milliseconds around a script-initiated navigation's commit fails with this
    protocol error even though the browser is healthy, and a recapture once the new document has
    painted succeeds. Playwright gives the failure no class of its own, so the message is the only
    signal.
    """
    return isinstance(exc, _playwright_error_types()) and (
        "unable to capture screenshot" in str(exc).lower()
    )


def _is_playwright_timeout(exc: BaseException) -> bool:
    """Whether *exc* is Playwright's own `TimeoutError`, matched by name like `_is_browser_fault`.

    By name rather than by the imported class so a test can stand one in through `_PW_ERRORS`, the
    way the wedge tests already stand in Playwright's base `Error`.
    """
    return isinstance(exc, _playwright_error_types()) and any(
        cls.__name__ == "TimeoutError" for cls in type(exc).__mro__
    )


def _is_main_frame(frame: Any) -> bool:
    """Whether *frame* is the page's top-level frame rather than an `<iframe>`.

    A frame-less stand-in counts as the main frame, the same fallback `_on_response` uses.
    """
    return getattr(frame, "parent_frame", None) is None


def _nav_reason(exc: BaseException, target: str) -> str:
    """The first meaningful line of a `goto` error, with the URL left out (BE-0464).

    The URL can carry a substituted `${secrets.*}` value, and Playwright may echo it percent-encoded
    where value redaction cannot match it, so the reason drops it the way the `http` step reports only
    a transport failure's reason.
    """
    lines = [line for line in str(exc).splitlines() if line.strip()]
    if not lines:
        return type(exc).__name__
    first = lines[0].replace(target, "<url>")
    return re.sub(r"\s+at\s+\S+\s*$", "", first)


def _page_address(url: str) -> str:
    """*url* without credentials, query, or fragment, any of which can carry a secret.

    A non-HTTP address is cut to its scheme: a `data:` URL holds the whole document.
    """
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        return f"{parts.scheme}:" if parts.scheme else "an unknown address"
    return f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}{parts.path}"


def web_is_alive(driver: PlaywrightDriver, elements: list[base.Element]) -> bool:
    """The web crash signal for the crawl (BE-0066).

    False on an uncaught JS exception, a 4xx/5xx main-frame navigation, or a blank document. All
    three are machine facts (an event fired, a status number, an empty element set), so prime
    directive #1 holds — AI stays out of the verdict. This is the web counterpart of the iOS
    accessibility-tree `is_app_alive`.
    """
    if driver.pop_page_errors():
        return False
    status = driver.last_nav_status()
    if status is not None and status >= 400:
        return False
    return bool(elements)
