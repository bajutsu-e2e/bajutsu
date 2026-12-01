"""The advisory review's passes: what each run covers, and when a request is skipped."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

_MODULE_PATH = Path(__file__).resolve().parent.parent / "scripts" / "claude_review_pass.py"
_spec = importlib.util.spec_from_file_location("claude_review_pass", _MODULE_PATH)
assert _spec and _spec.loader
crp = importlib.util.module_from_spec(_spec)
# Registered before execution: the dataclasses look their own module up while being built.
sys.modules[_spec.name] = crp
_spec.loader.exec_module(crp)

PREFIX = "🤖 **Claude Code**"


def test_the_first_run_reviews_everything() -> None:
    assert crp.decide(None, [], "aaa", "").mode == "full"


def test_the_second_run_verifies_only_what_changed() -> None:
    plan = crp.decide(crp.Ledger(1, "aaa"), [], "bbb", "@claude review")
    assert (plan.mode, plan.base) == ("verify", "aaa")


def test_a_later_request_verifies_again() -> None:
    plan = crp.decide(crp.Ledger(5, "aaa"), [], "bbb", "@claude review")
    assert (plan.mode, plan.base) == ("verify", "aaa")


def test_a_request_with_nothing_pushed_is_skipped() -> None:
    assert crp.decide(crp.Ledger(1, "aaa"), [], "aaa", "@claude review").mode == "skip"


def test_the_override_forces_a_full_pass() -> None:
    body = "Reworked the design.\n@claude review full"
    assert crp.decide(crp.Ledger(5, "aaa"), [], "aaa", body).mode == "full"


def test_mentioning_the_override_does_not_trigger_it() -> None:
    body = "@claude review (not `@claude review full`)"
    assert crp.decide(crp.Ledger(2, "aaa"), [], "bbb", body).mode == "verify"


def test_findings_without_a_ledger_count_as_one_pass() -> None:
    plan = crp.decide(None, ["aaa", "bbb"], "ccc", "@claude review")
    assert (plan.mode, plan.count, plan.base) == ("verify", 1, "bbb")


def test_the_ledger_round_trips_and_the_newest_wins() -> None:
    bodies = [crp.status_body(crp.Ledger(n, f"{n}ab"), PREFIX, "done") for n in (1, 2)]
    assert crp.parse_ledger(bodies) == crp.Ledger(2, "2ab")
    assert crp.parse_ledger(["no marker"]) is None


def test_the_ledger_comment_is_not_counted_as_a_finding() -> None:
    """Finding filters match on the prefix at the start, where the ledger has its marker."""
    assert not crp.status_body(crp.Ledger(1, "aaa"), PREFIX, "done").startswith(PREFIX)


def test_a_verification_pass_forbids_unchanged_lines() -> None:
    text = crp.scope_section(crp.Plan("verify", 1, "aaa"), has_delta=True)
    assert "nothing on unchanged lines" in text
    assert str(crp.DELTA_PATH) in text


def test_a_verification_pass_without_a_delta_narrows_by_severity_alone() -> None:
    """The reviewer cannot tell which lines changed, so it must not be told to skip unchanged ones."""
    text = crp.scope_section(crp.Plan("verify", 1, "aaa"), has_delta=False)
    assert "whole pull request diff is in scope" in text
    assert "unchanged lines" not in text
    assert "no prose-quality findings" in text


class _FakeGh:
    """Stands in for the ``gh`` CLI, recording the calls that would change the pull request."""

    def __init__(
        self,
        ledgers: list[dict[str, object]],
        findings: list[dict[str, object]] | None = None,
        diff_status: int = 0,
    ) -> None:
        self.ledgers = ledgers
        self.findings = findings or []
        self.diff_status = diff_status
        self.writes: list[list[str]] = []

    def run(self, args: list[str], *, capture: bool = False, stdin: str | None = None) -> str:
        if args[:2] == ["pr", "view"]:
            return "bbb\n"
        if "--paginate" in args:
            rows = self.ledgers if "/issues/" in args[2] else self.findings
            return "\n".join(json.dumps(row) for row in rows)
        self.writes.append(args)
        return ""

    def run_allow_failure(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        if "DELETE" in args:
            self.writes.append(args)
        return subprocess.CompletedProcess(args, self.diff_status, "diff --git\n", "")


def _ledger_row(count: int, sha: str = "aaa") -> dict[str, object]:
    return {"id": 7, "body": crp.status_body(crp.Ledger(count, sha), PREFIX, "done")}


def _install(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fake: _FakeGh, **extra: str) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(crp.gh_cli, "run", fake.run)
    monkeypatch.setattr(crp.gh_cli, "run_allow_failure", fake.run_allow_failure)
    output = tmp_path / "out"
    env = {
        "REPO": "o/r",
        "PR": "1",
        "FINDING_PREFIX": PREFIX,
        "GITHUB_OUTPUT": str(output),
        "RUN_ID": "42",
        "RUN_URL": "https://example.test/run/42",
        **extra,
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("COMMENT_BODY", raising=False)
    return output


def test_plan_writes_the_delta_for_a_verification_pass(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    output = _install(monkeypatch, tmp_path, _FakeGh([_ledger_row(1)]))
    crp.main(["plan"])
    assert "mode=verify\n" in output.read_text(encoding="utf-8")
    assert (tmp_path / crp.DELTA_PATH).read_text(encoding="utf-8") == "diff --git\n"


def test_plan_survives_a_delta_that_cannot_be_fetched(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    finding: dict[str, object] = {"body": f"{PREFIX} — issue", "sha": "aaa"}
    output = _install(monkeypatch, tmp_path, _FakeGh([], [finding], diff_status=1))
    crp.main(["plan"])
    assert "changes since commit aaa could not be fetched" in output.read_text(encoding="utf-8")
    assert not (tmp_path / crp.DELTA_PATH).exists()


def test_plan_reports_a_skipped_request(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _install(monkeypatch, tmp_path, _FakeGh([_ledger_row(2, "bbb")]))
    crp.main(["plan"])
    assert "::notice::" in capsys.readouterr().out


def _body_of(call: list[str]) -> str:
    return call[-1].removeprefix("body=")


def test_plan_marks_one_status_comment_as_in_progress(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    note: dict[str, object] = {"id": 3, "body": "<!-- bajutsu-claude-review:no-findings -->\nold"}
    fake = _FakeGh([note, _ledger_row(1)])
    _install(monkeypatch, tmp_path, fake)
    crp.main(["plan"])
    posted, *deleted = fake.writes
    assert crp.parse_ledger([_body_of(posted)]) == crp.Ledger(1, "aaa", "42")
    assert "🔄 **Review in progress**" in posted[-1]
    assert [call[-1].rsplit("/", 1)[1] for call in deleted] == ["3", "7"]


def test_a_skipped_request_posts_nothing_in_progress(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = _FakeGh([_ledger_row(2, "bbb")])
    _install(monkeypatch, tmp_path, fake)
    crp.main(["plan"])
    assert fake.writes == []


def _report(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fake: _FakeGh, **extra: str
) -> list[list[str]]:
    env = {
        "MODE": "verify",
        "COUNT": "1",
        "BASE": "aaa",
        "HEAD_SHA": "bbb",
        "REASON": "why",
        "OUTCOME": "success",
        "FINDING_COUNT": "0",
        **extra,
    }
    _install(monkeypatch, tmp_path, fake, **env)
    crp.main(["report"])
    return fake.writes


def _running_row(run_id: str) -> dict[str, object]:
    ledger = crp.Ledger(1, "aaa", run_id)
    return {"id": 7, "body": crp.status_body(ledger, PREFIX, f"in progress {run_id}")}


@pytest.mark.parametrize(
    ("outcome", "ledger", "phrase"),
    [
        ("success", crp.Ledger(2, "bbb"), "no new findings"),
        ("failure", crp.Ledger(1, "aaa"), "did not finish"),
        ("cancelled", crp.Ledger(1, "aaa"), "did not finish"),
    ],
)
def test_report_reposts_the_status_comment_with_the_outcome(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    outcome: str,
    ledger: object,
    phrase: str,
) -> None:
    writes = _report(monkeypatch, tmp_path, _FakeGh([_running_row("42")]), OUTCOME=outcome)
    assert len(writes) == 2
    assert "DELETE" in writes[1]
    assert crp.parse_ledger([_body_of(writes[0])]) == ledger
    assert phrase in writes[0][-1]


def test_report_counts_the_findings_this_run_added(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    finding: dict[str, object] = {"body": f"{PREFIX} — issue", "sha": "bbb"}
    writes = _report(monkeypatch, tmp_path, _FakeGh([_running_row("42")], [finding]))
    assert "1 new finding(s)" in writes[0][-1]


@pytest.mark.parametrize(
    ("outcome", "new", "mark"),
    [("success", 0, "✅ "), ("success", 2, "⛔️ "), ("failure", 0, "")],
)
def test_the_status_line_is_marked_by_its_state(outcome: str, new: int, mark: str) -> None:
    assert crp.outcome_line(outcome, "bbb", new, new, "url").startswith(f"{mark}**")


def test_report_keeps_showing_another_run_in_progress(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    writes = _report(monkeypatch, tmp_path, _FakeGh([_running_row("99")]))
    assert crp.parse_ledger([_body_of(writes[0])]) == crp.Ledger(2, "bbb", "99")
    assert "in progress 99" in writes[0][-1]


def test_report_posts_a_skipped_request_before_deleting_the_old(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = _FakeGh([_ledger_row(1)])
    writes = _report(monkeypatch, tmp_path, fake, MODE="skip", OUTCOME="skipped")
    assert crp.parse_ledger([_body_of(writes[0])]) == crp.Ledger(1, "aaa")
    assert "Request skipped" in writes[0][-1]
    assert "DELETE" in writes[1]


def test_a_skip_leaves_another_run_in_progress(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A skipped request must not replace the status comment of a review still running."""
    fake = _FakeGh([_running_row("99")])
    assert _report(monkeypatch, tmp_path, fake, MODE="skip", OUTCOME="skipped") == []


def test_report_creates_the_comment_when_none_was_posted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    writes = _report(monkeypatch, tmp_path, _FakeGh([]), MODE="full", COUNT="0", BASE="")
    assert crp.parse_ledger([_body_of(writes[0])]) == crp.Ledger(1, "bbb")


def test_a_failed_first_run_still_gets_a_full_pass() -> None:
    assert crp.decide(crp.Ledger(0, ""), ["aaa"], "bbb", "@claude review").mode == "full"
