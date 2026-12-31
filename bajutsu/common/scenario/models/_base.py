"""Shared base for the scenario models.

The strict pydantic base, small validators, the capture-kind token grammar, and the control-flow
action subset. (Step-action and assertion-kind names are each derived from their own model, not
listed here.) Everything here is dependency-free so every model module can import it without
cycles.
"""

from __future__ import annotations

import re
from collections.abc import Generator, Iterable
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from bajutsu.common.scenario.interp import (
    EXPANSION_NAMESPACES,
    RUNTIME_NAMESPACES,
    SUBSTITUTED_NAMESPACES,
    find_tokens,
)

Point = tuple[float, float]

# A duration or a ratio that cannot be negative, and a number of things.
NonNegativeFloat = Annotated[float, Field(ge=0)]
Count = Annotated[int, Field(ge=0)]

# capture token grammar.
_CAPTURE_KINDS = {
    "screenshot",
    "elements",
    "actionLog",
    "deviceLog",
    "network",
    "video",
    "webcam",
    "appTrace",
    # The raw dump behind `elements` (`base.RawSourceProvider`) — a diagnostic opt-in, never in
    # `Defaults.capture`, so it costs nothing unless a scenario asks for it by name.
    "rawTree",
}
_CAPTURE_MODS = {"before", "after", "around", "onError"}

# The step-action (models/steps.py) and assertion-kind (models/assertions.py) field names are each
# derived from their own model, so adding one edits exactly one place — the model — instead of also
# appending here. Only the control-flow subset, which the Step validator needs, is named.
_CONTROL_FLOW_ACTIONS = ("if_", "for_each", "while_", "web", "app", "group")


class _Model(BaseModel):
    # An infinite or NaN number would only surface mid-run, as a wait that never ends or a
    # comparison that never holds.
    model_config = ConfigDict(populate_by_name=True, extra="forbid", allow_inf_nan=False)


class _RegexError(ValueError):
    """Carries the field name apart from the message, which may quote a substituted value."""

    def __init__(self, field: str, problem: str) -> None:
        super().__init__(f"{field} {problem}")
        self.field = field


# Set once component and data expansion are over: a `${params.*}` / `${row.*}` token still there is
# literal text, so it no longer defers a check.
_EXPANSION_DONE: ContextVar[bool] = ContextVar("expansion_done", default=False)


@contextmanager
def expansion_done() -> Generator[None]:
    """Validate as text that no component or data expansion will touch again."""
    token = _EXPANSION_DONE.set(True)
    try:
        yield
    finally:
        _EXPANSION_DONE.reset(token)


def check_expanded(models: Iterable[BaseModel]) -> None:
    """Judge the regexes whose check waited for an expansion that never came.

    Only a regex error is raised: the models were already accepted, so nothing else is re-judged.

    Raises:
        ValueError: Such a regex is invalid.
    """
    for model in models:
        dumped = model.model_dump(by_alias=True, exclude_unset=True)
        if not any(t.startswith(EXPANSION_NAMESPACES) for t in find_tokens(dumped)):
            continue
        try:
            with expansion_done():
                type(model).model_validate(dumped)
        except ValidationError as e:
            causes = (err.get("ctx", {}).get("error") for err in e.errors())
            found = next((c for c in causes if isinstance(c, _RegexError)), None)
            if found is not None:
                raise ValueError(str(found)) from None


def check_regex(pattern: str, field: str) -> None:
    """Reject an empty or uncompilable regex, so a typo is a scenario error, not a mid-run crash.

    A pattern holding a token some layer substitutes is judged when the step is rebuilt with the
    value. Any other `${...}` text is literal, so it is judged as written.
    """
    deferring = RUNTIME_NAMESPACES if _EXPANSION_DONE.get() else SUBSTITUTED_NAMESPACES
    if any(t.startswith(deferring) for t in find_tokens(pattern)):
        return
    if not pattern:
        raise _RegexError(field, "must not be an empty regex: it matches every value")
    try:
        re.compile(pattern)
    except re.error as e:
        raise _RegexError(field, f"is not a valid regex: {e}") from e


def _exactly_one(obj: _Model, fields: tuple[str, ...], context: str) -> list[str]:
    """Return the list of set fields from *fields*; raise if not exactly one is set."""
    present = [f for f in fields if getattr(obj, f) is not None]
    if len(present) != 1:
        raise ValueError(f"exactly one of {list(fields)} required ({context}): {present or 'none'}")
    return present


def _validate_capture(tokens: list[str]) -> list[str]:
    for t in tokens:
        kind, _, mod = t.partition(".")
        if kind not in _CAPTURE_KINDS:
            raise ValueError(
                f"unknown capture kind: {t!r} (see docs/reference/scenario/evidence.md)"
            )
        if mod and mod not in _CAPTURE_MODS:
            raise ValueError(
                f"unknown capture modifier: {t!r} (see docs/reference/scenario/evidence.md)"
            )
    return tokens


def reject_error_outcome(value: Any, where: str) -> Any:
    """Refuse the outcome word `error`, which BE-0452 renamed to `failure`, naming the new word.

    Shared by a `cleanup` rule's `on` and a `capturePolicy` trigger's `result`, the two places the
    word named a failed outcome. Old spellings are not read (BE-0452 *Out of scope*), so this turns
    Pydantic's generic literal error into one that says what to write instead.

    Raises:
        ValueError: *value* is `error`.
    """
    if value == "error":
        raise ValueError(f"{where} 'error' was renamed; write 'failure' instead")
    return value
