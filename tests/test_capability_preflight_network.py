"""`network_read_locations` finds every construct that judges the observed network."""

from __future__ import annotations

import pytest

from bajutsu.common.capability.capability_preflight import _NETWORK_KINDS, network_read_locations
from bajutsu.common.scenario import Assertion, Scenario

_REQUEST = {"request": {"path": "/a", "count": 0}}
_TAP = {"tap": {"id": "a"}}


@pytest.mark.parametrize(
    "fields",
    [
        {"expect": [_REQUEST]},
        {"expect": [{"event": {"path": "/a"}}]},
        {"expect": [{"requestSequence": [{"path": "/a"}]}]},
        {"expect": [{"responseSchema": {"request": {"path": "/a"}, "schema": "a.json"}}]},
        {"steps": [{"wait": {"until": {"request": {"path": "/a"}}, "timeout": 1}}]},
        {"steps": [{"assert": [_REQUEST]}]},
        {"steps": [{"if": {"condition": _REQUEST, "then": [_TAP]}}]},
        {
            "steps": [
                {"if": {"condition": {"exists": {"id": "a"}}, "then": [{"assert": [_REQUEST]}]}}
            ]
        },
        {"steps": [{"while": {"condition": _REQUEST, "steps": [_TAP], "maxIterations": 1}}]},
        {"setup": [{"assert": [_REQUEST]}]},
        {"cleanup": [{"on": "always", "steps": [{"assert": [_REQUEST]}]}]},
        {"interrupts": [{"condition": _REQUEST, "steps": [_TAP]}]},
        {"interrupts": [{"condition": {"exists": {"id": "a"}}, "steps": [{"assert": [_REQUEST]}]}]},
    ],
)
def test_a_network_read_is_found(fields: dict[str, object]) -> None:
    scenario = Scenario.model_validate({"name": "s", "steps": [], **fields})
    assert len(network_read_locations(scenario)) == 1


def test_a_scenario_reading_only_the_screen_and_mocking_the_network_is_not_reported() -> None:
    # A mock is not a check: nothing reads it back, so it is no reason to refuse the run. With
    # collection off `run` drops it entirely (`_apply_mocks`).
    scenario = Scenario.model_validate(
        {
            "name": "s",
            "mocks": [{"match": {"path": "/a"}, "respond": {"status": 200}}],
            "steps": [_TAP],
            "expect": [{"exists": {"id": "a"}}],
            "interrupts": [{"tipKit": "dismiss"}],
        }
    )
    assert network_read_locations(scenario) == []


def test_every_assertion_kind_is_classified() -> None:
    # A new `Assertion` kind must be sorted into network or screen, never left unjudged.
    elsewhere = {
        "exists",
        "value",
        "label",
        "count",
        "enabled",
        "disabled",
        "selected",
        "visual",
        "clipboard",
        "var",
        "stream_events",
        "attribute",
        "golden",
    }
    kinds = set(Assertion.model_fields) - {"from_", "target"}
    assert {field for field, _ in _NETWORK_KINDS} | elsewhere == kinds
