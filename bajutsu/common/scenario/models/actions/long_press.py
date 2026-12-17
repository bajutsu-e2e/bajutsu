"""The `longPress` action: press and hold a selector for a stated duration."""

from __future__ import annotations

from pydantic import Field

from bajutsu.common.scenario.models._base import _Model
from bajutsu.common.scenario.models.point_selector import PointSelector

# A hold stalls the run for its whole length, so it takes the cap `sleep` has. It stays a gesture
# sized by the app's long-press threshold, not a fixed pause, so the determinism audit does not
# list it.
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
