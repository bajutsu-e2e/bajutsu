"""The rendered-screen settle parameters of one target, `targets.<name>.renderSettle` (BE-0547).

Shared by the config loader, the `until: renderSettled` wait, the `scroll` handler, and the
determinism audit, so all four read one set of values. A step cannot override them: thresholds
scattered across steps would escape the target's single place of record.

The defaults come from the showcase measurements in the item's `misc/render-settle/` report.
"""

from __future__ import annotations

from pydantic import Field, field_validator

from ._base import _Model

# The onset cap works as a bounded pause on an action with no visible effect, so the schema caps it
# as it caps the `sleep` step.
MAX_ONSET_TIMEOUT_SECONDS = 10.0


class RenderSettle(_Model):
    """Thresholds for judging that the rendered screen has stopped changing."""

    # The edge of one grid cell, in points on iOS and dp on Android.
    cell_size: int = Field(
        default=4,
        alias="cellSize",
        ge=1,
        strict=True,
        description="Edge of one grid cell, in points on iOS and dp on Android.",
    )
    # A cell counts as changed when its luminance differs by more than this.
    tolerance: int = Field(
        default=4,
        ge=0,
        le=254,
        strict=True,
        description="A cell counts as changed when its luminance differs by more than this.",
    )
    # The changed fraction of the screen that ends the onset phase.
    onset_area: float = Field(
        default=0.0025,
        alias="onsetArea",
        gt=0,
        le=1,
        description="Changed fraction of the screen that ends the onset phase.",
    )
    # The changed fraction of the screen the quiet phase must stay below.
    quiet_area: float = Field(
        default=0.01,
        alias="quietArea",
        gt=0,
        le=1,
        description="Changed fraction of the screen the quiet phase must stay below.",
    )
    # Seconds without such a change that end the quiet phase.
    quiet_window: float = Field(
        default=0.5,
        alias="quietWindow",
        gt=0,
        le=60,
        description="Seconds without such a change that end the quiet phase.",
    )
    # Grid comparisons the quiet phase needs since the last change.
    min_samples: int = Field(
        default=3,
        alias="minSamples",
        ge=1,
        le=1000,
        strict=True,
        description="Grid comparisons the quiet phase needs since the last change.",
    )
    # Seconds the onset phase may spend.
    onset_timeout: float = Field(
        default=2.0,
        alias="onsetTimeout",
        gt=0,
        json_schema_extra={"maximum": MAX_ONSET_TIMEOUT_SECONDS},
        description="Seconds the onset phase may spend.",
    )
    # The `scroll` handler's thresholds, as fractions of the scrolled region rather than the screen.
    region_onset_area: float = Field(
        default=0.01,
        alias="regionOnsetArea",
        gt=0,
        le=1,
        description="Onset fraction for `scroll`, measured over the scrolled region rather than the screen.",
    )
    region_quiet_area: float = Field(
        default=0.01,
        alias="regionQuietArea",
        gt=0,
        le=1,
        description="Quiet fraction for `scroll`, measured over the scrolled region rather than the screen.",
    )

    @field_validator("onset_timeout")
    @classmethod
    def _capped(cls, v: float) -> float:
        if v > MAX_ONSET_TIMEOUT_SECONDS:
            raise ValueError(
                f"renderSettle.onsetTimeout must be at most {MAX_ONSET_TIMEOUT_SECONDS:g} — an "
                "action with no visible effect spends it in full"
            )
        return v
