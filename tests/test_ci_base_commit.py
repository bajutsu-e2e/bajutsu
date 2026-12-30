"""The base `ci.yml` hands its pull-request checks is the `main` commit that was merged."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import yaml

_CI = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "ci.yml"
_STEPS = yaml.safe_load(_CI.read_text(encoding="utf-8"))["jobs"]["check"]["steps"]


def _step(prefix: str) -> dict[str, str]:
    return next(step for step in _STEPS if step.get("name", "").startswith(prefix))


def _git(repo: Path, *args: str) -> str:
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false")
    return subprocess.run(
        ["git", "-C", str(repo), *identity, *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def _merge_checkout(repo: Path) -> str:
    """A repository at the merge of a head into a `main` that moved on; returns that `main`."""
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "base recorded in the event")
    # Not "head": a case-insensitive filesystem reads that branch ref as `HEAD`.
    _git(repo, "checkout", "-q", "-b", "topic")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "the pull request")
    _git(repo, "checkout", "-q", "main")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "main moves on")
    tip = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "--detach")
    _git(repo, "merge", "-q", "--no-ff", "--no-edit", "topic")
    return tip


@pytest.mark.parametrize("pr", ["7", ""])
@pytest.mark.parametrize(("name", "tool"), [("Lint proposals", "make"), ("Coverage floors", "uv")])
def test_the_base_is_the_first_parent_on_a_pull_request(
    tmp_path: Path, name: str, tool: str, pr: str
) -> None:
    tip = _merge_checkout(tmp_path / "repo")
    stubs = tmp_path / "bin"
    stubs.mkdir()
    for stub, body in {tool: 'echo "$@" > "$ARGS_FILE"', "gh": "true"}.items():
        (stubs / stub).write_text(f"#!/bin/sh\n{body}\n")
        (stubs / stub).chmod(0o755)
    args_file = tmp_path / "args"
    env = os.environ | {
        "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
        "ARGS_FILE": str(args_file),
        "PR": pr,
        "GITHUB_REPOSITORY": "o/r",
    }

    subprocess.run(
        ["bash", "-e", "-c", _step(name)["run"]], cwd=tmp_path / "repo", env=env, check=True
    )

    assert (tip in args_file.read_text()) is bool(pr)


@pytest.mark.parametrize("name", ["Lint proposals", "Coverage floors"])
def test_a_checkout_that_is_not_a_merge_fails_on_a_pull_request(tmp_path: Path, name: str) -> None:
    repo = tmp_path / "repo"
    _merge_checkout(repo)
    _git(repo, "checkout", "-q", "topic")

    done = subprocess.run(
        ["bash", "-e", "-c", _step(name)["run"]],
        cwd=repo,
        env=os.environ | {"PR": "7"},
        capture_output=True,
        text=True,
        check=False,
    )

    assert done.returncode == 1
    assert "not a merge commit" in done.stdout


def test_the_checkout_brings_the_first_parent() -> None:
    checkout = next(s for s in _STEPS if s.get("uses", "").startswith("actions/checkout@"))
    depth = checkout["with"]["fetch-depth"]
    assert depth == 0 or depth >= 2  # 0 is the full history
