"""The `setPosture` action: pose a foldable simulator's hinge."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from bajutsu.common.scenario.models._base import _Model

# The hinge angle each named pose stands for, in degrees. 128 is the mid-pose the simulator's own
# controls report (BE-0582); a scenario that needs another angle writes `angle`.
POSE_ANGLES: dict[str, float] = {"closed": 0.0, "partiallyOpen": 128.0, "open": 180.0}


class SetPosture(_Model):
    """Pose the hinge of a foldable simulator, by a named pose or by an angle in degrees.

    Exactly one of the two fields is set. The validator rejects both, and neither, when the
    scenario loads rather than as a strategy's own error mid-run (BE-0582).
    """

    pose: Literal["closed", "partiallyOpen", "open"] | None = Field(
        default=None,
        description="Named pose: `closed` is 0 degrees, `partiallyOpen` 128, `open` 180.",
    )
    angle: float | None = Field(
        default=None,
        ge=0,
        le=180,
        description="Hinge angle in degrees, 0 (closed) to 180 (fully open).",
    )

    @model_validator(mode="after")
    def _one_of_pose_or_angle(self) -> SetPosture:
        if (self.pose is None) == (self.angle is None):
            raise ValueError("setPosture takes exactly one of `pose` or `angle`")
        return self

    @property
    def target_angle(self) -> float:
        """The requested hinge angle in degrees, whichever field named it."""
        if self.angle is not None:
            return self.angle
        assert self.pose is not None
        return POSE_ANGLES[self.pose]
