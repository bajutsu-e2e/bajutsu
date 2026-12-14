"""The device-environment operations a step may trigger, injected by the runner."""

from __future__ import annotations

from typing import Protocol

from bajutsu.common.drivers import base


class DeviceControl(Protocol):
    """Device-environment operations a step may trigger (simctl on iOS, adb on Android). Injected by
    the runner so the orchestrator stays backend-agnostic; None means unavailable (the fake driver,
    or parallel runs which don't pin a single device). A backend that backs only part of the family
    (the Android emulator) raises UnsupportedAction for the rest, guarded up front by preflight."""

    def set_location(self, lat: float, lon: float) -> None: ...
    def set_posture(self, angle: float) -> None:
        """Pose a foldable simulator's hinge at *angle* degrees (BE-0582)."""
        raise NotImplementedError

    def get_posture(self) -> float:
        """The hinge angle in degrees, as the backing route reads it (BE-0582)."""
        raise NotImplementedError

    def posture_pending(self, angle: float) -> str | None:
        """Why the device has not applied the pose *angle* yet, or None once it has (BE-0584)."""
        raise NotImplementedError

    def set_orientation(self, orientation: str) -> None:
        """Rotate the device to *orientation*, one of the four `setOrientation` values (BE-0585)."""

    def get_orientation(self) -> base.OrientationReading:
        """The device's orientation and the app screen's size, as the backend reads them."""
        raise NotImplementedError

    def follow_display(self) -> None:
        """Point any running screen recording at the display that is lit after posing (BE-0582)."""
        raise NotImplementedError

    # Declared here so a rename or a wrong type on one side is a type error, not a silent default.
    posture_strategy_name: str | None
    posture_settle_timeout: float | None

    def push(self, payload: dict[str, object]) -> None: ...
    def clear_keychain(self) -> None: ...
    def clear_clipboard(self) -> None: ...
    def set_clipboard(self, text: str) -> None: ...
    def get_clipboard(self) -> str: ...
    def home(self) -> None: ...
    def foreground(self) -> None: ...
    def override_status_bar(self, **kwargs: str | int) -> None: ...
    def clear_status_bar(self) -> None: ...
