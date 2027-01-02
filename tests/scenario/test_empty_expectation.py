"""An empty `contains` / `matches` / `urlMatches` / `pathMatches` / `bodyMatches` fails at load.

An empty substring or regex matches every actual value, so the assertion would pass vacuously.
"""

from __future__ import annotations

from typing import Any

import pytest
from _fakes.elements import el
from pydantic import ValidationError

from bajutsu.common.assertions import evaluate, evaluate_one
from bajutsu.common.evidence.network import NetworkExchange
from bajutsu.common.orchestrator import _interp_asserts
from bajutsu.common.scenario.models import Assertion, Step

_SEL = {"id": "x"}


def _step(assertion: dict[str, Any]) -> dict[str, Any]:
    return {"assert": [assertion]}


@pytest.mark.parametrize(
    "assertion",
    [
        {"label": {"sel": _SEL, "contains": ""}},
        {"label": {"sel": _SEL, "matches": ""}},
        {"value": {"sel": _SEL, "contains": ""}},
        {"attribute": {"sel": _SEL, "name": "href", "contains": ""}},
        {"attribute": {"sel": _SEL, "name": "href", "matches": ""}},
        {"clipboard": {"matches": ""}},
        {"request": {"urlMatches": ""}},
        {"request": {"method": "GET", "pathMatches": ""}},
        {"request": {"method": "GET", "bodyMatches": ""}},
        {"event": {"urlMatches": ""}},
        {"event": {"pathMatches": ""}},
    ],
)
def test_empty_expectation_is_rejected(assertion: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="must not be an empty string"):
        Step.model_validate(_step(assertion))


def test_empty_equals_is_still_allowed() -> None:
    Step.model_validate(_step({"label": {"sel": _SEL, "equals": ""}}))
    Step.model_validate(_step({"clipboard": {"equals": ""}}))


def test_empty_assert_list_is_rejected() -> None:
    with pytest.raises(ValidationError, match="at least one assertion"):
        Step.model_validate({"assert": []})


@pytest.mark.parametrize(
    "assertion",
    [
        {"label": {"sel": _SEL, "contains": "${vars.u}"}},
        {"clipboard": {"matches": "${vars.u}"}},
        {"request": {"urlMatches": "${vars.u}", "bodyMatches": "tok=${vars.s}"}},
        {"event": {"pathMatches": "${vars.u}"}},
        {
            "requestSequence": [
                {"method": "GET"},
                {"urlMatches": "${vars.u}"},
            ]
        },
        {"responseSchema": {"request": {"pathMatches": "${vars.u}"}, "schema": "s.json"}},
    ],
)
def test_token_substituting_to_empty_fails_the_assertion_without_quoting_a_value(
    assertion: dict[str, Any],
) -> None:
    """A load-time-valid token that expands to `""` fails at run time, never raises or leaks."""
    (a,) = _interp_asserts(
        [Assertion.model_validate(assertion)], {"vars.u": "", "vars.s": "SUPERSECRET"}
    )
    res = evaluate_one(
        [el("x", label="anything")], a, [NetworkExchange(method="GET", path="/p", status=200)]
    )
    assert not res.ok
    assert "SUPERSECRET" not in res.reason + res.detail
    assert "_matches" not in res.reason  # the authored key, not the Python attribute


def test_paired_bare_request_substituting_to_empty_does_not_take_an_exchange() -> None:
    """The one-to-one pairing of bare `request` assertions must not hand an empty matcher a match."""
    asserts = _interp_asserts(
        [
            Assertion.model_validate({"request": {"path": "/a"}}),
            Assertion.model_validate({"request": {"urlMatches": "${vars.u}"}}),
        ],
        {"vars.u": ""},
    )
    exchanges = [
        NetworkExchange(method="GET", path="/a", status=200),
        NetworkExchange(method="GET", path="/b", status=200),
    ]
    results = evaluate([], asserts, exchanges)
    assert results[0].ok
    assert not results[1].ok
    assert "urlMatches" in results[1].reason
