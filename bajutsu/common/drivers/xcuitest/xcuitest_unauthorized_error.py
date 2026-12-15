"""The runner refused this run's token."""

from __future__ import annotations

from bajutsu.common.devices import errors as device_errors


class XcuitestUnauthorizedError(device_errors.DeviceError):
    """The XCUITest runner answered 401: it is not the runner this run spawned.

    Deliberately not an `XcuitestChannelError`, for the reason `XcuitestProtocolError` gives: the
    readiness waits and the retry layers read that as a runner that is not up yet, and no wait or
    re-issue makes a runner accept a token it was never given.
    """
