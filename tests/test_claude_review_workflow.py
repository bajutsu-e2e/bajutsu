"""Deterministic checks on the advisory review workflow's trigger and event reach (BE-0347).

The workflow reviews on open/reopen, on every push, and on an explicit `@claude review` request.
What is machine-checkable is the workflow's own wiring, and each assertion below pins one way it
silently breaks:

- a missing `synchronize` would leave the fix for a finding unreviewed;
- a wrong concurrency group would let a review of a stale head keep running after a push, or let an
  unrelated comment cancel one;
- the pass plan (which also lists the prior findings) or the review prompt gated to `pull_request`
  would leave the on-demand run without dedup or the review contract.

bagu generates the workflow (`workflow:review` in `.bagu/config.toml`); these checks pin the
properties Bajutsu relies on, whatever the kit's template does next.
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


def test_the_automatic_trigger_includes_pushes() -> None:
    """Every push to the PR branch is reviewed, so a fix for a finding is reviewed too."""
    types = _triggers(_workflow())["pull_request"]["types"]
    assert sorted(types) == ["opened", "reopened", "synchronize"]


def test_a_push_cancels_the_running_review() -> None:
    """One group per PR, cancelled by pull-request events only, and set on the job: a workflow-level
    group would let a comment the job's ``if:`` skips displace a running or waiting review."""
    doc = _workflow()
    assert "concurrency" not in doc
    concurrency = doc["jobs"]["review"]["concurrency"]
    assert concurrency["group"] == (
        "ai-review-${{ github.event.pull_request.number || github.event.issue.number }}"
    )
    assert concurrency["cancel-in-progress"] == "${{ github.event_name == 'pull_request' }}"


def test_the_on_demand_comment_events_still_trigger() -> None:
    """The `@claude review` path is a fork PR's only review, so both comment events stay."""
    triggers = _triggers(_workflow())
    assert triggers["issue_comment"]["types"] == ["created"]
    assert triggers["pull_request_review_comment"]["types"] == ["created"]


def test_the_prior_findings_step_runs_on_every_event() -> None:
    """An on-demand run without the prior findings would re-post findings already settled."""
    step = _step(_workflow()["jobs"]["review"], "Plan the review pass")
    assert "github.event_name" not in step["if"]
    assert "review_ledger.py plan" in step["run"]


def test_the_review_prompt_is_supplied_on_every_event() -> None:
    """An empty prompt falls through to the action's default mention handling, which would run the
    on-demand pass without the repository's contract, its severity floor, or its dedup input."""
    step = _step(_workflow()["jobs"]["review"], "Run the advisory review")
    prompt = step["with"]["prompt"]
    assert "github.event_name" not in prompt
    assert ".claude-review/contract.md" in prompt


def test_the_contract_is_assembled_before_the_review_reads_it() -> None:
    """The reviewer may read only `.claude-review/`, so the contract has to be written there first,
    from the trusted default-branch checkout."""
    job = _workflow()["jobs"]["review"]
    names = [s.get("name") for s in job["steps"]]
    assemble = names.index("Assemble the review contract")
    assert names.index("Check out the default branch (trusted)") < assemble
    assert assemble < names.index("Run the advisory review")
    run = _step(job, "Assemble the review contract")["run"]
    assert "review_ledger.py contract --out .claude-review/contract.md" in run


def test_the_status_report_follows_the_review_whatever_its_result() -> None:
    """Without ``always()`` a failed review would stay shown as in progress."""
    job = _workflow()["jobs"]["review"]
    names = [s.get("name") for s in job["steps"]]
    assert names.index("Report the review status") > names.index("Run the advisory review")
    step = _step(job, "Report the review status")
    assert step["if"].startswith("always()")
    assert step["env"]["OUTCOME"] == "${{ steps.review.outcome }}"
    assert _step(job, "Run the advisory review")["id"] == "review"


def test_the_status_comment_never_fails_the_advisory_job() -> None:
    """A failed status comment must not turn the advisory review check red."""
    step = _step(_workflow()["jobs"]["review"], "Report the review status")
    assert step["continue-on-error"] is True


def test_only_the_status_script_comments_on_the_pull_request() -> None:
    """A second step posting its own note would bring back several status comments."""
    runs = [s.get("run", "") for s in _workflow()["jobs"]["review"]["steps"]]
    assert not any("issues/$PR/comments" in run for run in runs)


def test_every_finding_filter_shares_one_prefix() -> None:
    """A step with its own copy of the prefix could drift from the ledger's."""
    job = _workflow()["jobs"]["review"]
    prefix = job["env"]["FINDING_PREFIX"]
    # The contract defines the prefix the reviewer emits; a reworded contract with a stale copy here
    # would make every filter match nothing and every pass look clean.
    core = WORKFLOW.parent.parent / "bagu" / "review" / "core.md"
    assert f"`{prefix} — `" in core.read_text(encoding="utf-8")
    runs = [s.get("run", "") for s in job["steps"]]
    assert not any(prefix in run for run in runs)


def test_the_review_prompt_stays_advisory() -> None:
    """Prime directive 1: the reviewer is told it is no merge gate. The red job comes from the
    deterministic thread count, never from the model's own verdict, and the job keeps the name the
    contributor docs give it."""
    job = _workflow()["jobs"]["review"]
    assert job["name"] == "ai review"
    assert "your verdict is not a gate" in _step(job, "Run the advisory review")["with"]["prompt"]


def test_an_unresolved_finding_turns_the_job_red() -> None:
    """`review.fail_on_findings`: the last step fails while a finding thread is open, even when the
    review itself was skipped, and never when the run was cancelled by a newer push."""
    job = _workflow()["jobs"]["review"]
    step = job["steps"][-1]
    assert step["name"] == "Fail while a review finding is unresolved"
    assert "always()" in step["if"] and "!= 'cancelled'" in step["if"]
    assert "--unresolved" in step["run"] and "exit 1" in step["run"]
    assert "pipefail" in step["run"]
    assert step["env"]["PR"]
    # Without the prefix filter the step counts every unresolved thread, human ones included.
    assert "FINDING_PREFIX" in step["run"]
