"""The `overrideStatusBar` action: pin the status bar for deterministic screenshots."""

from __future__ import annotations

from pydantic import Field

from bajutsu.common.scenario.models._base import _Model


class OverrideStatusBar(_Model):
    """Override the Simulator's status bar for deterministic screenshots.

    All fields are optional; only the provided fields are overridden.
    """

    time: str | None = Field(default=None, description="Time text shown in the status bar.")
    battery_level: int | None = Field(
        default=None, alias="batteryLevel", description="Battery level percentage shown."
    )
    battery_state: str | None = Field(
        default=None, alias="batteryState", description="Battery state shown."
    )
    cellular_bars: int | None = Field(
        default=None, alias="cellularBars", description="Number of cellular signal bars shown."
    )
    wifi_bars: int | None = Field(
        default=None, alias="wifiBars", description="Number of Wi-Fi signal bars shown."
    )
