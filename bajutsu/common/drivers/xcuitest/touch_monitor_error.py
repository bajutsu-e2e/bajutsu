"""The error raised when the log stream that judges synthesized touches is not working."""

from __future__ import annotations

from .xcuitest_channel_error import XcuitestChannelError


class TouchMonitorError(XcuitestChannelError):
    """The touch monitor never started, never saw the runner, or its log stream died (BE-0462).

    Raised rather than reading every touch as `unverified`, which would remove the protection
    against a dropped touch while every run stayed green.
    """
