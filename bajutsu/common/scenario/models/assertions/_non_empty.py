"""Reject an empty expectation: `contains: ""` / `matches: ""` match every actual value."""

from __future__ import annotations

from pydantic import ValidationInfo

# Validation context for a model rebuilt after `${...}` substitution. A substituted value may be a
# secret, so a ValidationError must never quote it; the evaluator re-checks the value and fails the
# assertion with a message that names no value instead (`empty_expectation`).
SUBSTITUTED: dict[str, bool] = {"substituted": True}


def reject_empty(info: ValidationInfo, **fields: str | None) -> None:
    """Raise when a literal expectation is the empty string (`None` means unset).

    An empty substring is contained in every text and an empty regex matches every text, so the
    assertion would pass vacuously. A value holding a `${...}` token is judged after substitution,
    at run time, and the rebuilt copy is not judged here at all.
    """
    if info.context and info.context.get("substituted"):
        return
    for name, value in fields.items():
        if value == "":
            raise ValueError(f"{name} must not be an empty string: it matches every value")
