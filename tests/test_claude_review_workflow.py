"""Deterministic checks on the advisory review workflow's trigger and event reach (BE-0347).

BE-0347 narrows `.github/workflows/claude-review.yml` from reviewing on every push to reviewing on
open/reopen plus an explicit `@claude review` request, so that a fix-push-review cycle cannot run
unbounded. Everything else the item changes is procedure prose no test can judge; what *is*
machine-checkable is the workflow's own wiring, and each assertion below pins one way the narrowing
silently breaks:

- `synchronize` creeping back into the trigger would restore the per-push cycle;
- the prior-findings step or the review prompt staying gated to `pull_request` would leave the
  on-demand run — now the common path — without dedup or the review contract.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

WORKFLOW = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "claude-review.yml"


def _workflow() -> dict[str, Any]:
    parsed = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(parsed, dict)
    return parsed


def _triggers(doc: dict[Any, Any]) -> dict[str, Any]:
    """The `on:` block, which YAML resolves to the boolean ``True`` rather than the string "on"."""
    triggers = doc[True] if True in doc else doc["on"]
    assert isinstance(triggers, dict)
    return triggers


def _step(job: dict[str, Any], name: str) -> dict[str, Any]:
    for step in job["steps"]:
        if step.get("name") == name:
            assert isinstance(step, dict)
            return step
    raise AssertionError(f"no step named {name!r}")


def test_the_automatic_trigger_excludes_pushes() -> None:
    """A push to the PR branch must not start a review — only opening or reopening it does."""
    types = _triggers(_workflow())["pull_request"]["types"]
    assert sorted(types) == ["opened", "reopened"]


def test_the_on_demand_comment_events_still_trigger() -> None:
    """The `@claude review` path is what replaces the per-push runs, so both comment events stay."""
    triggers = _triggers(_workflow())
    assert triggers["issue_comment"]["types"] == ["created"]
    assert triggers["pull_request_review_comment"]["types"] == ["created"]


def test_the_prior_findings_step_runs_on_every_event() -> None:
    """An on-demand run without the prior findings would re-post findings already settled."""
    step = _step(_workflow()["jobs"]["review"], "Compute the review inputs (prior findings)")
    assert "github.event_name" not in step["if"]


def test_the_review_prompt_is_supplied_on_every_event() -> None:
    """An empty prompt falls through to the action's default mention handling, which would run the
    on-demand pass without the repository's contract, its severity floor, or its dedup input."""
    step = _step(_workflow()["jobs"]["review"], "Run the advisory Claude review")
    prompt = step["with"]["prompt"]
    assert "github.event_name" not in prompt
    assert ".github/claude-review-prompt.md" in prompt


def test_the_no_findings_note_follows_the_review() -> None:
    """The note must run after the review, or it compares the finding count before any were posted."""
    names = [s.get("name") for s in _workflow()["jobs"]["review"]["steps"]]
    assert names.index("Post or clear the no-findings note") > names.index(
        "Run the advisory Claude review"
    )


def test_the_no_findings_note_is_recreated_not_edited() -> None:
    """Editing in place would leave the note at its first timeline position, so the step deletes the
    marked comment and posts a fresh one; the marker is what keeps it to a single comment."""
    run = _step(_workflow()["jobs"]["review"], "Post or clear the no-findings note")["run"]
    assert "bajutsu-claude-review:no-findings" in run
    assert "-X DELETE" in run
    assert "PATCH" not in run
    # Overlapping on-demand runs both post; the post-publish sweep keeps only the newest note.
    assert "sort -n" in run


def test_the_no_findings_note_never_fails_the_advisory_job() -> None:
    """A failed cosmetic note must not turn the advisory review check red."""
    step = _step(_workflow()["jobs"]["review"], "Post or clear the no-findings note")
    assert step["continue-on-error"] is True


def test_every_finding_filter_shares_one_prefix() -> None:
    """The no-findings step subtracts two counts; a filter with its own copy of the prefix could drift
    from the others and make a pass that posted findings look like one that posted none."""
    job = _workflow()["jobs"]["review"]
    prefix = job["env"]["FINDING_PREFIX"]
    # The contract defines the prefix the reviewer emits; a reworded contract with a stale copy here
    # would make every filter match nothing and every pass look clean.
    contract = (WORKFLOW.parent.parent / "claude-review-prompt.md").read_text(encoding="utf-8")
    assert f"`{prefix} — `" in contract
    runs = [s.get("run", "") for s in job["steps"]]
    assert not any('startswith("' in run for run in runs)
    assert sum(run.count("startswith(env.FINDING_PREFIX)") for run in runs) == 3
