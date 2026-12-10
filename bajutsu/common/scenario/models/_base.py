"""Shared base for the scenario models.

The strict pydantic base, small validators, the capture-kind token grammar, and the control-flow
action subset. (Step-action and assertion-kind names are each derived from their own model, not
listed here.) Everything here is dependency-free so every model module can import it without
cycles.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

Point = tuple[float, float]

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
    model_config = ConfigDict(populate_by_name=True, extra="forbid")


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
            raise ValueError(f"unknown capture kind: {t!r} (§9)")
        if mod and mod not in _CAPTURE_MODS:
            raise ValueError(f"unknown capture modifier: {t!r} (§9)")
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
