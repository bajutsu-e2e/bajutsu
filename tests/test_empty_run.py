"""A run that would verify nothing does not succeed."""

from __future__ import annotations

from pathlib import Path

import pytest
from run_cli import invoke
from typer.testing import CliRunner

from bajutsu.cli import app
from bajutsu.common.report.manifest import run_ok
from bajutsu.common.scenario import load_scenarios, load_stored_scenario_file
from bajutsu.common.scenario.load_expanded import load_expanded_scenarios


@pytest.mark.parametrize("flags", [[], ["--tag", "smoke"]], ids=["no-filter", "tag"])
def test_zero_selected_scenarios_exits_2(tmp_path: Path, flags: list[str]) -> None:
    scn = tmp_path / "none.yaml"
    scn.write_text("scenarios: []\n", encoding="utf-8")
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        "targets:\n  demo:\n    platform: ios\n    subject: {id: com.example.demo}\n",
        encoding="utf-8",
    )
    result = invoke(
        CliRunner(),
        app,
        [
            *("run", "--target", "demo", "--scenario", str(scn), "--backend", "fake"),
            *("--config", str(cfg), "--runs-dir", str(tmp_path / "runs"), *flags),
        ],
    )
    assert result.exit_code == 2, result.output
    assert not list((tmp_path / "runs").glob("*/manifest.json"))


def test_a_run_with_no_results_is_not_ok() -> None:
    assert run_ok([]) is False


@pytest.mark.parametrize(
    "body",
    [
        "steps: []",
        "steps: []\n  expect: []",
        "setup: [{sleep: {seconds: 1, reason: r}}]\n  steps: []",
    ],
)
def test_a_scenario_with_no_steps_and_no_expect_is_rejected_at_load(body: str) -> None:
    with pytest.raises(ValueError, match="'empty' has no steps and no expect"):
        load_scenarios(f"- name: empty\n  {body}\n")


@pytest.mark.parametrize(
    "body", ["steps: []\n  expect: [{exists: {id: a}}]", "steps: [{tap: {id: a}}]"]
)
def test_a_scenario_with_either_steps_or_expect_loads(body: str) -> None:
    assert load_scenarios(f"- name: s\n  {body}\n")


def test_a_component_that_expands_to_nothing_leaves_no_scenario_to_run(tmp_path: Path) -> None:
    scn = tmp_path / "s.yaml"
    scn.write_text(
        "components:\n  nothing:\n    steps: []\n"
        "scenarios:\n  - name: hollow\n    steps: [{use: {component: nothing}}]\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="'hollow' has no steps and no expect"):
        load_expanded_scenarios(scn, root=tmp_path, config_dir=tmp_path)


def test_the_stored_run_reader_accepts_an_empty_scenario() -> None:
    # A run directory records what already ran, so re-reading it judges nothing.
    assert load_stored_scenario_file("- name: s\n  steps: []\n").scenarios[0].steps == []


def test_run_reports_an_empty_scenario_as_a_load_error(tmp_path: Path) -> None:
    # With --target given, the self-declaring pre-read is skipped, so the ordinary load reports it.
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        "targets:\n  demo:\n    platform: ios\n    subject: {id: com.example.demo}\n",
        encoding="utf-8",
    )
    scenario = tmp_path / "s.yaml"
    scenario.write_text("- name: s\n  steps: []\n", encoding="utf-8")
    args = ["run", "--target", "demo", "--scenario", str(scenario), "--backend", "fake"]
    result = invoke(
        CliRunner(), app, [*args, "--config", str(cfg), "--runs-dir", str(tmp_path / "runs")]
    )
    assert result.exit_code == 2, result.output
    assert "has no steps and no expect" in result.output
