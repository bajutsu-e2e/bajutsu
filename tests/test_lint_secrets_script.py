"""Tests for scripts/lint_secrets.sh: what a local run scans, and that it still catches a secret.

The script exists so a local `make check` stops walking ignored build trees and sibling worktrees.
The risk in narrowing a scan is a blind spot, so these drive the real script against a throwaway
repository: a secret on the branch must fail the run, untouched and ignored content must not.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "lint_secrets.sh"
CONFIG = ROOT / ".gitleaks.toml"

pytestmark = pytest.mark.skipif(
    shutil.which("git") is None or shutil.which("gitleaks") is None,
    reason="needs git and gitleaks",
)

# Assembled at runtime so this file never holds a contiguous key that the repo-wide scan flags.
SECRET = "sk-ant-api03-" + "A" * 40


def _git(repo: Path, *args: str) -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    cmd = ["git", "-c", "user.email=t@example.com", "-c", "user.name=T", *args]
    subprocess.run(cmd, cwd=repo, env=env, check=True, capture_output=True)


def _repo(tmp_path: Path) -> Path:
    """A repo whose `origin/main` is its first commit, with the real gitleaks config tracked."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main", ".")
    shutil.copy(CONFIG, repo / ".gitleaks.toml")
    (repo / ".gitignore").write_text("ignored/\n", encoding="utf-8")
    (repo / "old.txt").write_text(f"k = {SECRET}\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(repo, "checkout", "-q", "-b", "topic")
    return repo


def _run(repo: Path, **extra: str) -> subprocess.CompletedProcess[str]:
    stripped = ("CI", "LINT_SECRETS_FULL")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k not in stripped}
    env.update(extra)
    return subprocess.run(
        ["bash", str(SCRIPT)], cwd=repo, env=env, capture_output=True, text=True, check=False
    )


def _commit_all(repo: Path, message: str = "work") -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)


def test_secret_in_a_branch_commit_fails(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "new.txt").write_text(f"k = {SECRET}\n", encoding="utf-8")
    _commit_all(repo)
    assert _run(repo).returncode != 0


def test_secret_added_then_removed_in_a_later_commit_still_fails(tmp_path: Path) -> None:
    """The final tree is clean, but a push would still carry the secret in history."""
    repo = _repo(tmp_path)
    (repo / "new.txt").write_text(f"k = {SECRET}\n", encoding="utf-8")
    _commit_all(repo, "add")
    (repo / "new.txt").write_text("clean\n", encoding="utf-8")
    _commit_all(repo, "remove")
    assert _run(repo).returncode != 0


def test_secret_already_on_main_and_uncommitted_changes_are_not_scanned_locally(
    tmp_path: Path,
) -> None:
    """`old.txt` carries a secret on main; only this branch's commits are its own problem."""
    repo = _repo(tmp_path)
    (repo / "new.txt").write_text("clean\n", encoding="utf-8")
    _commit_all(repo)
    (repo / "uncommitted.txt").write_text(f"k = {SECRET}\n", encoding="utf-8")
    result = _run(repo)
    assert result.returncode == 0, result.stdout + result.stderr


def test_no_commits_ahead_of_main_scans_nothing(tmp_path: Path) -> None:
    result = _run(_repo(tmp_path))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "nothing to scan" in result.stdout


def test_full_sweep_flag_scans_every_tracked_file(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    assert _run(repo, LINT_SECRETS_FULL="1").returncode != 0


def test_ci_sweeps_every_tracked_file(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    assert _run(repo, CI="true").returncode != 0


def test_config_change_widens_the_scan_to_every_tracked_file(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    with (repo / ".gitleaks.toml").open("a", encoding="utf-8") as fh:
        fh.write("\n# edited\n")
    _commit_all(repo)
    assert _run(repo).returncode != 0


def test_deleted_tracked_file_does_not_break_the_sweep(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "old.txt").unlink()
    (repo / "fine.txt").write_text("ok\n", encoding="utf-8")
    result = _run(repo, LINT_SECRETS_FULL="1")
    assert result.returncode == 0, result.stdout + result.stderr


def test_sweep_leaves_out_untracked_and_ignored_content(tmp_path: Path) -> None:
    """The copy the sweep scans holds only tracked files, which is the point of the change."""
    repo = _repo(tmp_path)
    (repo / "old.txt").write_text("clean\n", encoding="utf-8")
    _commit_all(repo)
    (repo / "ignored").mkdir()
    (repo / "ignored" / "key.txt").write_text(f"k = {SECRET}\n", encoding="utf-8")
    (repo / "untracked.txt").write_text(f"k = {SECRET}\n", encoding="utf-8")
    result = _run(repo, LINT_SECRETS_FULL="1")
    assert result.returncode == 0, result.stdout + result.stderr


def test_secret_added_in_a_merge_commit_and_removed_later_still_fails(tmp_path: Path) -> None:
    """`git log -p` prints no patch for a merge unless asked, so a resolution could slip through."""
    repo = _repo(tmp_path)
    _git(repo, "checkout", "-q", "-b", "other", "main")
    (repo / "other.txt").write_text("other\n", encoding="utf-8")
    _commit_all(repo, "other")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(repo, "checkout", "-q", "topic")
    (repo / "topic.txt").write_text("topic\n", encoding="utf-8")
    _commit_all(repo, "topic")
    _git(repo, "merge", "--no-ff", "--no-commit", "origin/main")
    (repo / "resolved.txt").write_text(f"k = {SECRET}\n", encoding="utf-8")
    _commit_all(repo, "merge")
    (repo / "resolved.txt").write_text("clean\n", encoding="utf-8")
    _commit_all(repo, "drop")
    assert _run(repo).returncode != 0
