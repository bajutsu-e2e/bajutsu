"""Decide what a runner release builds, and publish it (BE-0563).

`.github/workflows/runner-release.yml` calls the subcommands in order:

- ``prepare``: each platform job compares its runner with the newest ``runner-`` release, and either
  asks for a build or downloads the previous archive.
- ``record``: after a build and its verification, writes the platform's manifest entry.
- ``assemble``: the last job turns the two entries into the manifest, the notes, and the tag.
- ``publish``: creates the release, replacing one that already holds the tag.

``archive-name`` serves the ``make runner-archive-*`` targets.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from bajutsu.common.devices.runner_protocol import ANDROID_RUNNER_PROTOCOL, IOS_RUNNER_PROTOCOL

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gh_cli

ROOT = Path(__file__).resolve().parents[1]
PLATFORMS = ("ios", "android")
TAG_PREFIX = "runner-"
MANIFEST_NAME = "bajutsu-runner-manifest.json"
ENTRY_NAME = "entry.json"

_SLUGS = {"ios": "ios-simulator", "android": "android"}
_PROTOCOLS = {"ios": IOS_RUNNER_PROTOCOL, "android": ANDROID_RUNNER_PROTOCOL}
_CONFIG_KEYS = {"ios": "driver.runner.testRunner", "android": "driver.runner.apkDir"}

# The runner sources, as the workflow's `paths:` filter lists them too (a test holds the two equal).
# The iOS list is `HASH_SOURCE_PATHS` plus `Package.resolved`, minus the library inside the app.
SOURCES = {
    "ios": (
        "Package.swift",
        "Package.resolved",
        "BajutsuKit/Runner/project.yml",
        "BajutsuKit/Runner/Host",
        "BajutsuKit/Runner/Sources",
        "BajutsuKit/Sources",
    ),
    "android": ("BajutsuAndroidUIAutomatorServer",),
}
# Globs git excludes from the lists above.
EXCLUDED = {
    "ios": ("BajutsuKit/Sources/BajutsuKit/**",),
    "android": ("BajutsuAndroidUIAutomatorServer/**/*.md",),
}

Gh = Callable[[list[str]], str]


def _gh(args: list[str]) -> str:
    try:
        return gh_cli.run(args, capture=True)
    except subprocess.CalledProcessError as exc:
        # The traceback alone says only "exit status 1", never gh's reason.
        print(exc.stderr, file=sys.stderr, end="")
        raise


def _output(args: list[str], cwd: Path = ROOT) -> str:
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def source_files(platform: str, root: Path = ROOT) -> list[str]:
    """The tracked files that decide whether *platform*'s runner changed, sorted."""
    pathspecs = [*SOURCES[platform], *(f":(exclude,glob){glob}" for glob in EXCLUDED[platform])]
    listed = _output(["git", "ls-files", "-z", "--", *pathspecs], cwd=root)
    return sorted(path for path in listed.split("\0") if path)


def source_hash(platform: str, root: Path = ROOT) -> str:
    """A hash over each source file's path and content."""
    files = source_files(platform, root)
    if not files:
        raise FileNotFoundError(f"no runner sources for {platform} under {root}")
    lines = (f"{_sha256(root / path)}  {path}\n" for path in files)
    return hashlib.sha256("".join(lines).encode()).hexdigest()


def toolchain(platform: str) -> dict[str, str]:
    """The versions of this job image that change what *platform*'s build produces."""
    if platform == "ios":
        # `xcodebuild -version` ends with `Build version 17B55`.
        return {
            "xcodeBuild": _output(["xcodebuild", "-version"]).split()[-1],
            "simulatorSdk": _output(
                ["xcodebuild", "-version", "-sdk", "iphonesimulator", "SDKVersion"]
            ),
        }
    home = os.environ.get("JAVA_HOME")
    javac = str(Path(home) / "bin/javac") if home else "javac"
    # `javac 17.0.12`; the major number alone, since Gradle and its plugins are pinned in source.
    return {"jdk": _output([javac, "-version"]).split()[-1].split(".")[0]}


def archive_name(platform: str, root: Path = ROOT) -> str:
    """`bajutsu-runner-<platform>-<commit date>-<short commit>.zip` for the checked-out commit."""
    date, commit = _commit_stamp(root)
    return f"bajutsu-runner-{_SLUGS[platform]}-{date}-{commit}.zip"


def _commit_stamp(root: Path) -> tuple[str, str]:
    stamp = _output(
        ["git", "log", "-1", "--abbrev=9", "--date=format:%Y%m%d", "--format=%cd %h"], cwd=root
    )
    date, commit = stamp.split()
    return date, commit


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _checksum_matches(archive: Path) -> bool:
    checksum = archive.with_name(f"{archive.name}.sha256")
    if not (archive.is_file() and checksum.is_file()):
        return False
    words = checksum.read_text(encoding="utf-8").split()
    return bool(words) and words[0] == _sha256(archive)


def newest_release(gh: Gh = _gh) -> str | None:
    """The tag of the newest published runner release, or None when there is none.

    A `gh` failure propagates: reading it as "no release" would publish over a history we never saw.
    """
    listed = json.loads(
        gh(["release", "list", "--limit", "100", "--json", "tagName,isDraft,publishedAt"])
    )
    runners = [r for r in listed if r["tagName"].startswith(TAG_PREFIX) and not r["isDraft"]]
    if not runners:
        return None
    return str(max(runners, key=lambda r: r["publishedAt"])["tagName"])


def prepare(
    platform: str,
    out: Path,
    *,
    current_hash: str,
    versions: dict[str, str],
    force: bool = False,
    gh: Gh = _gh,
) -> bool:
    """Whether *platform* needs a build; when it does not, put the previous archive in *out*."""
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    if force:
        return _build(platform, "a rebuild was asked for")
    tag = newest_release(gh)
    if tag is None:
        return _build(platform, "there is no earlier runner release")
    try:
        gh(["release", "download", tag, "--pattern", MANIFEST_NAME, "--dir", str(out)])
        entry = json.loads((out / MANIFEST_NAME).read_text(encoding="utf-8"))["platforms"][platform]
        name = entry["file"]
        if entry["sourceHash"] != current_hash:
            return _build(platform, f"its sources differ from {tag}")
        if entry["toolchain"] != versions:
            return _build(platform, f"its toolchain differs from {tag}: {entry['toolchain']}")
        gh(["release", "download", tag, "--pattern", f"{name}*", "--dir", str(out)])
    except (subprocess.CalledProcessError, OSError, ValueError, KeyError, TypeError) as exc:
        return _build(platform, f"{tag} could not be read: {exc!r}")
    if not _checksum_matches(out / name):
        return _build(platform, f"{name} in {tag} is missing or fails its checksum")
    (out / MANIFEST_NAME).unlink()
    _write_entry(out, {**entry, "built": False})
    print(f"{platform}: copying {name} from {tag}")
    return False


def _build(platform: str, why: str) -> bool:
    print(f"{platform}: building, because {why}")
    return True


def _write_entry(out: Path, entry: dict[str, Any]) -> None:
    (out / ENTRY_NAME).write_text(json.dumps(entry, indent=2) + "\n", encoding="utf-8")


def record(platform: str, out: Path, *, current_hash: str, versions: dict[str, str]) -> None:
    """Write the manifest entry for the archive just built into *out*."""
    name = archive_name(platform)
    if not _checksum_matches(out / name):
        raise FileNotFoundError(f"{out / name} and its checksum file are not both in place")
    _write_entry(
        out,
        {
            "file": name,
            "sourceHash": current_hash,
            "sourceCommit": _output(["git", "rev-parse", "HEAD"]),
            "toolchain": versions,
            "protocol": _PROTOCOLS[platform],
            "built": True,
        },
    )


def release_tag(root: Path = ROOT) -> str:
    """`runner-<commit date>-<short commit>`; the commit alone makes the tag unique."""
    date, commit = _commit_stamp(root)
    return f"{TAG_PREFIX}{date}-{commit}"


def assemble(dirs: dict[str, Path], out: Path, commit: str) -> bool:
    """Gather the assets, manifest, and notes into *out*; False when no platform was built.

    *commit* is the commit this run published from, which the notes name.
    """
    entries = {
        platform: json.loads((dirs[platform] / ENTRY_NAME).read_text(encoding="utf-8"))
        for platform in PLATFORMS
    }
    built = {platform: entry.pop("built") for platform, entry in entries.items()}
    if not any(built.values()):
        print("no runner changed; no release")
        return False
    assets = out / "assets"
    assets.mkdir(parents=True)
    for platform, entry in entries.items():
        archive = dirs[platform] / entry["file"]
        if not _checksum_matches(archive):
            raise ValueError(f"{archive} fails its checksum")
        shutil.copy(archive, assets)
        shutil.copy(archive.with_name(f"{archive.name}.sha256"), assets)
    manifest = {"platforms": entries}
    (assets / MANIFEST_NAME).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (out / "notes.md").write_text(release_notes(entries, built, commit), encoding="utf-8")
    return True


def release_notes(entries: dict[str, dict[str, Any]], built: dict[str, bool], commit: str) -> str:
    # GitHub links a bare commit SHA in release notes, so no repository URL is needed here.
    rows = "\n".join(
        f"| {platform} | `{entry['file']}` | `{_CONFIG_KEYS[platform]}` | {entry['protocol']} "
        f"| {'built' if built[platform] else 'copied'} | {entry['sourceCommit']} |"
        for platform, entry in entries.items()
    )
    return (
        "Prebuilt on-device runners. Unpack an archive and name it in your config.\n\n"
        f"Published from commit {commit}. A copied runner keeps the commit it was built from.\n\n"
        "| Platform | Archive | Config key | Protocol | This release | Built from |\n"
        "|---|---|---|---|---|---|\n"
        f"{rows}\n"
    )


def publish(out: Path, tag: str, target: str, gh: Gh = _gh) -> None:
    """Create the release, replacing one that already holds this tag.

    `publish` runs only when a platform was built, and the tag names the commit alone. A repeat
    on the same commit is therefore a forced or toolchain-driven rebuild whose manifest differs
    from the published one, so it supersedes that release rather than leaving it stale.
    """
    listed = json.loads(gh(["release", "list", "--limit", "100", "--json", "tagName,isDraft"]))
    if any(release["tagName"] == tag for release in listed):
        # `release create` drafts, uploads, then publishes: an interrupted run leaves the draft.
        gh(["release", "delete", tag, "--yes"])
    assets = sorted(str(path) for path in (out / "assets").iterdir())
    gh(
        [
            "release",
            "create",
            tag,
            *assets,
            "--target",
            target,
            "--title",
            tag,
            "--notes-file",
            str(out / "notes.md"),
            # A later release of Bajutsu itself keeps the "Latest" place.
            "--latest=false",
        ]
    )


def _set_output(name: str, value: str) -> None:
    print(f"{name}={value}")
    if path := os.environ.get("GITHUB_OUTPUT"):
        with Path(path).open("a", encoding="utf-8") as handle:
            handle.write(f"{name}={value}\n")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("archive-name", "prepare", "record"):
        command = commands.add_parser(name)
        command.add_argument("--platform", choices=PLATFORMS, required=True)
        if name != "archive-name":
            command.add_argument("--out", type=Path, required=True)
        if name == "prepare":
            command.add_argument("--rebuild", default="none", choices=("none", *PLATFORMS, "both"))
    assembling = commands.add_parser("assemble")
    for platform in PLATFORMS:
        assembling.add_argument(f"--{platform}", type=Path, required=True)
    assembling.add_argument("--out", type=Path, required=True)
    publishing = commands.add_parser("publish")
    publishing.add_argument("--out", type=Path, required=True)
    publishing.add_argument("--tag", required=True)
    publishing.add_argument("--target", required=True)
    args = parser.parse_args(argv)

    if args.command == "archive-name":
        print(archive_name(args.platform))
    elif args.command == "prepare":
        needed = prepare(
            args.platform,
            args.out,
            current_hash=source_hash(args.platform),
            versions=toolchain(args.platform),
            force=args.rebuild in (args.platform, "both"),
        )
        _set_output("build", str(needed).lower())
    elif args.command == "record":
        record(
            args.platform,
            args.out,
            current_hash=source_hash(args.platform),
            versions=toolchain(args.platform),
        )
    elif args.command == "assemble":
        publishing_needed = assemble(
            {"ios": args.ios, "android": args.android},
            args.out,
            _output(["git", "rev-parse", "HEAD"]),
        )
        _set_output("publish", str(publishing_needed).lower())
        _set_output("tag", release_tag())
    else:
        publish(args.out, args.tag, args.target)


if __name__ == "__main__":
    main()
