"""One request and response the app under test reported."""

from __future__ import annotations

import json
from functools import cached_property
from typing import Any
from urllib.parse import parse_qs, urlsplit

from pydantic import BaseModel, ConfigDict, Field


class RequestFile(BaseModel):
    """One fixture file an `http` step sent (BE-0535): what it was called and what it held, never the bytes.

    The digest lets a reader tell which fixture a run sent without the evidence directory keeping a
    copy. A fixture is content the scenario author wrote, so its digest is no guessing oracle in the
    sense of BE-0524's hash rule.
    """

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    filename: str
    size: int
    sha256: str
    content_type: str = Field(alias="contentType")


class NetworkExchange(BaseModel):
    """One request/response the app reported.

    Extra keys from the SDK are ignored (forward-compatible); field names accept their JSON aliases.
    """

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    method: str = ""
    url: str = ""
    path: str = ""  # path only (no query), for matching
    status: int | None = None
    request_headers: dict[str, str] = Field(default_factory=dict, alias="requestHeaders")
    response_headers: dict[str, str] = Field(default_factory=dict, alias="responseHeaders")
    request_body: str | None = Field(default=None, alias="requestBody")
    response_body: str | None = Field(default=None, alias="responseBody")
    started_at: float | None = Field(default=None, alias="startedAt")
    duration_ms: float | None = Field(default=None, alias="durationMs")
    mocked: bool = False  # served by a bajutsu mock stub (not a real network call)
    # Set only on an exchange the `http` step made (BE-0524); the app's own traffic leaves them
    # unset, so its entries keep their shape under `exclude_none`.
    source: str | None = None  # "step"; absent means the app's own traffic
    step_index: int | None = Field(default=None, alias="stepIndex")
    phase: str | None = None  # "setup" / "cleanup"; absent for the main steps
    # Header names Bajutsu added to a web request (BE-0565); the page's own view never shows them.
    # Absent means none, so an app's ordinary traffic keeps its shape under `exclude_none`.
    injected_headers: list[str] | None = Field(default=None, alias="injectedHeaders")
    attempts: int | None = None  # set only when a `timeout` wait sent more than one request
    error: str | None = None  # why the request got no response; set only without a `status`
    # The fixture files an `http` step sent (BE-0535), in the order they were sent.
    request_files: list[RequestFile] | None = Field(default=None, alias="requestFiles")
    body_truncated: bool | None = Field(default=None, alias="bodyTruncated")
    response_body_bytes: int | None = Field(default=None, alias="responseBodyBytes")
    response_body_sha256: str | None = Field(default=None, alias="responseBodySha256")

    # Cached because the `query` / `body` matchers (BE-0463) run once per matcher-exchange pair
    # and on every `until: {request}` poll; an exchange is never mutated after capture.
    @cached_property
    def query_params(self) -> dict[str, list[str]]:
        """The URL-decoded query parameters, every occurrence kept; `?debug` reads as `""`."""
        return parse_qs(urlsplit(self.url).query, keep_blank_values=True)

    @cached_property
    def request_json_object(self) -> dict[str, Any] | None:
        """The request body parsed as a JSON object, or None when absent, not JSON, or not an object."""
        if self.request_body is None:
            return None
        try:
            parsed = json.loads(self.request_body)
        except (ValueError, RecursionError):  # a pathologically deep body is still "not JSON" here
            return None
        return parsed if isinstance(parsed, dict) else None
