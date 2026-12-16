"""The automatic approval lane: which pull requests qualify, and what keeps the rest human (BE-0593).

The eligibility rule lives in `auto-approve.yml`, because the workflow checks out no code. These
tests run its two scripts as GitHub would, with only `gh` replaced, and pin the wiring that keeps
the approver App's key away from a pull request.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

_ROOT = Path(__file__).resolve().parent.parent
_WORKFLOW = _ROOT / ".github" / "workflows" / "auto-approve.yml"
_CODEOWNERS = _ROOT / ".github" / "CODEOWNERS"

_REPO = "bajutsu-e2e/bajutsu"
_HEAD = "a" * 40
_OLD = "b" * 40
_APP = "bajutsu-approver[bot]"

# Answers the two reads from files and records each write, one line per call.
_FAKE_GH = """#!/usr/bin/env bash
case "$*" in
  *"--method"*) echo "$*" >> "$FAKE_DIR/writes" ;;
  *"/reviews"*) cat "$FAKE_DIR/reviews.json" ;;
  *) cat "$FAKE_DIR/pr.json" ;;
esac
"""


def _workflow() -> dict[Any, Any]:
    parsed = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(parsed, dict)
    return parsed


def _run_script(job: str) -> str:
    """The job's one `run:` script."""
    scripts = [s["run"] for s in _workflow()["jobs"][job]["steps"] if "run" in s]
    assert len(scripts) == 1
    return str(scripts[0])


def _pull(**changes: Any) -> dict[str, Any]:
    pull: dict[str, Any] = {
        "state": "open",
        "draft": False,
        "title": "fix(run): honour the selector index",
        "author_association": "MEMBER",
        "base": {"ref": "main"},
        "head": {"sha": _HEAD, "repo": {"full_name": _REPO}},
        "labels": [{"name": "topic:dev-infra"}],
    }
    return pull | changes


def _review(review_id: int, *, commit: str = _HEAD, **changes: Any) -> dict[str, Any]:
    review: dict[str, Any] = {
        "id": review_id,
        "user": {"login": _APP},
        "state": "APPROVED",
        "commit_id": commit,
    }
    return review | changes


def _execute(tmp_path: Path, job: str, **env: str) -> subprocess.CompletedProcess[str]:
    gh = tmp_path / "gh"
    gh.write_text(_FAKE_GH, encoding="utf-8")
    gh.chmod(0o755)
    return subprocess.run(
        # The flags GitHub gives a step that names no shell.
        ["bash", "-e", "-c", _run_script(job)],
        env={
            "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
            "FAKE_DIR": str(tmp_path),
            "GITHUB_OUTPUT": str(tmp_path / "output"),
            "APPROVER_SLUG": _workflow()["env"]["APPROVER_SLUG"],
            "REPO": _REPO,
            "PR": "7",
            "HEAD_SHA": _HEAD,
            **env,
        },
        capture_output=True,
        text=True,
        check=False,
    )


def _decide(
    tmp_path: Path, pull: dict[str, Any], *pages: list[dict[str, Any]], enabled: str = "true"
) -> dict[str, str]:
    (tmp_path / "pr.json").write_text(json.dumps(pull), encoding="utf-8")
    (tmp_path / "reviews.json").write_text(json.dumps(list(pages) or [[]]), encoding="utf-8")
    result = _execute(tmp_path, "decide", ENABLED=enabled)
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "writes").exists()
    lines = (tmp_path / "output").read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines)


def _writes(tmp_path: Path) -> list[str]:
    path = tmp_path / "writes"
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


@pytest.mark.parametrize(
    "title",
    ["feat(run): add a step", "fix(run): stop a leak", "[BE-0593] feat(ci): approve by rule"],
)
@pytest.mark.parametrize("association", ["OWNER", "MEMBER", "COLLABORATOR"])
def test_an_eligible_pull_request_is_approved(tmp_path: Path, title: str, association: str) -> None:
    pull = _pull(title=title, author_association=association)
    assert _decide(tmp_path, pull) == {"action": "approve", "reviews": ""}


_INELIGIBLE = {
    "closed": {"state": "closed"},
    "draft": {"draft": True},
    "other base": {"base": {"ref": "release"}},
    "fork": {"head": {"sha": _HEAD, "repo": {"full_name": "someone/bajutsu"}}},
    "deleted fork": {"head": {"sha": _HEAD, "repo": None}},
    "outside author": {"author_association": "CONTRIBUTOR"},
    "docs title": {"title": "docs(run): describe a step"},
    "type named later in the title": {"title": "ci(gate): run fix(run): twice"},
    "type without a scope": {"title": "feat: add a step"},
    "type as a prefix of another word": {"title": "feature(run): add a step"},
    "malformed id": {"title": "[BE-59] feat(run): add a step"},
    "opt-out label": {"labels": [{"name": "bug"}, {"name": "no-automerge"}]},
}


@pytest.mark.parametrize("changes", _INELIGIBLE.values(), ids=_INELIGIBLE.keys())
def test_each_unmet_condition_withholds_and_withdraws(
    tmp_path: Path, changes: dict[str, Any]
) -> None:
    pull = _pull(**changes)
    assert _decide(tmp_path, pull) == {"action": "none", "reviews": ""}
    (tmp_path / "output").unlink()
    assert _decide(tmp_path, pull, [_review(11)]) == {"action": "dismiss", "reviews": "11"}


@pytest.mark.parametrize("enabled", ["", "false", "TRUE"])
def test_the_lane_is_off_unless_the_variable_is_true(tmp_path: Path, enabled: str) -> None:
    assert _decide(tmp_path, _pull(), enabled=enabled)["action"] == "none"


def test_a_withdrawal_covers_every_page_and_only_the_apps_live_approvals(tmp_path: Path) -> None:
    decided = _decide(
        tmp_path,
        _pull(draft=True),
        [_review(1, commit=_OLD), _review(2, user={"login": "a-human"})],
        [_review(3, state="DISMISSED"), _review(4)],
    )
    assert decided == {"action": "dismiss", "reviews": "1 4"}


def test_the_head_is_approved_once(tmp_path: Path) -> None:
    assert _decide(tmp_path, _pull(), [_review(1)])["action"] == "none"


def test_a_new_push_is_approved_again(tmp_path: Path) -> None:
    assert _decide(tmp_path, _pull(), [_review(1, commit=_OLD)])["action"] == "approve"


def test_a_human_approval_does_not_stand_in_for_the_apps(tmp_path: Path) -> None:
    reviews = [_review(1, user={"login": "a-human"})]
    assert _decide(tmp_path, _pull(), reviews)["action"] == "approve"


def test_a_run_older_than_the_head_approves_nothing(tmp_path: Path) -> None:
    pull = _pull(head={"sha": "c" * 40, "repo": {"full_name": _REPO}})
    assert _decide(tmp_path, pull)["action"] == "none"


def test_the_approval_is_pinned_to_the_judged_commit(tmp_path: Path) -> None:
    result = _execute(tmp_path, "act", APP_SLUG="bajutsu-approver", ACTION="approve", REVIEWS="")
    assert result.returncode == 0, result.stderr
    (write,) = _writes(tmp_path)
    assert f"--method POST repos/{_REPO}/pulls/7/reviews " in write
    assert "event=APPROVE" in write
    assert f"commit_id={_HEAD}" in write


def test_each_listed_approval_is_dismissed(tmp_path: Path) -> None:
    result = _execute(tmp_path, "act", APP_SLUG="bajutsu-approver", ACTION="dismiss", REVIEWS="1 4")
    assert result.returncode == 0, result.stderr
    first, second = _writes(tmp_path)
    assert f"--method PUT repos/{_REPO}/pulls/7/reviews/1/dismissals " in first
    assert f"--method PUT repos/{_REPO}/pulls/7/reviews/4/dismissals " in second


@pytest.mark.parametrize(("slug", "action"), [("other", "approve"), ("bajutsu-approver", "merge")])
def test_an_unexpected_app_or_action_writes_nothing(tmp_path: Path, slug: str, action: str) -> None:
    result = _execute(tmp_path, "act", APP_SLUG=slug, ACTION=action, REVIEWS="1")
    assert result.returncode == 1
    assert _writes(tmp_path) == []


def test_the_rule_runs_from_main_without_the_pull_requests_code() -> None:
    """A checkout under `pull_request_target` would run a pull request's code beside the key."""
    doc = _workflow()
    # YAML resolves the bare `on:` key to the boolean True.
    assert list(doc[True]) == ["pull_request_target"]
    assert sorted(doc[True]["pull_request_target"]["types"]) == [
        "converted_to_draft",
        "edited",
        "labeled",
        "opened",
        "ready_for_review",
        "reopened",
        "synchronize",
        "unlabeled",
    ]
    used = [s["uses"] for job in doc["jobs"].values() for s in job["steps"] if "uses" in s]
    assert [u.split("@")[0] for u in used] == ["actions/create-github-app-token"]


def test_only_the_environment_job_reads_the_key() -> None:
    doc = _workflow()
    assert doc["permissions"] == {}
    decide, act = doc["jobs"]["decide"], doc["jobs"]["act"]
    assert "environment" not in decide
    assert "secrets." not in json.dumps(decide)
    assert decide["permissions"] == {"pull-requests": "read"}
    assert act["environment"] == "auto-approve"
    assert "permissions" not in act
    assert act["if"] == "needs.decide.outputs.action != 'none'"


def test_no_script_interpolates_an_expression() -> None:
    """A title or a branch name spliced into a script would run as shell."""
    for job in ("decide", "act"):
        assert "${{" not in _run_script(job)


def test_the_human_owned_paths_have_the_steering_committee_as_owner() -> None:
    rules = dict(
        line.split(maxsplit=1)
        for line in _CODEOWNERS.read_text(encoding="utf-8").splitlines()
        if line and not line.startswith("#")
    )
    assert set(rules.values()) == {"@bajutsu-e2e/steering-committee"}
    assert set(rules) == {
        "/.github/",
        "/.bagu/",
        "/.apm/",
        "/.claude/",
        "/apm.yml",
        "/apm.lock.yaml",
        "**/AGENTS.md",
        "/Makefile",
        "/scripts/",
        "/tools/",
        "/.githooks/",
        "/coverage-floors.json",
        "/maestro-compat-floors.json",
        "/.gitleaks.toml",
        "/eslint.config.mjs",
        "/pyproject.toml",
    }
    for pattern in rules:
        if pattern.startswith("/"):
            path = _ROOT / pattern.strip("/")
            assert path.is_dir() if pattern.endswith("/") else path.is_file(), pattern
