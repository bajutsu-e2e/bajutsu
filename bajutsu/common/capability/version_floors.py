"""The version a feature needs, in one table (BE-0583).

A capability says what a backend can do (`capabilities.py`). It does not say which toolchain or OS
version the feature needs. This module holds that second fact as data, one row per feature, and the
pure checks that read it:

- `narrow_by_toolchain` drops a capability whose Xcode floor the Mac or the runner build misses, and
  reports each drop beside the set so preflight can name the floor and the version found;
- `declared_range_problems` fails a target whose declared `runsOn` range admits a version below a
  floor, before any device is taken;
- `device_floor_problems` judges the device a pool handed out against the same table.

An axis a row omits puts no constraint on it, and a version nobody read never refuses anything: a
refusal rests on a measured fact, never on a guess (prime directive 2). The runner's own `#available`
and `#if compiler` guards, and the step-level `UnsupportedAction`, stay as the run-time backstop.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from bajutsu.common.devices.version import Version, VersionSpec
from bajutsu.common.drivers import base


class Axis(StrEnum):
    """What a floor is a floor of; each axis has its own source and its own moment of being known."""

    # The Xcode on the Mac, for a feature its own tools provide (the `simctl` operations).
    HOST_XCODE = "hostXcode"
    # The Xcode that built the runner, for a feature the runner compiles in (`setLocation`).
    RUNNER_XCODE = "runnerXcode"
    # The iOS runtime of the device the run drives.
    IOS = "ios"
    # The Android API level of the device the run drives.
    ANDROID_API = "androidApi"


# A per-app locale is a precondition (`runsOn.android.locale`), not a step, so it has no capability
# token; the table keys it by this name instead.
APP_LOCALE = "appLocale"

_C = base.Capability

# Each row cites its evidence. `simctl push`, `privacy`, and `keychain` exist from Xcode 11.4 (Apple's
# Xcode release notes). `XCUIDevice.location` and `XCUIApplication.openURL` are annotated
# `ios(16.4)` in the XCUIAutomation headers (measured on Xcode 27.2: `XCUIDevice.h`,
# `XCUIApplication.h`). The runner compiles `setLocation` only under `#if compiler(>=6.1)`
# (`XcuitestElementProvider+Device.swift`), the Swift that ships with Xcode 16.3. The photo picker
# and the per-app locale command are built in from Android 13, API level 33.
FLOORS: Mapping[str, Mapping[Axis, Version]] = {
    _C.OPEN_URL: {Axis.IOS: Version(16, 4)},
    _C.DC_SET_LOCATION: {
        Axis.IOS: Version(16, 4),
        Axis.RUNNER_XCODE: Version(16, 3),
        Axis.HOST_XCODE: Version(14),
    },
    _C.DC_PUSH: {Axis.HOST_XCODE: Version(11, 4)},
    _C.DC_CLEAR_KEYCHAIN: {Axis.HOST_XCODE: Version(11, 4)},
    _C.SELECT_PHOTOS: {Axis.ANDROID_API: Version(33)},
    # `dumpsys device_state`, which `setPosture` settles on, exists from API level 31 (BE-0584).
    _C.DC_POSTURE: {Axis.ANDROID_API: Version(31)},
    APP_LOCALE: {Axis.ANDROID_API: Version(33)},
}

# The axes whose floors bind a real device only. A Simulator whose runtime or runner predates
# `XCUIDevice.location` falls back to `simctl location set`, so refusing `setLocation` there on those
# axes would reject a scenario that runs today. The fallback's own floor, `simctl location` from
# Xcode 14, is the `hostXcode` row and binds every target.
REAL_DEVICE_ONLY: Mapping[str, frozenset[Axis]] = {
    _C.DC_SET_LOCATION: frozenset({Axis.IOS, Axis.RUNNER_XCODE})
}

# The lowest API level that can set a per-app locale. The adb layer reads this one value instead of
# keeping a copy of its own.
APP_LOCALE_MIN_API = FLOORS[APP_LOCALE][Axis.ANDROID_API].major

# The lowest API level of the system photo picker, read by the adb driver for the same reason.
PHOTO_PICKER_MIN_API = FLOORS[_C.SELECT_PHOTOS][Axis.ANDROID_API].major

_AXIS_NAME = {
    Axis.HOST_XCODE: "Xcode",
    Axis.RUNNER_XCODE: "Xcode",
    Axis.IOS: "iOS",
    Axis.ANDROID_API: "API level",
}

_TOOLCHAIN_AXES = (Axis.HOST_XCODE, Axis.RUNNER_XCODE)


def format_version(version: Version) -> str:
    """A version as a person writes it: `16.4`, `33`, never `33.0.0`."""
    if version.patch:
        return str(version)
    if version.minor:
        return f"{version.major}.{version.minor}"
    return str(version.major)


def floor_text(axis: Axis, floor: Version) -> str:
    """`Xcode 16.3 or later`, `iOS 16.4 or later`, `API level 33 or later`."""
    return f"{_AXIS_NAME[axis]} {format_version(floor)} or later"


def found_text(axis: Axis, found: Version) -> str:
    """What was read on this axis, worded so the reader knows which tool to update."""
    version = format_version(found)
    return {
        Axis.HOST_XCODE: f"the Mac has Xcode {version}",
        Axis.RUNNER_XCODE: f"the runner was built with Xcode {version}",
        Axis.IOS: f"the device runs iOS {version}",
        Axis.ANDROID_API: f"the device is API level {version}",
    }[axis]


@dataclass(frozen=True)
class ToolchainEnv:
    """The two Xcode versions a floor is judged against; `None` means nobody read one."""

    host_xcode: Version | None
    runner_xcode: Version | None

    def found(self, axis: Axis) -> Version | None:
        """The version on *axis*, for the two axes known before a device exists."""
        if axis is Axis.HOST_XCODE:
            return self.host_xcode
        if axis is Axis.RUNNER_XCODE:
            return self.runner_xcode
        return None


@dataclass(frozen=True)
class FloorMiss:
    """One capability the environment is too old for: the axis, its floor, and what was found."""

    capability: str
    axis: Axis
    floor: Version
    found: Version

    @property
    def reason(self) -> str:
        """`Xcode 16.3 or later; the runner was built with Xcode 16.2`."""
        return f"{floor_text(self.axis, self.floor)}; {found_text(self.axis, self.found)}"


def _floor(capability: str, axis: Axis, real_device: bool) -> Version | None:
    """The floor of *capability* on *axis*, or None when the row has none that binds this target."""
    if axis in REAL_DEVICE_ONLY.get(capability, frozenset()) and not real_device:
        return None
    return FLOORS.get(capability, {}).get(axis)


def narrow_by_toolchain(
    capabilities: frozenset[str], env: ToolchainEnv, *, real_device: bool = False
) -> tuple[frozenset[str], dict[str, FloorMiss]]:
    """Drop each capability the Mac's Xcode or the runner's build is too old for.

    Args:
        capabilities: The set a run's route advertises.
        env: The Xcode versions read before any device is taken.
        real_device: Whether the target drives a physical device, which binds the `REAL_DEVICE_ONLY`
            rows.

    Returns:
        The narrowed set, and a report mapping each dropped capability to why. An axis nobody read
        never drops anything.
    """
    dropped: dict[str, FloorMiss] = {}
    for capability in capabilities:
        for axis in _TOOLCHAIN_AXES:
            floor, found = _floor(capability, axis, real_device), env.found(axis)
            if floor is not None and found is not None and found < floor:
                dropped[capability] = FloorMiss(capability, axis, floor, found)
                break
    return frozenset(c for c in capabilities if c not in dropped), dropped


def device_floor_problems(
    needs: Mapping[str, list[str]], axis: Axis, found: Version, *, real_device: bool = False
) -> list[str]:
    """Every construct whose floor on *axis* the device's *found* version misses.

    Args:
        needs: The scenario's needs as `capability_preflight.requirements` reads them: a capability
            mapped to the `path: label` of each construct that needs it.
        axis: `Axis.IOS` or `Axis.ANDROID_API`, from the device's platform.
        found: The device's version.
        real_device: Whether the device is physical; see `narrow_by_toolchain`.
    """
    problems: list[str] = []
    for capability, locations in needs.items():
        floor = _floor(capability, axis, real_device)
        if floor is None or found >= floor:
            continue
        problems.extend(
            f"{location} needs {floor_text(axis, floor)}; {found_text(axis, found)}"
            for location in locations
        )
    return problems


def _admits_below(spec: VersionSpec, floor: Version) -> bool:
    """Whether *spec* admits any version under *floor*.

    Each side of a `||` admits something below the floor exactly when the least version it admits
    does: the version at its lower bound, or the next patch past an exclusive one.
    """
    for alt in spec.alternatives:
        if alt.empty:
            continue
        if alt.lower is None:
            least = Version(0)
        elif alt.lower.inclusive:
            least = alt.lower.version
        else:
            v = alt.lower.version
            least = Version(v.major, v.minor, v.patch + 1)
        if least < floor and alt.contains(least):
            return True
    return False


def declared_range_problems(
    needs: Mapping[str, list[str]],
    axis: Axis,
    declared: str | None,
    *,
    field: str,
    real_device: bool = False,
) -> list[str]:
    """Every construct whose floor a declared `runsOn` range admits a version below.

    Read from config alone, before the pool takes a device: a range that admits an older version
    would meet the conflict only after a device boots.

    Args:
        needs: As for `device_floor_problems`.
        axis: `Axis.IOS` or `Axis.ANDROID_API`.
        declared: The target's `runsOn.ios.os` or `runsOn.android.apiLevel`; None declares none.
        field: The `runsOn` path *declared* was read from, named in the reason so a user knows what to
            narrow (`devices.runs.condition_path` owns the layout).
        real_device: Whether the target drives a physical device; see `narrow_by_toolchain`.
    """
    if declared is None or axis not in (Axis.IOS, Axis.ANDROID_API):
        return []
    spec = VersionSpec.parse(declared)
    problems: list[str] = []
    for capability, locations in needs.items():
        floor = _floor(capability, axis, real_device)
        if floor is None or not _admits_below(spec, floor):
            continue
        problems.extend(
            f"{location} needs {floor_text(axis, floor)}, but {field} {declared!r} admits an "
            f'earlier one; narrow it to ">={format_version(floor)}"'
            for location in locations
        )
    return problems
