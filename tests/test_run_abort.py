"""A run that stops before its own report still ends with a failing `manifest.json`.

The fake backend stands in for the device; the fault is injected where the pipeline would raise it.
`sid` is `NN-s`, since every scenario comes from `s.yaml`.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import typer
from run_cli import invoke
from typer.testing import CliRunner, Result

from bajutsu.cli import app
from bajutsu.cli._shared import close_pools
from bajutsu.common.devices.errors import DeviceError
from bajutsu.common.devices.runs import Combination
from bajutsu.common.doctor import Score
from bajutsu.common.orchestrator import RunResult
from bajutsu.common.platform_lifecycle import ReadinessResult
from bajutsu.common.report.load import load_run, rebake
from bajutsu.common.report.manifest import (
    manifest_cancelled,
    scenario_result_dict,
    scenario_unfinished,
)
from bajutsu.common.runner import pipeline
from bajutsu.common.scenario import Scenario
from bajutsu.run import abort, dispatch
from bajutsu.run.device_matrix import DeviceMatrix, PlannedRun
from bajutsu.run.dispatch import _abort_slots, _print_score

PASSING = "  steps: []\n  expect:\n    - exists:\n        id: none\n        negate: true\n"
SCENARIOS = f"- name: a\n{PASSING}- name: b\n{PASSING}"


@pytest.fixture(autouse=True)
def _ready_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "bajutsu.common.runner.launch.await_ready",
        lambda *_a, **_k: ReadinessResult(True, "skipped", 0.0),
    )


def _run(tmp_path: Path, *flags: str) -> Result:
    (tmp_path / "bajutsu.config.yaml").write_text(
        "targets:\n  site:\n    platform: web\n    subject: {url: 'http://127.0.0.1:9/'}\n",
        encoding="utf-8",
    )
    (tmp_path / "s.yaml").write_text(SCENARIOS, encoding="utf-8")
    return invoke(
        CliRunner(),
        app,
        [
            *("run", "--target", "site", "--scenario", str(tmp_path / "s.yaml")),
            *("--backend", "fake", "--config", str(tmp_path / "bajutsu.config.yaml")),
            *("--runs-dir", str(tmp_path / "runs"), *flags),
        ],
    )


def _run_dir(tmp_path: Path) -> Path:
    (run_dir,) = (tmp_path / "runs").iterdir()
    return run_dir


def _manifest(tmp_path: Path) -> dict[str, Any]:
    text = (_run_dir(tmp_path) / "manifest.json").read_text(encoding="utf-8")
    return json.loads(text)  # type: ignore[no-any-return]


def _fail_on_second_scenario(monkeypatch: pytest.MonkeyPatch, error: BaseException) -> None:
    run_one = pipeline._ScenarioRunner.run_one

    def faulty(self: Any, i: int, s: Scenario) -> RunResult:
        if i == 1:
            raise error
        return run_one(self, i, s)

    monkeypatch.setattr(pipeline._ScenarioRunner, "run_one", faulty)


def test_a_device_error_keeps_the_finished_scenario_and_fails_the_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fail_on_second_scenario(monkeypatch, DeviceError("the device is gone"))

    result = _run(tmp_path)

    assert result.exit_code == 2, result.output
    run_dir = _run_dir(tmp_path)
    assert f"FAIL  {run_dir / 'manifest.json'}" in result.output
    manifest = _manifest(tmp_path)
    assert manifest["ok"] is False
    assert manifest["aborted"] == "DeviceError: the device is gone"
    assert [(s["scenario"], s["ok"]) for s in manifest["scenarios"]] == [("a", True), ("b", False)]
    assert "did not finish" in manifest["scenarios"][1]["failure"]
    assert not manifest_cancelled(manifest)
    junit = (run_dir / "junit.xml").read_text(encoding="utf-8")
    assert 'name="run aborted"' in junit and 'failures="2"' in junit
    ctrf = json.loads((run_dir / "ctrf.json").read_text(encoding="utf-8"))
    assert ctrf["results"]["summary"]["failed"] == 2
    assert "run aborted: DeviceError" in (run_dir / "report.html").read_text(encoding="utf-8")
    start = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    assert start["scenarios"] == ["a", "b"] and start["target"] == "site"
    assert start["provenance"]["toolVersion"]


@pytest.mark.parametrize("error", [RuntimeError("boom"), KeyboardInterrupt()])
def test_any_other_abort_is_reported_and_still_raised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    _fail_on_second_scenario(monkeypatch, error)

    result = _run(tmp_path)

    assert result.exit_code != 0
    assert _manifest(tmp_path)["aborted"].startswith(type(error).__name__)


def test_an_abort_after_every_scenario_passed_is_still_a_failed_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_all = pipeline.run_all

    def faulty(*args: Any, **kwargs: Any) -> list[RunResult]:
        run_all(*args, **kwargs)
        raise DeviceError("teardown failed")

    monkeypatch.setattr(pipeline, "run_all", faulty)

    assert _run(tmp_path).exit_code == 2
    manifest = _manifest(tmp_path)
    assert all(s["ok"] for s in manifest["scenarios"])
    assert manifest["ok"] is False

    # An offline re-render keeps the verdict.
    run_dir = _run_dir(tmp_path)
    assert load_run(run_dir).aborted == "DeviceError: teardown failed"
    rebake(run_dir)
    assert 'name="run aborted"' in (run_dir / "junit.xml").read_text(encoding="utf-8")

    # A rerun has no scenario to pick, and must not exit 0 as if the run had passed.
    rerun = _run(tmp_path, "--rerun-failed", run_dir.name)
    assert rerun.exit_code == 2, rerun.output
    assert "aborted after every scenario passed" in rerun.output


def test_a_teardown_that_fails_after_the_report_turns_it_red(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    def faulty(*args: Any, **kwargs: Any) -> None:
        close_pools(*args, **kwargs)
        raise DeviceError("lease teardown failed")

    monkeypatch.setattr("bajutsu.run.dispatch.close_pools", faulty)

    result = _run(tmp_path)

    assert result.exit_code == 2, result.output
    assert "FAIL  " in result.output
    manifest = _manifest(tmp_path)
    assert manifest["ok"] is False
    assert manifest["aborted"] == "DeviceError: lease teardown failed"
    assert 'name="run aborted"' in (_run_dir(tmp_path) / "junit.xml").read_text(encoding="utf-8")


def test_a_usage_exit_writes_no_abort_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def usage(*_a: object, **_k: object) -> None:
        raise typer.Exit(2)

    monkeypatch.setattr(dispatch, "run_and_report", usage)

    assert _run(tmp_path).exit_code == 2
    assert not (_run_dir(tmp_path) / "manifest.json").exists()


def test_a_report_that_cannot_be_written_leaves_the_abort_as_the_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fail_on_second_scenario(monkeypatch, DeviceError("the device is gone"))

    def full_disk(*_a: object, **_k: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("bajutsu.run.dispatch.report_run_matrix", full_disk)

    result = _run(tmp_path)

    assert result.exit_code == 2, result.output
    assert "the device is gone" in result.output
    assert not (_run_dir(tmp_path) / "manifest.json").exists()


@pytest.mark.parametrize("content", ["{", '{"scenario": {"scenario": "a", "ok": "yes"}}', "[]"])
def test_an_unreadable_result_never_reads_as_a_pass(tmp_path: Path, content: str) -> None:
    scenario = Scenario(name="a", steps=[])
    entry = tmp_path / "00-a" / "result.json"
    entry.parent.mkdir()
    entry.write_text(content, encoding="utf-8")

    (result,) = abort.recover_results(tmp_path, [abort.Slot(0, scenario, position=0)], "why")

    assert not result.ok
    assert result.failure == "did not finish: the run aborted (why)"


def test_an_engine_pass_result_is_rerooted_under_its_engine(tmp_path: Path) -> None:
    scenario = Scenario(name="a", steps=[])
    entry = tmp_path / "webkit" / "00-a" / "result.json"
    entry.parent.mkdir(parents=True)
    done = RunResult(scenario="a", ok=True, steps=[], sid="00-a")
    entry.write_text(json.dumps(scenario_result_dict(done)), encoding="utf-8")
    slot = abort.Slot(0, scenario, prefix="webkit", position=0, engine="webkit")

    (result,) = abort.recover_results(tmp_path, [slot], "why")

    assert result.ok and result.engine == "webkit" and result.evidence_prefix == "webkit"


def test_a_browsers_run_expects_one_slot_per_engine_and_scenario() -> None:
    scenarios = [Scenario(name="a", steps=[]), Scenario(name="b", steps=[])]
    plan = SimpleNamespace(
        matrix=None,
        engines=["chromium", "webkit"],
        engine_scenarios={"chromium": [1], "webkit": [0, 1]},
        scenarios=scenarios,
        worker_failures={},
    )

    slots, not_applicable = _abort_slots(plan)  # type: ignore[arg-type]

    # The position is the one in that engine's pass, which its `result.json` directory is named by.
    assert [(s.engine, s.index, s.position) for s in slots] == [
        ("chromium", 1, 0),
        ("webkit", 0, 0),
        ("webkit", 1, 1),
    ]
    assert not_applicable == []


def test_a_matrix_run_expects_no_slot_for_a_not_applicable_record() -> None:
    record = PlannedRun(0, Combination((), "not-applicable", reason="no such device"))
    plan = SimpleNamespace(
        matrix=DeviceMatrix(cells=[], records=[record]),
        scenarios=[Scenario(name="a", steps=[])],
        worker_failures={},
        target_name="demo",
    )

    slots, not_applicable = _abort_slots(plan)  # type: ignore[arg-type]

    assert slots == []
    assert [(r["scenario"], r["reason"]) for r in not_applicable] == [("a", "no such device")]


def test_the_score_goes_to_stderr_not_stdout(capsys: pytest.CaptureFixture[str]) -> None:
    score = Score(
        actionable=1,
        with_id=1,
        id_coverage=1.0,
        namespace_conformance=1.0,
        duplicate_ids=0,
        grade="Ready",
        no_actionable=False,
        missing_id=[],
        off_namespace=[],
        duplicates=[],
    )

    _print_score(score)

    out = capsys.readouterr()
    assert out.out == ""
    assert "grade: Ready" in out.err


@pytest.mark.parametrize("content", ["{", "[]"])
def test_a_manifest_that_cannot_be_rewritten_is_reported_as_such(
    tmp_path: Path, content: str
) -> None:
    (tmp_path / "manifest.json").write_text(content, encoding="utf-8")

    assert abort.fail_written_report(tmp_path, "DeviceError: gone") is False


def test_a_report_that_cannot_be_re_rendered_still_fails_the_manifest(tmp_path: Path) -> None:
    # No `scenario.yaml` beside it, so the re-render has nothing to load.
    path = tmp_path / "manifest.json"
    path.write_text('{"ok": true}', encoding="utf-8")

    assert abort.fail_written_report(tmp_path, "DeviceError: gone") is True
    assert json.loads(path.read_text(encoding="utf-8"))["ok"] is False


def test_a_run_record_that_cannot_be_written_only_warns(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # A file where the run directory belongs, so every write under it fails.
    run_dir = tmp_path / "run"
    run_dir.write_text("", encoding="utf-8")

    abort.write_run_start(
        run_dir,
        run_id="run",
        scenarios=[],
        target="app",
        source_name=None,
        label="",
        config_source={"kind": "local"},
        secret_values=[],
        patterns=[],
    )

    assert "writing run.json failed" in caplog.text


def test_a_recovered_unfinished_slot_reads_as_unfinished(tmp_path: Path) -> None:
    # Runs the writer against the reader, so rewording one cannot silently part them.
    slot = abort.Slot(0, Scenario(name="a", steps=[]), position=0)
    (result,) = abort.recover_results(tmp_path, [slot], "DeviceError")
    entry = {"ok": result.ok, "failure": result.failure}
    assert scenario_unfinished({"aborted": "DeviceError"}, entry)
