"""The `render-wait` finding of the determinism audit (BE-0547 unit 7)."""

from __future__ import annotations

from bajutsu.analysis import audit
from bajutsu.common.scenario import RenderSettle, Scenario


def _scenario(*waits: dict[str, object]) -> Scenario:
    return Scenario.model_validate(
        {"name": "s", "steps": [{"wait": w} for w in waits] or [{"wait": _RENDER}]}
    )


_RENDER: dict[str, object] = {"until": "renderSettled", "timeout": 5}


def test_each_render_wait_is_named_with_the_targets_thresholds() -> None:
    params = RenderSettle(quietArea=0.02, onsetTimeout=2)
    report = audit.audit_scenario(_scenario(_RENDER, _RENDER), params)

    findings = [f for f in report.findings if f.kind == "render-wait"]
    assert len(findings) == 2
    assert "quietArea 0.02" in findings[0].detail
    assert "onset cap of 2s" in findings[0].detail
    assert "schema defaults" not in findings[0].detail


def test_without_a_target_the_finding_says_it_read_the_defaults() -> None:
    report = audit.audit_scenario(_scenario(_RENDER))

    (finding,) = [f for f in report.findings if f.kind == "render-wait"]
    assert "schema defaults: no target given" in finding.detail
    assert report.grade == "Stable"


def test_the_onset_caps_count_toward_the_fixed_pause_total() -> None:
    # Six waits at a 2 s cap exceed the 10 s of fixed pause a Stable scenario tolerates.
    report = audit.audit_scenario(_scenario(*[_RENDER] * 6), RenderSettle(onsetTimeout=2))

    assert report.grade == "Moderate"


def test_a_render_wait_inside_a_block_is_still_listed() -> None:
    scenario = Scenario.model_validate(
        {
            "name": "s",
            "steps": [
                {"if": {"condition": {"exists": {"id": "x"}}, "then": [{"wait": _RENDER}]}}
            ],
        }
    )

    assert any(f.kind == "render-wait" for f in audit.audit_scenario(scenario).findings)
