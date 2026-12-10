"""The error raised when the Simulator drops a synthesized touch for good (BE-0462)."""

from __future__ import annotations


class TouchNotDelivered(Exception):
    """The iOS Simulator discarded a touch before the app received it.

    Deliberately neither a `SelectorError` nor an `ElementNotTappable`: the element resolved and was
    reachable, and either of those would send the step into a retry or a scroll that touches again.
    """
