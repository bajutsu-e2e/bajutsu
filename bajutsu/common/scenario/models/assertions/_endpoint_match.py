"""The endpoint criteria the request and event assertions share."""

from __future__ import annotations

from typing import Any, Self

from pydantic import Field, ValidationInfo, model_validator

from bajutsu.common.scenario.models._base import _Model, check_regex

from ._dict_matcher import check_dict_matcher
from ._non_empty import reject_empty


class _EndpointMatch(_Model):
    """The endpoint and dictionary criteria shared by `RequestMatch` and `EventMatch`.

    Pins which exchange to match by `url` (exact full URL), `urlMatches` (regex/substring over the
    URL), or just the `path` (`pathMatches` for a regex over the path), optionally AND-ed with
    `method`. `query` and `body` are key/value dictionaries over the URL-decoded query string and
    the parsed JSON request body (BE-0463). Subclasses add their own extra criteria and require at
    least one criterion overall.
    """

    method: str | None = Field(default=None, description="HTTP method the request must use.")
    url: str | None = Field(default=None, description="Exact full URL the request must have.")
    url_matches: str | None = Field(
        default=None, alias="urlMatches", description="Regex or substring matched against the URL."
    )
    path: str | None = Field(default=None, description="Exact URL path, ignoring the query string.")
    path_matches: str | None = Field(
        default=None, alias="pathMatches", description="Regex matched against the URL path."
    )
    # `Any`, not a typed union: a typed `str | bool` value would coerce an unquoted `1` to `True`
    # and hide the mistake the grammar check exists to report.
    query: dict[str, Any] | None = Field(
        default=None,
        description="Key/value dictionary matched against the URL-decoded query parameters.",
    )
    body: dict[str, Any] | None = Field(
        default=None,
        description="Key/value dictionary matched against fields of the parsed JSON request body.",
    )

    @model_validator(mode="after")
    def _check_dictionaries(self, info: ValidationInfo) -> Self:
        check_dict_matcher(self.query, "query")
        check_dict_matcher(self.body, "body")
        reject_empty(info, urlMatches=self.url_matches, pathMatches=self.path_matches)
        if self.url_matches:
            check_regex(self.url_matches, "urlMatches")
        if self.path_matches:
            check_regex(self.path_matches, "pathMatches")
        return self

    def _endpoint_is_empty(self) -> bool:
        """Whether no endpoint criterion (method / url / urlMatches / path / pathMatches) is set."""
        return all(
            v is None
            for v in (self.method, self.url, self.url_matches, self.path, self.path_matches)
        )

    def _dictionaries_are_empty(self) -> bool:
        """Whether neither dictionary criterion (query / body) is set."""
        return self.query is None and self.body is None
