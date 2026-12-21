"""The error raised when an adb command runs past its deadline — a wedged adbd or emulator."""

from __future__ import annotations

from bajutsu.common.devices import errors as device_errors

from .device_error_type import DeviceError


class DeviceTimeout(DeviceError, device_errors.DeviceTimeout):
    """An adb command exceeded its deadline — the observable symptom of a wedged adbd or emulator.

    The Android counterpart of `simctl.DeviceTimeout` (BE-0363). It keeps being an `adb.DeviceError`
    so every handler that already converts or propagates a device fault works unchanged, and takes
    the platform-neutral `device_errors.DeviceTimeout` as a second base so the backend-agnostic run
    pipeline names the hang without importing an adb module (BE-0374).
    """
