"""The selector that may carry `css`: a `Selector` plus the standalone, standard-CSS-only field (BE-0525, BE-0542)."""

from __future__ import annotations

import re
from typing import Any, Self

from pydantic import BaseModel, Field, model_validator

from bajutsu.common.scenario.models.selector import Selector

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


class ElementSelector(Selector):
    """A `Selector`, or a standalone `css` (BE-0525, BE-0542).

    `css` is a last-resort escape hatch for an element no `id`, `label`, or role reaches, such as one
    inside a third-party widget. It stands alone, because the intersection of two query languages has
    no clear meaning, and it refuses `index`, the pattern the audit already grades fragile. Only a
    backend advertising `cssSelector` (the web) passes preflight with one. A selector position that
    the driver resolves on the page rather than on the snapshot takes this class; `within` and the
    positions without a page-side resolver keep the plain `Selector`, which refuses `css`.
    """

    css: str | None = Field(
        default=None,
        description="CSS selector for an element no other field reaches; it stands alone, refuses `index`, and needs a backend with CSS selectors (web).",
    )

    @model_validator(mode="before")
    @classmethod
    def _from_plain_selector(cls, data: Any) -> Any:
        # The recorder and the crawler hand a plain `Selector` to `model_validate`; it carries no
        # `css`, so revalidating its fields here is lossless.
        if isinstance(data, Selector) and not isinstance(data, ElementSelector):
            return data.model_dump(exclude_none=True, by_alias=True)
        return data

    @model_validator(mode="after")
    def _css_stands_alone(self) -> Self:
        if self.css is None:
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


def find_css(node: object, *, skip: frozenset[str] = frozenset()) -> str | None:
    """The first `css` string any `ElementSelector` inside `node` carries, or None (BE-0542).

    Walks the typed models, so only a field declared as a selector counts. A dumped dictionary would
    also match a `css` key inside a free-form matcher (`request` / `event` `body`, a `push` payload,
    `httpRequest` headers), which is data, not a selector. `skip` names fields to leave unvisited,
    such as the nested step lists a caller visits at their own paths.
    """
    if isinstance(node, ElementSelector):
        return node.css
    if isinstance(node, BaseModel):
        return next(
            (
                c
                for name, v in node
                if name not in skip and (c := find_css(v, skip=skip)) is not None
            ),
            None,
        )
    if isinstance(node, list):
        return next((c for v in node if (c := find_css(v, skip=skip)) is not None), None)
    if isinstance(node, dict):  # `extract` maps a name to its selector
        return next((c for v in node.values() if (c := find_css(v, skip=skip)) is not None), None)
    return None
