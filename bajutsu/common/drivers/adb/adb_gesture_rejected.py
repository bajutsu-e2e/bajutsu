"""The error raised when the device refused a gesture, possibly partway through."""

from __future__ import annotations

from .adb_resident_error import AdbResidentError


class AdbGestureRejected(AdbResidentError):
    """The resident server began a gesture and the platform rejected one of its events.

    The events before the rejected one may already have reached the screen — a finger down, a few
    moves, or a double tap's first tap — so a second gesture injected on top of this one is ruled out.
    Held apart from its base, whose other faults (a channel that could not be reached before the
    request went out) injected nothing and are safe to fall back from. The driver fails a two-finger
    step on this one, and treats a single-finger `/act` as landed so its own wait decides.
    """
