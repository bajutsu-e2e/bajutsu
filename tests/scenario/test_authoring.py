"""The step descriptions and the settle wait the AI authoring paths share."""

from __future__ import annotations

from typing import Any

import pytest

from bajutsu.common.scenario import Assertion, Step
from bajutsu.common.scenario.authoring import describe_selector, describe_step, settle_step

_ID = {"id": "a.b"}


@pytest.mark.parametrize(
    ("step", "described"),
    [
        ({"tap": _ID}, "tap #a.b"),
        ({"tap": {"label": "Go", "index": 1}}, "tap label='Go' index=1"),
        ({"tap": {"value": "on", "traits": ["button"]}}, "tap value='on' traits=['button']"),
        ({"tapPoint": {"x": 0.5, "y": 0.25}}, "tap point (0.50, 0.25) [located in screenshot]"),
        ({"swipe": {"on": _ID, "direction": "up", "amount": 0.5}}, "swipe up 50% on #a.b"),
        ({"type": {"text": "hi", "into": _ID}}, "type 'hi' into #a.b"),
        ({"wait": {"for": _ID, "timeout": 1}}, "wait for #a.b"),
        ({"manual": {"label": "sign in"}}, "manual takeover: sign in"),
        ({"back": {}}, "back"),
    ],
)
def test_describe_step_names_the_action_and_its_target(
    step: dict[str, Any], described: str
) -> None:
    assert describe_step(Step.model_validate(step)) == described


def test_a_step_with_no_selector_field_is_described_by_a_placeholder() -> None:
    assert describe_selector(None) == "?"


@pytest.mark.parametrize(
    "assertion",
    [
        {"exists": _ID},
        {"value": {"sel": _ID, "equals": "x"}},
        {"label": {"sel": _ID, "equals": "x"}},
        {"enabled": _ID},
    ],
)
def test_settle_step_waits_for_a_positive_assertion_target(assertion: dict[str, Any]) -> None:
    step = settle_step([Assertion.model_validate(assertion)])
    assert step is not None and step.wait is not None
    assert describe_step(step) == "wait for #a.b"


def test_settle_step_has_no_wait_for_an_absence() -> None:
    assert settle_step([Assertion.model_validate({"exists": _ID | {"negate": True}})]) is None
