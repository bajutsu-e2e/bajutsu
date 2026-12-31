"""One machine check in a scenario — exactly one kind may be set."""

from __future__ import annotations

from typing import Self

from pydantic import Field, model_validator

from bajutsu.common.scenario.models._base import _exactly_one, _Model
from bajutsu.common.scenario.models.element_selector import ElementSelector

from .attribute_match import AttributeMatch
from .clipboard_match import ClipboardMatch
from .count_match import CountMatch
from .event_match import EventMatch
from .exists import Exists
from .golden_match import GoldenMatch
from .request_match import RequestMatch
from .response_schema_match import ResponseSchemaMatch
from .stream_events_match import StreamEventsMatch
from .text_match import TextMatch
from .var_match import VarMatch
from .visual_match import VisualMatch


class Assertion(_Model):
    """One machine check. Exactly one kind may be set."""

    exists: Exists | None = Field(
        default=None,
        description="The element the selector names must exist, or not exist with `negate`.",
    )
    value: TextMatch | None = Field(default=None, description="Checks an element's value text.")
    label: TextMatch | None = Field(default=None, description="Checks an element's label text.")
    count: CountMatch | None = Field(
        default=None, description="Checks how many elements a selector matches."
    )
    enabled: ElementSelector | None = Field(
        default=None, description="The matched element must be enabled."
    )
    disabled: ElementSelector | None = Field(
        default=None, description="The matched element must be disabled."
    )
    selected: ElementSelector | None = Field(
        default=None, description="The matched element must be selected."
    )
    request: RequestMatch | None = Field(
        default=None, description="A matching network exchange must have been observed."
    )
    event: EventMatch | None = Field(
        default=None, description="A matching analytics or telemetry event must have been sent."
    )
    request_sequence: list[RequestMatch] | None = Field(
        default=None,
        alias="requestSequence",
        min_length=1,
        description="Matching network exchanges must have been observed in this order.",
    )
    response_schema: ResponseSchemaMatch | None = Field(
        default=None,
        alias="responseSchema",
        description="A captured response body must validate against a stored JSON Schema.",
    )
    visual: VisualMatch | None = Field(
        default=None, description="A screenshot must match a baseline image."
    )
    clipboard: ClipboardMatch | None = Field(
        default=None, description="Checks the text the app copied to the pasteboard."
    )
    # Reads a variable an earlier step wrote (BE-0541), so it needs no device or tree.
    var: VarMatch | None = Field(
        default=None,
        description="Checks a variable an earlier step wrote; needs no device or element tree.",
    )
    # Reads the events an `http` step's `stream` block saved (BE-0540); no device or tree either.
    stream_events: StreamEventsMatch | None = Field(
        default=None,
        alias="streamEvents",
        description="Checks the events an `http` step's `saveEvents` list holds.",
    )
    # Web only (BE-0466): read on demand through `Driver.read_attributes`, gated by `elementAttribute`.
    attribute: AttributeMatch | None = Field(
        default=None, description="Checks a DOM attribute of an element (web only)."
    )
    golden: GoldenMatch | None = Field(
        default=None, description="The live element tree must match a recorded golden file."
    )
    # Provenance (BE-0044): the natural-language phrase this check was normalized from. Not one of
    # the assertion kinds (`_ASSERTION_KINDS`), so it doesn't disturb the one-kind rule; `run`
    # ignores it.
    from_: str | None = Field(
        default=None,
        alias="from",
        description="The natural-language phrase this check was normalized from; `run` never reads it.",
    )
    # Which target this assertion checks (BE-0428) — only legal on a top-level `expect` entry, never
    # on one reached through an inline `assert:` list or an `if`'s `condition`, where the enclosing
    # step's own `target` already fixes it (`_check_target_requirements` enforces both rules). Not a
    # kind either, for the same reason `from_` isn't.
    target: str | None = Field(
        default=None,
        description="Which declared target this assertion checks; legal only on a top-level `expect` entry.",
    )

    @model_validator(mode="after")
    def _one_kind(self) -> Self:
        _exactly_one(self, _ASSERTION_KINDS, "see docs/reference/scenario/assertions.md")
        return self


# The assertion-kind field names, derived from the model so a new kind is declared in exactly one
# place — adding an `Assertion` field — instead of also appending to a parallel hand-maintained
# tuple (a per-kind merge-conflict point). `from_` is provenance (BE-0044) and `target` is routing
# (BE-0428); neither is a kind.
_ASSERTION_KINDS = tuple(f for f in Assertion.model_fields if f not in ("from_", "target"))
