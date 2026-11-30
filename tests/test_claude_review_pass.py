"""The advisory review's pass limit: what each run covers, and when a request is skipped."""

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


def test_a_third_request_is_skipped() -> None:
    assert crp.decide(crp.Ledger(2, "aaa"), [], "bbb", "@claude review").mode == "skip"


def test_a_request_with_nothing_pushed_is_skipped() -> None:
    assert crp.decide(crp.Ledger(1, "aaa"), [], "aaa", "@claude review").mode == "skip"


def test_the_override_forces_a_full_pass_past_the_limit() -> None:
    body = "Reworked the design.\n@claude review full"
    assert crp.decide(crp.Ledger(5, "aaa"), [], "aaa", body).mode == "full"


def test_mentioning_the_override_does_not_trigger_it() -> None:
    body = "@claude review (not `@claude review full`)"
    assert crp.decide(crp.Ledger(2, "aaa"), [], "bbb", body).mode == "skip"


def test_findings_without_a_ledger_count_as_one_pass() -> None:
    plan = crp.decide(None, ["aaa", "bbb"], "ccc", "@claude review")
    assert (plan.mode, plan.count, plan.base) == ("verify", 1, "bbb")


def test_the_ledger_round_trips_and_the_newest_wins() -> None:
    bodies = [crp.ledger_body(crp.Ledger(n, f"{n}ab"), PREFIX) for n in (1, 2)]
    assert crp.parse_ledger(bodies) == crp.Ledger(2, "2ab")
    assert crp.parse_ledger(["no marker"]) is None


def test_the_ledger_comment_is_not_counted_as_a_finding() -> None:
    """Finding filters match on the prefix at the start, where the ledger has its marker."""
    assert not crp.ledger_body(crp.Ledger(1, "aaa"), PREFIX).startswith(PREFIX)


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


def _ledger_row(count: int) -> dict[str, object]:
    return {"id": 7, "body": crp.ledger_body(crp.Ledger(count, "aaa"), PREFIX)}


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
    _install(monkeypatch, tmp_path, _FakeGh([_ledger_row(2)]))
    crp.main(["plan"])
    assert "::notice::" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("mode", "expected"), [("verify", "count=2 sha=bbb"), ("skip", "count=1 sha=aaa")]
)
def test_record_posts_the_new_ledger_before_deleting_the_old(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mode: str, expected: str
) -> None:
    fake = _FakeGh([_ledger_row(1)])
    _install(
        monkeypatch, tmp_path, fake, MODE=mode, COUNT="1", BASE="aaa", HEAD_SHA="bbb", REASON="why"
    )
    crp.main(["record"])
    assert expected in fake.writes[0][-1]
    assert "DELETE" in fake.writes[1]
