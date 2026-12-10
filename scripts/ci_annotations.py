"""Read a check run's annotations and name the cause they carry (BE-0579).

The jobs API reports a superseded run, a `timeout-minutes` kill, and a hosted-runner capacity
failure alike as `cancelled`; only the annotation GitHub leaves on the check run tells them apart.
This is the one place that read lives, so the three scripts that classify a cancelled job share it.
Standard library only, so a workflow step can run it on the runner's system `python3`.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable, Sequence
from typing import Any

Gh = Callable[[Sequence[str]], str]

TIMEOUT_ANNOTATION = "exceeded the maximum execution time"
# GitHub's wording when no hosted runner picked the job up; the job never starts, so it has no log.
CAPACITY_ANNOTATION = "not acquired by Runner"

_ESCAPES_FLAG = "--allow-escape-sequences"


def gh_api(gh: Gh, args: Sequence[str]) -> str:
    """`gh api <args>`, retrying once with the escape flag when a newer `gh` refuses the output.

    Job output holds terminal escapes, which a newer `gh` refuses. Pass the flag only on that
    refusal: an older `gh` rejects it as unknown.
    """
    try:
        return gh(["api", *args])
    except subprocess.CalledProcessError as exc:
        if _ESCAPES_FLAG not in (exc.stderr or ""):
            raise
        return gh(["api", _ESCAPES_FLAG, *args])


def messages(gh: Gh, repo: str, job_id: Any) -> str | None:
    """Every annotation message of the job's check run, or `None` when they cannot be read.

    `None` is not the same as an empty string: callers take it as "cause unknown" and fall back to
    the ordinary cancellation, and the stderr line says why.
    """
    try:
        return gh_api(gh, [f"repos/{repo}/check-runs/{job_id}/annotations", "--jq", ".[].message"])
    except subprocess.CalledProcessError:
        print(f"job {job_id}: annotations unreadable", file=sys.stderr)
        return None


def timed_out(gh: Gh, repo: str, job_id: Any) -> bool:
    """Whether a cancelled job was killed by its `timeout-minutes` rather than superseded.

    The jobs API reports both as `cancelled`; only the timeout leaves an annotation on the check
    run, so an unreadable annotation leaves the job taken as superseded.
    """
    found = messages(gh, repo, job_id)
    return found is not None and TIMEOUT_ANNOTATION in found
