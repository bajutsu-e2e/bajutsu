"""The `longPress` action: press and hold a selector for a stated duration."""

from __future__ import annotations

from pydantic import Field

from bajutsu.common.scenario.models._base import _Model
from bajutsu.common.scenario.models.point_selector import PointSelector

# A hold is a fixed pause in disguise, so it is bounded like `sleep`: no real long-press gesture
# needs more, and a longer one stalls the run without a stated reason.
MAX_LONG_PRESS_SECONDS = 30.0


class LongPress(_Model):
    """`longPress` action — press and hold a selector for `duration` seconds."""

    sel: PointSelector = Field(description="Selector of the element to press.")
    # Bounded at load because backends disagree outside the range: a zero or negative hold is a
    # plain tap on iOS and Android but a raised error on the web.
    duration: float = Field(
        gt=0,
        le=MAX_LONG_PRESS_SECONDS,
        description="Seconds to hold the press, above 0 and capped.",
    )
