"""Expansion and serialization re-validate a model's own dump; the dump must carry what was written."""

from __future__ import annotations

from bajutsu.common.orchestrator import _interp_asserts, _interp_step
from bajutsu.common.scenario import (
    Scenario,
    Step,
    dump_scenarios,
    expand_components,
    expand_data,
    load_component,
    load_scenarios,
    redact_totp_secrets,
)

_DROPS_CONTEXT = """
- name: logged out
  preconditions: { subject: { context: null } }
  {data}
  steps:
    - tap: { id: "home.title" }
"""


def _no_csv(_ref: str) -> list[dict[str, str]]:
    raise AssertionError("CSV resolver should not be called for inline data")


def _drops_context(scenario: Scenario) -> bool:
    return scenario.preconditions.subject.drops_context()


def _rows(text: str) -> list[Scenario]:
    return expand_data(load_scenarios(text), _no_csv)


def test_data_rows_keep_an_explicit_null_context() -> None:
    rows = _rows(_DROPS_CONTEXT.replace("{data}", "data: [{ q: a }, { q: b }]"))
    assert len(rows) == 2
    assert all(_drops_context(row) for row in rows)


def test_data_rows_leave_an_unwritten_context_unset() -> None:
    rows = _rows("- name: s\n  data: [{ q: a }]\n  steps:\n    - tap: { id: x }\n")
    assert "context" not in rows[0].preconditions.subject.model_fields_set


def test_stored_scenario_keeps_an_explicit_null_context() -> None:
    (scenario,) = load_scenarios(_DROPS_CONTEXT.replace("{data}", ""))
    assert _drops_context(redact_totp_secrets(scenario))
    (reloaded,) = load_scenarios(dump_scenarios([scenario]))
    assert _drops_context(reloaded)


def test_stored_scenario_writes_no_context_the_author_left_unset() -> None:
    (scenario,) = load_scenarios("- name: s\n  steps:\n    - tap: { id: x }\n")
    assert "preconditions" not in dump_scenarios([scenario])


def test_data_rows_accept_an_exact_visual_assertion() -> None:
    rows = _rows(
        """
- name: s
  data: [{ q: a }]
  steps:
    - tap: { id: "${row.q}" }
  expect:
    - visual: { baseline: b.png, compare: exact }
"""
    )
    visual = rows[0].expect[0].visual
    assert visual is not None and visual.compare == "exact"
    # The engine check at run time reads `model_fields_set`, so a round-trip that sets the
    # pixelmatch fields fails the assertion under a target's `visualCompare: exact`.
    assert not {"color_tolerance", "antialiasing"} & visual.model_fields_set


def test_component_accepts_an_exact_visual_assertion() -> None:
    component = load_component(
        "steps:\n  - assert:\n      - visual: { baseline: b.png, compare: exact }\n"
    )
    scenarios = load_scenarios("- name: s\n  steps:\n    - use: { component: c.yaml }\n")
    expand_components(scenarios, {"c.yaml": component}.__getitem__)
    asserted = scenarios[0].steps[0].assert_
    assert asserted is not None and asserted[0].visual is not None
    assert asserted[0].visual.compare == "exact"


def test_runtime_substitution_accepts_an_exact_visual_assertion() -> None:
    written = {"visual": {"baseline": "${vars.b}.png", "compare": "exact"}}
    step = _interp_step(Step.model_validate({"assert": [written]}), {"vars.b": "home"})
    assert step.assert_ is not None and step.assert_[0].visual is not None
    assert step.assert_[0].visual.baseline == "home.png"
    scenario = Scenario.model_validate(
        {"name": "s", "steps": [{"tap": {"id": "x"}}], "expect": [written]}
    )
    (substituted,) = _interp_asserts(scenario.expect, {"vars.b": "home"})
    assert substituted.visual is not None and substituted.visual.baseline == "home.png"
