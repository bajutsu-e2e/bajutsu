"""One deterministic network stub the app under test calls instead of the real service."""

from __future__ import annotations

from typing import Self

from pydantic import Field, model_validator

from bajutsu.common.scenario.models._base import _Model
from bajutsu.common.scenario.models.assertions import RequestMatch

from .mock_response import MockResponse


class Mock(_Model):
    """A deterministic network stub.

    When an outgoing request matches `match`, BajutsuKit returns `respond` instead of hitting the
    network (so tests don't depend on a live server). `match` reuses the request matcher's
    request-side fields (method / url / urlMatches / path / pathMatches / bodyMatches); status /
    count do not apply here, and `query` / `body` are refused (see `_no_dictionaries`). A match
    must set at least one request-side field, or the backends would disagree on what it covers.
    """

    match: RequestMatch = Field(
        description=(
            "Which outgoing requests the mock answers: at least one of method / url / urlMatches / "
            "path / pathMatches / bodyMatches; `status`, `count`, `query`, and `body` do not apply."
        )
    )
    respond: MockResponse = Field(
        default_factory=MockResponse,
        description="The canned response returned for a matching request.",
    )

    @model_validator(mode="after")
    def _no_dictionaries(self) -> Self:
        # The in-app BajutsuKit matcher would ignore these fields and stub more traffic than the
        # scenario says, so they are refused until a later item teaches it the grammar (BE-0463).
        if self.match.query is not None or self.match.body is not None:
            raise ValueError(
                "mock match does not support query/body dictionaries yet; "
                "use urlMatches/bodyMatches for a mock"
            )
        return self

    @model_validator(mode="after")
    def _has_request_side_field(self) -> Self:
        # Only status/count would match nothing on web (they are dropped, leaving no criterion) but
        # every request on iOS (all request-side fields nil), so it is refused at load.
        if not self.match.has_request_side_criterion():
            raise ValueError(
                "mock match requires at least one request-side field: "
                "method/url/urlMatches/path/pathMatches/bodyMatches "
                "(status/count do not apply to a mock)"
            )
        return self
