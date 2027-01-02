"""A `${vars.*}` / `${secrets.*}` / `${hooks.*}` token the run has no value for fails its step."""

from __future__ import annotations

from typing import Any, cast

import pytest
from _fakes.elements import el
from _orch import FakeClock, _scenario

from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.orchestrator import run_scenario

_GONE = {"exists": {"id": "row.${vars.typo}", "negate": True}}


def _run(spec: dict[str, Any], bindings: dict[str, str] | None = None) -> Any:
    driver = FakeDriver([el("field", "Field"), el("row.1", "Row")])
    result = run_scenario(
        driver, _scenario({"name": "s", **spec}), clock=FakeClock(), bindings=bindings
    )
    return result, driver


@pytest.mark.parametrize("bindings", [None, {"vars.other": "1", "secrets.pw": "hunter2"}])
@pytest.mark.parametrize(
    "spec",
    [
        {"steps": [{"assert": [_GONE]}]},
        {"steps": [{"wait": {"until": {"gone": {"id": "row.${vars.typo}"}}, "timeout": 1}}]},
        {"steps": [{"tap": {"id": "field"}}], "expect": [_GONE]},
        {"steps": [{"if": {"condition": _GONE, "then": [{"tap": {"id": "field"}}]}}]},
        {
            "steps": [
                {
                    "forEach": {
                        "sel": {"idMatches": "${vars.typo}*"},
                        "as": "row",
                        "steps": [{"tap": {"id": "${vars.row}"}}],
                    }
                }
            ]
        },
    ],
    ids=["assert", "wait-gone", "expect", "if", "forEach"],
)
def test_an_unbound_token_fails_and_names_the_variable(
    spec: dict[str, Any], bindings: dict[str, str] | None
) -> None:
    result, _ = _run(spec, bindings)
    assert not result.ok
    assert "no value is bound for ${vars.typo}" in (result.failure or "")
    assert "hunter2" not in (result.failure or "")


@pytest.mark.parametrize("token", ["secrets.TYPO", "hooks.seed.typo"])
def test_the_action_does_not_run_with_a_literal_token(token: str) -> None:
    result, driver = _run({"steps": [{"type": {"into": {"id": "field"}, "text": f"${{{token}}}"}}]})
    assert not result.ok
    assert f"${{{token}}}" in (result.failure or "")
    assert driver.actions == []


def test_a_token_outside_the_runtime_namespaces_stays_literal() -> None:
    result, _ = _run({"steps": [{"type": {"into": {"id": "field"}, "text": "${HOME}"}}]})
    assert result.ok, result.failure


def test_a_substituted_value_holding_token_text_is_not_rescanned() -> None:
    result, _ = _run(
        {"steps": [{"type": {"into": {"id": "field"}, "text": "${vars.a}"}}]},
        {"vars.a": "${vars.notAToken}"},
    )
    assert result.ok, result.failure


def test_a_nested_step_reads_a_variable_bound_by_its_loop() -> None:
    result, _ = _run(
        {
            "steps": [
                {
                    "forEach": {
                        "sel": {"idMatches": "row.*"},
                        "as": "row",
                        "steps": [{"tap": {"id": "${vars.row}"}}],
                    }
                }
            ]
        }
    )
    assert result.ok, result.failure


def test_an_interrupt_waiting_on_a_later_variable_stays_inert() -> None:
    result, driver = _run(
        {
            "steps": [{"tap": {"id": "field"}}],
            "interrupts": [{"condition": _GONE, "steps": [{"tap": {"id": "row.1"}}]}],
        }
    )
    assert result.ok, result.failure
    assert ("tap", {"id": "row.1"}) not in driver.actions


class _Bridge:
    """A WebView source that is never reached: the block fails before entering it."""


@pytest.mark.parametrize(
    ("kind", "step"),
    [
        ("web", {"web": {"within": {"id": "${vars.typo}"}, "steps": [{"tap": {"id": "field"}}]}}),
        ("app", {"app": {"bundleId": "${vars.typo}", "steps": [{"tap": {"id": "field"}}]}}),
    ],
)
def test_a_block_with_an_unbound_token_of_its_own_is_not_entered(
    kind: str, step: dict[str, Any]
) -> None:
    driver = FakeDriver([el("field", "Field")])
    result = run_scenario(
        driver,
        _scenario({"name": "s", "steps": [step]}),
        clock=FakeClock(),
        webview_bridge=cast(Any, _Bridge()),
    )
    assert f"{kind}: no value is bound for ${{vars.typo}}" in (result.failure or "")
    assert driver.actions == []


@pytest.mark.parametrize(
    ("extract", "warned"),
    [({}, True), ({"typo": {"sel": {"id": "row.1"}, "prop": "label"}}, False)],
    ids=["never-bound", "bound-later"],
)
def test_an_interrupt_variable_never_bound_is_named_once(
    caplog: pytest.LogCaptureFixture, extract: dict[str, Any], warned: bool
) -> None:
    step: dict[str, Any] = {"tap": {"id": "field"}}
    if extract:
        step["extract"] = extract
    result, _ = _run(
        {
            "steps": [step, {"tap": {"id": "field"}}],
            "interrupts": [{"condition": _GONE, "steps": [{"tap": {"id": "row.1"}}]}],
        },
        {"secrets.pw": "hunter2"},
    )
    assert result.ok, result.failure
    messages = [r.getMessage() for r in caplog.records if "interrupts condition" in r.getMessage()]
    assert len(messages) == (1 if warned else 0)
    assert all("${vars.typo}" in m and "hunter2" not in m for m in messages)
