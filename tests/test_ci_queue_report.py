"""Tests for `scripts/ci_queue_report.py`, the queue-wait and run-time report (BE-0561)."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Sequence
from typing import Any

import pytest

from scripts import ci_queue_report as qr


def _job(conclusion: str, minute: int, *, queue: int = 60) -> dict[str, Any]:
    return {
        "name": "run (xcuitest)",
        "labels": ["macos-latest"],
        "conclusion": conclusion,
        "created_at": f"2026-12-07T00:{minute:02d}:00Z",
        "started_at": f"2026-12-07T00:{minute + queue // 60:02d}:00Z",
        "completed_at": f"2026-12-07T00:{minute + queue // 60 + 5:02d}:00Z",
    }


def _gh(jobs_by_run: dict[int, dict[str, Any]]) -> qr.Gh:
    def gh(args: Sequence[str]) -> str:
        if args[:2] == ["run", "list"]:
            if "missing.yml" in args:
                raise subprocess.CalledProcessError(1, "gh", stderr="not found")
            return json.dumps([{"databaseId": i, "event": "pull_request"} for i in jobs_by_run])
        if args[:2] == ["repo", "view"]:
            return "o/r\n"
        return json.dumps(jobs_by_run[int(args[2].split("/")[-2])])

    return gh


def test_percentile_is_nearest_rank() -> None:
    assert qr.percentile([float(n) for n in range(1, 11)], 0.9) == 9.0
    assert qr.percentile([5.0], 0.9) == 5.0
    assert qr.percentile([], 0.9) is None


def test_skipped_and_cancelled_jobs_are_not_counted() -> None:
    runs = {1: _job("success", 0), 2: _job("skipped", 10), 3: _job("cancelled", 20)}
    records = qr.collect(["ios-e2e.yml"], 30, repo="o/r", gh=_gh(runs))
    assert [r["passed"] for r in records] == [True]
    assert (records[0]["queue_s"], records[0]["run_s"]) == (60.0, 300.0)


def test_a_timed_out_job_breaks_the_streak_and_a_superseded_one_does_not() -> None:
    jobs = {
        1: _job("success", 0),
        2: {**_job("cancelled", 10), "id": 2, "runner_name": "r"},
        3: {**_job("cancelled", 20), "id": 3, "runner_name": "r"},
        4: _job("success", 30),
    }
    listing = _gh(jobs)

    def gh(args: Sequence[str]) -> str:
        if args[0] == "api" and "check-runs" in args[1]:
            timed_out = "check-runs/2/" in args[1]
            return "The job has exceeded the maximum execution time" if timed_out else "canceled"
        return listing(args)

    records = qr.collect(["ios-e2e.yml"], 30, repo="o/r", gh=gh)
    (history,) = qr.history_rows(records)
    assert (history["runs"], history["passed"], history["streak"]) == (3, 2, 1)


def test_rows_group_timings_and_count_the_current_pass_streak() -> None:
    runs = {
        1: _job("success", 0),
        2: _job("failure", 10),
        3: _job("success", 20, queue=180),
        4: _job("success", 30),
    }
    records = qr.collect(["ios-e2e.yml"], 30, repo="o/r", gh=_gh(runs))
    (timing,) = qr.timing_rows(records)
    assert (timing["runs"], timing["queue_p50_s"], timing["queue_p90_s"]) == (4, 60.0, 180.0)
    (history,) = qr.history_rows(records)
    assert (history["runs"], history["passed"], history["streak"]) == (4, 3, 2)


def test_a_workflow_without_history_is_reported_and_skipped(
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh = _gh({1: _job("success", 0)})
    assert qr.main(["--workflow", "missing.yml", "--workflow", "ios-e2e.yml"], gh=gh) == 0
    out = capsys.readouterr().out
    assert "missing.yml: no run history" in out
    assert "| macos-latest | ios-e2e.yml | run (xcuitest) | pull_request | 1 |" in out


def test_json_output(capsys: pytest.CaptureFixture[str]) -> None:
    assert qr.main(["--workflow", "ios-e2e.yml", "--repo", "o/r", "--json"], gh=_gh({})) == 0
    assert json.loads(capsys.readouterr().out) == {"timing": [], "history": []}
