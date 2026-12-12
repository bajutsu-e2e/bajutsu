"""The hinge-posing settings of one target, `targets.<name>.posture` (BE-0582).

Shared by the config loader and the iOS environment that builds the device control, so both read
one value. A step cannot choose the strategy: how a device is posed is a fact about the host and
the Xcode it runs, which the target's config records once, not about the scenario.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from ._base import _Model

# The strategies a `setPosture` step can run through. Later units add `runner-hid` and
# `external-command`; each is named in the config and never chosen by a fallback.
PostureStrategyName = Literal["xcuitest-hinge"]


class Posture(_Model):
    """How `setPosture` poses the device of this target."""

    strategy: PostureStrategyName = Field(
        default="xcuitest-hinge",
        description=(
            "The route that poses the hinge. `xcuitest-hinge` sets `XCUIDevice.hinge` through "
            "the runner and needs the iOS 27.3 simulator runtime."
        ),
    )
