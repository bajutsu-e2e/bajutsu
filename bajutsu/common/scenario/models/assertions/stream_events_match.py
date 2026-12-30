"""The `streamEvents` assertion: judge the events an `http` step's `stream` block saved (BE-0540).

Named apart from `event`, which means an analytics event the app sent (BE-0048).
"""

from __future__ import annotations

from typing import Self

from pydantic import Field, model_validator

from bajutsu.common.scenario.json_path import JsonPathError, parse_path
from bajutsu.common.scenario.models._base import _Model

from .count_op import CountOp

_Names = list[str]


class StreamEventsMatch(_Model):
    """Checks over the list a `saveEvents` name holds; every check set must hold.

    ``include`` / ``exclude`` name event names that must or must not appear; ``order`` names a
    subsequence; ``count`` counts every event, or those of ``name``; ``monotonic`` reads a number
    from each checked event's JSON `data` and requires it to rise strictly.
    """

    from_: str = Field(
        alias="from", min_length=1, description="Name of the `saveEvents` list the checks read."
    )
    include: _Names | None = Field(
        default=None, min_length=1, description="Event names that must all appear."
    )
    exclude: _Names | None = Field(
        default=None, min_length=1, description="Event names that must not appear."
    )
    order: _Names | None = Field(
        default=None,
        min_length=1,
        description="Event names that must appear as a subsequence, in this order.",
    )
    name: str | None = Field(
        default=None, description="Restricts `count` or `monotonic` to events of this name."
    )
    count: CountOp | None = Field(
        default=None, description="Expected number of events, all of them or those of `name`."
    )
    monotonic: str | None = Field(
        default=None,
        min_length=1,
        description="JSON path read from each checked event's data, whose number must rise strictly.",
    )

    @model_validator(mode="after")
    def _checks_something(self) -> Self:
        operators = (self.include, self.exclude, self.order, self.count, self.monotonic)
        if all(o is None for o in operators):
            raise ValueError(
                "streamEvents requires at least one of include/exclude/order/count/monotonic (see docs/reference/scenario/assertions.md)"
            )
        if self.name is not None and self.count is None and self.monotonic is None:
            raise ValueError("streamEvents: name scopes count or monotonic; set one of them")
        # A path holding a token is parsed at run time, once the token has a value.
        if self.monotonic is not None and "${" not in self.monotonic:
            try:
                parse_path(self.monotonic, "streamEvents monotonic")
            except JsonPathError as e:
                raise ValueError(str(e)) from None
        return self
