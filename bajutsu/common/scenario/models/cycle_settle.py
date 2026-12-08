"""The repeating-screen settle parameters of one target, `targets.<name>.cycleSettle` (BE-0562).

Shared by the config loader, the `until: settled` and `until: renderSettled` waits, and the
determinism audit. A step cannot override them, for the reason `renderSettle` states.

The defaults come from the showcase measurements in the item's `misc/cycle-settle/` report.
"""

from __future__ import annotations

from pydantic import Field, field_validator

from ._base import _Model

# A longer window lets a slow screen look closed, so the schema caps it as it caps `onsetTimeout`.
MAX_CYCLE_WINDOW_SECONDS = 10.0


class CycleSettle(_Model):
    """When a screen that repeats the same states counts as settled."""

    enabled: bool = Field(
        default=True,
        strict=True,
        description="Whether a screen that repeats the same states counts as settled.",
    )
    # Seconds without a new state that close the set.
    window: float = Field(
        default=2.0,
        gt=0,
        json_schema_extra={"maximum": MAX_CYCLE_WINDOW_SECONDS},
        description="Seconds without a new state that close the set of states.",
    )
    # Returns to another already-seen state needed after the last new one.
    min_recurrences: int = Field(
        default=2,
        alias="minRecurrences",
        ge=1,
        le=1000,
        strict=True,
        description="Returns to an already-seen state needed after the last new one.",
    )
    # The largest set of states kept; one state cannot cycle, so the floor is two.
    max_states: int = Field(
        default=16,
        alias="maxStates",
        ge=2,
        le=1000,
        strict=True,
        description="Largest set of states kept, at least two.",
    )

    @field_validator("window")
    @classmethod
    def _capped(cls, v: float) -> float:
        if v > MAX_CYCLE_WINDOW_SECONDS:
            raise ValueError(
                f"cycleSettle.window must be at most {MAX_CYCLE_WINDOW_SECONDS:g} — a longer window "
                "lets a screen that is still progressing look closed"
            )
        return v
