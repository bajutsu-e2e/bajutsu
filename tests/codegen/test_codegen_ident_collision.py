"""Distinct scenario names must yield distinct test-method identifiers (issue #2983)."""

from __future__ import annotations

import re
from collections.abc import Callable

import pytest

from bajutsu.codegen import to_xcuitest
from bajutsu.codegen.uiautomator import to_uiautomator
from bajutsu.common.scenario import Scenario, load_scenarios

_NAMES = ["ログイン", "設定", "***", "scenario 2", "login-flow", "login flow", "Login!"]
_YAML = "".join(f"- name: {name!r}\n  steps:\n    - tap: {{ id: a }}\n" for name in _NAMES)


@pytest.mark.parametrize(
    ("emit", "pattern"),
    [
        (lambda s: to_xcuitest(s, "T", {}), r"func (test_\w+)\(\)"),
        (lambda s: to_uiautomator(s, "T", "com.x", {}), r"fun (test_\w+)\(\)"),
    ],
    ids=["xcuitest", "uiautomator"],
)
def test_colliding_names_get_unique_methods(
    emit: Callable[[list[Scenario]], str], pattern: str
) -> None:
    methods = re.findall(pattern, emit(load_scenarios(_YAML)))
    assert len(methods) == len(_NAMES)
    assert len(set(methods)) == len(methods)
    assert methods[:4] == [
        "test_scenario",
        "test_scenario_2",
        "test_scenario_3",
        "test_scenario_2_2",
    ]
