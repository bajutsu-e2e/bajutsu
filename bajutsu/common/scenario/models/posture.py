"""The hinge-posing settings of one target, `targets.<name>.posture` (BE-0582).

Shared by the config loader and the iOS environment that builds the device control, so both read
one value. A step cannot choose the strategy: how a device is posed is a fact about the host and
the Xcode it runs, which the target's config records once, not about the scenario.
"""

from __future__ import annotations

import re
from typing import Literal, Self

from pydantic import Field, model_validator

from ._base import _Model

# The strategies a `setPosture` step can run through. Each is named in the config and never chosen
# by a fallback.
PostureStrategyName = Literal["xcuitest-hinge", "runner-hid", "external-command"]

# The route a target runs when its config names none. The evidence note leaves it out, since it is
# what a run does anyway, so the note reads this one value.
DEFAULT_POSTURE_STRATEGY: PostureStrategyName = "xcuitest-hinge"

# The settle wait's default bound, in seconds. A route that is slow to read back raises it with
# `posture.settleTimeoutS` instead of the step waiting a fixed pause.
DEFAULT_SETTLE_TIMEOUT_S = 10.0


class Posture(_Model):
    """How `setPosture` poses the device of this target."""

    strategy: PostureStrategyName = Field(
        default=DEFAULT_POSTURE_STRATEGY,
        description=(
            "The route that poses the hinge. `xcuitest-hinge` sets `XCUIDevice.hinge` through "
            "the runner and needs the iOS 27.3 simulator runtime. `runner-hid` sends the HID event "
            "Device Hub sends from inside the Simulator, for the runtimes the native route cannot "
            "pose; it rests on a private interface and warns outside the iOS versions it was "
            "measured on. `external-command` runs the `command` and `readback` the config names, "
            "for a team that poses the device with its own tool."
        ),
    )
    command: str | None = Field(
        default=None,
        description=(
            "`external-command` only: the command line that poses the device. `{udid}` and "
            "`{angle}` (degrees) are put into the argument vector after the line is split, so "
            "neither reaches a shell. The worker's `commandExecution` policy decides whether it runs."
        ),
    )
    readback: str | None = Field(
        default=None,
        description=(
            "`external-command` only: the command line that prints the hinge angle. It takes "
            "`{udid}` as `command` does."
        ),
    )
    readback_pattern: str | None = Field(
        default=None,
        alias="readbackPattern",
        description=(
            "`external-command` only: a regular expression with one group that captures the angle "
            "in degrees from the `readback` output. Without it the output must be the angle alone."
        ),
    )
    settle_timeout_s: float = Field(
        default=DEFAULT_SETTLE_TIMEOUT_S,
        gt=0,
        le=300,
        alias="settleTimeoutS",
        description=(
            "How long the step waits for the hinge to read back within tolerance and the layout to "
            "hold still, in seconds, up to 300. Raise it for a route whose read-back is slow."
        ),
    )

    @model_validator(mode="after")
    def _external_command_keys(self) -> Self:
        external = self.strategy == "external-command"
        if external and (self.command is None or self.readback is None):
            raise ValueError("posture.strategy external-command needs `command` and `readback`")
        if not external and (
            self.command is not None
            or self.readback is not None
            or self.readback_pattern is not None
        ):
            raise ValueError(
                "`command`, `readback`, and `readbackPattern` belong to the external-command strategy"
            )
        if self.readback_pattern is not None:
            try:
                compiled = re.compile(self.readback_pattern)
            except re.error as exc:
                raise ValueError(
                    f"posture.readbackPattern is not a regular expression: {exc}"
                ) from exc
            if compiled.groups != 1:
                raise ValueError("posture.readbackPattern needs exactly one capture group")
        return self
