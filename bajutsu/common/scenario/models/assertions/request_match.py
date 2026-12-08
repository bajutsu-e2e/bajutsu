"""The `request` assertion: a network call the app made."""

from __future__ import annotations

from typing import Self

from pydantic import Field, model_validator

from ._endpoint_match import _EndpointMatch


class RequestMatch(_EndpointMatch):
    """Network-traffic matcher, shared by the `request` assertion and `until: { request: ... }`.

    The fields (method / url / urlMatches / path / pathMatches / query / body / status /
    bodyMatches) are AND-ed; `count` is how many exchanges matched — exact for the assertion, a
    lower bound for the wait. The endpoint can be pinned by `url` (exact full URL) or `urlMatches`
    (regex/substring), or just the `path`; `query` / `body` check query parameters and JSON body
    fields by key (BE-0463), and `bodyMatches` is a regex over the raw request body. At least one
    match field is required.
    """

    status: int | None = Field(
        default=None, description="HTTP status code of the matched exchange."
    )
    body_matches: str | None = Field(
        default=None,
        alias="bodyMatches",
        description="Regex or substring matched against the raw request body.",
    )
    count: int | None = Field(
        default=None,
        description="How many exchanges matched: exact for the `request` assertion, a lower bound for `until: { request: ... }`, and ignored inside `requestSequence` and `responseSchema.request`.",
    )

    @model_validator(mode="after")
    def _has_criterion(self) -> Self:
        if (
            self._endpoint_is_empty()
            and self._dictionaries_are_empty()
            and self.status is None
            and self.body_matches is None
        ):
            raise ValueError(
                "request requires at least one of "
                "method/url/urlMatches/path/pathMatches/query/body/status/bodyMatches"
            )
        return self
