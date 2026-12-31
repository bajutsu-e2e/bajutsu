"""The `visual` assertion: a screenshot against its approved baseline."""

from __future__ import annotations

from typing import Literal, Self

from pydantic import Field, model_validator

from bajutsu.common.scenario.models._base import _Model
from bajutsu.common.scenario.models.selector import Selector

from .exclude_region import ExcludeRegion
from .selector_region import SelectorRegion


class VisualMatch(_Model):
    """Visual regression assertion — compare a screenshot to a baseline image.

    By default the whole screen is compared. `element` (BE-0171) scopes the comparison to one
    element's frame: the screenshot is cropped to it and the baseline is that crop, so unrelated
    on-screen changes no longer churn the baseline.

    `fullPage` (BE-0536) compares the whole scrollable page instead of the viewport. It is a web
    capability: the preflight refuses it on every backend that does not advertise
    `fullPageScreenshot`.
    """

    baseline: str = Field(
        description="Path of the baseline image to compare the screenshot against."
    )
    element: Selector | None = Field(
        default=None,
        description="Scopes the comparison to this element's frame, with the baseline being that crop.",
    )
    full_page: bool = Field(
        default=False,
        alias="fullPage",
        description="Compares the whole scrollable page instead of the viewport; a web capability.",
    )
    compare: Literal["exact", "pixelmatch"] | None = Field(
        default=None,
        description=(
            "Comparison engine: `exact` or `pixelmatch`. When omitted, the target's "
            "`evidence.visualCompare` decides, itself `exact` unless configured."
        ),
    )
    threshold: float = Field(
        default=0.0,
        ge=0,
        lt=100,
        description="Allowed percentage of changed pixels, below 100; 0.0 requires an exact match.",
    )
    color_tolerance: float = Field(
        default=0.1,
        ge=0.0,
        le=1.0,
        alias="colorTolerance",
        description="Per-pixel perceptual tolerance from 0 to 1; pixelmatch only.",
    )
    antialiasing: bool = Field(
        default=True, description="Discounts anti-aliased pixels from the diff; pixelmatch only."
    )
    exclude: list[ExcludeRegion | SelectorRegion] | None = Field(
        default=None,
        description="Regions ignored in both images before comparison, as pixel boxes or element selectors.",
    )

    @model_validator(mode="after")
    def _engine_fields(self) -> Self:
        pm_fields = {"color_tolerance", "antialiasing"} & self.model_fields_set
        if self.compare == "exact" and pm_fields:
            raise ValueError(
                "colorTolerance/antialiasing are pixelmatch-only; "
                "remove them or set compare to 'pixelmatch'"
            )
        return self
