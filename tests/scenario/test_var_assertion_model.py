"""Load-time rules of the `var` assertion kind (BE-0541)."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from bajutsu.common.scenario import Assertion


def _var(**body: Any) -> dict[str, Any]:
    return {"var": {"name": "item", **body}}


def test_all_conditions_load() -> None:
    a = Assertion.model_validate(
        _var(
            contains=['"state":"ready"'],
            excludes=['"error"'],
            matches=r"^\{",
            json={"path": "owner.id", "equals": 42},
            normalize=["nfkc", "casefold"],
        )
    )
    assert a.var is not None and a.var.json_ is not None
    assert a.var.json_.equals == 42


@pytest.mark.parametrize(
    "body",
    [
        {},  # no condition
        {"normalize": "nfkc"},  # normalize alone checks nothing
        {"contains": []},
        {"excludes": []},
        {"contains": [""]},
        {"excludes": ["ok", ""]},
        {"matches": ""},
        {"matches": "("},
        {"contains": ["a"], "normalize": []},
        {"contains": ["a"], "normalize": ["none"]},
        {"contains": ["a"], "normalize": ["casefold", "bogus"]},
        {"json": {"path": "a"}},  # no operator
        {"json": {"path": "a", "equals": "1", "exists": True}},  # two operators
        {"json": {"path": "a", "exists": False}},
        {"json": {"path": "a", "notExists": False}},
        {"json": {"path": "a", "equals": None}},
        {"json": {"path": "a", "matches": ""}},
        {"json": {"path": "", "exists": True}},
    ],
)
def test_invalid_entry_is_a_load_error(body: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Assertion.model_validate(_var(**body))


def test_name_takes_no_token() -> None:
    with pytest.raises(ValidationError):
        Assertion.model_validate({"var": {"name": "${vars.x}", "contains": ["a"]}})


def test_equals_may_be_empty_and_a_pattern_token_defers_compilation() -> None:
    Assertion.model_validate(_var(json={"path": "a", "equals": ""}))
    Assertion.model_validate(_var(matches="^${vars.prefix}("))  # compiled once the token is bound


def test_var_is_exclusive_with_other_kinds() -> None:
    with pytest.raises(ValidationError):
        Assertion.model_validate({**_var(contains=["a"]), "clipboard": {"equals": "x"}})
