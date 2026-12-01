"""The `press` action: send one key from a fixed vocabulary to the focused element (BE-0527)."""

from __future__ import annotations

from typing import Any, Literal, get_args

from pydantic import Field, model_validator

from bajutsu.common.scenario.models._base import _Model
from bajutsu.common.scenario.models.selector import Selector

# Playwright's key names. A closed enumeration rather than a free-form string, so a typo or a key
# some backend names differently fails at load instead of late or silently (BE-0527).
PressKeyName = Literal[
    "Enter",
    "Escape",
    "Tab",
    "Space",
    "Backspace",
    "Delete",
    "ArrowUp",
    "ArrowDown",
    "ArrowLeft",
    "ArrowRight",
    "Home",
    "End",
    "PageUp",
    "PageDown",
]
PRESS_KEYS: tuple[str, ...] = get_args(PressKeyName)

# Caps a repeat the way `sleep` caps a pause: a runaway count is an authoring slip, not a test.
PRESS_MAX_COUNT = 50


class Press(_Model):
    """`press` action — send `key` `count` times to the focused element, tapping `into` first.

    `press: Enter` is the shorthand for `press: {key: Enter}`. The step does not wait for the key's
    effect; a later assertion or condition wait observes it, as after a `tap`.
    """

    key: PressKeyName
    count: int = Field(default=1, ge=1, le=PRESS_MAX_COUNT)
    into: Selector | None = None

    @model_validator(mode="before")
    @classmethod
    def _shorthand(cls, data: Any) -> Any:
        return {"key": data} if isinstance(data, str) else data
