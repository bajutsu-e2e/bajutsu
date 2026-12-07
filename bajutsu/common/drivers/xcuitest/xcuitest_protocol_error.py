"""The runner and this Bajutsu speak different protocol numbers (BE-0563)."""

from __future__ import annotations

from bajutsu.common.devices import errors as device_errors


class XcuitestProtocolError(device_errors.DeviceError):
    """The XCUITest runner is incompatible with this Bajutsu.

    Deliberately not an `XcuitestChannelError`: the readiness waits swallow that as "not up yet" and
    the warm-reuse probe reads it as a cache miss, either of which would hide a mismatch no wait or
    respawn can fix.
    """
