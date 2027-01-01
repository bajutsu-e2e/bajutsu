"""The `clipboard` assertion: what the app put on the pasteboard."""

from __future__ import annotations

from typing import Self

from pydantic import Field, ValidationInfo, model_validator

from bajutsu.common.scenario.models._base import _Model, check_regex
from bajutsu.common.scenario.models.assertions._non_empty import reject_empty


class ClipboardMatch(_Model):
    """`clipboard`: verify what the app copied to the pasteboard — exactly one of equals / matches.

    Read off the device (`simctl pbpaste` on iOS; the BajutsuAndroid receiver on Android, BE-0233),
    so it needs the per-device control channel and is
    unavailable on the fake driver / in parallel runs.
    """

    equals: str | None = Field(default=None, description="The clipboard text must equal this text.")
    matches: str | None = Field(default=None, description="Regex the clipboard text must match.")

    @model_validator(mode="after")
    def _one_op(self, info: ValidationInfo) -> Self:
        if sum(o is not None for o in (self.equals, self.matches)) != 1:
            raise ValueError(
                "clipboard requires exactly one of equals/matches (see docs/reference/scenario/assertions.md)"
            )
        reject_empty(info, matches=self.matches)
        if self.matches:
            check_regex(self.matches, "clipboard matches")
        return self
