"""The `http` action: issue a request, for test-data setup or a webhook trigger."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

from pydantic import Field, PrivateAttr, model_validator

from bajutsu.common.scenario.models._base import _Model

from .http_condition import HttpCondition
from .http_stream import HttpStream, SaveEventData

_EXTRACT_BODY_REMOVED = (
    "http: extractBody was removed (BE-0516). Keep the response with `saveBody: <name>`, then add "
    'a `parseJson: { from: "${vars.<name>}", extract: [ { var, path } ] }` step after this one; '
    "the path grammar is unchanged"
)


# A status HTTP defines, 100 to 599. A code outside it is a typo more often than a deliberate match
# (BE-0541), so it fails at load instead of waiting for a server that can never send it.
_Status = Annotated[int, Field(ge=100, le=599)]


class MultipartPart(_Model):
    """One part of an `http` step's `multipart` body (BE-0535): a text `value` or a fixture `file`.

    ``file`` is the authored ref, resolved against the directory of the file that holds the step and
    kept inside the root that file loads under, when the scenario loads; the resolved path stays private, so the serialized step and
    the run's `scenario.yaml` carry the ref alone. ``filename`` defaults to the ref's base name, and
    a file part with no ``contentType`` is sent as `application/octet-stream`.
    """

    name: str = Field(description="Form field name of the part.")
    value: str | None = Field(
        default=None, description="Text content of the part; exclusive with `file`."
    )
    file: str | None = Field(
        default=None,
        description="Fixture file sent as the part, resolved against the file that holds the step; exclusive with `value`.",
    )
    filename: str | None = Field(
        default=None,
        description="File name sent for a file part; the fixture's base name when omitted.",
    )
    content_type: str | None = Field(
        default=None,
        alias="contentType",
        description="Content type of a file part; `application/octet-stream` when omitted.",
    )
    # Set by the fixture resolver at load (`scenario/fixture_refs.py`); never serialized.
    _resolved: Path | None = PrivateAttr(default=None)

    @model_validator(mode="after")
    def _check_shape(self) -> MultipartPart:
        if (self.value is None) == (self.file is None):
            raise ValueError(f"http: multipart part {self.name!r} needs exactly one of value, file")
        if self.value is not None and self.filename is not None:
            # A server would read the part as a file that no `requestFiles` entry records.
            raise ValueError(
                f"http: multipart part {self.name!r} sets filename on a value part; only a file "
                "part takes one"
            )
        return self

    @property
    def resolved_file(self) -> Path | None:
        """The fixture's real path, once the scenario loader has resolved and contained it."""
        return self._resolved

    def set_resolved(self, path: Path) -> None:
        """Record the contained real path of `file` (the fixture resolver's alone to call)."""
        self._resolved = path


class HttpRequest(_Model):
    """Issue an HTTP request (for test-data setup, webhook triggers, API calls).

    The response status is checked against ``status`` (if given), one code or a non-empty list of
    acceptable codes (BE-0541); a status outside it fails the step. ``saveBody`` stores the response body text as
    ``vars.<saveBody>`` for subsequent ``${vars.*}`` interpolation; a `parseJson` step reads
    single values out of it. ``saveStatus`` stores the response status the same way, as decimal
    text, so a later step can read a status the scenario did not predict (BE-0522).

    ``timeout`` (BE-0515), in seconds, turns the step into a condition wait: the request repeats until
    the response carries ``status`` (any listed code) or the deadline passes.

    The body takes one of three forms (BE-0535): ``body``, text sent as UTF-8; ``bodyFile``, one
    fixture file's bytes sent unchanged; or ``multipart``, a form of text and file parts.

    ``stream`` (BE-0540) reads a Server-Sent Events response as events instead of one body.
    ``saveEvents`` keeps the parsed list under a name for the `streamEvents` assertion and the run's
    `events.json`, and ``saveEventData`` stores one event's `data` in a variable.
    """

    method: str = Field(default="GET", description="HTTP method; written exactly as sent.")
    url: str = Field(description="URL to request.")
    headers: dict[str, str] | None = Field(default=None, description="Request headers, by name.")
    body: str | None = Field(default=None, description="Request body sent as UTF-8 text.")
    body_file: str | None = Field(
        default=None,
        alias="bodyFile",
        description="Fixture file whose bytes are sent unchanged as the body.",
    )
    multipart: list[MultipartPart] | None = Field(
        default=None, description="Form of text and file parts sent as the body."
    )
    status: _Status | Annotated[list[_Status], Field(min_length=1)] | None = Field(
        default=None,
        description="Acceptable response status, one code or a list; a status outside it fails the step.",
    )
    timeout: float | None = Field(
        default=None,
        gt=0,
        allow_inf_nan=False,
        description="Seconds to repeat the request until the response satisfies `status` or `until`; GET or HEAD only.",
    )
    # The body wait of BE-0534: `until` / `failOn` conditions, the pause between attempts, and the
    # time one request may take.
    until: HttpCondition | None = Field(
        default=None, description="Body condition that ends the repeat."
    )
    fail_on: HttpCondition | None = Field(
        default=None, alias="failOn", description="Body condition that fails the step at once."
    )
    interval: float | None = Field(
        default=None,
        ge=0.5,
        le=60,
        allow_inf_nan=False,
        description="Seconds between attempts, from 0.5 to 60.",
    )
    request_timeout: float | None = Field(
        default=None,
        ge=1,
        le=300,
        allow_inf_nan=False,
        alias="requestTimeout",
        description="Seconds one request may take, from 1 to 300.",
    )
    save_body: str | None = Field(
        default=None, alias="saveBody", description="Variable that receives the response body text."
    )
    save_status: str | None = Field(
        default=None,
        alias="saveStatus",
        description="Variable that receives the response status as decimal text.",
    )
    stream: HttpStream | None = Field(
        default=None, description="Read the response as a stream of events instead of one body."
    )
    save_events: str | None = Field(
        default=None,
        min_length=1,
        alias="saveEvents",
        description="Name under which the parsed events are kept for the `streamEvents` assertion and the run's `events.json`.",
    )
    save_event_data: SaveEventData | None = Field(
        default=None,
        alias="saveEventData",
        description="Stores the `data` of one matching event in a variable.",
    )
    # Set by the fixture resolver at load (`scenario/fixture_refs.py`); never serialized.
    _resolved_body_file: Path | None = PrivateAttr(default=None)

    @property
    def resolved_body_file(self) -> Path | None:
        """The `bodyFile` fixture's real path, once the scenario loader has resolved and contained it."""
        return self._resolved_body_file

    def set_resolved_body_file(self, path: Path) -> None:
        """Record the contained real path of `bodyFile` (the fixture resolver's alone to call)."""
        self._resolved_body_file = path

    @property
    def sends_files(self) -> bool:
        """Whether the request reads a fixture file: a `bodyFile`, or a `multipart` file part."""
        return self.body_file is not None or any(p.file is not None for p in self.multipart or [])

    def fixture_refs(self) -> list[str]:
        """The authored fixture refs the request names, in the order they are sent."""
        if self.body_file is not None:
            return [self.body_file]
        return [p.file for p in self.multipart or [] if p.file is not None]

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
        waits = {"until": self.until, "failOn": self.fail_on, "interval": self.interval}
        if self.timeout is None:
            named = [k for k, v in waits.items() if v is not None]
            if named:
                raise ValueError(f"http: {', '.join(named)} requires timeout (the whole wait)")
            return self
        if self.status is None and self.until is None:
            raise ValueError("http: timeout requires status or until (the condition to wait for)")
        # Case-sensitive, as HTTP methods are: the value reaches the wire verbatim.
        if self.method not in ("GET", "HEAD"):
            raise ValueError(
                f"http: timeout requires method GET or HEAD, got {self.method!r} "
                "(repeating another method can create data twice)"
            )
        if (self.until is not None or self.fail_on is not None) and self.method != "GET":
            raise ValueError("http: until and failOn require method GET (HEAD has no body to read)")
        if self.body_file is not None or self.multipart is not None:
            raise ValueError(
                "http: timeout cannot go with bodyFile or multipart; an upload is sent once"
            )
        return self

    @model_validator(mode="after")
    def _check_body_forms(self) -> HttpRequest:
        forms = [
            name
            for name, value in (
                ("body", self.body),
                ("bodyFile", self.body_file),
                ("multipart", self.multipart),
            )
            if value is not None
        ]
        if len(forms) > 1:
            raise ValueError(f"http: set at most one of body, bodyFile, multipart; got {forms}")
        if self.multipart is not None and any(
            k.lower() == "content-type" for k in self.headers or {}
        ):
            # The step writes the boundary into the header; a hand-written one cannot carry it.
            raise ValueError(
                "http: multipart sets its own Content-Type header (with the boundary); remove "
                "Content-Type from headers"
            )
        return self

    @model_validator(mode="after")
    def _check_save_names(self) -> HttpRequest:
        if self.save_status is not None and self.save_status == self.save_body:
            raise ValueError(
                f"http: saveStatus and saveBody must name different variables, both are "
                f"{self.save_status!r}"
            )
        data = self.save_event_data
        if data is not None and self.save_status == data.var:
            raise ValueError(
                f"http: saveStatus and saveEventData must name different variables, both are "
                f"{data.var!r}"
            )
        return self

    @model_validator(mode="after")
    def _check_stream(self) -> HttpRequest:
        if self.stream is None:
            named = [
                k
                for k, v in (
                    ("saveEvents", self.save_events),
                    ("saveEventData", self.save_event_data),
                )
                if v is not None
            ]
            if named:
                raise ValueError(f"http: {', '.join(named)} requires a stream block")
            return self
        # `timeout` is the repeating status wait of BE-0515, and a stream cannot be sent twice;
        # `saveBody` has no single value to keep once the body is a sequence of events.
        refused = [
            k
            for k, v in (
                ("timeout", self.timeout),
                ("requestTimeout", self.request_timeout),
                ("saveBody", self.save_body),
            )
            if v is not None
        ]
        if refused:
            raise ValueError(
                f"http: a stream block cannot go with {', '.join(refused)}; stream.timeout bounds "
                "the whole step"
            )
        outside = [c for c in self.status_codes or [] if not 200 <= c < 300]
        if outside:
            # A refused request has no events to read; a plain `http` step covers it.
            raise ValueError(
                f"http: a stream block takes only 2xx statuses, got {outside}; check a refused "
                "request with an http step without stream"
            )
        return self
