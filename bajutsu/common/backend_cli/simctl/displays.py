"""Which of a Simulator's built-in displays is lit (BE-0582).

A foldable Simulator has two, and `simctl io screenshot` / `recordVideo` refuse to choose between
them. `simctl io enumerate` reports both as powered on in every pose, so the lit one is read from the
pixels: an unlit display captures as pure black.
"""

from __future__ import annotations

import logging
import re
import struct
import subprocess
import tempfile
from pathlib import Path

from bajutsu.common.devices.id import is_valid_device_id

from ._functions import enumerate_cmd, simctl_command
from ._shared import RunFn
from .device_error_type import DeviceError

_logger = logging.getLogger(__name__)

_SCREEN_ID = re.compile(r"^\s*Screen ID: (\d+)\s*$")
_SCREEN_TYPE = re.compile(r"^\s*Screen Type: (\S+)\s*$")
_BMP_PIXEL_OFFSET_AT = 10

# The set of built-in displays only changes with the device model, so one successful enumeration
# answers every later scenario start on the same Simulator. A posture step, a failed screenshot and
# a recording that cannot start drop the entry (`forget_displays`), because those are the moments
# the answer may have moved.
_display_ids: dict[str, list[int]] = {}


def forget_displays(udid: str | None = None) -> None:
    """Drop the cached display list of `udid`, or of every device when None."""
    if udid is None:
        _display_ids.clear()
    else:
        _display_ids.pop(udid, None)


def integrated_display_ids(enumeration: str) -> list[int]:
    """The screen ids of the built-in displays in `simctl io enumerate` output, in listed order."""
    found: list[int] = []
    current: int | None = None
    for line in enumeration.splitlines():
        if match := _SCREEN_ID.match(line):
            current = int(match.group(1))
        elif (match := _SCREEN_TYPE.match(line)) and current is not None:
            if match.group(1) == "Integrated":
                found.append(current)
            current = None
    return found


def is_black_bitmap(data: bytes) -> bool:
    """Whether a 32-bit BMP capture holds no light this can read, ignoring its alpha channel.

    A capture too short to parse, or whose pixel offset falls outside it, counts as black: the probe
    established nothing, and reading that as light would pick a display nobody saw lit, silently.
    """
    if len(data) < _BMP_PIXEL_OFFSET_AT + 4:
        return True
    offset = struct.unpack_from("<I", data, _BMP_PIXEL_OFFSET_AT)[0]
    pixels = data[offset:]
    if not pixels:
        return True
    # Alpha is opaque on every capture, so an all-black frame is three zero bytes in every four.
    return pixels.count(0) >= len(pixels) // 4 * 3


def _is_lit(udid: str, display: int, run: RunFn) -> bool:
    with tempfile.TemporaryDirectory() as scratch:
        shot = Path(scratch) / "probe.bmp"
        run(
            [
                *simctl_command(),
                "io",
                udid,
                "screenshot",
                "--type=bmp",
                f"--display={display}",
                str(shot),
            ],
            None,
        )
        return not is_black_bitmap(shot.read_bytes())


def lit_display(
    udid: str, run: RunFn, prefer: int | None = None, *, refresh: bool = False
) -> int | None:
    """The lit built-in display of a device that has several, or None when there is nothing to choose.

    None means simctl needs no `--display`: the device has one display, or the displays could not be
    read, in which case the capture runs as it always did and reports its own failure.

    Args:
        udid: The target Simulator.
        run: The subprocess runner for simctl.
        prefer: The display to probe first, so an unchanged pose costs one capture.
        refresh: Ask simctl again instead of using the display list cached for this device.
    """
    if not is_valid_device_id(udid):
        raise DeviceError(f"invalid device id: {udid!r}")
    try:
        if refresh:
            forget_displays(udid)
        displays = _display_ids.get(udid)
        if displays is None:
            displays = integrated_display_ids(run(enumerate_cmd(udid), None))
            # An empty list means the output was unreadable, which is worth asking again.
            if displays:
                _display_ids[udid] = displays
        if len(displays) < 2:
            return None
        for display in sorted(displays, key=lambda d: d != prefer):
            if _is_lit(udid, display, run):
                return display
    except (subprocess.SubprocessError, OSError, DeviceError) as exc:
        _logger.warning("could not tell which display is lit on %s: %s", udid, exc)
        return None
    fallback = prefer if prefer in displays else displays[0]
    _logger.warning("every display of %s captured black; using display %d", udid, fallback)
    return fallback
