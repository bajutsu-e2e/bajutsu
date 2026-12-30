"""The canned response a mock returns."""

from __future__ import annotations

from pydantic import Field

from bajutsu.common.scenario.models._base import NonNegativeFloat, _Model


class MockResponse(_Model):
    """The canned response a mock returns (defaults to an empty 200)."""

    status: int = Field(default=200, description="HTTP status code of the canned response.")
    headers: dict[str, str] = Field(default_factory=dict, description="Response headers, by name.")
    body: str | None = Field(
        default=None, description="Response body text; an empty body when omitted."
    )
    delay_ms: NonNegativeFloat | None = Field(
        default=None,
        alias="delayMs",
        description="Artificial latency in milliseconds before the response is returned.",
    )
