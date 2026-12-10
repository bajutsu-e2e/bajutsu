"""Tests for `scripts/ci_capacity_cancel.py`, the runner-capacity cancellation namer (BE-0579)."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from scripts import ci_capacity_cancel as cc

CAPACITY = "The job was not acquired by Runner of type hosted even after multiple attempts"
TIMEOUT = "The job running on runner X has exceeded the maximum execution time of 30 minutes."
SUPERSEDED = "Canceling since a higher priority waiting request for ios-e2e-main exists"


def _job(job_id: int, name: str, *, started: bool = False) -> dict[str, Any]:
    return {
        "id": job_id,
        "name": name,
        "conclusion": "cancelled",
        "runner_name": "GitHub Actions 5" if started else None,
        "steps": [{"name": "Set up job", "started_at": "2026-12-10T00:00:00Z"}] if started else [],
    }


def _gh(jobs: Sequence[dict[str, Any]], notes: dict[int, str], *, jobs_fail: bool = False) -> cc.Gh:
    def gh(args: Sequence[str]) -> str:
        endpoint = next(a for a in args if a.startswith("repos/"))
        if endpoint.endswith("/jobs"):
            if jobs_fail:
                raise subprocess.CalledProcessError(1, "gh", stderr="boom")
            return "\n".join(json.dumps(job) for job in jobs)
        job_id = int(endpoint.split("/")[-2])
        if job_id not in notes:
            raise subprocess.CalledProcessError(1, "gh", stderr="gone")
        return notes[job_id]

    return gh


def test_a_capacity_cancellation_is_named() -> None:
    gh = _gh([_job(1, "codegen (xcuitest)")], {1: CAPACITY})
    assert cc.capacity_cancelled(gh, "o/r", "9", ["codegen (xcuitest)"]) == ["codegen (xcuitest)"]


@pytest.mark.parametrize(
    ("job", "note"),
    [
        (_job(1, "j", started=True), TIMEOUT),
        (_job(1, "j"), SUPERSEDED),
        (_job(1, "j", started=True), CAPACITY),
    ],
    ids=["timeout", "superseded", "started-job-ignores-capacity-text"],
)
def test_other_cancellations_are_not_named(job: dict[str, Any], note: str) -> None:
    assert cc.capacity_cancelled(_gh([job], {1: note}), "o/r", "9", ["j"]) == []


def test_an_api_error_leaves_an_ordinary_cancellation(capsys: pytest.CaptureFixture[str]) -> None:
    assert cc.capacity_cancelled(_gh([], {}, jobs_fail=True), "o/r", "9", ["j"]) == []
    unreadable = _gh([_job(1, "j")], {})
    assert cc.capacity_cancelled(unreadable, "o/r", "9", ["j"]) == []
    assert "unreadable" in capsys.readouterr().err


def test_only_the_named_jobs_are_looked_at() -> None:
    gh = _gh([_job(1, "a"), _job(2, "b")], {1: CAPACITY, 2: CAPACITY})
    assert cc.capacity_cancelled(gh, "o/r", "9", ["b"]) == ["b"]


def test_main_prints_an_error_line_and_a_step_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    gh = _gh([_job(1, "codegen (xcuitest)"), _job(2, "run (xcuitest)")], {1: CAPACITY, 2: TIMEOUT})
    code = cc.main(
        ["--repo", "o/r", "--run-id", "9", "codegen (xcuitest)", "run (xcuitest)"], gh=gh
    )
    assert code == 0
    assert capsys.readouterr().out.strip() == (
        "::error::codegen (xcuitest) never started: hosted-runner capacity. "
        "A re-run starts on its own; re-run by hand if it does not."
    )
    text = summary.read_text(encoding="utf-8")
    assert "`codegen (xcuitest)`" in text
    assert "run (xcuitest)" not in text


def test_main_is_silent_without_a_capacity_cancellation(
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh = _gh([_job(1, "j")], {1: SUPERSEDED})
    assert cc.main(["--repo", "o/r", "--run-id", "9", "j"], gh=gh) == 0
    assert capsys.readouterr().out == ""
