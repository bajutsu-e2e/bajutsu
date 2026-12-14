"""The settle after `setOrientation`: device, app screen, and element tree all agree (BE-0585).

The app follows a rotation some time after the device reports it, so this waits on conditions
instead of a fixed pause, and fails when they do not hold before the timeout. A portrait-locked app
never passes: its screen keeps the portrait shape.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from bajutsu.common.drivers import base
from bajutsu.common.orchestrator.types import DeviceControl

ORIENTATION_SETTLE_TIMEOUT_S = 10.0
_POLL_S = 0.1


def _screen_matches(
    target: str, reading: base.OrientationReading, before: base.OrientationReading
) -> bool:
    # A half turn keeps the screen's shape, and many iPhones never turn their UI upside down, so
    # there the screen says nothing and only the device and the tree are checked.
    if target == "portraitUpsideDown":
        return True
    landscape = target.startswith("landscape")
    if not reading.foldable:
        return (reading.width > reading.height) == landscape
    # After a half turn the UI's shape is unknown, so a foldable has no change to judge against.
    if before.orientation == "portraitUpsideDown":
        return True
    # A foldable's two displays disagree on which shape portrait has, so judge the change instead:
    # the window's shape flips exactly when the device goes between portrait and landscape.
    turned = landscape != before.orientation.startswith("landscape")
    flipped = (reading.width > reading.height) != (before.width > before.height)
    return flipped == turned


def wait_orientation_settled(
    driver: base.Driver,
    control: DeviceControl,
    target: str,
    before: base.OrientationReading,
    *,
    timeout: float | None = None,
    now: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Wait until the device and the app screen match *target* and the layout holds still.

    *before* is the reading taken ahead of the rotation, which a foldable is judged against.

    Raises:
        base.UnsupportedAction: The conditions did not all hold within *timeout*. The message names
            what was last read.
    """
    if timeout is None:
        # Read at call time, so the constant stays adjustable.
        timeout = ORIENTATION_SETTLE_TIMEOUT_S
    deadline = now() + timeout
    previous: object = None
    while True:
        reading = control.get_orientation()
        device_there = reading.orientation == target
        screen_there = device_there and _screen_matches(target, reading, before)
        if screen_there:
            layer = base.page_layer(driver.query())
            if layer == previous:
                return
            previous = layer
        else:
            previous = None
        if now() >= deadline:
            if not device_there:
                # Android reads back the applied rotation, which the front app's lock decides.
                why = "the device never reached it (is the app locked to another orientation?)"
            elif not screen_there:
                why = "the app's screen did not follow (is the app locked to another orientation?)"
            else:
                why = "the layout kept changing"
            raise base.UnsupportedAction(
                f"setOrientation {target}: {why} within {timeout:g}s (last read: device "
                f"{reading.orientation}, screen {reading.width:g}x{reading.height:g})"
            )
        sleep(_POLL_S)
