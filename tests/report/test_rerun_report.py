"""A rerun's `rerunOf` and `notFound` in the manifest and every report (BE-0531)."""

from __future__ import annotations

import json
from pathlib import Path

from bajutsu.common.orchestrator import RunResult
from bajutsu.common.report import RerunRecord, manifest_dict, rebake, write_report
from bajutsu.common.report.ctrf import ctrf_json
from bajutsu.common.report.manifest import history_summary, junit_xml, run_ok


def _pass(name: str = "a") -> RunResult:
    return RunResult(scenario=name, ok=True, steps=[])


MISSING = (
    {"scenario": "gone"},
    {"scenario": "login", "engine": "firefox"},
    {"scenario": "pay", "coordinates": "iPad / iOS 18"},
)


def test_run_ok_fails_a_rerun_with_a_cell_it_could_not_place() -> None:
    gone = RerunRecord("r1", MISSING)
    na = [{"scenario": "x", "coordinates": "c", "reason": "none"}]

    assert run_ok([_pass()]) is True
    assert run_ok([_pass()], na) is True  # an ordinary run: not applicable is neither pass nor fail
    assert run_ok([_pass()], (), RerunRecord("r1")) is True
    assert run_ok([_pass()], (), gone) is False
    assert run_ok([_pass()], na, RerunRecord("r1")) is False
    assert run_ok([], (), RerunRecord("r1")) is False  # a rerun that ran nothing confirmed nothing


def test_the_manifest_records_what_was_reran_and_what_was_not_found() -> None:
    data = manifest_dict("r2", [_pass()], rerun=RerunRecord("r1", MISSING))

    assert data["rerunOf"] == "r1"
    assert data["notFound"] == list(MISSING)
    assert data["ok"] is False
    assert history_summary(data)["notFound"] == 3
    clean = manifest_dict("r2", [_pass()], rerun=RerunRecord("r1"))
    assert clean["rerunOf"] == "r1" and "notFound" not in clean and clean["ok"] is True
    assert "rerunOf" not in manifest_dict("r2", [_pass()])


def test_junit_and_ctrf_count_each_unconfirmed_cell_as_failed() -> None:
    rerun = RerunRecord("r1", MISSING)

    junit = junit_xml([_pass()], (), rerun)
    ctrf = ctrf_json("20260101-000000", [_pass()], rerun=rerun)

    assert 'tests="4"' in junit and 'failures="3"' in junit
    assert 'name="login [firefox]"' in junit and 'name="pay [iPad / iOS 18]"' in junit
    summary = ctrf["results"]["summary"]  # type: ignore[index]
    assert (summary["tests"], summary["failed"], summary["passed"]) == (4, 3, 1)


def test_a_not_applicable_cell_is_a_failure_in_a_rerun_and_a_skip_otherwise() -> None:
    na = [{"scenario": "x", "target": "t", "coordinates": "c", "reason": "none"}]

    assert 'skipped="1"' in junit_xml([_pass()], na)
    rerun = junit_xml([_pass()], na, RerunRecord("r1"))
    assert 'failures="1"' in rerun and "skipped" not in rerun.replace("<skipped", "")


def test_an_offline_rebake_keeps_the_rerun_verdict(tmp_path: Path) -> None:
    run_dir = tmp_path / "r2"
    run_dir.mkdir()
    write_report(run_dir, "r2", [_pass()], rerun=RerunRecord("r1", MISSING[:1]))
    (run_dir / "scenario.yaml").write_text(
        "- name: a\n  steps: []\n  expect:\n    - exists:\n        id: none\n        negate: true\n",
        encoding="utf-8",
    )

    rebake(run_dir)

    assert 'failures="1"' in (run_dir / "junit.xml").read_text(encoding="utf-8")
    html = (run_dir / "report.html").read_text(encoding="utf-8")
    assert "rerun of r1" in html and "FAIL" in html
    ctrf = json.loads((run_dir / "ctrf.json").read_text(encoding="utf-8"))
    assert ctrf["results"]["summary"]["failed"] == 1
