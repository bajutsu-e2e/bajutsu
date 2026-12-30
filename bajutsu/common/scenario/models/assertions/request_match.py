"""The `request` assertion: a network call the app made."""

from __future__ import annotations

from typing import Self

from pydantic import Field, ValidationInfo, model_validator

from bajutsu.common.scenario.models._base import Count, check_regex

from ._endpoint_match import _EndpointMatch
from ._non_empty import reject_empty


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
    count: Count | None = Field(
        default=None,
        description="How many exchanges matched: exact for the `request` assertion, a lower bound for the `request` form of an `until` wait, and ignored inside `requestSequence` and `responseSchema.request`.",
    )

    @model_validator(mode="after")
    def _has_criterion(self, info: ValidationInfo) -> Self:
        reject_empty(info, bodyMatches=self.body_matches)
        if self.body_matches:
            check_regex(self.body_matches, "bodyMatches")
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

    def has_request_side_criterion(self) -> bool:
        """Whether a request-side field (method/url/urlMatches/path/pathMatches/bodyMatches) is set.

        A blank string counts as unset: an empty regex matches every request, which is the rule a
        mock must not express. `status` / `count` and the `query` / `body` dictionaries are not
        request-side here: a mock matcher ignores the first two and refuses the last two.
        """
        return any(
            (
                self.method,
                self.url,
                self.url_matches,
                self.path,
                self.path_matches,
                self.body_matches,
            )
        )
