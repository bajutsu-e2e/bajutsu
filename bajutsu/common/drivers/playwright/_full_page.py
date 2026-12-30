"""The page reads behind a full-page capture (BE-0536): document state, scrollers, and iframe identity.

Everything here is a read; `PlaywrightDriver.capture_full_page` brackets the shutter with it. The
mapping rule is the one the placement fixture measured on Chromium: a `position: fixed` element and
a stuck `position: sticky` element land at their viewport frame plus the scroll offset, exactly as an
in-flow element does, so one uniform shift maps every frame (`tests/test_full_page_web.py`).
"""

from __future__ import annotations

from typing import Any, NamedTuple

from bajutsu.common.drivers import base

from ._functions import (
    _IFRAME_CONTENT_BOX_JS,
    _attached_children,
    _intersect,
    _playwright_error_types,
)

# One document's scroll state, identity, and its qualifying scrollers. `scrollers` excludes the
# document's own scrolling element and a body whose overflow propagates to the viewport; it leaves
# out a scroller the user cannot see (hidden, fully transparent, zero-area, off the document) and one
# that hides a pixel or less, which is layout rounding. Frames are viewport-relative CSS pixels.
# The document's size comes from the scrolling element, not `documentElement`: with no doctype
# (quirks mode) Firefox gives the root's own content height, while the scrolling element (the body
# there) reports the viewport-floored size the screenshot has (BE-0536).
_STATE_JS = """
() => {
  const de = document.documentElement;
  const se = document.scrollingElement || de;
  const sx = window.scrollX, sy = window.scrollY;
  const propagates = getComputedStyle(de).overflowY === 'visible';
  const faded = (n) => {
    for (let e = n; e; e = e.parentElement) {
      if (parseFloat(getComputedStyle(e).opacity) === 0) return true;
    }
    return false;
  };
  const label = (n) => n.getAttribute('data-testid') || n.id
    || (n.tagName.toLowerCase() + (n.className && typeof n.className === 'string'
        ? '.' + n.className.trim().split(/\\s+/).join('.') : ''));
  const docW = Math.max(se.scrollWidth, se.clientWidth);
  const docH = Math.max(se.scrollHeight, se.clientHeight);
  const scrollers = [];
  for (const n of document.querySelectorAll('*')) {
    if (n === de || (n === document.body && propagates)) continue;
    const cs = getComputedStyle(n);
    if (cs.overflowY !== 'auto' && cs.overflowY !== 'scroll') continue;
    const hidden = n.scrollHeight - n.clientHeight;
    if (hidden <= 1) continue;
    if (cs.visibility === 'hidden' || faded(n)) continue;
    const r = n.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) continue;
    const left = r.left + sx, top = r.top + sy;
    if (left + r.width <= 0 || top + r.height <= 0 || left >= docW || top >= docH) continue;
    scrollers.push({frame: [r.left, r.top, r.width, r.height], hidden, label: label(n)});
  }
  return {
    href: location.href.split('#')[0], timeOrigin: performance.timeOrigin,
    sx, sy, dpr: window.devicePixelRatio,
    sw: se.scrollWidth, sh: se.scrollHeight, ch: se.clientHeight,
    docHidden: se.scrollHeight - se.clientHeight, scrollers,
  };
}
"""

# Whether an element, or any ancestor, is fully transparent: a closed panel mid-transition.
_FADED_JS = """
(el) => {
  for (let e = el; e; e = e.parentElement) {
    if (parseFloat(getComputedStyle(e).opacity) === 0) return true;
  }
  return false;
}
"""


class Refused(Exception):
    """A read that cannot describe the page as captured; the capture retakes."""


class FrameRead(NamedTuple):
    """One iframe's state at a read, with where its content sits in the main page."""

    frame: Any
    origin: base.Point
    state: dict[str, Any]
    visible: bool
    size: tuple[float, float]


def read_state(frame: Any) -> dict[str, Any]:
    """The document state of *frame*'s page (see `_STATE_JS`)."""
    state = frame.evaluate(_STATE_JS)
    if not isinstance(state, dict):
        raise Refused("the page state read returned nothing")
    return state


def identity(state: dict[str, Any]) -> tuple[Any, ...]:
    """What must hold still around the shutter: the document, and where it is scrolled.

    The URL ignores its fragment, so a scroll-spy that rewrites it as the reader moves does not fail
    the capture; a scroll it causes already shows in the offset.
    """
    return (state["href"], state["timeOrigin"], state["sx"], state["sy"])


def read_frames(page: Any, *, strict: bool = True) -> list[FrameRead]:
    """Every on-screen iframe's state, nested ones included.

    A frame with a zero-area box, or clipped wholly outside its enclosing iframe, is not on screen and
    is left out, as is one already removed from the page. With `strict`, one that detaches or
    navigates mid-read raises `Refused`: its content is unread, so the verdict would depend on timing.
    Without it, the frame is simply absent from the result, which `changed_frames` counts as moved, so
    a reloading iframe is marked rather than retaken around.
    """
    main = getattr(page, "main_frame", None)
    if main is None:
        return []
    out: list[FrameRead] = []

    def walk(frame: Any, origin: base.Point, clip: base.Frame | None) -> None:
        for child in _attached_children(frame):
            try:
                host = child.frame_element()
                try:
                    box = host.evaluate(_IFRAME_CONTENT_BOX_JS)
                    faded = host.evaluate(_FADED_JS) if isinstance(box, list) else False
                finally:
                    host.dispose()
                # A full-page capture compares pixels, so a frame it cannot place is left out here.
                if not isinstance(box, list) or box[2] <= 0 or box[3] <= 0:
                    continue
                child_origin = (origin[0] + box[0], origin[1] + box[1])
                child_clip = _intersect((*child_origin, box[2], box[3]), clip)
                if child_clip is None:
                    continue
                state = read_state(child)
            except _playwright_error_types() as exc:
                if not strict:
                    continue
                raise Refused(f"an iframe changed while the page was read: {exc}") from exc
            out.append(FrameRead(child, child_origin, state, not faded, (box[2], box[3])))
            walk(child, child_origin, child_clip)

    walk(main, (0.0, 0.0), None)
    return out


def changed_frames(before: list[FrameRead], after: list[FrameRead]) -> set[int]:
    """The ids of iframes whose identity or scroll offset moved, or that left, around the shutter."""
    now = {id(f.frame): identity(f.state) for f in after}
    return {id(f.frame) for f in before if now.get(id(f.frame)) != identity(f.state)}


def to_image(frame: base.Frame, sx: float, sy: float, dpr: float) -> base.ImageFrame:
    """A viewport-space frame in the full-page image's pixels: shifted by the scroll, then scaled."""
    x, y, w, h = frame
    return base.ImageFrame(((x + sx) * dpr, (y + sy) * dpr, w * dpr, h * dpr))


def hidden_scrollers(
    main: dict[str, Any], frames: list[FrameRead], sx: float, sy: float, dpr: float
) -> list[base.HiddenScroller]:
    """Every container that hides content from the capture, in image pixels.

    The top document is left out (the capture extends it). An iframe's own document counts, cross-origin
    ones included, since a full-page capture never expands an iframe; so do the scrollers inside it.
    """
    out = [_scroller(s, (0.0, 0.0), sx, sy, dpr) for s in main["scrollers"]]
    for fr in frames:
        if not fr.visible or _off_document(fr, main, sx, sy):
            continue
        out.extend(_scroller(s, fr.origin, sx, sy, dpr) for s in fr.state["scrollers"])
        if fr.state["docHidden"] > 1:
            frame = (fr.origin[0], fr.origin[1], fr.size[0], fr.size[1])
            out.append(
                base.HiddenScroller(
                    to_image(frame, sx, sy, dpr), float(fr.state["docHidden"]), "iframe"
                )
            )
    return out


def _off_document(fr: FrameRead, main: dict[str, Any], sx: float, sy: float) -> bool:
    """Whether an iframe sits wholly outside the document, like an off-canvas drawer (BE-0536).

    The same exclusion the in-document scrollers get: the user cannot see it, so what it hides is
    not content missing from the comparison. `walk` clips only nested frames, so a top-level one needs it.
    """
    x, y = fr.origin[0] + sx, fr.origin[1] + sy
    return (
        x + fr.size[0] <= 0
        or y + fr.size[1] <= 0
        or x >= main["sw"]
        or y >= max(main["sh"], main["ch"])
    )


def _scroller(
    s: dict[str, Any], origin: base.Point, sx: float, sy: float, dpr: float
) -> base.HiddenScroller:
    x, y, w, h = s["frame"]
    return base.HiddenScroller(
        to_image((x + origin[0], y + origin[1], w, h), sx, sy, dpr),
        float(s["hidden"]),
        str(s["label"]),
    )
