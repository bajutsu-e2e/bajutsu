"""What a run keeps, how it compares, and what it masks, as written under `evidence:` (BE-0452)."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import Field, field_validator

from bajutsu.common.scenario import Redact

from ._model import _Model

DEFAULT_CAPTURE: tuple[str, ...] = ("screenshot.after", "elements", "actionLog")

_WEBCAM_SIZE = re.compile(r"^[1-9][0-9]*x[1-9][0-9]*$")


class WebcamSettings(_Model):
    """`evidence.webcam`: the camera a `webcam` capture records; the device name belongs to one machine."""

    device: str | None = Field(
        default=None,
        description="The camera's name as AVFoundation lists it; required when `webcam` is requested.",
    )
    size: str = Field(
        default="1280x720",
        description="Frame width and height in pixels, written `WIDTHxHEIGHT`.",
    )
    fps: int = Field(default=30, ge=1, le=120, description="Frames per second.")

    @field_validator("device")
    @classmethod
    def _device_name(cls, v: str | None) -> str | None:
        # A colon is avfoundation's own video/audio separator, so a name holding one cannot be passed.
        if v is not None and ":" in v:
            raise ValueError(f"webcam device names cannot hold a colon, got {v!r}")
        return v

    @field_validator("size")
    @classmethod
    def _size_shape(cls, v: str) -> str:
        if not _WEBCAM_SIZE.match(v):
            raise ValueError(f"webcam size must look like 1280x720, got {v!r}")
        return v


class Evidence(_Model):
    """`evidence`: the artifacts a run captures, how it compares them, and the values it masks."""

    capture: list[str] = Field(
        default_factory=lambda: list(DEFAULT_CAPTURE),
        description="Evidence tokens captured for every step, such as `screenshot.after`.",
    )
    # Unions with `defaults.evidence.redact`, list by list, so a target never unmasks a team rule.
    redact: Redact = Field(
        default_factory=Redact,
        description="Values masked before evidence is written; unions with `defaults.evidence.redact`.",
    )
    # Collect the app's network exchanges for `request` assertions; the `network` capture kind needs
    # it. The `--network` / `--no-network` flag wins over this value.
    collect_network: bool = Field(
        default=True,
        alias="collectNetwork",
        description="Whether the app's network exchanges are collected for `request` assertions; the `--network` / `--no-network` flag wins.",
    )
    # The camera a `webcam` capture records. A machine-specific device, so it belongs on the one
    # target that machine runs, never on the shared `defaults.evidence`.
    webcam: WebcamSettings | None = Field(
        default=None,
        description="The camera a `webcam` capture records; set it on the target the rig's machine runs.",
    )
    # Captures an iOS Simulator target starts before the app launches (BE-0586). Empty keeps the
    # start at scenario start.
    prestart: list[Literal["video", "deviceLog"]] = Field(
        default_factory=list,
        description="iOS Simulator only: the captures (`video`, `deviceLog`) started before the app launches.",
    )
    # How `visual` assertions compare; None falls through to the built-in `exact`.
    visual_compare: Literal["exact", "pixelmatch"] | None = Field(
        default=None,
        alias="visualCompare",
        description="How `visual` assertions compare: `exact` or `pixelmatch`; `exact` when unset.",
    )
    # Whether a step's `before.png` may be copied from the previous step's `after.png` when the
    # screen is proven unchanged; `never` keeps every one a fresh, pixel-exact capture (BE-0588).
    reuse_before_screenshot: Literal["auto", "never"] | None = Field(
        default=None,
        alias="reuseBeforeScreenshot",
        description="Whether `before.png` may copy the previous `after.png`: `auto` (when unset) or `never`.",
    )
    # An input injected as `${secrets.X}`, masked in evidence because of that role; the list unions
    # with `defaults.evidence.secrets`, so a target adding one never stops masking a team-wide one.
    secrets: list[str] = Field(
        default_factory=list,
        description="Inputs injected as `${secrets.X}` that are masked in evidence; unions with the defaults.",
    )
