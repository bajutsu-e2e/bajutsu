"""Resolve a selector that may carry `css`, from the page rather than the element snapshot (BE-0542)."""

from __future__ import annotations

from bajutsu.common.drivers import base


def css_matches(driver: base.Driver, css: str) -> list[base.Element]:
    """Every visible element `css` matches right now, read from the page.

    Raises:
        base.SelectorError: the browser rejected the string. It raises at once instead of reading
            as "no match", because no later read can make a syntax error valid.
    """
    (got,) = driver.query_css([css])
    if isinstance(got, base.SelectorError):
        raise got
    return got


def resolve_element(
    driver: base.Driver, sel: base.Selector, elements: list[base.Element]
) -> base.Element:
    """The one element `sel` addresses: the page's for `css`, else `elements`' by `resolve_unique`."""
    if "css" in sel:
        return base.only_css_match(css_matches(driver, sel["css"]), sel["css"])
    return base.resolve_unique(elements, sel)
