"""The error raised when a WebDriver endpoint never answered or answered badly."""

from __future__ import annotations


class WebDriverError(RuntimeError):
    """The WebDriver endpoint failed: it never answered, returned a non-WebDriver reply, or errored.

    An infrastructure failure, kept distinct from a test outcome — a wedged / absent grid fails the
    run loudly rather than being read as "element not found".
    """

    def __init__(self, message: str, *, w3c_error: str | None = None) -> None:
        super().__init__(message)
        # The W3C `error` code of an error reply (e.g. "stale element reference"), when one was sent.
        self.w3c_error = w3c_error

    @property
    def is_stale_element(self) -> bool:
        """True when the server reported the element gone (stale reference / no such element)."""
        return self.w3c_error in STALE_ELEMENT_ERRORS


# The W3C error codes meaning "this element id no longer names a live element": the screen changed
# between `findElements` and a per-element read, so a re-read of the tree can succeed.
STALE_ELEMENT_ERRORS = frozenset({"stale element reference", "no such element"})
