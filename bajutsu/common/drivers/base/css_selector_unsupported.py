"""The error raised when a `css` selector reaches the element-snapshot matcher."""

from __future__ import annotations


class CssSelectorUnsupported(RuntimeError):
    """A `css` selector reached a path that resolves against the element snapshot (BE-0525, BE-0542).

    The snapshot holds semantic nodes alone, so the matcher cannot evaluate CSS. Every place that
    takes a selector resolves `css` through the driver's page query instead, so reaching the matcher
    means a place was missed. This is a programming error and so sits outside `SelectorError` and
    `ValueError`: some callers read those as "no match" or a passing fault, which would hide the
    mistake and match every element.
    """
