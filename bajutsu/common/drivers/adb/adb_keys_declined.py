"""The error raised when the resident server declines a key entry before injecting any of it."""

from __future__ import annotations

from .adb_resident_error import AdbResidentError


class AdbKeysDeclined(AdbResidentError):
    """The focused node is not editable, so the server typed nothing and left the entry to the host.

    Held apart from its base, whose refusals fail the step: `input text` can still enter this one,
    and nothing was injected, so doing so cannot enter it twice.
    """
