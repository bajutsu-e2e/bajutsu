"""The `var` assertion: judge the text of a variable an earlier step wrote (BE-0541)."""

from __future__ import annotations

import re
from typing import Literal, Self

from pydantic import Field, field_validator, model_validator

from bajutsu.common.scenario.models._base import _Model

_NormalizeStep = Literal["nfkc", "casefold"]


class VarJson(_Model):
    """`var.json`: one JSON path, with exactly one of equals / exists / notExists / matches.

    `equals` takes a scalar and compares by its JSON text, so `true` and `"true"` are one check. A
    YAML `null` is refused, because an absent `equals` and a `null` one would read alike.
    """

    path: str = Field(min_length=1, description="JSON path into the variable's text.")
    equals: str | int | float | bool | None = Field(
        default=None,
        description="The value at the path must equal this scalar, compared by its JSON text.",
    )
    exists: Literal[True] | None = Field(
        default=None, description="When true, the path must exist."
    )
    not_exists: Literal[True] | None = Field(
        default=None, alias="notExists", description="When true, the path must not exist."
    )
    matches: str | None = Field(default=None, description="Regex the value at the path must match.")

    @model_validator(mode="after")
    def _one_operator(self) -> Self:
        if "equals" in self.model_fields_set and self.equals is None:
            raise ValueError("var json: equals takes a scalar, not null (write the text 'null')")
        written = [o is not None for o in (self.equals, self.exists, self.not_exists, self.matches)]
        if sum(written) != 1:
            raise ValueError(
                "var json requires exactly one of equals/exists/notExists/matches (see docs/reference/scenario/assertions.md)"
            )
        _check_pattern(self.matches, "var json matches")
        return self


def _check_pattern(pattern: str | None, where: str) -> None:
    if pattern is None:
        return
    if not pattern:
        raise ValueError(f"{where} must not be empty")
    # A pattern holding a token is compiled at run time, once the token has a value.
    if "${" not in pattern:
        try:
            re.compile(pattern)
        except re.error as e:
            raise ValueError(f"{where} is not a valid regular expression: {e}") from None


class VarMatch(_Model):
    """`var`: check a variable's text. Every condition written must hold, and one is required.

    The variable is read when the assertion runs, so it needs no device. The evaluator substitutes
    `${vars.*}` / `${secrets.*}` tokens in the arguments itself, so that a failure never quotes a
    substituted value (see the evaluator).
    """

    name: str = Field(min_length=1, description="Literal name of the variable to read.")
    contains: list[str] | None = Field(
        default=None, min_length=1, description="Texts the variable must contain."
    )
    excludes: list[str] | None = Field(
        default=None, min_length=1, description="Texts the variable must not contain."
    )
    matches: str | None = Field(default=None, description="Regex the variable text must match.")
    json_: VarJson | None = Field(
        default=None,
        alias="json",
        description="A check on one JSON path inside the variable's text.",
    )
    normalize: Literal["none", "casefold", "nfkc"] | list[_NormalizeStep] | None = Field(
        default=None,
        description="Normalization applied before comparing: `none`, `casefold`, `nfkc`, or a list of the last two.",
    )

    @field_validator("name")
    @classmethod
    def _literal_name(cls, v: str) -> str:
        if "${" in v:
            raise ValueError("var name is a literal variable name and takes no ${...} token")
        return v

    @field_validator("contains", "excludes")
    @classmethod
    def _no_empty_string(cls, v: list[str] | None) -> list[str] | None:
        if v is not None and any(not s for s in v):
            raise ValueError("var contains/excludes must not hold an empty string")
        return v

    @field_validator("normalize")
    @classmethod
    def _nonempty_normalize(
        cls, v: str | list[_NormalizeStep] | None
    ) -> str | list[_NormalizeStep] | None:
        if isinstance(v, list) and not v:
            raise ValueError("var normalize must not be an empty list")
        return v

    @model_validator(mode="after")
    def _has_condition(self) -> Self:
        if all(c is None for c in (self.contains, self.excludes, self.matches, self.json_)):
            raise ValueError(
                "var requires at least one of contains/excludes/matches/json (see docs/reference/scenario/assertions.md)"
            )
        _check_pattern(self.matches, "var matches")
        return self
