"""`targets.<name>.cycleSettle` and the `cycle-settle` audit finding (BE-0562 units 4 and 7)."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from bajutsu.analysis import audit
from bajutsu.common.config import load_config, resolve
from bajutsu.common.scenario import CycleSettle, Scenario


def _config(block: str) -> str:
    return (
        f"targets:\n  app:\n    platform: ios\n    subject: {{id: com.example.app}}\n{block}"
    )


def test_a_target_overrides_the_defaults() -> None:
    config = load_config(
        _config("    cycleSettle:\n      window: 3\n      minRecurrences: 4\n      maxStates: 8\n")
    )

    params = resolve(config, "app").cycle_settle

    assert (params.enabled, params.window, params.min_recurrences, params.max_states) == (
        True,
        3,
        4,
        8,
    )


def test_a_target_without_the_block_gets_the_defaults() -> None:
    assert resolve(load_config(_config("")), "app").cycle_settle == CycleSettle()


@pytest.mark.parametrize(
    "values", [{"window": 10.1}, {"window": 0}, {"minRecurrences": 0}, {"maxStates": 1}, {"x": 1}]
)
def test_out_of_bounds_values_are_rejected(values: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        CycleSettle.model_validate(values)


def _scenario(*untils: str) -> Scenario:
    return Scenario.model_validate(
        {"name": "s", "steps": [{"wait": {"until": u, "timeout": 5}} for u in untils]}
    )


def test_each_settling_wait_is_named_with_the_effective_values() -> None:
    report = audit.audit_scenario(
        _scenario("settled", "renderSettled", "screenChanged"),
        cycle_settle=CycleSettle(window=4),
    )

    first, second = [f.detail for f in report.findings if f.kind == "cycle-settle"]
    assert "'settled', which accepts a repeating screen: window 4s" in first
    assert "'renderSettled'" in second
    assert "schema defaults" not in first


def test_the_finding_says_when_it_read_the_defaults_and_when_disabled() -> None:
    (default,) = [
        f for f in audit.audit_scenario(_scenario("settled")).findings if f.kind == "cycle-settle"
    ]
    (off,) = [
        f
        for f in audit.audit_scenario(
            _scenario("settled"), cycle_settle=CycleSettle(enabled=False)
        ).findings
        if f.kind == "cycle-settle"
    ]

    assert "schema defaults: no target resolved" in default.detail
    assert "cycleSettle disabled" in off.detail
