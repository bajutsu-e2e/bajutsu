"""A cancelled scenario reads apart from a failed one, and leaves the pass rates (BE-0370)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from bajutsu.analysis.audit import longitudinal
from bajutsu.analysis.flakiness import rank_flakiness, records_from_manifests
from bajutsu.analysis.stats import aggregate_runs, render, render_html
from bajutsu.common.cancellation import is_cancelled_failure
from bajutsu.common.orchestrator import RunResult
from bajutsu.common.report.html import html_report
from bajutsu.common.report.manifest import history_summary, manifest_cancelled, manifest_dict


def _result(name: str, failure: str | None = None) -> RunResult:
    return RunResult(scenario=name, ok=failure is None, steps=[], sid=f"00-{name}", failure=failure)


def _manifest(run_id: str, *results: RunResult) -> dict[str, Any]:
    manifest: dict[str, Any] = manifest_dict(run_id, list(results))
    manifest["provenance"] = {"scenarioHash": "sha256:x"}
    return manifest


def test_only_a_failure_led_by_the_cancel_spelling_is_a_cancel() -> None:
    assert is_cancelled_failure("cancelled")
    assert is_cancelled_failure("cancelled: the backend crashed mid-run")
    assert not is_cancelled_failure("expect: boom; cleanup: cancelled")
    assert not is_cancelled_failure(None)


def test_the_report_header_shows_the_scenario_failure_text() -> None:
    page = html_report("r1", [_result("a", "unsupported: <pinch>")])

    assert '<span class="sfail">unsupported: &lt;pinch&gt;</span>' in page
    assert '<span class="fail">FAIL</span>' in page


def test_a_cancelled_run_is_shown_as_cancelled_and_not_counted_as_failed() -> None:
    page = html_report("r1", [_result("a"), _result("b", "cancelled")])

    assert page.count('<span class="cancel">CANCELLED</span>') == 2  # run header and scenario
    assert '<span class="chip ng">0 failed</span>' in page
    assert '<span class="chip cchip">1 cancelled</span>' in page


def test_a_real_failure_keeps_the_run_failed() -> None:
    results = [_result("a", "expect: boom"), _result("b", "cancelled")]
    manifest = _manifest("r1", *results)

    assert '<h1>Bajutsu run r1 <span class="fail">FAIL</span></h1>' in html_report("r1", results)
    assert "cancelled" not in history_summary(manifest)


def test_history_summary_marks_the_cancel_and_leaves_ok_alone() -> None:
    manifest = _manifest("r1", _result("a", "cancelled"))
    summary = history_summary(manifest)

    assert manifest["ok"] is False
    assert summary["cancelled"] is True
    assert summary["scenarioResults"] == [{"name": "a", "ok": False, "cancelled": True}]


def test_pass_rates_and_flakiness_leave_a_cancel_out() -> None:
    passed = _manifest("20260101-000000", _result("a"), _result("b"))
    cancelled = _manifest("20260102-000000", _result("a"), _result("b", "cancelled"))

    stats = aggregate_runs([passed, cancelled])
    assert (stats.runs, stats.pass_rate, stats.cancelled_runs) == (1, 1.0, 1)
    assert stats.failing_scenarios == []
    assert "cancelled: 1 run(s), not counted" in render(stats)
    assert "1 cancelled run(s)" in render_html(stats)

    observed = {h.name: h.runs for h in longitudinal([passed, cancelled]).histories}
    assert observed == {"a": 2, "b": 1}

    report = rank_flakiness(records_from_manifests([passed, cancelled]))
    assert {s.name: (s.runs, s.failed) for s in report.scenarios} == {"a": (2, 0), "b": (1, 0)}


def test_a_wholly_cancelled_run_adds_no_observation() -> None:
    manifest = _manifest("20260102-000000", _result("a", "cancelled"))

    assert rank_flakiness(records_from_manifests([manifest])).scenarios == []
    assert render(aggregate_runs([manifest])).splitlines()[0] == "no runs to aggregate"


def test_the_engine_matrix_marks_a_cancelled_cell() -> None:
    results = [
        replace(_result("a"), engine="chromium"),
        replace(_result("a", "cancelled"), engine="webkit"),
    ]

    assert 'class="mxc mx-cancel"' in html_report("r1", results)


def test_the_run_matrix_marks_a_cancelled_cell() -> None:
    results = [
        replace(_result("a"), coordinates="iPhone 15"),
        replace(_result("a", "cancelled"), coordinates="iPhone 16"),
    ]
    page = html_report("r1", results)

    assert 'class="mxc mx-cancel" title="cancelled">CANCELLED</td>' in page


def test_a_rerun_with_an_unconfirmed_cell_stays_a_failed_run() -> None:
    manifest = _manifest("r1", _result("a", "cancelled"))
    manifest["rerunOf"] = "r0"
    manifest["notApplicable"] = [{"scenario": "b", "engine": "webkit"}]

    assert not manifest_cancelled(manifest)


def test_pass_rates_and_flakiness_leave_out_what_an_aborted_run_never_finished() -> None:
    passed = _manifest("20260101-000000", _result("a"), _result("b"))
    aborted = _manifest(
        "20260102-000000",
        _result("a", "expect: boom"),
        _result("b", "did not finish: the run aborted (DeviceError)"),
    )
    aborted["aborted"] = "DeviceError"

    stats = aggregate_runs([passed, aborted])
    assert (stats.runs, stats.passed_runs) == (2, 1)
    assert [p.total for p in stats.by_run] == [2, 1]
    assert [h.key for h in stats.failing_scenarios] == ["a"]
    assert history_summary(aborted)["scenarioResults"] == [
        {"name": "a", "ok": False},
        {"name": "b", "ok": False, "unfinished": True},
    ]

    observed = {h.name: h.runs for h in longitudinal([passed, aborted]).histories}
    assert observed == {"a": 2, "b": 1}

    report = rank_flakiness(records_from_manifests([passed, aborted]))
    assert {s.name: (s.runs, s.failed) for s in report.scenarios} == {"a": (2, 1), "b": (1, 0)}
