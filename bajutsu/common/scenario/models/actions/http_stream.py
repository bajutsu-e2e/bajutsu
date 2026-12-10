"""The `stream` block of an `http` step, and what the step saves from the events it read (BE-0540)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from bajutsu.common.scenario.models._base import _Model

# The caps a stream gets when the scenario names none: generous for a chat reply or a progress feed,
# yet small enough that a runaway stream fails the step instead of exhausting memory.
DEFAULT_MAX_EVENTS = 10_000
DEFAULT_MAX_BYTES = 16 * 1024 * 1024


class StreamUntil(_Model):
    """The event that ends the read: by its name, its whole `data`, or both (both must match)."""

    event: str | None = Field(default=None, description="Event name that ends the read.")
    data: str | None = Field(
        default=None,
        description="Event data that ends the read; both must match when both are set.",
    )

    @model_validator(mode="after")
    def _check_shape(self) -> StreamUntil:
        if self.event is None and self.data is None:
            raise ValueError("http: stream.until needs event, data, or both")
        return self


class HttpStream(_Model):
    """Read the response as a stream of events instead of one body.

    ``timeout`` bounds the whole step, and ``idleTimeout`` the gap between two chunks, so no stream
    can hold the step open (directive 2). Crossing ``maxEvents`` or ``maxBytes`` fails the step
    rather than truncating, since a dropped event would change what a count sees.
    """

    kind: Literal["sse"] = Field(
        description="Stream format; only `sse` (Server-Sent Events) is supported."
    )
    until: StreamUntil | None = Field(default=None, description="The event that ends the read.")
    timeout: float = Field(
        gt=0, le=3600, allow_inf_nan=False, description="Seconds bounding the whole read."
    )
    idle_timeout: float | None = Field(
        default=None,
        gt=0,
        le=3600,
        allow_inf_nan=False,
        alias="idleTimeout",
        description="Seconds allowed between two chunks; the whole `timeout` when omitted.",
    )
    max_events: int = Field(
        default=DEFAULT_MAX_EVENTS,
        ge=1,
        alias="maxEvents",
        description="Event count that fails the step when crossed.",
    )
    max_bytes: int = Field(
        default=DEFAULT_MAX_BYTES,
        ge=1,
        alias="maxBytes",
        description="Byte count that fails the step when crossed.",
    )

    @property
    def idle_limit(self) -> float:
        """The longest gap between two chunks: `idleTimeout`, or the whole `timeout`."""
        return self.idle_timeout if self.idle_timeout is not None else self.timeout


class SaveEventData(_Model):
    """Store the `data` of one matching event in ``vars.<var>``; ``which`` picks first or last."""

    event: str = Field(description="Name of the event whose data is stored.")
    which: Literal["first", "last"] = Field(
        description="Which matching event to store: `first` or `last`."
    )
    var: str = Field(min_length=1, description="Variable that receives the data.")
