"""Values that can only fail mid-run are refused at load, and again after `${...}` substitution."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pytest

from bajutsu.common.config.schema.hooks import Hooks
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.orchestrator import _interp_asserts, _interp_step, run_scenario
from bajutsu.common.orchestrator.substitution import SubstitutedValueError
from bajutsu.common.scenario import (
    Assertion,
    Interrupt,
    Scenario,
    Step,
    load_expanded_scenarios,
)
from bajutsu.common.scenario.models._base import _Model, check_expanded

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


@pytest.mark.parametrize("pattern", ["(${env.user}", "(${var.x}"])
def test_a_token_no_layer_substitutes_does_not_defer_the_check(pattern: str) -> None:
    with pytest.raises(ValueError, match="regex"):
        Assertion.model_validate(_text(matches=pattern))


@pytest.mark.parametrize("namespace", ["params", "row", "vars", "secrets", "hooks"])
def test_a_substituted_namespace_defers_the_check(namespace: str) -> None:
    Assertion.model_validate(_text(matches=f"(${{{namespace}.x}}"))


def test_a_visual_threshold_that_passes_every_screen_fails_at_load() -> None:
    with pytest.raises(ValueError, match="less than 100"):
        Assertion.model_validate({"visual": {"baseline": "b.png", "threshold": 100}})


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
    assert "at: " in (result.failure or "")
    assert not (result.failure or "").endswith("at: ")


@pytest.mark.parametrize(
    "step",
    [
        {"forEach": {"sel": {"labelMatches": "${vars.x}"}, "as": "i", "steps": []}},
        {"web": {"within": {"labelMatches": "${vars.x}"}, "steps": [{"tap": _SEL}]}},
    ],
    ids=["forEach", "web-within"],
)
def test_an_invalid_substituted_selector_names_its_field_and_no_value(step: dict[str, Any]) -> None:
    # A selector validated as the root model, whose after-validator error carries no location.
    driver = FakeDriver([])

    result = run_scenario(
        driver,
        Scenario.model_validate({"name": "s", "steps": [step]}),
        bindings={"vars.x": "(hunter2"},
        webview_bridge=cast(Any, object()),  # never reached: `within` fails first
    )

    assert not result.ok
    assert "substitution at: labelMatches" in (result.failure or "")
    assert "substitution at: labelMatches" in result.steps[0].reason
    assert "hunter2" not in (result.failure or "") + result.steps[0].reason
    assert driver.actions == []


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


# A `${params.*}` / `${row.*}` token that nothing expands is literal text by the time it runs.
_STRAY = "(${params.x}"


@pytest.mark.parametrize(
    "body",
    [
        f"steps: [{{ tap: {{ labelMatches: '{_STRAY}' }} }}]",
        f"steps: []\n  expect: [{{ exists: {{ labelMatches: '{_STRAY}' }} }}]",
        "steps: [{ tap: { id: a } }]\n  interrupts:\n"
        f"    - {{ condition: {{ exists: {{ labelMatches: '{_STRAY}' }} }}, steps: [] }}",
    ],
    ids=["step", "expect", "interrupt"],
)
def test_an_unexpanded_token_does_not_defer_the_check_past_load(tmp_path: Path, body: str) -> None:
    path = tmp_path / "s.yaml"
    path.write_text(f"- name: s\n  {body}\n", encoding="utf-8")

    with pytest.raises(ValueError, match="not a valid regex"):
        load_expanded_scenarios(path)


@pytest.mark.parametrize("pattern", ["${params.x}", "a${row.x}"])
def test_an_unexpanded_token_that_compiles_still_loads(tmp_path: Path, pattern: str) -> None:
    path = tmp_path / "s.yaml"
    data = "data: [{x: '1'}]\n  " if "row." in pattern else ""
    path.write_text(
        f"- name: s\n  {data}steps: [{{ tap: {{ labelMatches: '{pattern}' }} }}]\n",
        encoding="utf-8",
    )

    assert load_expanded_scenarios(path)


@pytest.mark.parametrize(
    "hooks",
    [
        {"interrupts": [{"condition": {"exists": {"labelMatches": _STRAY}}, "steps": []}]},
        {"setup": [{"tap": {"labelMatches": "(${row.x}"}}]},
        {"cleanup": [{"on": "always", "steps": [{"tap": {"labelMatches": _STRAY}}]}]},
    ],
    ids=["interrupts", "setup", "cleanup"],
)
def test_a_config_hook_with_an_unexpanded_token_is_checked_at_load(hooks: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="not a valid regex"):
        Hooks.model_validate(hooks)


def test_a_hooks_component_with_an_unexpanded_token_is_checked_at_load(tmp_path: Path) -> None:
    (tmp_path / "h.hook.yaml").write_text(
        "setup:\n  - tap: { labelMatches: '(${row.x}' }\n", encoding="utf-8"
    )
    path = tmp_path / "s.yaml"
    path.write_text(
        "- name: s\n  hooks: { use: [{ hook: ./h.hook.yaml }] }\n  steps: [{ tap: { id: a } }]\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="not a valid regex"):
        load_expanded_scenarios(path, config_dir=tmp_path)


def test_substitution_treats_an_unexpanded_token_as_literal() -> None:
    step = Step.model_validate({"tap": {"labelMatches": "(${params.x}${vars.y}"}})

    with pytest.raises(SubstitutedValueError, match=r"labelMatches|tap"):
        _interp_step(step, {"vars.y": "z"})


def test_check_expanded_raises_only_for_a_regex() -> None:
    class Sample(_Model):
        label: str
        count: int

    # Already accepted models are not re-judged: a non-regex fault passes through.
    check_expanded([Sample.model_construct(label="${params.x}", count="many")])
