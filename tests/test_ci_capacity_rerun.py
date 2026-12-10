"""Tests for `scripts/ci_capacity_rerun.py` and `.github/workflows/ci-capacity-rerun.yml`."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
import yaml

from scripts import ci_capacity_rerun as rr

CAPACITY = "The job was not acquired by Runner of type hosted even after multiple attempts"
TIMEOUT = "The job running on runner X has exceeded the maximum execution time of 30 minutes."
SUPERSEDED = "Canceling since a higher priority waiting request for ios-e2e-main exists"
WORKFLOW = (
    Path(__file__).resolve().parent.parent / ".github" / "workflows" / "ci-capacity-rerun.yml"
)


def _job(
    job_id: int, name: str, *, started: bool = False, conclusion: str = "cancelled"
) -> dict[str, Any]:
    return {
        "id": job_id,
        "name": name,
        "conclusion": conclusion,
        "runner_name": "GitHub Actions 5" if started else None,
        "steps": [{"name": "Set up job", "started_at": "2026-12-10T00:00:00Z"}] if started else [],
    }


class FakeGh:
    """A `gh` that serves jobs and annotations and records every POST."""

    def __init__(
        self,
        jobs: Sequence[dict[str, Any]],
        notes: dict[int, str],
        *,
        jobs_fail: bool = False,
        rerun_fails: bool = False,
        head: str | None = "abc123",
    ) -> None:
        self.jobs, self.notes = jobs, notes
        self.jobs_fail, self.rerun_fails = jobs_fail, rerun_fails
        self.head = head
        self.reruns: list[str] = []

    def __call__(self, args: Sequence[str]) -> str:
        endpoint = next(a for a in args if a.startswith("repos/"))
        if "POST" in args:
            if self.rerun_fails:
                raise subprocess.CalledProcessError(1, "gh", stderr="403 forbidden")
            self.reruns.append(endpoint)
            return ""
        if "/git/ref/heads/" in endpoint:
            if self.head is None:
                raise subprocess.CalledProcessError(1, "gh", stderr="404")
            return self.head + "\n"
        if endpoint.endswith("/jobs"):
            if self.jobs_fail:
                raise subprocess.CalledProcessError(1, "gh", stderr="boom")
            return "\n".join(json.dumps(job) for job in self.jobs)
        job_id = int(endpoint.split("/")[-2])
        if job_id not in self.notes:
            raise subprocess.CalledProcessError(1, "gh", stderr="gone")
        return self.notes[job_id]


def _run(gh: FakeGh, attempt: int = 1, *extra: str, sha: str = "abc123", repo: str = "o/r") -> int:
    argv = ["--repo", "o/r", "--run-id", "9", "--run-attempt", str(attempt)]
    argv += ["--head-repo", repo, "--head-sha", sha, "--head-branch", "claude/topic", *extra]
    return rr.main(argv, gh=gh)


def test_a_capacity_cancelled_job_is_rerun(capsys: pytest.CaptureFixture[str]) -> None:
    gh = FakeGh([_job(1, "codegen (xcuitest)")], {1: CAPACITY})
    assert _run(gh) == 0
    assert gh.reruns == ["repos/o/r/actions/jobs/1/rerun"]
    assert "re-ran codegen (xcuitest)" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("job", "note"),
    [
        (_job(1, "j", started=True), TIMEOUT),
        (_job(1, "j"), SUPERSEDED),
        (_job(1, "j", started=True), CAPACITY),
        (_job(1, "j", conclusion="failure"), CAPACITY),
    ],
    ids=["timeout", "superseded", "started-job", "failed-job"],
)
def test_other_outcomes_are_never_rerun(job: dict[str, Any], note: str) -> None:
    gh = FakeGh([job], {1: note})
    assert _run(gh) == 0
    assert gh.reruns == []


def test_only_the_first_of_two_starved_jobs_is_rerun() -> None:
    gh = FakeGh([_job(1, "a"), _job(2, "b")], {1: CAPACITY, 2: CAPACITY})
    _run(gh)
    assert gh.reruns == ["repos/o/r/actions/jobs/1/rerun"]


def test_a_run_at_the_attempt_cap_is_left_alone(capsys: pytest.CaptureFixture[str]) -> None:
    gh = FakeGh([_job(1, "j")], {1: CAPACITY})
    assert _run(gh, rr.MAX_ATTEMPTS) == 0
    assert gh.reruns == []
    assert "not re-running" in capsys.readouterr().out
    assert _run(gh, rr.MAX_ATTEMPTS - 1) == 0
    assert len(gh.reruns) == 1


def test_the_cap_can_be_set_on_the_command_line() -> None:
    gh = FakeGh([_job(1, "j")], {1: CAPACITY})
    _run(gh, 2, "--max-attempts", "2")
    assert gh.reruns == []


@pytest.mark.parametrize("head", ["def456", None], ids=["moved-head", "unreadable-head"])
def test_a_stale_run_is_left_alone(head: str | None, capsys: pytest.CaptureFixture[str]) -> None:
    gh = FakeGh([_job(1, "j")], {1: CAPACITY}, head=head)
    assert _run(gh) == 0
    assert gh.reruns == []
    assert "no longer its branch's head" in capsys.readouterr().out


def test_a_fork_run_is_left_alone(capsys: pytest.CaptureFixture[str]) -> None:
    gh = FakeGh([_job(1, "j")], {1: CAPACITY})
    assert _run(gh, repo="fork/r") == 0
    assert gh.reruns == []
    assert "comes from a fork" in capsys.readouterr().out


def test_a_malformed_jobs_payload_never_fails_the_step(capsys: pytest.CaptureFixture[str]) -> None:
    def gh(args: Sequence[str]) -> str:
        return "not json"

    assert (
        rr.main(
            [
                "--repo",
                "o/r",
                "--run-id",
                "9",
                "--run-attempt",
                "1",
                "--head-repo",
                "o/r",
                "--head-sha",
                "a",
                "--head-branch",
                "b",
            ],
            gh=gh,
        )
        == 0
    )
    assert "::warning::" in capsys.readouterr().out


def test_an_api_error_never_fails_the_step(capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(FakeGh([], {}, jobs_fail=True)) == 0
    unreadable = FakeGh([_job(1, "j")], {})
    assert _run(unreadable) == 0
    assert unreadable.reruns == []
    refused = FakeGh([_job(1, "j")], {1: CAPACITY}, rerun_fails=True)
    assert _run(refused) == 0
    assert "::warning::" in capsys.readouterr().out


def _workflow() -> dict[str, Any]:
    parsed = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(parsed, dict)
    return parsed


def test_the_workflow_watches_the_ios_lane_only_when_it_fails() -> None:
    parsed = _workflow()
    triggers: dict[Any, Any] = parsed  # PyYAML reads the bare key `on` as True
    trigger = triggers[True]["workflow_run"]
    assert trigger["workflows"] == ["iOS E2E (Simulator)"]
    assert trigger["types"] == ["completed"]
    job = parsed["jobs"]["rerun"]
    assert job["if"] == "github.event.workflow_run.conclusion == 'failure'"
    assert job["runs-on"] == "ubuntu-latest"


def test_the_workflow_holds_least_privilege_and_never_checks_out_the_head() -> None:
    parsed = _workflow()
    assert parsed["permissions"] == {"actions": "write", "checks": "read", "contents": "read"}
    for step in parsed["jobs"]["rerun"]["steps"]:
        with_ = step.get("with") or {}
        assert "ref" not in with_, "workflow_run must not check out the run's head"
        assert "repository" not in with_
