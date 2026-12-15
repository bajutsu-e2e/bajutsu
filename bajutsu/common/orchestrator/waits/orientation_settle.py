"""The settle after `setOrientation`: device, app screen, and element tree all agree (BE-0585).

The app follows a rotation some time after the device reports it, so this waits on conditions
instead of a fixed pause, and fails when they do not hold before the timeout. A portrait-locked app
never passes: its screen keeps the portrait shape.

A half turn keeps both the shape and the element tree. Where the backend reads the app's interface
orientation, that says when the UI turned, and the rendered screen holding still says when the
animation ended.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from bajutsu.common.drivers import base
from bajutsu.common.orchestrator.types import DeviceControl
from bajutsu.common.scenario import RenderSettle

ORIENTATION_SETTLE_TIMEOUT_S = 10.0
_POLL_S = 0.1


def _screen_matches(
    target: str, reading: base.OrientationReading, before: base.OrientationReading
) -> bool:
    # A half turn keeps the screen's shape, so the shape says nothing here; `_is_half_turn` decides
    # whether the interface orientation and pixels are checked as well.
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


def _is_half_turn(
    target: str, reading: base.OrientationReading, before: base.OrientationReading
) -> bool:
    """Whether the turn is one the screen's shape cannot show, which only the interface says.

    A half turn keeps the shape. The shape check also accepts any `portraitUpsideDown` target
    without reading the shape, so an iPad's quarter turn into it needs the interface too.
    """
    if reading.interface is None or before.orientation == target:
        return False
    # Many iPhones never turn their UI upside down, so only a device that does is held to it.
    if target == "portraitUpsideDown":
        return reading.turns_upside_down
    if target == "portrait":
        return reading.turns_upside_down and before.orientation == "portraitUpsideDown"
    # Without an earlier interface reading there is no change to judge, and any value would pass.
    return (
        target.startswith("landscape")
        and before.orientation.startswith("landscape")
        and before.interface is not None
    )


def _interface_matches(
    target: str, reading: base.OrientationReading, before: base.OrientationReading
) -> bool:
    if target.startswith("portrait"):
        return reading.interface == target
    # Interface and device orientations name the two landscapes oppositely, so judge the change.
    return reading.interface != before.interface


def wait_orientation_settled(
    driver: base.Driver,
    control: DeviceControl,
    target: str,
    before: base.OrientationReading,
    *,
    timeout: float | None = None,
    render_settle: RenderSettle | None = None,
    now: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Wait until the device and the app screen match *target* and the layout holds still.

    *before* is the reading taken ahead of the rotation, which a foldable is judged against.
    *render_settle* is the target's thresholds for two screen captures to count as the same.

    Raises:
        base.UnsupportedAction: The conditions did not all hold within *timeout*. The message names
            what was last read.
    """
    if timeout is None:
        # Read at call time, so the constant stays adjustable.
        timeout = ORIENTATION_SETTLE_TIMEOUT_S
    deadline = now() + timeout
    pixels = render_settle or RenderSettle()
    previous: object = None
    previous_grid: base.RenderGrid | None = None
    while True:
        rendered_still = True
        reading = control.get_orientation()
        device_there = reading.orientation == target
        screen_there = device_there and _screen_matches(target, reading, before)
        half_turn = screen_there and _is_half_turn(target, reading, before)
        if half_turn:
            screen_there = _interface_matches(target, reading, before)
        if screen_there:
            if half_turn and isinstance(driver, base.RenderGridProvider):
                grid = driver.render_grid(pixels.cell_size)
                rendered_still = previous_grid is not None and (
                    base.changed_area(previous_grid, grid, pixels.tolerance).fraction
                    < pixels.quiet_area
                )
                previous_grid = grid
            layer = base.page_layer(driver.query())
            if layer == previous and rendered_still:
                return
            previous = layer
        else:
            previous = previous_grid = None
        if now() >= deadline:
            if not device_there:
                # Android reads back the applied rotation, which the front app's lock decides.
                why = "the device never reached it (is the app locked to another orientation?)"
            elif not screen_there:
                why = "the app's screen did not follow (is the app locked to another orientation?)"
            else:
                why = "the layout kept changing" if rendered_still else "the screen kept changing"
            raise base.UnsupportedAction(
                f"setOrientation {target}: {why} within {timeout:g}s (last read: device "
                f"{reading.orientation}, screen {reading.width:g}x{reading.height:g})"
            )
        sleep(_POLL_S)
