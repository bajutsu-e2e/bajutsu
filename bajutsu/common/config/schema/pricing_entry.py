"""One provider-and-model pair's rates under `ai.pricing`, in USD per million tokens (BE-0196)."""

from __future__ import annotations

from pydantic import Field

from ._model import _Model


class PricingEntry(_Model):
    """Per-token rates for one `(provider, model)` in `ai.pricing` (BE-0196), USD per million tokens.

    Overrides a shipped default. `cacheWrite` / `cacheRead` default to 0 for a provider that does
    not price cache separately, so an entry may name only `input` / `output`.
    """

    input: float = Field(description="USD per million input tokens.")
    output: float = Field(description="USD per million output tokens.")
    cache_write: float = Field(
        default=0.0,
        alias="cacheWrite",
        description="USD per million cache-write tokens; 0 when the provider prices no cache separately.",
    )
    cache_read: float = Field(
        default=0.0,
        alias="cacheRead",
        description="USD per million cache-read tokens; 0 when the provider prices no cache separately.",
    )
