"""Tests for the bounded `while` step (BE-0566)."""

from __future__ import annotations

import pytest
from _fakes.elements import el
from _orch import FakeClock, _scenario, _tap_ids
from pydantic import ValidationError

from bajutsu.codegen.common import CodegenError
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.orchestrator import run_scenario
from bajutsu.common.orchestrator.types import RunResult, StepOutcome
from bajutsu.common.report.load import results_from_manifest
from bajutsu.common.report.manifest import manifest_dict

_COND = {"exists": {"id": "dialog.close"}}


def _while(max_iterations: int | None = 5, steps: object = None) -> dict[str, object]:
    body: dict[str, object] = {"condition": _COND}
    if max_iterations is not None:
        body["maxIterations"] = max_iterations
    body["steps"] = [{"tap": {"id": "dialog.close"}}] if steps is None else steps
    return {"name": "w", "steps": [{"while": body}]}


def _loop(result: RunResult) -> StepOutcome:
    """The `while` step's own outcome; its body steps are recorded as outcomes of their own."""
    return next(o for o in result.steps if o.action == "while_")


def _stack(depth: int) -> FakeDriver:
    """A driver whose `dialog.close` button disappears after *depth* taps."""
    taps = 0

    def react(driver: FakeDriver, kind: str, _arg: object) -> None:
        nonlocal taps
        if kind != "tap":
            return
        taps += 1
        if taps >= depth:
            driver.screen = []

    return FakeDriver([el("dialog.close", "Close", ["button"])] if depth else [], react=react)


def test_while_runs_zero_times_when_the_condition_is_false() -> None:
    driver = FakeDriver([])
    result = run_scenario(driver, _scenario(_while()), clock=FakeClock())
    assert result.ok, result.failure
    assert _tap_ids(driver) == []
    step = _loop(result)
    assert step.while_runs == 0
    assert step.while_checks == [False]


def test_while_exits_when_the_condition_turns_false() -> None:
    driver = _stack(3)
    result = run_scenario(driver, _scenario(_while()), clock=FakeClock())
    assert result.ok, result.failure
    assert _tap_ids(driver) == ["dialog.close"] * 3
    assert _loop(result).while_runs == 3
    assert _loop(result).while_checks == [True, True, True, False]


def test_while_passes_when_the_last_allowed_run_clears_the_condition() -> None:
    driver = _stack(2)
    result = run_scenario(driver, _scenario(_while(max_iterations=2)), clock=FakeClock())
    assert result.ok, result.failure
    assert _loop(result).while_runs == 2


def test_while_fails_when_the_bound_runs_out_with_the_condition_true() -> None:
    driver = _stack(10)
    result = run_scenario(driver, _scenario(_while(max_iterations=2)), clock=FakeClock())
    assert not result.ok
    step = _loop(result)
    assert step.while_runs == 2
    assert "maxIterations: 2" in step.reason
    assert "dialog.close" in step.reason
    assert "after 2 runs" in step.reason
    assert _tap_ids(driver) == ["dialog.close"] * 2


def test_while_fails_when_a_body_step_fails() -> None:
    driver = FakeDriver([el("dialog.close", "Close", ["button"])])
    scenario = _scenario(_while(steps=[{"tap": {"id": "missing"}}]))
    result = run_scenario(driver, scenario, clock=FakeClock())
    assert not result.ok
    assert _loop(result).while_runs == 1


def test_while_condition_with_an_ambiguous_selector_ends_the_loop_like_if() -> None:
    driver = FakeDriver(
        [
            el("flag", "F", value="on"),
            el("flag", "F2", value="on"),
        ]
    )
    scenario = _scenario(
        {
            "name": "amb",
            "steps": [
                {
                    "while": {
                        "condition": {"value": {"sel": {"id": "flag"}, "equals": "on"}},
                        "maxIterations": 3,
                        "steps": [{"tap": {"id": "flag"}}],
                    }
                }
            ],
        }
    )
    result = run_scenario(driver, scenario, clock=FakeClock())
    assert result.ok, result.failure
    assert _loop(result).while_runs == 0


def test_while_evidence_round_trips_through_the_manifest() -> None:
    result = run_scenario(_stack(2), _scenario(_while()), clock=FakeClock())
    loaded = results_from_manifest(manifest_dict("r1", [result]))[0]
    assert _loop(loaded).while_runs == 2
    assert _loop(loaded).while_checks == [True, True, False]


@pytest.mark.parametrize("bound", [None, 0, 101, -1])
def test_while_rejects_a_missing_or_out_of_range_bound(bound: int | None) -> None:
    with pytest.raises(ValidationError, match=r"maxIterations|max_iterations"):
        _scenario(_while(max_iterations=bound))


def test_while_rejects_an_empty_body() -> None:
    with pytest.raises(ValidationError):
        _scenario(_while(steps=[]))


def test_while_rejects_capture_and_extract() -> None:
    data = _while()
    data["steps"][0]["capture"] = ["screenshot"]  # type: ignore[index]
    with pytest.raises(ValidationError, match="capture is not supported on while_"):
        _scenario(data)


def test_while_body_is_walked_for_group_nesting() -> None:
    data = _while(steps=[{"group": {"name": "g", "steps": [{"tap": {"id": "a"}}]}}])
    with pytest.raises(ValidationError, match="must not nest inside while"):
        _scenario(data)


def test_codegen_refuses_a_while_step() -> None:
    from bajutsu.codegen.common._functions import _reject_runtime_only

    step = _scenario(_while()).steps[0]
    with pytest.raises(CodegenError, match="`while`"):
        _reject_runtime_only(step)
