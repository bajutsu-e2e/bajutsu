"""adb builders and parsers for `setOrientation` (BE-0585).

Android numbers a rotation in quarter turns from the display's natural orientation, which is
portrait on a phone and often landscape on a tablet, so the four scenario values map to different
numbers on the two. Builders are pure; `Env` runs them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ._functions import _adb
from .device_error_type import DeviceError

# Quarter turns from a portrait natural orientation. Measured on a Pixel 9 emulator (API 35): at
# rotation 1 the three-button navigation bar, which sits at the device's physical bottom, is on the
# right, which is `landscapeLeft` with `XCUIDevice`'s meaning.
_PORTRAIT_NATURAL: dict[str, int] = {
    "portrait": 0,
    "landscapeLeft": 1,
    "portraitUpsideDown": 2,
    "landscapeRight": 3,
}


def rotation_for(orientation: str, *, natural_landscape: bool) -> int:
    """The `user_rotation` number that puts the device in *orientation*.

    A landscape-natural display reads `landscapeLeft` at rotation 0, the mapping AOSP's
    `DisplayRotation` uses when `config_reverseDefaultRotation` is unset.
    """
    return (_PORTRAIT_NATURAL[orientation] - int(natural_landscape)) % 4


def orientation_for(rotation: int, *, natural_landscape: bool) -> str:
    """The scenario value a display at *rotation* is in; the inverse of `rotation_for`."""
    turns = (rotation + int(natural_landscape)) % 4
    return next(name for name, n in _PORTRAIT_NATURAL.items() if n == turns)


def lock_rotation_cmds(serial: str, rotation: int) -> list[list[str]]:
    """Turn off auto-rotation, then pin the display at *rotation*.

    `user_rotation` sets an absolute rotation. The emulator console's `rotate` turns from the
    current state instead, so its result would depend on what ran before.
    """
    return [
        _adb(serial, "shell", "settings", "put", "system", "accelerometer_rotation", "0"),
        _adb(serial, "shell", "settings", "put", "system", "user_rotation", str(rotation)),
    ]


def display_rotation_cmd(serial: str) -> list[str]:
    """Dump the window manager's display state, which `parse_display_rotation` reads."""
    return _adb(serial, "shell", "dumpsys", "window", "displays")


@dataclass(frozen=True)
class DisplayRotation:
    """What the window manager reports about the display's rotation, in raw pixels."""

    # The display's size in its natural orientation.
    natural: tuple[int, int]
    # The area the app is laid out in, in the applied rotation.
    app: tuple[int, int]
    # The rotation the display is drawn at. The front activity's requested orientation decides it,
    # so an app locked to portrait keeps it at the portrait number whatever `user_rotation` says.
    rotation: int
    # The rotation the device was told to hold.
    user_rotation: int

    @property
    def natural_landscape(self) -> bool:
        return self.natural[0] > self.natural[1]

    @property
    def orientation(self) -> str:
        return orientation_for(self.rotation, natural_landscape=self.natural_landscape)


# `init=1080x2424 420dpi … cur=2424x1080 app=2424x1036 rng=…` on the display's own line.
_SIZES = re.compile(r"\binit=(\d+)x(\d+)\b.*?\bapp=(\d+)x(\d+)\b")
_CURRENT = re.compile(r"\bmCurrentRotation=ROTATION_(0|90|180|270)\b")
_USER = re.compile(r"\bmUserRotation=ROTATION_(0|90|180|270)\b")


def parse_display_rotation(text: str) -> DisplayRotation:
    """Read the default display's rotation from a `dumpsys window displays` dump.

    The first display listed is the default one, so the first match of each field is read.

    Raises:
        DeviceError: The dump lacks one of the fields, as on a level that names them differently.
    """
    sizes = _SIZES.search(text)
    current = _CURRENT.search(text)
    user = _USER.search(text)
    if sizes is None or current is None or user is None:
        raise DeviceError(
            "could not read the display rotation from `dumpsys window displays` "
            "(no init=/app= sizes, mCurrentRotation, or mUserRotation)"
        )
    w, h, aw, ah = (int(g) for g in sizes.groups())
    return DisplayRotation(
        natural=(w, h),
        app=(aw, ah),
        rotation=int(current.group(1)) // 90,
        user_rotation=int(user.group(1)) // 90,
    )
