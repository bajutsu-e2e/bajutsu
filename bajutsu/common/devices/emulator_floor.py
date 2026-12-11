"""The Android Emulator version a system image needs, checked by `doctor` (BE-0583).

An old emulator cannot start a new system image. This floor depends on the image, not on a step, so
it stays out of the capability floor table (`version_floors`): Bajutsu never starts an emulator, and
`adb` drives one that already runs, so a run-time check would add nothing. `doctor` reads the
installed emulator and each installed Android Virtual Device and reports an image the emulator cannot
start.

A row enters the table with evidence from the Android documentation. An image with no confirmed floor
adds no row, and a gap in the table never reports a problem.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path

from bajutsu.common.devices.toolchain import Probe
from bajutsu.common.devices.version import Version

# System-image API level -> the lowest emulator that starts it. API 34 needs emulator 32 or later
# (Android Emulator release notes). The API 33 floor is not confirmed, so it has no row.
EMULATOR_FLOORS: Mapping[int, Version] = {34: Version(32)}

_EMULATOR_RE = re.compile(r"emulator version\s+(\d+(?:\.\d+){0,2})", re.IGNORECASE)
_API_RE = re.compile(r"android-(\d+)")


def parse_emulator_version(text: str) -> Version | None:
    """The version in `emulator -version` output (`Android emulator version 34.2.16.0`), or None."""
    match = _EMULATOR_RE.search(text)
    return None if match is None else Version.parse(match.group(1))


def read_emulator_version(emulator: str, probe: Probe) -> Version | None:
    """The installed emulator's version, or None when it cannot be read."""
    out = probe([emulator, "-version"])
    return None if out is None else parse_emulator_version(out)


def parse_avd_api_level(config_ini: str) -> int | None:
    """The API level an AVD's `config.ini` names, from its system image directory or its target."""
    for line in config_ini.splitlines():
        key, _, value = line.partition("=")
        if key.strip() in ("image.sysdir.1", "target"):
            match = _API_RE.search(value)
            if match is not None:
                return int(match.group(1))
    return None


def read_avd_levels(avd_home: Path) -> dict[str, int]:
    """Each installed AVD's name mapped to its API level; an AVD that names none is left out."""
    levels: dict[str, int] = {}
    for config in sorted(avd_home.glob("*.avd/config.ini")):
        try:
            level = parse_avd_api_level(config.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        if level is not None:
            levels[config.parent.name.removesuffix(".avd")] = level
    return levels


def emulator_floor_problems(emulator: Version | None, avds: Mapping[str, int]) -> list[str]:
    """Every installed AVD whose system image the installed emulator is too old to start.

    Args:
        emulator: The installed emulator's version; None when it is absent or unreadable, which
            reports nothing, since no version was read.
        avds: Each AVD's name mapped to its API level.
    """
    if emulator is None:
        return []
    return [
        f"AVD {name!r} uses an API {level} system image, which needs Android Emulator "
        f"{floor.major} or later; the installed emulator is {emulator}"
        for name, level in sorted(avds.items())
        if (floor := EMULATOR_FLOORS.get(level)) is not None and emulator < floor
    ]


def emulator_summary(emulator: str, avd_home: Path, probe: Probe) -> list[str]:
    """`doctor`'s emulator lines: one per AVD the installed emulator cannot start, else none."""
    version = read_emulator_version(emulator, probe)
    return [f"⚠ {p}" for p in emulator_floor_problems(version, read_avd_levels(avd_home))]
