"""Values that can only fail mid-run are refused at load, and again after `${...}` substitution."""

from __future__ import annotations

from typing import Any

import pytest

from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.orchestrator import _interp_asserts, _interp_step, run_scenario
from bajutsu.common.orchestrator.substitution import SubstitutedValueError
from bajutsu.common.scenario import Assertion, Interrupt, Scenario, Step

_SEL = {"id": "a"}


def _text(**op: str) -> dict[str, Any]:
    return {"label": {"sel": _SEL, **op}}


_BAD_REGEX_ASSERTIONS = [
    lambda p: {"exists": {"labelMatches": p}},
    lambda p: _text(matches=p),
    lambda p: {"attribute": {"sel": _SEL, "name": "href", "matches": p}},
    lambda p: {"clipboard": {"matches": p}},
    lambda p: {"request": {"urlMatches": p}},
    lambda p: {"request": {"pathMatches": p}},
    lambda p: {"request": {"bodyMatches": p}},
    lambda p: {"event": {"urlMatches": p}},
    lambda p: {"request": {"body": {"a": {"$matches": p}}}},
]


@pytest.mark.parametrize("pattern", ["(", ""])
@pytest.mark.parametrize("make", _BAD_REGEX_ASSERTIONS)
def test_a_bad_regex_fails_at_load(make: Any, pattern: str) -> None:
    with pytest.raises(ValueError, match=r"regex|empty"):
        Assertion.model_validate(make(pattern))


@pytest.mark.parametrize("make", _BAD_REGEX_ASSERTIONS)
def test_a_pattern_holding_a_token_loads(make: Any) -> None:
    Assertion.model_validate(make("(${vars.x}"))


@pytest.mark.parametrize(
    "step",
    [
        {"wait": {"for": _SEL, "timeout": float("inf")}},
        {"wait": {"for": _SEL, "timeout": float("nan")}},
        {"sleep": {"seconds": float("inf"), "reason": "r"}},
        {"handleSystemAlert": {"sel": {"label": "Allow"}, "timeout": -1}},
        {"selectPhotos": {"indices": [0], "timeout": -1}},
        {"setViewport": {"width": 1, "height": 1, "timeout": float("inf")}},
        {"assert": [{"count": {"sel": _SEL, "equals": -1}}]},
        {"assert": [{"count": {"sel": _SEL, "atLeast": -1}}]},
        {"assert": [{"count": {"sel": _SEL, "atMost": -1}}]},
        {"assert": [{"request": {"path": "/a", "count": -1}}]},
        {"assert": [{"event": {"path": "/a", "count": {"equals": -1}}}]},
        {"assert": [{"visual": {"baseline": "b.png", "threshold": -1}}]},
    ],
)
def test_an_out_of_range_number_fails_at_load(step: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match=r"greater than or equal|finite|greater than"):
        Step.model_validate(step)


@pytest.mark.parametrize("value", ["(secret", ""])
def test_substitution_reapplies_the_check_without_quoting_the_value(value: str) -> None:
    step = Step.model_validate({"tap": {"labelMatches": "${vars.x}"}})

    with pytest.raises(SubstitutedValueError, match=r"tap") as caught:
        _interp_step(step, {"vars.x": value})

    assert "secret" not in str(caught.value)


def test_substitution_checks_expect_assertions() -> None:
    expect = [Assertion.model_validate(_text(matches="${vars.x}"))]

    with pytest.raises(SubstitutedValueError):
        _interp_asserts(expect, {"vars.x": "("})


@pytest.mark.parametrize(
    "body",
    [
        {"steps": [{"tap": {"labelMatches": "${vars.x}"}}]},
        {"steps": [], "expect": [{"exists": {"labelMatches": "${vars.x}"}}]},
        {"steps": [{"forEach": {"sel": {"labelMatches": "${vars.x}"}, "as": "i", "steps": []}}]},
        {
            "steps": [
                {
                    "if": {
                        "condition": {"exists": {"labelMatches": "${vars.x}"}},
                        "then": [{"tap": _SEL}],
                    }
                }
            ]
        },
    ],
)
def test_an_invalid_substituted_value_fails_the_scenario(body: dict[str, Any]) -> None:
    scenario = Scenario.model_validate({"name": "s", **body})

    result = run_scenario(FakeDriver([]), scenario, bindings={"vars.x": "("})

    assert not result.ok
    assert "substitution" in (result.failure or "")


def test_an_invalid_substituted_interrupt_condition_fails_the_step() -> None:
    interrupt = Interrupt.model_validate(
        {"condition": {"exists": {"labelMatches": "${vars.x}"}}, "steps": [{"tap": _SEL}]}
    )

    result = run_scenario(
        FakeDriver([]),
        Scenario.model_validate({"name": "s", "steps": [{"tap": _SEL}]}),
        interrupts=[interrupt],
        bindings={"vars.x": "("},
    )

    assert not result.ok
    assert "substitution" in (result.failure or "")
