"""One `capture` entry: which evidence kind to take, and when."""

from __future__ import annotations

from pydantic import Field, field_validator

from bajutsu.common.scenario.models._base import _Model, _validate_capture

from .trigger import Trigger


class CaptureRule(_Model):
    """A `capturePolicy` rule — capture the artifacts in `capture` when its `on` trigger fires."""

    on: Trigger = Field(description="The condition that makes this rule capture evidence.")
    capture: list[str] = Field(
        description="Evidence tokens to capture when the trigger fires, such as `screenshot` or `elements.after`."
    )
    # Provenance (BE-0044): the instruction this evidence rule was normalized from. Authoring
    # metadata only — `run` never reads it.
    from_: str | None = Field(
        default=None,
        alias="from",
        description="The authoring instruction this rule was normalized from; `run` never reads it.",
    )

    @field_validator("capture")
    @classmethod
    def _cap(cls, v: list[str]) -> list[str]:
        return _validate_capture(v)
