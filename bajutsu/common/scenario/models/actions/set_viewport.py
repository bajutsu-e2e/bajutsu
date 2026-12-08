"""The `setViewport` action: resize the page mid-scenario on a backend that can (BE-0528)."""

from __future__ import annotations

from pydantic import Field

from bajutsu.common.scenario.models._base import _Model


class SetViewport(_Model):
    """`setViewport` action — resize the page to `width` x `height` CSS pixels, then wait for it.

    Web-only, gated by the `viewportResize` capability. The step returns once the page reports the
    new size, bounded by the required `timeout` in seconds, so no fixed pause enters the run. Only
    the size changes: the scale, the user agent, and touch input are fixed when the browser context
    is created, so the step takes no `deviceScaleFactor`. The resize lasts until the scenario ends;
    the next scenario starts at the target's own size.
    """

    # Strict, so a YAML `"375"` or `375.5` is refused rather than coerced into another size.
    width: int = Field(gt=0, strict=True, description="Page width in CSS pixels.")
    height: int = Field(gt=0, strict=True, description="Page height in CSS pixels.")
    # Required, as every other condition wait's bound is, so the scenario names the number to raise.
    timeout: float = Field(gt=0, description="Seconds to wait for the page to report the new size.")
