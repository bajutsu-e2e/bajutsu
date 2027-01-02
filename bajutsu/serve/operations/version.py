"""Serve endpoints reporting bajutsu's own version and Git checkout identity (BE-0272)."""

from __future__ import annotations

import functools
from pathlib import Path
from typing import Any

from bajutsu import __version__
from bajutsu.common.run_identity.git import build_commit, run_git

# Anchor the Git reads at bajutsu's own package directory, not the process CWD. A bound
# `github:` config repoints serve's CWD at the config's checkout cache, so reading Git there
# would report the *config's* commit — the "which build of the tool" vs "where the config came
# from" conflation this badge exists to dispel. The package dir is always the tool's own source,
# so `git` walks up to the checkout serving the page (or finds none, for a pip-installed copy).
_REPO_ANCHOR = Path(__file__).resolve().parent


def _git(*args: str, anchor: Path | None = None) -> str | None:
    """Run a read-only `git` command anchored at bajutsu's source, or None on any failure.

    A missing `git`, a non-checkout install, or a non-zero exit all collapse to None so the
    caller simply omits the field.
    """
    out = run_git(_REPO_ANCHOR if anchor is None else anchor, *args)
    if out is None or out.returncode != 0:
        return None
    return out.stdout.strip()


def server_version() -> tuple[Any, int]:
    """The running server's own version string — always available, never sensitive (BE-0272)."""
    return {"version": __version__}, 200


def server_checkout(anchor: Path | None = None) -> tuple[Any, int]:
    """bajutsu's checkout identity: short commit SHA, branch name, dirty flag, and source (BE-0272).

    Read fresh per request so a serve left running while its checkout is edited stays accurate.
    Git detection is the primary source and runs first, unchanged; only when it finds no checkout
    does the build-time `BAJUTSU_BUILD_COMMIT` fall back in (BE-0277), for a self-hosted Docker
    image that ships no `.git`. `source` names where `commit` came from ("git" / "build-arg"), or
    is None when neither yields one — a build-arg value has no branch or dirty-tree concept, so
    those stay their "unknown" defaults rather than fabricating a clean-checkout look.
    *anchor* is the directory Git is read from; bajutsu's own package directory when None.

    admin-gated by the caller (`authz`): a branch name routinely encodes an in-progress BE slug.
    """
    git = _git if anchor is None else functools.partial(_git, anchor=anchor)
    commit = git("rev-parse", "--short", "HEAD")
    if commit is None:  # not a Git checkout — fall back to a build-time embedded commit, if any
        embedded = build_commit()
        if embedded:
            return {
                "commit": embedded,
                "branch": None,
                "dirty": None,
                "source": "build-arg",
            }, 200
        return {"commit": None, "branch": None, "dirty": False, "source": None}, 200
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    if branch == "HEAD":  # detached HEAD — "HEAD" is not a branch name, so report none
        branch = None
    # A failed status read → None (unknown), not False: `dirty`'s job is to flag attention-worthy
    # state, so reporting "clean" when the read itself failed (e.g. a stale index.lock from a
    # concurrent git op) is the wrong default — match commit/branch, which stay None on a failure.
    status = git("status", "--porcelain")
    dirty = bool(status) if status is not None else None
    return {"commit": commit, "branch": branch, "dirty": dirty, "source": "git"}, 200
