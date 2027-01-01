"""Shared ``gh`` CLI subprocess wrapper (BE-0149).

Every script that talks to GitHub through ``gh`` shares these helpers; this is the one
place that invocation lives, so a fix (retry, error formatting) lands once instead of drifting
across copies — the same reasoning that justified ``scripts/roadmap_ids.py``.
"""

from __future__ import annotations

import subprocess
from collections.abc import Sequence


def run(args: list[str], *, capture: bool = False, stdin: str | None = None) -> str:
    """Run ``gh <args>``, raising on a non-zero exit; return stdout when ``capture`` is set.

    Undecodable bytes (a job log or a comment can hold any) are replaced rather than raised.

    Args:
        stdin: Text piped to the process — how a caller hands ``gh api --input -`` a JSON body it
            cannot express as flat ``-f`` fields (a nested array, say).
    """
    result = subprocess.run(
        ["gh", *args],
        text=True,
        capture_output=capture,
        check=True,
        input=stdin,
        errors="replace",
    )
    return result.stdout if capture else ""


def output(args: Sequence[str]) -> str:
    """Run ``gh <args>`` and return stdout, raising on a non-zero exit."""
    return run(list(args), capture=True)


def run_allow_failure(args: list[str]) -> subprocess.CompletedProcess[str]:
    """Run ``gh <args>`` without raising on failure — the caller inspects ``.returncode``."""
    return subprocess.run(
        ["gh", *args], text=True, capture_output=True, check=False, errors="replace"
    )
