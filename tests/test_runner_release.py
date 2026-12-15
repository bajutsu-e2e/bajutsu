"""scripts/runner_release.py: what a runner release builds, copies, and publishes (BE-0563)."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from bajutsu.common.devices.runner_protocol import ANDROID_RUNNER_PROTOCOL
from bajutsu.common.platform_lifecycle.environments._bundled_runner import HASH_SOURCE_PATHS
from bajutsu.common.platform_lifecycle.environments.xcuitest import _RUNNER_STARTUP_TIMEOUT_ENV
from scripts import runner_release as release

_ROOT = Path(__file__).resolve().parents[1]
_VERSIONS = {"jdk": "17"}


def _tracked(*pathspecs: str) -> set[str]:
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--", *pathspecs],
        cwd=_ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return {path for path in listed.split("\0") if path}


# --- the source lists ---


def test_the_ios_list_derives_from_the_bundled_runners_hashed_paths() -> None:
    expected = {
        path
        for path in _tracked(*HASH_SOURCE_PATHS, "Package.resolved")
        if not path.startswith("BajutsuKit/Sources/BajutsuKit/")
    }
    assert set(release.source_files("ios")) == expected


def test_the_android_list_leaves_out_markdown_alone() -> None:
    expected = {p for p in _tracked("BajutsuAndroidUIAutomatorServer") if not p.endswith(".md")}
    assert set(release.source_files("android")) == expected


def test_the_workflows_path_filter_matches_the_scripts_lists() -> None:
    workflow = yaml.safe_load(
        (_ROOT / ".github/workflows/runner-release.yml").read_text(encoding="utf-8")
    )
    # YAML reads the bare `on:` key as the boolean true.
    paths = workflow[True]["push"]["paths"]
    expected = []
    for platform in release.PLATFORMS:
        expected += [
            source if (_ROOT / source).is_file() else f"{source}/**"
            for source in release.SOURCES[platform]
        ]
        expected += [f"!{glob}" for glob in release.EXCLUDED[platform]]
    assert paths == expected


def test_the_ios_check_waits_as_long_for_a_cold_runner_as_the_e2e_lane() -> None:
    def load(name: str) -> Any:
        return yaml.safe_load((_ROOT / ".github/workflows" / name).read_text(encoding="utf-8"))

    key = _RUNNER_STARTUP_TIMEOUT_ENV
    assert load("runner-release.yml")["jobs"]["ios"]["env"][key] == load("ios-e2e.yml")["env"][key]


def test_the_source_hash_follows_content_and_ignores_excluded_files(tmp_path: Path) -> None:
    server = tmp_path / "BajutsuAndroidUIAutomatorServer"
    server.mkdir()
    (server / "build.gradle.kts").write_text("one")
    (server / "README.md").write_text("one")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    before = release.source_hash("android", tmp_path)
    (server / "README.md").write_text("two")
    assert release.source_hash("android", tmp_path) == before
    (server / "build.gradle.kts").write_text("two")
    assert release.source_hash("android", tmp_path) != before


def test_a_platform_with_no_sources_is_an_error(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    with pytest.raises(FileNotFoundError):
        release.source_hash("android", tmp_path)


# --- build or copy ---

_NAME = "bajutsu-runner-android-20260101-abc.zip"


def _entry(**overrides: Any) -> dict[str, Any]:
    return {
        "file": _NAME,
        "sourceHash": "same",
        "sourceCommit": "abc",
        "toolchain": _VERSIONS,
        "protocol": 1,
        **overrides,
    }


class _Releases:
    """A fake `gh` holding releases as `{tag: {asset name: bytes}}`."""

    def __init__(self, releases: dict[str, dict[str, bytes]] | None = None) -> None:
        self.releases = releases or {}
        self.created: list[list[str]] = []
        self.drafts: set[str] = set()
        self.deleted: list[str] = []

    def __call__(self, args: list[str]) -> str:
        verb = args[1]
        if verb == "list":
            return json.dumps(
                [
                    {
                        "tagName": tag,
                        "isDraft": tag in self.drafts,
                        "publishedAt": f"2026-01-{n:02}",
                    }
                    for n, tag in enumerate(self.releases, start=1)
                ]
            )
        if verb == "create":
            self.created.append(args)
            return ""
        if verb == "delete":
            self.deleted.append(args[2])
            return ""
        tag, pattern, out = args[2], args[4], Path(args[6])
        found = {
            name: data
            for name, data in self.releases[tag].items()
            if (name.startswith(pattern[:-1]) if pattern.endswith("*") else name == pattern)
        }
        if not found:
            raise subprocess.CalledProcessError(1, args)
        for name, data in found.items():
            (out / name).write_bytes(data)
        return ""


def _published(entry: dict[str, Any], archive: bytes = b"zip") -> _Releases:
    digest = hashlib.sha256(b"zip").hexdigest()
    return _Releases(
        {
            "runner-20260101-abc-1": {
                release.MANIFEST_NAME: json.dumps({"platforms": {"android": entry}}).encode(),
                _NAME: archive,
                f"{_NAME}.sha256": f"{digest}  {_NAME}\n".encode(),
            }
        }
    )


def _prepare(tmp_path: Path, gh: _Releases, **kwargs: Any) -> bool:
    return release.prepare(
        "android",
        tmp_path / "out",
        current_hash="same",
        versions=_VERSIONS,
        gh=gh,
        **kwargs,
    )


def test_an_unchanged_runner_is_copied_with_its_own_entry(tmp_path: Path) -> None:
    assert _prepare(tmp_path, _published(_entry())) is False
    out = tmp_path / "out"
    assert sorted(p.name for p in out.iterdir()) == [_NAME, f"{_NAME}.sha256", "entry.json"]
    assert json.loads((out / "entry.json").read_text()) == {**_entry(), "built": False}


@pytest.mark.parametrize(
    "gh",
    [
        _Releases(),
        _Releases({"v1.0.0": {}}),
        _Releases({"runner-20260101-abc-1": {}}),
        _published(_entry(sourceHash="other")),
        _published(_entry(toolchain={"jdk": "21"})),
        _published(_entry(), archive=b"corrupt"),
        _published(_entry(file="bajutsu-runner-android-gone.zip")),
    ],
    ids=["none", "no-runner-tag", "no-manifest", "sources", "toolchain", "checksum", "missing"],
)
def test_a_platform_is_built(tmp_path: Path, gh: _Releases) -> None:
    assert _prepare(tmp_path, gh) is True


def test_a_forced_rebuild_asks_github_nothing(tmp_path: Path) -> None:
    def refuse(args: list[str]) -> str:
        raise AssertionError(args)

    assert release.prepare(
        "android", tmp_path, current_hash="same", versions={}, force=True, gh=refuse
    )


def test_the_newest_runner_release_wins(tmp_path: Path) -> None:
    assert (
        release.newest_release(_Releases({"runner-a": {}, "runner-b": {}, "v2": {}})) == "runner-b"
    )


def test_a_failed_listing_is_not_read_as_no_release() -> None:
    def broken(args: list[str]) -> str:
        raise subprocess.CalledProcessError(1, args)

    with pytest.raises(subprocess.CalledProcessError):
        release.newest_release(broken)


# --- assemble and publish ---


def _platform_dir(tmp_path: Path, platform: str, *, built: bool) -> Path:
    out = tmp_path / platform
    out.mkdir()
    name = f"bajutsu-runner-{platform}.zip"
    (out / name).write_bytes(b"zip")
    (out / f"{name}.sha256").write_text(f"{hashlib.sha256(b'zip').hexdigest()}  {name}\n")
    (out / "entry.json").write_text(json.dumps({**_entry(file=name), "built": built}))
    return out


def _assemble(tmp_path: Path, *, ios: bool, android: bool) -> tuple[bool, Path]:
    dirs = {
        "ios": _platform_dir(tmp_path, "ios", built=ios),
        "android": _platform_dir(tmp_path, "android", built=android),
    }
    return release.assemble(dirs, tmp_path / "release"), tmp_path / "release"


def test_nothing_built_means_no_release(tmp_path: Path) -> None:
    publish, out = _assemble(tmp_path, ios=False, android=False)
    assert publish is False
    assert not out.exists()


def test_a_release_holds_both_archives_and_says_which_was_built(tmp_path: Path) -> None:
    publish, out = _assemble(tmp_path, ios=True, android=False)
    assert publish is True
    assert sorted(p.name for p in (out / "assets").iterdir()) == [
        "bajutsu-runner-android.zip",
        "bajutsu-runner-android.zip.sha256",
        "bajutsu-runner-ios.zip",
        "bajutsu-runner-ios.zip.sha256",
        release.MANIFEST_NAME,
    ]
    manifest = json.loads((out / "assets" / release.MANIFEST_NAME).read_text())
    assert set(manifest["platforms"]) == {"ios", "android"}
    assert "built" not in manifest["platforms"]["ios"]
    notes = (out / "notes.md").read_text()
    assert "`driver.runner.testRunner` | 1 | built |" in notes
    assert "`driver.runner.apkDir` | 1 | copied |" in notes


def test_publish_creates_the_release_without_taking_latest(tmp_path: Path) -> None:
    _, out = _assemble(tmp_path, ios=True, android=True)
    gh = _Releases()
    release.publish(out, "runner-x-1", "sha", gh=gh)
    (created,) = gh.created
    assert created[:3] == ["release", "create", "runner-x-1"]
    assert "--latest=false" in created
    assert str(out / "assets" / release.MANIFEST_NAME) in created


def test_publish_replaces_a_published_release_with_the_same_tag(tmp_path: Path) -> None:
    _, out = _assemble(tmp_path, ios=True, android=True)
    gh = _Releases({"runner-x-1": {}})
    release.publish(out, "runner-x-1", "sha", gh=gh)
    assert gh.deleted == ["runner-x-1"]
    assert len(gh.created) == 1


def test_publish_replaces_a_draft_an_interrupted_run_left(tmp_path: Path) -> None:
    _, out = _assemble(tmp_path, ios=True, android=True)
    gh = _Releases({"runner-x-1": {}})
    gh.drafts.add("runner-x-1")
    release.publish(out, "runner-x-1", "sha", gh=gh)
    assert gh.deleted == ["runner-x-1"]
    assert len(gh.created) == 1


def test_a_gh_failure_shows_the_reason_gh_gave(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def refuse(args: list[str], **_: Any) -> str:
        raise subprocess.CalledProcessError(1, args, stderr="HTTP 403: not allowed\n")

    monkeypatch.setattr("scripts.runner_release.gh_cli.run", refuse)
    with pytest.raises(subprocess.CalledProcessError):
        release.newest_release()
    assert "HTTP 403" in capsys.readouterr().err


# --- names and entries ---


def test_the_archive_and_tag_names_carry_the_commit() -> None:
    assert release.archive_name("ios").startswith("bajutsu-runner-ios-simulator-20")
    tag = release.release_tag()
    assert tag.startswith("runner-20")
    assert tag.count("-") == 2


def test_record_writes_a_built_entry(tmp_path: Path) -> None:
    name = release.archive_name("android")
    (tmp_path / name).write_bytes(b"zip")
    (tmp_path / f"{name}.sha256").write_text(f"{hashlib.sha256(b'zip').hexdigest()}  {name}\n")
    release.record("android", tmp_path, current_hash="h", versions=_VERSIONS)
    entry = json.loads((tmp_path / "entry.json").read_text())
    assert (entry["file"], entry["sourceHash"], entry["built"]) == (name, "h", True)
    assert entry["protocol"] == ANDROID_RUNNER_PROTOCOL


def test_record_refuses_a_missing_archive(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        release.record("android", tmp_path, current_hash="h", versions=_VERSIONS)


@pytest.mark.parametrize(
    ("platform", "answers", "versions"),
    [
        (
            "ios",
            ["Xcode 26.1\nBuild version 17B55", "26.1"],
            {"xcodeBuild": "17B55", "simulatorSdk": "26.1"},
        ),
        ("android", ["javac 17.0.12"], {"jdk": "17"}),
    ],
)
def test_the_toolchain_versions_are_read(
    monkeypatch: pytest.MonkeyPatch, platform: str, answers: list[str], versions: dict[str, str]
) -> None:
    replies = iter(answers)
    monkeypatch.setattr(release, "_output", lambda *a, **k: next(replies))
    assert release.toolchain(platform) == versions
