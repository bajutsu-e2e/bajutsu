"""The error raised when a request never reached the resident server."""

from __future__ import annotations

from .adb_resident_error import AdbResidentError


class AdbResidentUnreachable(AdbResidentError):
    """The request never went out: the server is stopped, or the connection could not carry it.

    Held apart from its base, whose faults include refusals and rejections the device answered, because
    nothing was injected here, so another route may enter the same text without entering it twice.
    """
