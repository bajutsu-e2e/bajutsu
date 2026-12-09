"""The `websocket` action: send frames, wait for one that matches, and record the exchange (BE-0533).

Like `http`, it is a runner-side protocol step: it speaks beside the app, never inside it. The
authored `until` is kept as written through `${...}` substitution (the handler substitutes and checks
it itself), so no error here quotes a substituted value, which may derive from a secret.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any, Self

from pydantic import Field, PrivateAttr, field_validator, model_validator

from bajutsu.common.scenario.interp import _TOKEN
from bajutsu.common.scenario.json_path import JsonPathError, parse_path
from bajutsu.common.scenario.models._base import _Model

from .http_condition import Operand, check_pattern

# The ceiling on one step, in seconds. The step runs beside the whole scenario's own time budget, so
# a longer wait belongs in several steps, each with its own deadline.
MAX_WEBSOCKET_TIMEOUT = 300

_WS_SCHEMES = ("ws://", "wss://")


class WebsocketSend(_Model):
    """One frame to send: `text`, `json` (compact text), or `file` (a binary frame)."""

    text: str | None = Field(default=None, description="Text frame to send.")
    json_: dict[str, Any] | list[Any] | None = Field(
        default=None, alias="json", description="JSON frame, sent as compact text."
    )
    file: str | None = Field(default=None, description="Fixture file sent as a binary frame.")
    # Set by the fixture resolver at load (`scenario/fixture_refs.py`); never serialized.
    _resolved: Path | None = PrivateAttr(default=None)

    @model_validator(mode="after")
    def _one_form(self) -> Self:
        given = [v is not None for v in (self.text, self.json_, self.file)]
        if sum(given) != 1:
            raise ValueError("websocket: a send entry needs exactly one of text, json, file")
        return self

    @property
    def resolved_file(self) -> Path | None:
        """The fixture's real path, once the scenario loader has resolved and contained it."""
        return self._resolved

    def set_resolved(self, path: Path) -> None:
        """Record the contained real path of `file` (the fixture resolver's alone to call)."""
        self._resolved = path


class WebsocketJsonCondition(_Model):
    """One `until.json` condition: the value at `path` equals `equals` or is one of `in`."""

    path: str = Field(description="JSON path into the frame.")
    equals: Operand = Field(default=None, description="The value at the path must equal this.")
    in_: list[Operand] | None = Field(
        default=None,
        alias="in",
        min_length=1,
        description="The value at the path must be one of these.",
    )

    @field_validator("equals", mode="before")
    @classmethod
    def _null_operand(cls, value: object) -> object:
        # Kept as the JSON text `null`, which survives the `exclude_none` dump of a step rebuild.
        return "null" if value is None else value

    @model_validator(mode="after")
    def _check(self) -> Self:
        if (self.equals is not None) == (self.in_ is not None):
            raise ValueError("websocket: a json condition needs exactly one of equals, in")
        # Each `${...}` token stands for one segment, so a stand-in checks the grammar at load.
        try:
            parse_path(_TOKEN.sub("0", self.path), "websocket: a condition path")
        except JsonPathError as e:
            raise ValueError(str(e)) from None
        return self


class WebsocketText(_Model):
    """`until.text`: the frame holds `contains`, or matches the regular expression `matches`."""

    contains: str | None = Field(default=None, description="Text the frame must contain.")
    matches: str | None = Field(default=None, description="Regex the frame must match.")

    @model_validator(mode="after")
    def _check(self) -> Self:
        if (self.contains is None) == (self.matches is None):
            raise ValueError("websocket: a text condition needs exactly one of contains, matches")
        if self.matches is not None:
            try:
                check_pattern(self.matches)
            except ValueError:
                raise ValueError(
                    "websocket: a condition holds a regular expression that does not compile"
                ) from None
        return self


class WebsocketUntil(_Model):
    """The condition that ends the wait: `json` (every condition holds) or `text`."""

    json_: Annotated[list[WebsocketJsonCondition], Field(min_length=1)] | None = Field(
        default=None, alias="json", description="JSON conditions that must all hold on the frame."
    )
    text: WebsocketText | None = Field(default=None, description="Text condition on the frame.")

    @model_validator(mode="after")
    def _one_key(self) -> Self:
        if (self.json_ is None) == (self.text is None):
            raise ValueError("websocket: until needs exactly one of json, text")
        return self


class Websocket(_Model):
    """Open a WebSocket, send `send` in order, and receive until a frame satisfies `until`.

    ``saveMessages`` stores every received frame as a JSON array in ``vars.<name>``, and
    ``saveMatched`` stores the matching frame alone. Whatever the ending, the step writes its
    sent and received frames to ``websocket-<n>.json`` in its evidence directory.
    """

    url: str = Field(description="WebSocket URL to open.")
    headers: dict[str, str] | None = Field(
        default=None, description="Headers sent on the handshake."
    )
    send: list[WebsocketSend] | None = Field(
        default=None, description="Frames sent in order after the connection opens."
    )
    until: WebsocketUntil = Field(
        description="The condition on a received frame that ends the wait."
    )
    timeout: float = Field(
        gt=0,
        le=MAX_WEBSOCKET_TIMEOUT,
        allow_inf_nan=False,
        description="Seconds to wait before the step fails.",
    )
    save_messages: str | None = Field(
        default=None,
        alias="saveMessages",
        description="Variable that receives every received frame as a JSON array.",
    )
    save_matched: str | None = Field(
        default=None,
        alias="saveMatched",
        description="Variable that receives the matching frame alone.",
    )

    @model_validator(mode="after")
    def _check_url(self) -> Self:
        # A `${...}` token may supply the scheme, so the handler checks it again after substitution.
        if "${" not in self.url and not self.url.startswith(_WS_SCHEMES):
            raise ValueError("websocket: url must start with ws:// or wss://")
        return self

    def fixture_refs(self) -> list[str]:
        """The authored fixture refs the step sends, in order."""
        return [s.file for s in self.send or [] if s.file is not None]

    @property
    def sends_files(self) -> bool:
        """Whether any frame reads a fixture file."""
        return any(s.file is not None for s in self.send or [])
