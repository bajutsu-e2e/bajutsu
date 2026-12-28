"""Tests for scripts/android_release_tag.py (BE-0486)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from scripts import android_release_tag as release_tag


@pytest.mark.parametrize(
    ("tag", "library", "version"),
    [
        ("bajutsu-android-v0.1.0", "bajutsu-android", "0.1.0"),
        ("bajutsu-identifier-tool-v10.2.33", "bajutsu-identifier-tool", "10.2.33"),
    ],
)
def test_parse_tag_splits_library_and_version(tag: str, library: str, version: str) -> None:
    assert release_tag.parse_tag(tag) == release_tag.Release(library, version)


@pytest.mark.parametrize(
    "tag",
    [
        "bajutsu-android-v0.1",
        "bajutsu-android-v0.1.0.1",
        "bajutsu-android-v01.0.0",
        "bajutsu-android-v0.1.0-SNAPSHOT",
        "bajutsu-android-v0.1.0\n",
        "bajutsu-android-0.1.0",
        "bajutsu-ios-v0.1.0",
        "v0.1.0",
    ],
)
def test_parse_tag_rejects_anything_else(tag: str) -> None:
    with pytest.raises(ValueError, match="is not <library>"):
        release_tag.parse_tag(tag)


def _git(repo: Path, *args: str) -> str:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    done = subprocess.run(
        ["git", *identity, *args], cwd=repo, capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> tuple[Path, str, str]:
    """A repository with one commit on ``main`` and one on a side branch."""
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", "on main")
    on_main = _git(tmp_path, "rev-parse", "HEAD")
    _git(tmp_path, "switch", "-q", "-c", "side")
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", "off main")
    return tmp_path, on_main, _git(tmp_path, "rev-parse", "HEAD")


def test_require_on_main_accepts_an_ancestor(repo: tuple[Path, str, str]) -> None:
    path, on_main, _ = repo
    release_tag.require_on_main(on_main, "main", path)


def test_require_on_main_rejects_a_commit_outside_main(repo: tuple[Path, str, str]) -> None:
    path, _, off_main = repo
    with pytest.raises(ValueError, match="not an ancestor"):
        release_tag.require_on_main(off_main, "main", path)


def test_require_on_main_fails_when_git_cannot_tell(repo: tuple[Path, str, str]) -> None:
    path, on_main, _ = repo
    with pytest.raises(ValueError, match="merge-base failed"):
        release_tag.require_on_main(on_main, "no-such-ref", path)


def test_main_prints_the_github_output_lines(
    repo: tuple[Path, str, str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path, on_main, _ = repo
    _git(path, "update-ref", "refs/remotes/origin/main", on_main)
    monkeypatch.chdir(path)
    assert release_tag.main(["bajutsu-android-v0.1.0", on_main]) == 0
    assert capsys.readouterr().out == "library=bajutsu-android\nversion=0.1.0\n"


def test_main_reports_a_bad_tag(capsys: pytest.CaptureFixture[str]) -> None:
    assert release_tag.main(["bajutsu-android-v1", "HEAD"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("::error::")
