"""The error raised when a scenario's own starting state cannot be applied."""

from __future__ import annotations

from .device_error import DeviceError


class PreconditionError(DeviceError):
    """A scenario's `preconditions` hold a value the backend refuses, such as an invalid cookie.

    The host is fine and the next scenario may well start, so the run pipeline fails this scenario
    alone. A command that runs no scenario handles it as any other `DeviceError`.
    """
