"""A body condition of the `http` step's wait: `until` and `failOn` (BE-0534).

The authored form is kept as written through ${...} substitution (the step substitutes and checks it
itself), so no error here quotes a substituted value, which may derive from a secret.
"""

from __future__ import annotations

import re
from typing import Self

from pydantic import Field, field_validator, model_validator

from bajutsu.common.scenario.interp import _TOKEN
from bajutsu.common.scenario.json_path import JsonPathError, parse_path
from bajutsu.common.scenario.models._base import _Model

# A scalar the scenario can write as an operand; the step compares its JSON text (BE-0534).
Operand = str | int | float | bool | None


class HttpJsonCondition(_Model):
    """`json`: the value at `path` satisfies exactly one of `equals`, `in`, `matches`."""

    path: str = Field(description="JSON path into the response body.")
    equals: Operand = Field(
        default=None, description="The value at the path must equal this scalar."
    )
    in_: list[Operand] | None = Field(
        default=None,
        alias="in",
        min_length=1,
        description="The value at the path must be one of these.",
    )
    matches: str | None = Field(default=None, description="Regex the value at the path must match.")

    @field_validator("equals", mode="before")
    @classmethod
    def _null_operand(cls, value: object) -> object:
        # A `null` operand compares as the JSON text `null`, the same text a string "null" gives. Kept
        # as that text, it survives the dump with `exclude_none` that every step rebuild goes through.
        return "null" if value is None else value

    @property
    def has_equals(self) -> bool:
        """Whether `equals` was written."""
        return self.equals is not None

    @model_validator(mode="after")
    def _check(self) -> Self:
        operators = [self.has_equals, self.in_ is not None, self.matches is not None]
        if sum(operators) != 1:
            raise ValueError("http: a json condition needs exactly one of equals, in, matches")
        # Each `${...}` token stands for one segment, so a stand-in checks the grammar at load.
        try:
            parse_path(_TOKEN.sub("0", self.path), "http: a condition path")
        except JsonPathError as e:
            raise ValueError(str(e)) from None
        if self.matches is not None:
            check_pattern(self.matches)
        return self


def check_pattern(pattern: str) -> None:
    """Fail a pattern that does not compile; one holding a `${...}` token compiles at run time."""
    if _TOKEN.search(pattern):
        return
    try:
        re.compile(pattern)
    except re.error:
        # The pattern is the author's own text, but the compiler's message may quote a fragment.
        raise ValueError(
            "http: a condition holds a regular expression that does not compile"
        ) from None


class HttpCondition(_Model):
    """A body condition: `bodyMatches` (a regular expression) or `json` (a path and one operator)."""

    body_matches: str | None = Field(
        default=None, alias="bodyMatches", description="Regex the response body must match."
    )
    json_: HttpJsonCondition | None = Field(
        default=None, alias="json", description="A condition on one JSON path in the response body."
    )

    @model_validator(mode="after")
    def _one_key(self) -> Self:
        if (self.body_matches is None) == (self.json_ is None):
            raise ValueError("http: a condition needs exactly one of bodyMatches, json")
        if self.body_matches is not None:
            check_pattern(self.body_matches)
        return self
