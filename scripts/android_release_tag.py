#!/usr/bin/env python3
"""Validate an Android library release tag before anything is uploaded (BE-0486).

Maven Central never deletes or overwrites a release, so the release job refuses a tag whose version
is not ``<major>.<minor>.<patch>``, or whose commit is not on ``main``.

Usage::

    android_release_tag.py <tag> <commit>    # prints library=<name> and version=<semver>

The two printed lines are in the shape ``$GITHUB_OUTPUT`` takes.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

LIBRARIES = ("bajutsu-android", "bajutsu-identifier-tool")
_NUMBER = r"(?:0|[1-9][0-9]*)"
_TAG = re.compile(
    rf"(?P<library>{'|'.join(LIBRARIES)})-v(?P<version>{_NUMBER}\.{_NUMBER}\.{_NUMBER})"
)


@dataclass(frozen=True)
class Release:
    """The library a tag releases, and the version it releases it as."""

    library: str
    version: str


def parse_tag(tag: str) -> Release:
    """Split a release tag into its library and version.

    Args:
        tag: The tag name, without ``refs/tags/``.

    Returns:
        The release the tag names.

    Raises:
        ValueError: The tag names no published library, or its version is not semantic.
    """
    match = _TAG.fullmatch(tag)
    if match is None:
        raise ValueError(
            f"tag {tag!r} is not <library>-v<major>.<minor>.<patch>, "
            f"with <library> one of {', '.join(LIBRARIES)}"
        )
    return Release(match["library"], match["version"])


def require_on_main(commit: str, main_ref: str = "origin/main", cwd: Path | None = None) -> None:
    """Refuse a commit that ``main`` does not contain.

    Args:
        commit: The tagged commit.
        main_ref: The ref that stands for ``main``.
        cwd: The repository to ask; the current directory when omitted.

    Raises:
        ValueError: The commit is not an ancestor of ``main_ref``, or git cannot tell.
    """
    result = subprocess.run(
        ["git", "merge-base", "--is-ancestor", commit, main_ref],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode == 1:
        raise ValueError(f"commit {commit} is not an ancestor of {main_ref}")
    if result.returncode != 0:
        raise ValueError(f"git merge-base failed: {result.stderr.strip()}")


def main(argv: list[str] | None = None) -> int:
    """Run the validation and print the release it allows."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("commit")
    args = parser.parse_args(argv)
    try:
        release = parse_tag(args.tag)
        require_on_main(args.commit)
    except ValueError as error:
        print(f"::error::{error}", file=sys.stderr)
        return 1
    print(f"library={release.library}")
    print(f"version={release.version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
