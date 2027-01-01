"""GitHub Actions integration for `bajutsu run`.

Active only inside Actions (`GITHUB_ACTIONS` set). Emits an `::error::` workflow command
for each failed scenario (shown inline on the PR / in the run log) and appends a PASS/FAIL
table to the job summary (`$GITHUB_STEP_SUMMARY`). A scenario a cancel stopped is a `::warning::`
instead, since no check judged it. A no-op everywhere else.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from bajutsu.common.cancellation import is_cancelled_failure
from bajutsu.common.orchestrator import RunResult


def _one_line(text: str) -> str:
    """Collapse whitespace — an annotation message must be a single line."""
    return " ".join(text.split())


def emit(
    results: list[RunResult],
    report: Path,
    env: Mapping[str, str] | None = None,
    echo: Callable[[str], None] = print,
    ok: bool | None = None,
    unconfirmed: Sequence[tuple[str, str]] = (),
    cancelled: bool = False,
) -> bool:
    """Emit annotations + a job summary when running in GitHub Actions.

    *ok* overrides the verdict line when the run's own verdict differs from the scenario counts,
    as a rerun with a not-found cell does (BE-0531). *unconfirmed* holds the (cell, reason) pairs such a
    rerun could not run: each is an error annotation and counts as a failure in the summary.
    *cancelled* says the run is red only because it was cancelled (`run_cancelled`), so the verdict
    line reads CANCELLED.

    Returns whether anything was emitted (False outside Actions, so callers can stay quiet
    locally)."""
    env = os.environ if env is None else env
    if not env.get("GITHUB_ACTIONS"):
        return False
    total = len(results) + len(unconfirmed)
    passed = sum(1 for r in results if r.ok)
    for r in results:
        if not r.ok:
            level = "warning" if is_cancelled_failure(r.failure) else "error"
            echo(f"::{level} title=bajutsu: {r.scenario}::{_one_line(r.failure or 'failed')}")
    for name, why in unconfirmed:
        echo(f"::error title=bajutsu: {name}::{_one_line(why)}")
    summary = env.get("GITHUB_STEP_SUMMARY")
    if summary:
        green = passed == total if ok is None else ok
        verdict = "PASS" if green else "CANCELLED" if cancelled else "FAIL"
        rows = [
            f"## bajutsu — {verdict} ({passed}/{total})",
            "",
            "| | scenario | reason |",
            "|---|---|---|",
        ]
        for r in results:
            reason = "" if r.ok else _one_line(r.failure or "").replace("|", "\\|")
            mark = "✅" if r.ok else "⊘" if is_cancelled_failure(r.failure) else "❌"
            rows.append(f"| {mark} | {r.scenario} | {reason} |")
        rows += [f"| ❌ | {name} | {_one_line(why)} |" for name, why in unconfirmed]
        rows += ["", f"Report: `{report}`"]
        with Path(summary).open("a", encoding="utf-8") as handle:
            handle.write("\n".join(rows) + "\n")
    return True
