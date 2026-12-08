"""The `press` action: send one key from a fixed vocabulary to the focused element (BE-0527)."""

from __future__ import annotations

from typing import Any

from pydantic import Field, model_validator

from bajutsu.common.drivers.base import PRESS_KEYS, PressKeyName
from bajutsu.common.scenario.models._base import _Model
from bajutsu.common.scenario.models.element_selector import ElementSelector

# Caps a repeat the way `sleep` caps a pause: a runaway count is an authoring slip, not a test.
PRESS_MAX_COUNT = 50


__all__ = ["PRESS_KEYS", "PRESS_MAX_COUNT", "Press", "PressKeyName"]


class Press(_Model):
    """`press` action — send `key` `count` times to the focused element, tapping `into` first.

    `press: Enter` is the shorthand for `press: {key: Enter}`. The step does not wait for the key's
    effect; a later assertion or condition wait observes it, as after a `tap`.
    """

    key: PressKeyName = Field(description="Key to send, from a fixed vocabulary.")
    count: int = Field(
        default=1, ge=1, le=PRESS_MAX_COUNT, description="Number of times the key is sent."
    )
    into: ElementSelector | None = Field(
        default=None, description="Selector tapped first to focus it."
    )

    @model_validator(mode="before")
    @classmethod
    def _shorthand(cls, data: Any) -> Any:
        return {"key": data} if isinstance(data, str) else data
