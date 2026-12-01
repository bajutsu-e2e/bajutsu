"""The selector of a point action (tap / doubleTap / longPress), the one place `css` is accepted."""

from __future__ import annotations

import re
from typing import Any, ClassVar, Self

from pydantic import Field, model_validator

from bajutsu.common.scenario.models.selector import Selector

# The ceiling on a `css` tap's own wait, matching the bound `wait` steps live under (BE-0525).
CSS_TAP_TIMEOUT_MAX_S = 60.0

# Playwright-only selector syntax. The driver resolves `css` with the page's `querySelectorAll`, so
# none of these could run; failing at load names the construct instead of a browser syntax error.
# Engine prefixes count only at the start, where Playwright reads them.
_ENGINE_PREFIXES = ("text=", "xpath=", "css=", "id=", "data-testid=", "internal:", "//", "..")
_PLAYWRIGHT_ONLY = (
    ">>",
    ":has-text(",
    ":text(",
    ":text-is(",
    ":text-matches(",
    ":visible",
    ":nth-match(",
    ":left-of(",
    ":right-of(",
    ":above(",
    ":below(",
    ":near(",
)


# A quoted attribute value (`[title=":visible"]`) is data, not syntax, so it is blanked before the scan.
_QUOTED = re.compile(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"")


def _playwright_construct(css: str) -> str | None:
    """The first Playwright-only construct in `css`, or None when it is standard CSS alone."""
    head = css.lstrip()
    for prefix in _ENGINE_PREFIXES:
        if head.startswith(prefix):
            return prefix
    syntax = _QUOTED.sub("''", css)
    for construct in _PLAYWRIGHT_ONLY:
        if construct in syntax:
            return construct
    return None


class PointSelector(Selector):
    """A tap / doubleTap / longPress selector: a `Selector`, or a standalone `css` (BE-0525).

    `css` is a last-resort escape hatch for an element no `id`, `label`, or role reaches, such as one
    inside a third-party widget. It stands alone, because the intersection of two query languages has
    no clear meaning, and it refuses `index`, the pattern the audit already grades fragile. `timeout`
    bounds the driver's wait for exactly one visible, uncovered match; it is legal only beside `css`.
    Only a backend advertising `cssSelector` (the web) passes preflight with one.
    """

    css: str | None = None
    timeout: float | None = Field(default=None, gt=0, le=CSS_TAP_TIMEOUT_MAX_S)

    _accepts_css: ClassVar[bool] = True

    @model_validator(mode="before")
    @classmethod
    def _from_plain_selector(cls, data: Any) -> Any:
        # The recorder and the crawler hand a plain `Selector` to `model_validate`; it carries no
        # `css`, so revalidating its fields as a `PointSelector` is lossless.
        if isinstance(data, Selector) and not isinstance(data, PointSelector):
            return data.model_dump(exclude_none=True, by_alias=True)
        return data

    @model_validator(mode="after")
    def _css_stands_alone(self) -> Self:
        if self.css is None:
            if self.timeout is not None:
                raise ValueError("`timeout` is accepted only alongside `css` (BE-0525)")
            return self
        others = sorted(
            self.model_dump(exclude_none=True, by_alias=True, exclude={"css", "timeout"})
        )
        if others:
            raise ValueError(f"`css` stands alone in a selector; drop {others} (BE-0525)")
        if not self.css.strip():
            raise ValueError("`css` must be a non-empty CSS selector (BE-0525)")
        construct = _playwright_construct(self.css)
        if construct is not None:
            raise ValueError(
                f"`css` takes standard CSS only; {construct!r} is Playwright selector syntax"
                f" (BE-0525): {self.css!r}"
            )
        return self
