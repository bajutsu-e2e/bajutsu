"""The `http` action: issue a request, for test-data setup or a webhook trigger."""

from __future__ import annotations

from typing import Annotated

from pydantic import Field, model_validator

from bajutsu.common.scenario.models._base import _Model

_EXTRACT_BODY_REMOVED = (
    "http: extractBody was removed (BE-0516). Keep the response with `saveBody: <name>`, then add "
    'a `parseJson: { from: "${vars.<name>}", extract: [ { var, path } ] }` step after this one; '
    "the path grammar is unchanged"
)


# A status HTTP defines, 100 to 599. A code outside it is a typo more often than a deliberate match
# (BE-0541), so it fails at load instead of waiting for a server that can never send it.
_Status = Annotated[int, Field(ge=100, le=599)]


class HttpRequest(_Model):
    """Issue an HTTP request (for test-data setup, webhook triggers, API calls).

    The response status is checked against ``status`` (if given), one code or a non-empty list of
    acceptable codes (BE-0541); a status outside it fails the step. ``saveBody`` stores the response body text as
    ``vars.<saveBody>`` for subsequent ``${vars.*}`` interpolation; a `parseJson` step reads
    single values out of it. ``saveStatus`` stores the response status the same way, as decimal
    text, so a later step can read a status the scenario did not predict (BE-0522).

    ``timeout`` (BE-0515), in seconds, turns the step into a condition wait: the request repeats until
    the response carries ``status`` (any listed code) or the deadline passes.
    """

    method: str = "GET"
    url: str
    headers: dict[str, str] | None = None
    body: str | None = None
    status: _Status | Annotated[list[_Status], Field(min_length=1)] | None = None
    timeout: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    save_body: str | None = Field(default=None, alias="saveBody")
    save_status: str | None = Field(default=None, alias="saveStatus")

    @property
    def status_codes(self) -> list[int] | None:
        """The acceptable statuses as a list, or None when the step checks none."""
        if self.status is None:
            return None
        return [self.status] if isinstance(self.status, int) else list(self.status)

    @property
    def status_label(self) -> str:
        """How a failure names the expected status: one code, or the list."""
        codes = self.status_codes or []
        return str(codes[0]) if len(codes) == 1 and isinstance(self.status, int) else f"in {codes}"

    @model_validator(mode="before")
    @classmethod
    def _no_extract_body(cls, data: object) -> object:
        # Named here so an old scenario is told what to write instead, not just "extra field".
        if isinstance(data, dict) and "extractBody" in data:
            raise ValueError(_EXTRACT_BODY_REMOVED)
        return data

    @model_validator(mode="after")
    def _check_timeout(self) -> HttpRequest:
        # Safe as model validation: a literal GET/HEAD survives
        # `${...}` substitution unchanged, so rebuilding a loaded step can never newly fail it.
        if self.timeout is None:
            return self
        if self.status is None:
            raise ValueError("http: timeout requires status (the response status to wait for)")
        # Case-sensitive, as HTTP methods are: the value reaches the wire verbatim.
        if self.method not in ("GET", "HEAD"):
            raise ValueError(
                f"http: timeout requires method GET or HEAD, got {self.method!r} "
                "(repeating another method can create data twice)"
            )
        return self

    @model_validator(mode="after")
    def _check_save_names(self) -> HttpRequest:
        if self.save_status is not None and self.save_status == self.save_body:
            raise ValueError(
                f"http: saveStatus and saveBody must name different variables, both are "
                f"{self.save_status!r}"
            )
        return self
