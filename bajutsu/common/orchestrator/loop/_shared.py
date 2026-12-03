"""The poll intervals and failure vocabulary the step loop is written against."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace

from bajutsu.common.assertions import AttributeRead, EvalContext, attribute_key
from bajutsu.common.drivers import base
from bajutsu.common.scenario import Assertion, SelectorRegion, Step

_logger = logging.getLogger(__name__)


# A recursive step runner: run these steps against this active driver, return the failure or None.
# The driver is passed explicitly so a web block can hand its inner steps a WebView driver without
# any shared mutable state (BE-0172).
_ExecSteps = Callable[[list[Step], base.Driver], str | None]


def _attributes_for(
    driver: base.Driver, block: list[Assertion]
) -> dict[tuple[str, str], AttributeRead] | None:
    """Read every `attribute` assertion's element in `block`; None when the block has none.

    Called right after each `query()` the block is polled against (BE-0466), so the read follows the
    tree and a value an action settles a beat late is caught on a later tick. The whole block goes
    in one `read_attributes` call, so its assertions are judged against one instant: two reads a few
    milliseconds apart could pass a pair of values that never held together. A selector that fails
    to resolve comes back as that pair's reason, so the poll reads again instead of aborting the
    step. A backend that cannot read raises `UnsupportedAction` through: the preflight should have
    refused it, and a quiet `else` branch or a never-firing interrupt would hide that it did not.
    """
    wanted: dict[tuple[str, str], tuple[base.Selector, str]] = {}
    for a in block:
        if a.attribute is not None:
            key = attribute_key(a.attribute)
            wanted.setdefault(key, (a.attribute.sel.as_selector(), a.attribute.name))
    if not wanted:
        return None
    results = driver.read_attributes(list(wanted.values()))
    return {
        key: AttributeRead(error=str(r))
        if isinstance(r, base.SelectorError)
        else AttributeRead(value=r)
        for key, r in zip(wanted, results, strict=True)
    }


def css_strings(block: list[Assertion]) -> list[str]:
    """Every distinct `css` selector the assertions of `block` carry, in first-seen order (BE-0542)."""
    sels = [h.sel for a in block for h in (a.exists, a.value, a.label, a.count) if h is not None]
    sels += [s for a in block for s in (a.enabled, a.disabled, a.selected) if s is not None]
    # A `visual` selector mask is judged beside the other matches of its block, so one page state
    # decides every css assertion in it.
    sels += [
        r.selector
        for a in block
        if a.visual is not None
        for r in a.visual.exclude or []
        if isinstance(r, SelectorRegion)
    ]
    return list(dict.fromkeys(c for s in sels if (c := getattr(s, "css", None)) is not None))


def _css_for(
    driver: base.Driver, block: list[Assertion]
) -> dict[str, list[base.Element] | base.SelectorError] | None:
    """Read every `css` selector in `block` in one `query_css` call; None when it has none.

    Called right after each `query()` the block is polled against, like `_attributes_for`, so the
    block's `css` assertions are judged against one page state. A string the browser rejects comes
    back as that string's error, so the assertion fails with it. A backend that cannot read raises
    `UnsupportedAction` through: preflight should have refused it.
    """
    wanted = css_strings(block)
    if not wanted:
        return None
    return dict(zip(wanted, driver.query_css(wanted), strict=True))


def raise_on_invalid_css(ctx: EvalContext) -> None:
    """Raise the first CSS error a condition's page read came back with (BE-0542).

    An assertion turns a rejected string into a failing result, which is right for a check. A
    condition (`if`, an interrupt) would instead read it as "false": the `else` branch would run, or
    the interrupt would never fire, on every run with no error. A syntax error is the author's
    mistake, so it ends the step the way `wait.for` does.
    """
    for got in (ctx.css or {}).values():
        if isinstance(got, base.SelectorError):
            raise got


def _with_attributes(ctx: EvalContext, driver: base.Driver, block: list[Assertion]) -> EvalContext:
    """`ctx` carrying this tick's attribute and `css` reads for `block`, or `ctx` itself with neither."""
    reads = _attributes_for(driver, block)
    css = _css_for(driver, block)
    if reads is not None:
        ctx = replace(ctx, attributes=reads)
    return ctx if css is None else replace(ctx, css=css)
