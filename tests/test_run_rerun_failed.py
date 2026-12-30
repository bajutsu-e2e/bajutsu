"""`bajutsu run --rerun-failed` reruns what an earlier run left without a pass (BE-0531).

The fake backend stands in for the device. The earlier run is written by hand, so each test names
exactly the verdicts it reruns, and the rerun's own scenarios (which run no steps) all pass.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from run_cli import invoke
from typer.testing import CliRunner, Result

from bajutsu.cli import app
from bajutsu.common.platform_lifecycle import ReadinessResult

SCENARIOS = """\
scenarios:
  - name: a
    steps: []
    expect:
      - exists:
          id: none
          negate: true
  - name: b
    steps: []
    expect:
      - exists:
          id: none
          negate: true
  - name: rows
    data: [{n: x}, {n: y}]
    steps: []
    expect:
      - exists:
          id: none
          negate: true
"""


@pytest.fixture(autouse=True)
def _ready_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "bajutsu.common.runner.launch.await_ready",
        lambda *_a, **_k: ReadinessResult(True, "skipped", 0.0),
    )


def _project(tmp_path: Path, scenarios: str = SCENARIOS) -> None:
    (tmp_path / "bajutsu.config.yaml").write_text(
        "targets:\n  site:\n    platform: web\n    subject: {url: 'http://127.0.0.1:9/'}\n",
        encoding="utf-8",
    )
    (tmp_path / "s.yaml").write_text(scenarios, encoding="utf-8")


def _earlier(
    tmp_path: Path,
    scenarios: list[dict[str, Any]],
    *,
    run_id: str = "20260101-000000",
    snapshot: str | None = None,
    **extra: Any,
) -> Path:
    run_dir = tmp_path / "runs" / run_id
    run_dir.mkdir(parents=True)
    manifest = {"schemaVersion": 28, "runId": run_id, "target": "site", **extra}
    manifest["scenarios"] = scenarios
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    if snapshot is not None:
        (run_dir / "scenario.yaml").write_text(snapshot, encoding="utf-8")
    return run_dir


def _entry(name: str, ok: bool) -> dict[str, Any]:
    return {"scenario": name, "ok": ok}


def _rerun(tmp_path: Path, *flags: str, ref: str = "20260101-000000") -> Result:
    return invoke(
        CliRunner(),
        app,
        [
            *("run", "--rerun-failed", ref, "--scenario", str(tmp_path / "s.yaml")),
            *("--backend", "fake", "--config", str(tmp_path / "bajutsu.config.yaml")),
            *("--runs-dir", str(tmp_path / "runs"), *flags),
        ],
    )


def _new_run(tmp_path: Path) -> Path:
    (new,) = [d for d in (tmp_path / "runs").iterdir() if d.name != "20260101-000000"]
    return new


def test_a_rerun_holds_only_the_scenarios_and_rows_that_did_not_pass(tmp_path: Path) -> None:
    _project(tmp_path)
    earlier = _earlier(
        tmp_path,
        [
            _entry("a", True),
            _entry("b", False),
            _entry("rows [row 1: n=x]", True),
            _entry("rows [row 2: n=y]", False),
        ],
    )
    before = (earlier / "manifest.json").read_bytes()

    result = _rerun(tmp_path)

    assert result.exit_code == 0, result.output
    manifest = json.loads((_new_run(tmp_path) / "manifest.json").read_text(encoding="utf-8"))
    assert [s["scenario"] for s in manifest["scenarios"]] == ["b", "rows [row 2: n=y]"]
    assert manifest["rerunOf"] == "20260101-000000"
    assert "notFound" not in manifest
    assert manifest["ok"] is True
    # The earlier run is only read.
    assert (earlier / "manifest.json").read_bytes() == before
    assert sorted(p.name for p in earlier.iterdir()) == ["manifest.json"]


def test_a_cell_the_suite_cannot_match_fails_the_run_in_every_report(tmp_path: Path) -> None:
    _project(tmp_path)
    _earlier(tmp_path, [_entry("a", False), _entry("gone", False)])

    result = _rerun(tmp_path)

    assert result.exit_code == 1, result.output
    assert "not found: gone" in result.output
    run = _new_run(tmp_path)
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["ok"] is False
    assert [s["scenario"] for s in manifest["scenarios"]] == ["a"]
    assert manifest["notFound"] == [{"scenario": "gone"}]
    junit = (run / "junit.xml").read_text(encoding="utf-8")
    assert 'failures="1"' in junit and 'name="gone"' in junit
    ctrf = json.loads((run / "ctrf.json").read_text(encoding="utf-8"))
    assert ctrf["results"]["summary"]["failed"] == 1
    html = (run / "report.html").read_text(encoding="utf-8")
    assert "FAIL" in html and "rerun of 20260101-000000" in html


def test_a_changed_data_row_is_not_found_rather_than_guessed(tmp_path: Path) -> None:
    _project(tmp_path)
    _earlier(tmp_path, [_entry("rows [row 2: n=z]", False)])

    result = _rerun(tmp_path)

    assert result.exit_code == 1, result.output
    manifest = json.loads((_new_run(tmp_path) / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["scenarios"] == []
    assert manifest["notFound"] == [{"scenario": "rows [row 2: n=z]"}]
    assert manifest["ok"] is False


def test_a_run_that_fully_passed_creates_no_run(tmp_path: Path) -> None:
    _project(tmp_path)
    _earlier(tmp_path, [_entry("a", True), _entry("b", True)])

    result = _rerun(tmp_path)

    assert result.exit_code == 0, result.output
    assert "nothing to rerun" in result.output
    assert [d.name for d in (tmp_path / "runs").iterdir()] == ["20260101-000000"]


def test_a_not_applicable_cell_that_stays_unplaced_fails_the_rerun(tmp_path: Path) -> None:
    _project(tmp_path)
    _earlier(
        tmp_path,
        [_entry("a", True)],
        notApplicable=[
            {"scenario": "b", "target": "site", "coordinates": "iPad", "reason": "no device"}
        ],
    )

    result = _rerun(tmp_path)

    # The suite forms no `runsOn` run for `b`, so the cell with coordinates has nothing to rerun.
    assert result.exit_code == 1, result.output
    manifest = json.loads((_new_run(tmp_path) / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["ok"] is False
    assert manifest["notFound"] == [{"scenario": "b", "coordinates": "iPad"}]


def test_a_run_without_a_manifest_is_refused_naming_the_file(tmp_path: Path) -> None:
    _project(tmp_path)
    (tmp_path / "runs" / "20260101-000000" / "00-a").mkdir(parents=True)

    result = _rerun(tmp_path)

    assert result.exit_code == 2
    assert "manifest.json" in result.output


def test_a_target_other_than_the_recorded_one_is_refused(tmp_path: Path) -> None:
    _project(tmp_path)
    _earlier(tmp_path, [_entry("a", False)])

    result = _rerun(tmp_path, "--target", "elsewhere")

    assert result.exit_code == 2
    assert "ran target 'site', not 'elsewhere'" in result.output


def test_a_manifest_recording_no_target_is_refused_for_an_ordinary_scenario(
    tmp_path: Path,
) -> None:
    _project(tmp_path)
    run_dir = _earlier(tmp_path, [_entry("a", False)])
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    del manifest["target"]
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    result = _rerun(tmp_path)

    assert result.exit_code == 2
    assert "recorded no target" in result.output


def test_a_name_two_files_declare_is_refused_naming_both(tmp_path: Path) -> None:
    _project(tmp_path)
    (tmp_path / "t.yaml").write_text(
        "- name: b\n  steps: []\n  expect:\n    - exists:\n        id: none\n        negate: true\n",
        encoding="utf-8",
    )
    _earlier(tmp_path, [_entry("b", False)])

    result = _rerun(tmp_path, "--scenario", str(tmp_path / "t.yaml"))

    assert result.exit_code == 2
    assert "s.yaml" in result.output and "t.yaml" in result.output
    assert [d.name for d in (tmp_path / "runs").iterdir()] == ["20260101-000000"]


def test_an_edited_scenario_is_named_in_a_warning_and_the_rerun_goes_ahead(
    tmp_path: Path,
) -> None:
    _project(tmp_path)
    _earlier(
        tmp_path,
        [_entry("b", False)],
        snapshot="- name: b\n  steps:\n    - tap: {id: old}\n",
    )

    result = _rerun(tmp_path)

    assert result.exit_code == 0, result.output
    assert "differs from run 20260101-000000's for: b" in result.output


def test_an_unchanged_scenario_draws_no_warning(tmp_path: Path) -> None:
    _project(tmp_path)
    _earlier(
        tmp_path,
        [_entry("b", False)],
        snapshot="- name: b\n  steps: []\n  expect:\n    - exists:\n        id: none\n        negate: true\n",
    )

    result = _rerun(tmp_path)

    assert result.exit_code == 0, result.output
    assert "differs from run" not in result.output


def test_a_browsers_flag_beside_engine_cells_is_refused(tmp_path: Path) -> None:
    _project(tmp_path)
    _earlier(tmp_path, [{"scenario": "a", "ok": False, "engine": "firefox"}])

    result = _rerun(tmp_path, "--browsers", "chromium,firefox")

    assert result.exit_code == 2
    assert "engines come from run" in result.output


TAGGED = """\
scenarios:
  - name: a
    tags: [slow]
    steps: []
    expect:
      - exists:
          id: none
          negate: true
  - name: b
    steps: []
    expect:
      - exists:
          id: none
          negate: true
"""


def test_a_tag_excluded_cell_is_skipped_not_reported_as_not_found(tmp_path: Path) -> None:
    _project(tmp_path, TAGGED)
    _earlier(tmp_path, [_entry("a", False), _entry("b", False)])

    result = _rerun(tmp_path, "--exclude", "slow")

    assert result.exit_code == 0, result.output
    manifest = json.loads((_new_run(tmp_path) / "manifest.json").read_text(encoding="utf-8"))
    assert [s["scenario"] for s in manifest["scenarios"]] == ["b"]
    assert "notFound" not in manifest


def test_a_rerun_that_selects_nothing_still_writes_its_manifest_and_fails(tmp_path: Path) -> None:
    _project(tmp_path, TAGGED)
    _earlier(tmp_path, [_entry("a", False), _entry("gone", False)])

    result = _rerun(tmp_path, "--exclude", "slow")

    assert result.exit_code == 1, result.output
    manifest = json.loads((_new_run(tmp_path) / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["rerunOf"] == "20260101-000000"
    assert manifest["ok"] is False
    assert manifest["notFound"] == [{"scenario": "gone"}]


def test_the_ci_summary_and_the_webhook_follow_the_rerun_verdict(tmp_path: Path) -> None:
    from bajutsu.common.github.actions import emit
    from bajutsu.common.orchestrator.types.run_result import RunResult
    from bajutsu.run.notify._functions import build_summary

    results = [RunResult(scenario="a", ok=True, steps=[])]
    summary = tmp_path / "summary.md"
    env = {"GITHUB_ACTIONS": "true", "GITHUB_STEP_SUMMARY": str(summary)}

    echoed: list[str] = []
    emit(
        results,
        tmp_path / "report.html",
        env=env,
        echo=echoed.append,
        ok=False,
        unconfirmed=[("gone", "not found in the current suite")],
    )

    text = summary.read_text(encoding="utf-8")
    assert "FAIL (1/2)" in text and "| ❌ | gone |" in text
    assert any(line.startswith("::error title=bajutsu: gone::") for line in echoed)
    note = build_summary(results, run_id="r", source_name="s", backend="fake", ok=False)
    assert note.ok is False
    assert build_summary(results, run_id="r", source_name="s", backend="fake").ok is True
