"""The report names each scenario and each executed step, so a share URL can point at one (BE-0544)."""

from __future__ import annotations

import re
from dataclasses import replace

from _report import _el

from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.evidence import Artifact
from bajutsu.common.orchestrator import RunResult, run_scenario
from bajutsu.common.report import html_report
from bajutsu.common.report.html import scenario_render_inputs
from bajutsu.common.scenario import Scenario


def _run(steps: dict[str, object], sid: str = "00-share") -> tuple[RunResult, Scenario]:
    scenario = Scenario.model_validate({"name": "share", **steps})
    result = run_scenario(FakeDriver([_el("a", "A", ["button"])]), scenario)
    return replace(result, sid=sid), scenario


def _html(result: RunResult, scenario: Scenario) -> str:
    definitions, sources = scenario_render_inputs([scenario])
    return html_report("r", [result], definitions=definitions, sources=sources)


def _step_anchors(html: str) -> list[str]:
    return re.findall(r"<tr class=[^>]* data-step='([^']+)'", html)


def _scenario_anchors(html: str) -> list[str]:
    return re.findall(r'<details class="scn"[^>]* data-scenario="([^"]+)"', html)


def test_each_executed_step_is_named_by_its_table_and_recorded_index() -> None:
    result, scenario = _run(
        {
            "setup": [{"tap": {"id": "a"}}],
            "steps": [{"tap": {"id": "a"}}, {"tap": {"id": "a"}}],
            "cleanup": [{"on": "always", "steps": [{"tap": {"id": "a"}}]}],
        }
    )
    assert _step_anchors(_html(result, scenario)) == ["setup-0", "main-0", "main-1", "cleanup-0"]


def test_a_step_that_did_not_run_gets_no_anchor() -> None:
    result, scenario = _run({"steps": [{"tap": {"id": "missing"}}, {"tap": {"id": "a"}}]})
    assert _step_anchors(_html(result, scenario)) == ["main-0"]


def test_scenario_anchor_is_the_sid() -> None:
    result, scenario = _run({"steps": [{"tap": {"id": "a"}}]})
    assert _scenario_anchors(_html(result, scenario)) == ["00-share"]


def test_scenario_anchor_carries_the_directory_a_matrix_pass_wrote_under() -> None:
    result, scenario = _run({"steps": [{"tap": {"id": "a"}}]})
    for prefix in ("webkit", "run-02"):
        nested = replace(result, artifacts=[Artifact(f"{prefix}/00-share/rec.mp4", "video", "t")])
        assert _scenario_anchors(_html(nested, scenario)) == [f"{prefix}/00-share"]


def test_engine_names_the_directory_when_no_artifact_does() -> None:
    result, scenario = _run({"steps": [{"tap": {"id": "a"}}]})
    bare = replace(
        result,
        engine="firefox",
        artifacts=[],
        steps=[replace(s, artifacts=[]) for s in result.steps],
    )
    assert _scenario_anchors(_html(bare, scenario)) == ["firefox/00-share"]


def test_no_scenario_anchor_where_the_directory_is_unknown() -> None:
    result, scenario = _run({"steps": [{"tap": {"id": "a"}}]})
    bare = replace(result, artifacts=[], steps=[replace(s, artifacts=[]) for s in result.steps])
    # Runs formed by `runsOn` conditions share a sid, and an unwritten evidence dir has none.
    for ambiguous in (replace(bare, coordinates="iPhone / iOS 17"), replace(bare, sid="")):
        assert _scenario_anchors(_html(ambiguous, scenario)) == []
