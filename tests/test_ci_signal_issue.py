"""Tests for `scripts/ci_signal_issue.py`, which keeps a lane's signal failures visible (BE-0561)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from scripts import ci_signal_issue as si


class FakeGh:
    """Answers the two listings the script reads and records every call."""

    def __init__(self, issues: Sequence[dict[str, Any]] = (), green: str | None = "old") -> None:
        self.issues = list(issues)
        self.green = green
        self.calls: list[list[str]] = []

    def __call__(self, args: Sequence[str]) -> str:
        self.calls.append(list(args))
        if args[:2] == ["issue", "list"]:
            return json.dumps(self.issues)
        if args[:2] == ["run", "list"]:
            return json.dumps([{"headSha": self.green}] if self.green else [])
        return ""

    def writes(self) -> list[list[str]]:
        return [c for c in self.calls if c[1] != "list"]


def _env(**results: str) -> dict[str, str]:
    return {
        "LANE": "ios",
        "WORKFLOW_FILE": "ios-e2e-signals.yml",
        "NEEDS_JSON": json.dumps({job: {"result": result} for job, result in results.items()}),
        "GITHUB_REPOSITORY": "o/r",
        "GITHUB_RUN_ID": "7",
        "GITHUB_SHA": "new",
    }


_OPEN = [{"number": 12, "title": si.issue_title("ios")}]


def _flag(call: list[str], name: str) -> str:
    return call[call.index(name) + 1]


def test_a_first_failure_opens_the_lane_issue() -> None:
    gh = FakeGh()
    assert si.report(_env(visual="failure", golden="success"), gh=gh) == "opened"
    create = gh.writes()[-1]
    assert create[:2] == ["issue", "create"]
    assert _flag(create, "--title") == si.issue_title("ios")
    assert _flag(create, "--label") == si.LABEL
    body = _flag(create, "--body")
    assert "`visual`" in body and "`golden`" not in body
    assert "https://github.com/o/r/actions/runs/7" in body
    assert "https://github.com/o/r/compare/old...new" in body


def test_a_repeated_failure_comments_on_the_open_issue() -> None:
    gh = FakeGh(issues=_OPEN)
    # A timeout surfaces as `cancelled`, so it has to count.
    assert si.report(_env(network="cancelled"), gh=gh) == "commented"
    assert [c[:3] for c in gh.writes()] == [["issue", "comment", "12"]]


def test_an_all_green_run_closes_the_issue() -> None:
    gh = FakeGh(issues=_OPEN)
    assert si.report(_env(visual="success", golden="success"), gh=gh) == "closed"
    assert [c[:3] for c in gh.writes()] == [["issue", "close", "12"]]


def test_a_partial_run_neither_closes_nor_opens() -> None:
    gh = FakeGh(issues=_OPEN)
    assert si.report(_env(visual="success", golden="skipped"), gh=gh) == "unchanged"
    assert gh.calls == []


def test_a_green_run_with_no_open_issue_writes_nothing() -> None:
    gh = FakeGh(issues=[{"number": 3, "title": si.issue_title("android")}])
    assert si.report(_env(visual="success"), gh=gh) == "unchanged"
    assert gh.writes() == []


def test_the_compare_link_needs_an_earlier_green_run() -> None:
    gh = FakeGh(green=None)
    si.report(_env(visual="failure"), gh=gh)
    assert "/compare/" not in _flag(gh.writes()[-1], "--body")


def test_the_post_merge_run_keeps_its_own_issue_and_compares_from_its_own_green_run() -> None:
    # A green nightly signal run must not close the post-merge Issue, nor the reverse.
    assert si.issue_title("ios-post-merge") != si.issue_title("ios")
    gh = FakeGh(issues=_OPEN)
    env = _env(conformance="failure") | {"LANE": "ios-post-merge", "GREEN_EVENT": "push"}
    assert si.report(env, gh=gh) == "opened"
    listing = next(c for c in gh.calls if c[:2] == ["run", "list"])
    assert _flag(listing, "--event") == "push"
