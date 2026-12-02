"""The `render-wait` finding of the determinism audit (BE-0547 unit 7)."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from bajutsu.analysis import audit
from bajutsu.cli import app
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
    assert "schema defaults: no target resolved" in finding.detail
    assert report.grade == "Stable"


def test_the_onset_caps_count_toward_the_fixed_pause_total() -> None:
    # Six waits at a 2 s cap exceed the 10 s of fixed pause a Stable scenario tolerates.
    report = audit.audit_scenario(_scenario(*[_RENDER] * 6), RenderSettle(onsetTimeout=2))

    assert report.grade == "Moderate"


def test_a_render_wait_inside_a_block_is_still_listed() -> None:
    scenario = Scenario.model_validate(
        {
            "name": "s",
            "steps": [{"if": {"condition": {"exists": {"id": "x"}}, "then": [{"wait": _RENDER}]}}],
        }
    )

    assert any(f.kind == "render-wait" for f in audit.audit_scenario(scenario).findings)


def test_the_static_audit_survives_a_target_it_cannot_resolve(tmp_path: Path) -> None:
    scenario = tmp_path / "s.yaml"
    scenario.write_text("- name: s\n  steps:\n    - wait: {until: renderSettled, timeout: 5}\n")

    result = CliRunner().invoke(
        app,
        [
            "audit",
            str(scenario),
            "--target",
            "nope",
            "--config",
            str(tmp_path / "missing.yaml"),
            "--json",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "schema defaults" in json.loads(result.stdout)[0]["findings"][0]["detail"]
