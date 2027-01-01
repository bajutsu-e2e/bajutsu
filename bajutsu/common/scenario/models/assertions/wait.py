"""The `for` wait: the condition a step blocks on, never a fixed sleep."""

from __future__ import annotations

from typing import Literal, Self

from pydantic import Field, model_validator

from bajutsu.common.scenario.models._base import _Model
from bajutsu.common.scenario.models.element_selector import ElementSelector

from .gone import Gone
from .wait_request import WaitRequest


class Wait(_Model):
    """`wait` step — block until a selector appears (`for`) or a condition holds (`until`).

    Bounded by `timeout`; always a condition wait, never a fixed sleep.
    """

    for_: ElementSelector | None = Field(
        default=None, alias="for", description="Selector to wait for until it appears."
    )
    # settled = wait until the screen stops changing (best-effort; for transition settle)
    # renderSettled = wait until the rendered screen stops changing (strict; BE-0547)
    until: Literal["screenChanged", "settled", "renderSettled"] | Gone | WaitRequest | None = Field(
        default=None,
        description="Condition to wait for: `screenChanged`, `settled`, `renderSettled`, a `gone` selector, or a `request` matcher.",
    )
    # Zero is one poll. A negative or non-finite budget can only fail at once or never end.
    timeout: float = Field(
        ge=0,
        allow_inf_nan=False,
        description="Seconds to wait for the condition; a timeout fails the step, except `until: settled`, which passes with the screen as it stands.",
    )

    @model_validator(mode="after")
    def _one(self) -> Self:
        if (self.for_ is None) == (self.until is None):
            raise ValueError(
                "wait requires exactly one of 'for' or 'until' (see docs/reference/scenario/waits.md)"
            )
        return self
