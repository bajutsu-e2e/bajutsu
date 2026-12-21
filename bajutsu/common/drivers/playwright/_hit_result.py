"""Whether a point hit its element, and what covered it if not."""

from __future__ import annotations

from typing import NamedTuple

from bajutsu.common.drivers import base


class _HitResult(NamedTuple):
    """`_point_hits`'s verdict: whether the point hit `el`, and what covered it if not.

    `cover` / `rect` name the covering element the same way `base.raise_if_covered` names a cover on
    the other backends; both are `None` together on a hit, or when nothing rendered at the point at
    all (BE-0349). `via_label` marks a hit that landed on the target's own `<label>` rather than on the
    target, which the browser forwards to it as a click on the control (BE-0523). `offscreen` marks a
    point outside the viewport, which no occlusion check can judge: `ok` stays true there so
    `is_tappable` does not read it as covered, and the actuation path refuses it instead.
    """

    ok: bool
    cover: str | None
    rect: base.Frame | None
    via_label: bool = False
    offscreen: bool = False
