"""adb commands and parsers for posing a foldable emulator's hinge (BE-0584)."""

from __future__ import annotations

import re

from ._functions import _adb
from .device_error_type import DeviceError

# AOSP's `Settings.System.FOLD_LOCK_BEHAVIOR` and the value that keeps the app running on the outer
# screen after closing. The default, "Swipe up to continue", puts a keyguard over it (BE-0584).
FOLD_LOCK_KEY = "fold_lock_behavior_setting"
FOLD_LOCK_STAY_AWAKE = "stay_awake_on_fold_key"

_HINGE_SENSOR = "hinge-angle0"
_HINGE_REPLY = re.compile(rf"{_HINGE_SENSOR} = (-?\d+(?:\.\d+)?)")
_COMMITTED_STATE = re.compile(r"mCommittedState=Optional\[DeviceState\{[^}]*?name='([^']*)'")
_PENDING_STATE = re.compile(r"mPendingState=Optional\[")
_DISPLAY_DEVICE = re.compile(r'DisplayDeviceInfo\{"[^"]*": uniqueId="local:(\d+)".*?, state (\w+),')


def hinge_get_cmd(serial: str) -> list[str]:
    return _adb(serial, "emu", "sensor", "get", _HINGE_SENSOR)


def hinge_set_cmd(serial: str, angle: float) -> list[str]:
    return _adb(serial, "emu", "sensor", "set", _HINGE_SENSOR, f"{angle:g}")


def check_console_reply(out: str) -> None:
    """Raise on a console `KO`: `adb emu` exits 0 for it, so the exit status says nothing.

    Raises:
        DeviceError: The console refused the command.
    """
    for line in out.splitlines():
        if line.startswith("KO"):
            raise DeviceError(f"the emulator console refused: {line.strip()}")


def parse_hinge_angle(out: str) -> float:
    """The angle in a `sensor get` reply.

    Raises:
        DeviceError: The console refused, as it does on a virtual device with no hinge, or the
            reply named no angle.
    """
    check_console_reply(out)
    match = _HINGE_REPLY.search(out)
    if match is None:
        raise DeviceError(f"the emulator console printed no hinge angle: {out.strip()!r}")
    return float(match.group(1))


def device_state_cmd(serial: str) -> list[str]:
    return _adb(serial, "shell", "dumpsys", "device_state")


def parse_device_state(out: str) -> tuple[str, bool]:
    """The committed state's name and whether another state is still pending.

    Raises:
        DeviceError: The dump named no committed state.
    """
    match = _COMMITTED_STATE.search(out)
    if match is None:
        raise DeviceError("dumpsys device_state reported no committed state")
    return match.group(1), _PENDING_STATE.search(out) is not None


def posture_states(angle: float) -> frozenset[str]:
    """The state names the guest may report at *angle*, as measured on BE-0584's two profiles.

    The boundaries are the same opening and closing. Exactly 150 degrees falls on either side
    depending on the profile, so both names count there.
    """
    if angle <= 30:
        return frozenset({"CLOSED"})
    if angle < 150:
        return frozenset({"HALF_OPENED"})
    if angle == 150:
        return frozenset({"HALF_OPENED", "OPENED"})
    return frozenset({"OPENED"})


def wake_cmds(serial: str) -> list[list[str]]:
    return [
        _adb(serial, "shell", "input", "keyevent", "KEYCODE_WAKEUP"),
        _adb(serial, "shell", "wm", "dismiss-keyguard"),
    ]


def fold_lock_get_cmd(serial: str) -> list[str]:
    return _adb(serial, "shell", "settings", "get", "system", FOLD_LOCK_KEY)


def fold_lock_set_cmd(serial: str, value: str | None) -> list[str]:
    """Store *value*, or remove the key when the device had none."""
    if value is None:
        return _adb(serial, "shell", "settings", "delete", "system", FOLD_LOCK_KEY)
    return _adb(serial, "shell", "settings", "put", "system", FOLD_LOCK_KEY, value)


def display_devices_cmd(serial: str) -> list[str]:
    return _adb(serial, "shell", "dumpsys", "display")


def parse_display_devices(out: str) -> dict[str, bool]:
    """Each physical display's id mapped to whether it is lit.

    The id is the one `screencap -d` takes.
    """
    return {m.group(1): m.group(2) == "ON" for m in _DISPLAY_DEVICE.finditer(out)}
