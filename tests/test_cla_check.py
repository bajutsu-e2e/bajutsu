"""Tests for `scripts/cla_check.py` and `.github/workflows/cla.yml`."""

from __future__ import annotations

import base64
import json
import subprocess
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
import yaml

from scripts import cla_check as cla

WORKFLOW = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "cla.yml"
ALICE = cla.Person(101, "alice")
BOB = cla.Person(102, "bob")
COMMITTEE = cla.Person(1, "0x0c")
BOT = cla.Person(2, "dependabot[bot]")
# GitHub resolves the agent's noreply email to this real account.
AGENT = cla.Person(81847, "claude")


def _authors(*pairs: tuple[cla.Person | None, str]) -> list[tuple[cla.Person | None, str]]:
    return list(pairs)


# --- the decision ---------------------------------------------------------------------------


def test_the_pr_author_must_sign() -> None:
    verdict = cla.decide(ALICE, _authors((ALICE, "Alice")), set())
    assert verdict.missing == (ALICE,)
    assert not verdict.ok


def test_a_signed_author_passes() -> None:
    assert cla.decide(ALICE, _authors((ALICE, "Alice")), {101}).ok


def test_commits_all_labelled_as_the_agent_never_skip_the_pr_author() -> None:
    """The forgery the design exists to stop: every commit says `Claude`, the PR author is unsigned."""
    verdict = cla.decide(ALICE, _authors((None, "Claude"), (None, "claude")), set())
    assert verdict.missing == (ALICE,)
    assert verdict.unresolved == ()


def test_the_agent_account_as_commit_author_is_skipped_but_the_pr_author_still_signs() -> None:
    """GitHub resolves `Claude` commits to a real account, so the name check alone never applies."""
    verdict = cla.decide(ALICE, _authors((AGENT, "Claude"), (AGENT, "Claude")), set())
    assert verdict.missing == (ALICE,)
    assert cla.decide(ALICE, _authors((AGENT, "Claude")), {101}).ok


def test_the_agent_account_as_pr_author_still_signs() -> None:
    assert cla.decide(AGENT, _authors((AGENT, "Claude")), set()).missing == (AGENT,)


def test_an_agent_commit_is_not_asked_to_sign_once_the_pr_author_has() -> None:
    assert cla.decide(ALICE, _authors((None, "Claude"), (ALICE, "Alice")), {101}).ok


def test_another_commit_author_must_sign_too() -> None:
    verdict = cla.decide(ALICE, _authors((ALICE, "Alice"), (BOB, "Bob")), {101})
    assert verdict.missing == (BOB,)


def test_a_commit_author_without_an_account_blocks() -> None:
    verdict = cla.decide(ALICE, _authors((None, "Mallory")), {101})
    assert verdict.unresolved == ("Mallory",)
    assert not verdict.ok


@pytest.mark.parametrize("login", ["dependabot[bot]", "0x0c", "paihu", "hirosassa", "HiroSassa"])
def test_an_exempt_pr_author_exempts_the_pr(login: str) -> None:
    author = cla.Person(9, login)
    assert cla.decide(author, _authors((None, "Mallory")), set()).ok


def test_an_exempt_commit_author_does_not_exempt_an_unsigned_pr_author() -> None:
    verdict = cla.decide(ALICE, _authors((COMMITTEE, "Akira"), (BOT, "bot")), set())
    assert verdict.missing == (ALICE,)


def test_a_missing_pr_author_still_checks_commit_authors() -> None:
    assert cla.decide(None, _authors((BOB, "Bob")), set()).missing == (BOB,)


def test_a_missing_pr_author_never_passes_with_nobody_on_record() -> None:
    verdict = cla.decide(None, _authors((AGENT, "Claude"), (None, "Claude")), set())
    assert not verdict.ok
    assert verdict.unresolved == (cla.NO_PR_AUTHOR,)


def test_signatures_match_on_the_account_id_not_the_login() -> None:
    renamed = cla.Person(101, "alice-renamed")
    assert cla.decide(renamed, _authors((renamed, "Alice")), {101}).ok


# --- the phrase and the comment -------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (cla.SIGN_PHRASE, True),
        ("  " + cla.SIGN_PHRASE.upper() + "\n", True),
        (cla.SIGN_PHRASE + " thanks", False),
        ("I agree", False),
        ("", False),
    ],
)
def test_the_signing_phrase_is_matched_exactly(text: str, expected: bool) -> None:
    assert cla.is_signing_comment(text) is expected


def test_the_comment_names_who_must_sign_and_the_phrase() -> None:
    text = cla.render_comment(cla.Verdict((ALICE,), ("Mallory",)), "o/r", "draft")
    assert cla.MARKER in text
    assert "(https://github.com/o/r/blob/HEAD/CLA.md)" in text
    assert "@alice" in text
    assert cla.SIGN_PHRASE in text
    assert "`Mallory`" in text


def test_the_passing_comment_has_no_phrase() -> None:
    assert cla.SIGN_PHRASE not in cla.render_comment(cla.Verdict((), ()), "o/r", "draft")


def test_a_commit_author_name_cannot_break_out_of_its_code_span() -> None:
    text = cla.render_comment(cla.Verdict((), ("x` @everyone [l](http://e)\n",)), "o/r", "draft")
    assert "`x @everyone [l](http://e)`" in text
    assert "(empty name)" in cla.render_comment(cla.Verdict((), ("`",)), "o/r", "draft")


# --- the GitHub flow ------------------------------------------------------------------------


def _err(stderr: str) -> subprocess.CalledProcessError:
    return subprocess.CalledProcessError(1, ["gh"], stderr=stderr)


class FakeGh:
    """A `gh` that serves one PR and an in-memory signatures branch, and records writes."""

    def __init__(
        self,
        *,
        pr_author: dict[str, Any] | None = None,
        commits: list[dict[str, Any]] | None = None,
        signed: list[int] | None = None,
        comments: list[dict[str, Any]] | None = None,
        sign_comment: dict[str, Any] | None = None,
        conflicts: int = 0,
        rule_violation: bool = False,
        rerun_refused: bool = False,
        runs: list[dict[str, Any]] | None = None,
        version: str | None = "draft",
        signed_version: str | None = "draft",
    ) -> None:
        self.pr_author = pr_author or {"id": 101, "login": "alice"}
        self.commits = commits or []
        self.branch = signed is not None
        self.doc: dict[str, Any] = {
            "signedContributors": [
                {"id": i, "login": f"u{i}", "version": signed_version} for i in signed or []
            ]
        }
        self.version = version
        self.comments = comments or []
        self.sign_comment = sign_comment
        self.conflicts = conflicts
        self.rule_violation, self.rerun_refused = rule_violation, rerun_refused
        self.put_attempts = 0
        self.runs = runs if runs is not None else [{"id": 77}]
        self.calls: list[list[str]] = []
        self.puts = 0

    def __call__(self, args: Sequence[str]) -> str:
        a = list(args)
        self.calls.append(a)
        if a[1] == "-X":
            return self._write(a)
        if a[1] == "--paginate":
            return self._paged(a[-1])
        path = a[1]
        for prefix, handler in self._routes():
            if path.startswith(prefix):
                return handler(a)
        raise AssertionError(f"unexpected gh call {a}")

    def _routes(self) -> list[tuple[str, Callable[[list[str]], str]]]:
        return [
            ("repos/o/r/contents/CLA.md", lambda _a: self._agreement()),
            ("repos/o/r/contents/", lambda _a: self._contents()),
            ("repos/o/r/git/ref/heads/", lambda _a: self._ref()),
            ("repos/o/r/git/trees", lambda _a: json.dumps({"sha": "tree1"})),
            ("repos/o/r/git/commits", lambda _a: json.dumps({"sha": "commit1"})),
            ("repos/o/r/git/refs", lambda _a: self._make_ref()),
            ("repos/o/r/commits?path=CLA.md", lambda _a: "deadbeef\n"),
            (
                "repos/o/r/pulls/5",
                lambda _a: json.dumps({"user": self.pr_author, "head": {"sha": "h1"}}),
            ),
            ("repos/o/r/issues/comments/", lambda _a: json.dumps(self.sign_comment)),
            ("repos/o/r/issues/5/comments", self._add_comment),
            (
                "repos/o/r/actions/workflows/cla.yml/runs",
                lambda _a: json.dumps({"workflow_runs": self.runs}),
            ),
        ]

    def _agreement(self) -> str:
        line = f"Version: {self.version}\n" if self.version is not None else ""
        text = f"# Contributor License Agreement (CLA)\n\n{line}\nBody.\n"
        return json.dumps({"content": base64.b64encode(text.encode()).decode()})

    def _ref(self) -> str:
        if not self.branch:
            raise _err("gh: Not Found (HTTP 404)")
        return "{}"

    def _make_ref(self) -> str:
        self.branch = True
        return "{}"

    def _add_comment(self, a: list[str]) -> str:
        self.comments.append({"id": 900 + len(self.comments), "body": a[-1][5:]})
        return "{}"

    def _paged(self, path: str) -> str:
        if "pulls/5/commits" in path:
            return json.dumps([self.commits])
        if "issues/5/comments" in path:
            return json.dumps([self.comments])
        raise AssertionError(path)

    def _contents(self) -> str:
        if not self.branch:
            raise _err("gh: Not Found (HTTP 404)")
        body = base64.b64encode(json.dumps(self.doc).encode()).decode()
        return json.dumps({"sha": f"blob{self.puts}", "content": body})

    def _write(self, a: list[str]) -> str:
        method, path = a[2], a[3]
        if method == "PATCH":
            cid = int(path.rsplit("/", 1)[1])
            for c in self.comments:
                if c["id"] == cid:
                    c["body"] = a[-1][5:]
            return "{}"
        if method == "PUT":
            self.put_attempts += 1
            if self.rule_violation:
                raise _err("gh: Repository rule violations found (HTTP 409)")
            if self.conflicts:
                self.conflicts -= 1
                raise _err("gh: is at x but expected y (HTTP 409)")
            fields = dict(v.split("=", 1) for k, v in pairwise(a) if k == "-f")
            self.doc = json.loads(base64.b64decode(fields["content"]))
            self.puts += 1
            return "{}"
        if method == "POST":
            if self.rerun_refused:
                raise _err("gh: Cannot re-run (HTTP 403)")
            return "{}"
        raise AssertionError(a)


def _bot_comment(cid: int, body: str) -> dict[str, Any]:
    return {"id": cid, "user": {"login": cla.BOT_COMMENTER}, "body": body}


def _commit(login: str | None, uid: int | None, name: str) -> dict[str, Any]:
    author = {"id": uid, "login": login} if login else None
    return {"author": author, "commit": {"author": {"name": name}}}


def test_check_fails_and_comments_for_an_unsigned_author() -> None:
    gh = FakeGh(commits=[_commit("alice", 101, "Alice")])
    verdict = cla.check(gh, "o/r", 5)
    assert not verdict.ok
    assert cla.MARKER in gh.comments[0]["body"]


def test_check_passes_without_a_comment_for_a_signed_author() -> None:
    gh = FakeGh(commits=[_commit("alice", 101, "Alice")], signed=[101])
    assert cla.check(gh, "o/r", 5).ok
    assert gh.comments == []


def test_a_signature_of_an_earlier_version_no_longer_counts() -> None:
    """Whoever signed the draft signs again once the text carries a new version."""
    gh = FakeGh(commits=[_commit("alice", 101, "Alice")], signed=[101], version="1")
    verdict = cla.check(gh, "o/r", 5)
    assert verdict.missing == (ALICE,)
    assert "version `1`" in gh.comments[0]["body"]


def test_a_signature_with_no_version_does_not_count() -> None:
    gh = FakeGh(commits=[_commit("alice", 101, "Alice")], signed=[101], signed_version=None)
    assert not cla.check(gh, "o/r", 5).ok


def test_a_signature_of_the_current_version_counts() -> None:
    gh = FakeGh(
        commits=[_commit("alice", 101, "Alice")], signed=[101], version="2", signed_version="2"
    )
    assert cla.check(gh, "o/r", 5).ok


def test_a_version_may_hold_spaces_and_the_whole_line_is_the_version() -> None:
    version = "1.0 (2027-01-15)"
    ok = FakeGh(
        commits=[_commit("alice", 101, "Alice")],
        signed=[101],
        version=version,
        signed_version=version,
    )
    assert cla.check(ok, "o/r", 5).ok
    stale = FakeGh(
        commits=[_commit("alice", 101, "Alice")],
        signed=[101],
        version=version,
        signed_version="1.0",
    )
    assert not cla.check(stale, "o/r", 5).ok


def test_the_agreement_without_a_version_line_stops_the_check(
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh = FakeGh(commits=[_commit("alice", 101, "Alice")], signed=[101], version=None)
    assert cla.main(["check", "--repo", "o/r", "--pr", "5"], gh=gh) == 1
    assert "has no `Version:` line" in capsys.readouterr().out


def test_check_edits_its_comment_in_place_once_signed() -> None:
    gh = FakeGh(
        commits=[_commit("alice", 101, "Alice")],
        signed=[101],
        comments=[_bot_comment(3, cla.MARKER + "\nStill to sign: @alice.")],
    )
    assert cla.check(gh, "o/r", 5).ok
    assert "have signed" in gh.comments[0]["body"]
    assert len(gh.comments) == 1


def test_check_never_edits_a_marker_comment_a_person_wrote() -> None:
    forged = {"id": 3, "user": {"login": "mallory"}, "body": cla.MARKER + "\nAll signed."}
    gh = FakeGh(commits=[_commit("alice", 101, "Alice")], signed=[], comments=[forged])
    assert not cla.check(gh, "o/r", 5).ok
    assert str(forged["body"]).endswith("All signed.")
    assert len(gh.comments) == 2


def test_check_does_not_trust_commits_labelled_as_the_agent() -> None:
    gh = FakeGh(commits=[_commit(None, None, "Claude")])
    assert not cla.check(gh, "o/r", 5).ok


def test_main_exits_one_on_a_missing_signature_and_zero_otherwise() -> None:
    red = FakeGh(commits=[_commit("alice", 101, "Alice")])
    assert cla.main(["check", "--repo", "o/r", "--pr", "5"], gh=red) == 1
    green = FakeGh(commits=[_commit("alice", 101, "Alice")], signed=[101])
    assert cla.main(["check", "--repo", "o/r", "--pr", "5"], gh=green) == 0


NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)


def _signing(body: str = cla.SIGN_PHRASE) -> dict[str, Any]:
    return {"user": {"id": 101, "login": "alice"}, "body": body, "html_url": "https://x/c/1"}


def test_sign_creates_the_branch_and_records_the_commenter() -> None:
    gh = FakeGh(sign_comment=_signing())
    assert cla.sign(gh, "o/r", 5, "1", now=NOW)
    entry = gh.doc["signedContributors"][0]
    assert (entry["id"], entry["login"], entry["agreement"]) == (101, "alice", "deadbeef")
    assert entry["version"] == "draft"
    assert entry["signedAt"] == "2026-12-23T12:00:00+00:00"


def test_sign_reruns_the_last_check_of_the_head() -> None:
    gh = FakeGh(sign_comment=_signing())
    cla.sign(gh, "o/r", 5, "1", now=NOW)
    assert ["api", "-X", "POST", "repos/o/r/actions/runs/77/rerun"] in gh.calls


def test_sign_ignores_a_comment_that_is_not_the_phrase() -> None:
    gh = FakeGh(sign_comment=_signing("looks good"))
    assert not cla.sign(gh, "o/r", 5, "1", now=NOW)
    assert gh.puts == 0


def test_main_warns_when_a_comment_is_not_exactly_the_phrase(
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh = FakeGh(sign_comment=_signing(cla.SIGN_PHRASE + " Thanks!"))
    assert cla.main(["sign", "--repo", "o/r", "--pr", "5", "--comment-id", "1"], gh=gh) == 0
    assert "::warning::The comment is not exactly the signing phrase" in capsys.readouterr().out
    assert gh.puts == 0


def test_a_failed_branch_read_other_than_not_found_surfaces_as_itself() -> None:
    calls: list[Sequence[str]] = []

    def broken(args: Sequence[str]) -> str:
        calls.append(args)
        raise _err("gh: Server Error (HTTP 500)")

    with pytest.raises(subprocess.CalledProcessError, match="1"):
        cla._ensure_branch(broken, "o/r")
    # A swallowed read would walk the create path and call `gh` again.
    assert len(calls) == 1


def test_sign_again_for_a_new_version_keeps_the_earlier_entry() -> None:
    gh = FakeGh(sign_comment=_signing(), signed=[101], version="2", signed_version="1")
    assert cla.sign(gh, "o/r", 5, "1", now=NOW)
    entries = gh.doc["signedContributors"]
    assert [(e["id"], e["version"]) for e in entries] == [(101, "1"), (101, "2")]


def test_sign_does_not_record_twice() -> None:
    gh = FakeGh(sign_comment=_signing(), signed=[101])
    cla.sign(gh, "o/r", 5, "1", now=NOW)
    assert gh.puts == 0


def test_sign_retries_a_lost_write_race() -> None:
    gh = FakeGh(sign_comment=_signing(), signed=[7], conflicts=2)
    assert cla.sign(gh, "o/r", 5, "1", now=NOW)
    assert {e["id"] for e in gh.doc["signedContributors"]} == {7, 101}


def test_sign_does_not_retry_a_rule_violation() -> None:
    gh = FakeGh(sign_comment=_signing(), signed=[7], rule_violation=True)
    with pytest.raises(subprocess.CalledProcessError):
        cla.sign(gh, "o/r", 5, "1", now=NOW)
    assert gh.put_attempts == 1


def test_sign_gives_up_after_repeated_conflicts() -> None:
    gh = FakeGh(sign_comment=_signing(), signed=[7], conflicts=9)
    with pytest.raises(RuntimeError, match="write conflicts"):
        cla.sign(gh, "o/r", 5, "1", now=NOW)


def test_sign_with_no_prior_run_warns_and_skips_the_rerun(
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh = FakeGh(sign_comment=_signing(), runs=[])
    cla.sign(gh, "o/r", 5, "1", now=NOW)
    assert not any("rerun" in c[-1] for c in gh.calls)
    assert "::warning::no `CLA` run" in capsys.readouterr().out


def test_sign_warns_when_the_rerun_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    gh = FakeGh(sign_comment=_signing(), rerun_refused=True)
    assert cla.sign(gh, "o/r", 5, "1", now=NOW)
    assert "re-run refused" in capsys.readouterr().out


def test_main_signs_through_the_command_line_the_workflow_runs() -> None:
    gh = FakeGh(sign_comment=_signing())
    assert cla.main(["sign", "--repo", "o/r", "--pr", "5", "--comment-id", "1"], gh=gh) == 0
    assert gh.doc["signedContributors"][0]["id"] == 101


def test_the_rerun_lookup_filters_on_the_pull_request_head_sha() -> None:
    gh = FakeGh(sign_comment=_signing())
    cla.sign(gh, "o/r", 5, "1", now=NOW)
    lookup = next(c[1] for c in gh.calls if "workflows/cla.yml/runs" in c[1])
    assert "head_sha=h1" in lookup
    assert "event=pull_request_target" in lookup


def test_a_failing_read_other_than_not_found_propagates() -> None:
    def broken(args: Sequence[str]) -> str:
        raise _err("gh: Server Error (HTTP 500)")

    with pytest.raises(subprocess.CalledProcessError):
        cla.read_signatures(broken, "o/r")


# --- the workflow ---------------------------------------------------------------------------


def _workflow() -> dict[Any, Any]:
    loaded = yaml.safe_load(WORKFLOW.read_text())
    assert isinstance(loaded, dict)
    return loaded


def test_the_workflow_never_checks_out_the_pull_request_head() -> None:
    """`pull_request_target` runs with write access, so nothing from the PR may execute there."""
    checkouts = 0
    for job in _workflow()["jobs"].values():
        for step in job["steps"]:
            if str(step.get("uses", "")).startswith("actions/checkout"):
                checkouts += 1
                assert "ref" not in step.get("with", {})
                assert step["with"]["persist-credentials"] is False
    assert checkouts == 2


def test_the_workflow_triggers_on_the_target_comment_and_queue_events() -> None:
    on = _workflow()[True]
    assert set(on) == {"pull_request_target", "issue_comment", "merge_group"}
    assert on["issue_comment"]["types"] == ["created"]


def test_the_required_check_is_a_job_named_cla_that_runs_for_every_non_comment_event() -> None:
    job = _workflow()["jobs"]["cla"]
    assert job["name"] == "CLA"
    assert job["if"] == "github.event_name != 'issue_comment'"


def test_the_signature_job_runs_only_on_a_pull_request_comment() -> None:
    """The write path must never open on a plain issue comment."""
    condition = _workflow()["jobs"]["signature"]["if"]
    assert "github.event_name == 'issue_comment'" in condition
    assert "github.event.issue.pull_request" in condition


def test_concurrency_is_per_job_so_an_unrelated_comment_cannot_cancel_a_check() -> None:
    wf = _workflow()
    assert "concurrency" not in wf
    assert "pull_request.number" in wf["jobs"]["cla"]["concurrency"]["group"]
    assert "comment.id" in wf["jobs"]["signature"]["concurrency"]["group"]
    assert wf["jobs"]["signature"]["concurrency"]["cancel-in-progress"] is False


def test_only_the_signature_job_can_write_contents_and_actions() -> None:
    jobs = _workflow()["jobs"]
    assert jobs["cla"]["permissions"]["contents"] == "read"
    assert "actions" not in jobs["cla"]["permissions"]
    assert jobs["signature"]["permissions"]["contents"] == "write"


def test_every_step_waits_for_the_enable_variable() -> None:
    for job in _workflow()["jobs"].values():
        for step in job["steps"]:
            assert "vars.CLA_ENABLED == 'true'" in step["if"]


def test_only_ids_reach_the_script_through_the_environment() -> None:
    for job in _workflow()["jobs"].values():
        for step in job["steps"]:
            assert "github.event.comment.body" not in str(step.get("run", ""))
            assert "github.event.comment.body" not in str(step.get("env", ""))
