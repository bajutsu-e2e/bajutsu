"""The selector of a point action (tap / doubleTap / longPress), the one place `timeout` is accepted."""

from __future__ import annotations

from typing import Self

from pydantic import Field, model_validator

from bajutsu.common.scenario.models.element_selector import ElementSelector

# The ceiling on a `css` tap's own wait, matching the bound `wait` steps live under (BE-0525).
CSS_TAP_TIMEOUT_MAX_S = 60.0


class PointSelector(ElementSelector):
    """A tap / doubleTap / longPress selector: an `ElementSelector` whose `css` may bear a `timeout`.

    `timeout` bounds the driver's wait for exactly one visible, uncovered match; it is legal only
    beside `css`.
    """

    timeout: float | None = Field(
        default=None,
        gt=0,
        le=CSS_TAP_TIMEOUT_MAX_S,
        description="Seconds to wait for exactly one visible, uncovered match; legal only beside `css`.",
    )

    @model_validator(mode="after")
    def _timeout_needs_css(self) -> Self:
        if self.css is None and self.timeout is not None:
            raise ValueError("`timeout` is accepted only alongside `css` (BE-0525)")
        return self
