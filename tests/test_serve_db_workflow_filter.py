"""The serve-db workflow's path filter must name paths that exist.

A literal entry for a module that later became a package matched nothing, so DB-layer PRs skipped
the Postgres job silently (#2989).
"""

from __future__ import annotations

import subprocess
from fnmatch import fnmatch
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent


def _filter_entries() -> list[str]:
    workflow = yaml.safe_load((REPO / ".github/workflows/serve-db.yml").read_text())
    steps = workflow["jobs"]["changes"]["steps"]
    step = next(s for s in steps if s.get("id") == "filter")
    filters = yaml.safe_load(step["with"]["filters"])
    return [str(entry).removeprefix("!") for entry in filters["serve_db"]]


def _tracked() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files"], cwd=REPO, check=True, capture_output=True, text=True
    ).stdout
    return out.splitlines()


def test_every_serve_db_filter_entry_matches_a_tracked_file() -> None:
    tracked = _tracked()
    entries = _filter_entries()
    # A floor, so a filter restructure that leaves `_filter_entries` returning nothing fails here
    # rather than passing vacuously.
    assert len(entries) >= 9, f"only {len(entries)} filter entries checked - filter moved?"
    dead = [entry for entry in entries if not any(fnmatch(path, entry) for path in tracked)]
    assert not dead, f"serve-db path filter entries match no tracked file: {dead}"
