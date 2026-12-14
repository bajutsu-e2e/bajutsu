"""The settle after `setPosture`: the angle, the device's own state, then a stable tree (BE-0582).

The runner's reply to a hinge request reads the angle straight after the assignment, so it lags: the
hinge sweeps through intermediate angles after the step would otherwise return. An emulator's console
instead echoes the angle before the guest has switched screens (BE-0584). This waits on conditions
instead of a fixed pause, and fails when they do not hold before the timeout.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from bajutsu.common.drivers import base
from bajutsu.common.orchestrator.types import DeviceControl

# The ends of the travel read back exactly in every report, so there the tolerance is only float noise.
_END_TOLERANCE = 1e-6
# Elsewhere the read-back settles off the request. The `runner-hid` route measured up to 4 degrees on
# the iOS 27.2 runtime (BE-0582 unit 4), and a report has 128 to 138 for a 135 request on a route
# that sends the same event. 10 degrees clears both with room, so the starting value stays.
_MID_TOLERANCE = 10.0
POSTURE_SETTLE_TIMEOUT_S = 10.0
_POLL_S = 0.1


def angle_tolerance(target: float) -> float:
    """The read-back error, in degrees, that still counts as having reached *target*."""
    return _END_TOLERANCE if target in (0.0, 180.0) else _MID_TOLERANCE


def wait_posture_settled(
    driver: base.Driver,
    control: DeviceControl,
    target: float,
    *,
    timeout: float = POSTURE_SETTLE_TIMEOUT_S,
    now: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Wait until the hinge reads back within tolerance of *target* and the layout holds still.

    A condition wait, with no fixed pause: it returns as soon as all hold. The layout holds still
    when two consecutive element reads match, so a screen mid-reflow is not mistaken for the new pose.

    Raises:
        base.UnsupportedAction: The conditions did not hold within *timeout*. The message names
            the last read-back angle.
    """
    deadline = now() + timeout
    tolerance = angle_tolerance(target)
    previous: object = None
    while True:
        last_angle = control.get_posture()
        reached = abs(last_angle - target) <= tolerance
        pending = control.posture_pending(target) if reached else None
        if reached and pending is None:
            layer = base.page_layer(driver.query())
            if layer == previous:
                return
            previous = layer
        else:
            previous = None
        if now() >= deadline:
            if not reached:
                why = "the hinge never reached it"
            else:
                why = pending if pending is not None else "the layout kept changing"
            raise base.UnsupportedAction(
                f"setPosture {target:g}: {why} within {timeout:g}s "
                f"(last read-back angle {last_angle:g} degrees)"
            )
        sleep(_POLL_S)
