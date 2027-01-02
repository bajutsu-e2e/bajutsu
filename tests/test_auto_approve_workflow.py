"""The automatic approval lane: which pull requests qualify, and what keeps the rest human (BE-0593).

The eligibility rule lives in `auto-approve.yml`, because the workflow checks out no code. These
tests run its two scripts as GitHub would, with only `gh` replaced, and pin the wiring that keeps
the approver App's key away from a pull request.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

_ROOT = Path(__file__).resolve().parent.parent
_WORKFLOW = _ROOT / ".github" / "workflows" / "auto-approve.yml"
_CODEOWNERS = _ROOT / ".github" / "CODEOWNERS"

_REPO = "bajutsu-e2e/bajutsu"
_HEAD = "a" * 40
_OLD = "b" * 40
_APP = "bajutsu-approver-bot[bot]"

# Answers the two reads from files and records each write, one line per call.
_FAKE_GH = """#!/usr/bin/env bash
case "$*" in
  "pr merge"*) echo "$*" >> "$FAKE_DIR/merges"; [[ -z "$MERGE_FAILS" ]] ;;
  *asCodeOwner*) [[ "$OWNED" != error ]] && echo "$OWNED" ;;
  "api graphql"*) echo "$3 $4" >> "$FAKE_DIR/folds"; [[ "$4" != "id=R_404" ]] ;;
  *"--method"*) echo "$*" >> "$FAKE_DIR/writes"; [[ "$*" != *"/404"* ]] ;;
  *"/comments"*) [[ -z "$NO_COMMENTS" ]] && cat "$FAKE_DIR/comments.json" ;;
  *"/contents/.github/CODEOWNERS?ref=main") [[ -z "$NO_RULES" ]] && cat "$RULES" ;;
  *"/files"*) cat "$FAKE_DIR/files.json" ;;
  *"/reviews"*) cat "$FAKE_DIR/reviews.json" ;;
  *) cat "$FAKE_DIR/pr.json" ;;
esac
"""


def _workflow() -> dict[Any, Any]:
    parsed = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(parsed, dict)
    return parsed


def _run_scripts(job: str) -> list[str]:
    return [s["run"] for s in _workflow()["jobs"][job]["steps"] if "run" in s]


def _pull(**changes: Any) -> dict[str, Any]:
    pull: dict[str, Any] = {
        "state": "open",
        "draft": False,
        "title": "fix(run): honour the selector index",
        "author_association": "MEMBER",
        "base": {"ref": "main"},
        "head": {"sha": _HEAD, "repo": {"full_name": _REPO}},
        "labels": [{"name": "topic:dev-infra"}],
    }
    return pull | changes


def _review(review_id: int, *, commit: str = _HEAD, **changes: Any) -> dict[str, Any]:
    review: dict[str, Any] = {
        "id": review_id,
        "node_id": f"R_{review_id}",
        "user": {"login": _APP},
        "state": "APPROVED",
        "commit_id": commit,
    }
    return review | changes


def _execute(
    tmp_path: Path, job: str, *, script: int = -1, **env: str
) -> subprocess.CompletedProcess[str]:
    """Run one of the job's scripts, its last by default."""
    gh = tmp_path / "gh"
    gh.write_text(_FAKE_GH, encoding="utf-8")
    gh.chmod(0o755)
    return subprocess.run(
        # The flags GitHub gives a step that names no shell.
        ["bash", "-e", "-c", _run_scripts(job)[script]],
        env={
            "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
            "FAKE_DIR": str(tmp_path),
            "GITHUB_OUTPUT": str(tmp_path / "output"),
            "APPROVER_SLUG": _workflow()["env"]["APPROVER_SLUG"],
            "NOTE_MARKER": _workflow()["env"]["NOTE_MARKER"],
            "REPO": _REPO,
            "PR": "7",
            **env,
        },
        capture_output=True,
        text=True,
        check=False,
    )


def _decide(
    tmp_path: Path,
    pull: dict[str, Any],
    *pages: list[dict[str, Any]],
    enabled: str = "true",
    event: str = "edited",
) -> dict[str, str]:
    """The approval half of the job's outputs."""
    outputs = _outputs(tmp_path, pull, *pages, enabled=enabled, event=event)
    return {name: outputs[name] for name in ("action", "reviews", "earlier")}


def _outputs(
    tmp_path: Path,
    pull: dict[str, Any],
    *pages: list[dict[str, Any]],
    enabled: str = "true",
    event: str = "edited",
    owned: str = "false",
    comments: tuple[dict[str, Any], ...] | None = (),
    files: tuple[dict[str, str], ...] = (),
    rules: str | None = None,
) -> dict[str, str]:
    """The job's outputs, without the head once it matches the pull request's.

    `rules` stands in for the `CODEOWNERS` text on `main`, and an empty one fails that read.
    """
    if rules:
        (tmp_path / "rules").write_text(rules, encoding="utf-8")
    (tmp_path / "files.json").write_text(json.dumps([list(files)]), encoding="utf-8")
    (tmp_path / "comments.json").write_text(json.dumps([list(comments or ())]), encoding="utf-8")
    (tmp_path / "pr.json").write_text(json.dumps(pull), encoding="utf-8")
    (tmp_path / "reviews.json").write_text(json.dumps(list(pages) or [[]]), encoding="utf-8")
    result = _execute(
        tmp_path,
        "decide",
        ENABLED=enabled,
        EVENT_ACTION=event,
        OWNED=owned,
        NO_COMMENTS="1" if comments is None else "",
        NO_RULES="1" if rules == "" else "",
        RULES=str(tmp_path / "rules" if rules else _CODEOWNERS),
    )
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "writes").exists()
    lines = (tmp_path / "output").read_text(encoding="utf-8").splitlines()
    outputs = dict(line.split("=", 1) for line in lines)
    head = outputs.pop("head")
    assert head == pull["head"]["sha"]
    return outputs


def _writes(tmp_path: Path) -> list[str]:
    path = tmp_path / "writes"
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


@pytest.mark.parametrize(
    "title",
    [
        "feat(run): add a step",
        "fix(run): stop a leak",
        "chore(deps): bump a package",
        "refactor(run): split a module",
        "test(run): pin a retry",
        "perf(run): cache a lookup",
        "[BE-0593] feat(ci): approve by rule",
    ],
)
@pytest.mark.parametrize("association", ["OWNER", "MEMBER", "COLLABORATOR"])
def test_an_eligible_pull_request_is_approved(tmp_path: Path, title: str, association: str) -> None:
    pull = _pull(title=title, author_association=association)
    assert _decide(tmp_path, pull) == {"action": "approve", "reviews": "", "earlier": ""}


_INELIGIBLE = {
    "closed": {"state": "closed"},
    "draft": {"draft": True},
    "other base": {"base": {"ref": "release"}},
    "fork": {"head": {"sha": _HEAD, "repo": {"full_name": "someone/bajutsu"}}},
    "deleted fork": {"head": {"sha": _HEAD, "repo": None}},
    "outside author": {"author_association": "CONTRIBUTOR"},
    "docs title": {"title": "docs(run): describe a step"},
    "ci title": {"title": "ci(gate): add a step"},
    "type named later in the title": {"title": "ci(gate): run fix(run): twice"},
    "type without a scope": {"title": "feat: add a step"},
    "type as a prefix of another word": {"title": "feature(run): add a step"},
    "malformed id": {"title": "[BE-59] feat(run): add a step"},
    "opt-out label": {"labels": [{"name": "bug"}, {"name": "no-automerge"}]},
    "accepted coverage drop": {"labels": [{"name": "accept-coverage-drop"}]},
}


@pytest.mark.parametrize("changes", _INELIGIBLE.values(), ids=_INELIGIBLE.keys())
def test_each_unmet_condition_withholds_and_withdraws(
    tmp_path: Path, changes: dict[str, Any]
) -> None:
    pull = _pull(**changes)
    assert _decide(tmp_path, pull) == {"action": "none", "reviews": "", "earlier": ""}
    (tmp_path / "output").unlink()
    assert _decide(tmp_path, pull, [_review(11)]) == {
        "action": "dismiss",
        "reviews": "11",
        "earlier": "",
    }


def test_a_codeowners_path_withholds_and_withdraws(tmp_path: Path) -> None:
    """An approval beside the note would read as a verdict the code-owner review has yet to give."""
    assert _outputs(tmp_path, _pull(), owned="true")["action"] == "none"
    (tmp_path / "output").unlink()
    held = _outputs(tmp_path, _pull(), [_review(1)], owned="true", event="synchronize")
    assert (held["action"], held["reviews"]) == ("dismiss", "1")


def test_a_failed_read_of_the_review_requests_still_approves(tmp_path: Path) -> None:
    assert _outputs(tmp_path, _pull(), owned="error")["action"] == "approve"


@pytest.mark.parametrize("enabled", ["", "false", "TRUE"])
def test_the_lane_is_off_unless_the_variable_is_true(tmp_path: Path, enabled: str) -> None:
    assert _decide(tmp_path, _pull(), enabled=enabled)["action"] == "none"


def test_a_withdrawal_covers_every_page_and_only_the_apps_live_approvals(tmp_path: Path) -> None:
    decided = _decide(
        tmp_path,
        _pull(draft=True),
        [_review(1, commit=_OLD), _review(2, user={"login": "a-human"})],
        [_review(3, state="DISMISSED"), _review(4)],
    )
    assert decided == {"action": "dismiss", "reviews": "1 4", "earlier": ""}


def test_the_head_is_approved_once(tmp_path: Path) -> None:
    assert _decide(tmp_path, _pull(), [_review(1)])["action"] == "none"


def test_a_new_push_is_approved_again(tmp_path: Path) -> None:
    assert _decide(tmp_path, _pull(), [_review(1, commit=_OLD)])["action"] == "approve"


def test_a_human_approval_does_not_stand_in_for_the_apps(tmp_path: Path) -> None:
    reviews = [_review(1, user={"login": "a-human"})]
    assert _decide(tmp_path, _pull(), reviews)["action"] == "approve"


def test_a_push_back_to_an_approved_commit_is_approved_again(tmp_path: Path) -> None:
    """`require_last_push_approval` asks for a review newer than the push, whatever its commit."""
    assert _decide(tmp_path, _pull(), [_review(1)], event="synchronize")["action"] == "approve"


@pytest.mark.parametrize(("decided", "code"), [("2", 0), ("1", 1)])
def test_a_rerun_of_the_approval_alone_is_refused(tmp_path: Path, decided: str, code: int) -> None:
    result = _execute(tmp_path, "act", script=0, DECIDED_ATTEMPT=decided, ATTEMPT="2")
    assert result.returncode == code


def test_the_approval_uses_the_decisions_head_and_attempt() -> None:
    jobs = _workflow()["jobs"]
    assert jobs["decide"]["outputs"]["head"] == "${{ steps.decide.outputs.head }}"
    assert jobs["decide"]["outputs"]["attempt"] == "${{ github.run_attempt }}"
    first, *_, last = jobs["act"]["steps"]
    assert first["env"]["DECIDED_ATTEMPT"] == "${{ needs.decide.outputs.attempt }}"
    assert first["env"]["ATTEMPT"] == "${{ github.run_attempt }}"
    assert last["env"]["HEAD_SHA"] == "${{ needs.decide.outputs.head }}"


def test_the_rule_reads_the_switch_and_the_event_action() -> None:
    """The other tests inject both values, so only this pins the expressions behind them."""
    (rule,) = _workflow()["jobs"]["decide"]["steps"]
    assert rule["env"]["ENABLED"] == "${{ vars.AUTO_APPROVE_ENABLED }}"
    assert rule["env"]["EVENT_ACTION"] == "${{ github.event.action }}"


def test_the_approval_is_pinned_to_the_judged_commit(tmp_path: Path) -> None:
    result = _execute(
        tmp_path,
        "act",
        APP_SLUG="bajutsu-approver-bot",
        ACTION="approve",
        REVIEWS="",
        HEAD_SHA=_HEAD,
    )
    assert result.returncode == 0, result.stderr
    (write,) = _writes(tmp_path)
    assert f"--method POST repos/{_REPO}/pulls/7/reviews " in write
    assert "event=APPROVE" in write
    assert f"commit_id={_HEAD}" in write
    assert "body=" not in write


def test_a_new_approval_folds_every_earlier_review_of_the_app(tmp_path: Path) -> None:
    pages = (
        [_review(1, commit=_OLD), _review(2, user={"login": "octocat"})],
        [_review(3, commit=_OLD, state="DISMISSED")],
    )
    assert _decide(tmp_path, _pull(), *pages, event="synchronize") == {
        "action": "approve",
        "reviews": "",
        "earlier": "R_1 R_3",
    }
    last = _workflow()["jobs"]["act"]["steps"][-1]
    assert last["env"]["EARLIER"] == "${{ needs.decide.outputs.earlier }}"
    assert _workflow()["jobs"]["decide"]["outputs"]["earlier"] == (
        "${{ steps.decide.outputs.earlier }}"
    )


def test_only_the_last_few_earlier_reviews_are_folded(tmp_path: Path) -> None:
    reviews = [_review(n, commit=_OLD) for n in range(1, 8)]
    decided = _decide(tmp_path, _pull(), reviews[:4], reviews[4:], event="synchronize")
    assert decided["earlier"] == "R_3 R_4 R_5 R_6 R_7"


def test_a_failed_fold_neither_stops_the_rest_nor_fails_the_approval(tmp_path: Path) -> None:
    result = _execute(
        tmp_path,
        "act",
        APP_SLUG="bajutsu-approver-bot",
        ACTION="approve",
        REVIEWS="",
        EARLIER="R_404 R_3",
        HEAD_SHA=_HEAD,
    )
    assert result.returncode == 0, result.stderr
    assert "::warning::could not fold the earlier review R_404" in result.stdout
    assert len(_writes(tmp_path)) == 1
    folds = (tmp_path / "folds").read_text(encoding="utf-8").splitlines()
    assert folds == ["-f id=R_404", "-f id=R_3"]


def _approve(tmp_path: Path, *, merge_fails: bool = False) -> subprocess.CompletedProcess[str]:
    return _execute(
        tmp_path,
        "act",
        APP_SLUG="bajutsu-approver-bot",
        ACTION="approve",
        REVIEWS="",
        HEAD_SHA=_HEAD,
        MERGE_FAILS="1" if merge_fails else "",
    )


def _merges(tmp_path: Path) -> list[str]:
    path = tmp_path / "merges"
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def test_an_approval_also_enables_auto_merge_on_the_judged_commit(tmp_path: Path) -> None:
    result = _approve(tmp_path)
    assert result.returncode == 0, result.stderr
    assert _merges(tmp_path) == [
        f"pr merge 7 --repo {_REPO} --auto --merge --match-head-commit {_HEAD}"
    ]


def test_auto_merge_is_enabled_before_the_approval_lands() -> None:
    """GitHub refuses auto-merge on a pull request that can already merge."""
    script = _run_scripts("act")[-1]
    assert script.index("gh pr merge") < script.index("event=APPROVE")


def test_a_failed_auto_merge_does_not_fail_the_approval(tmp_path: Path) -> None:
    result = _approve(tmp_path, merge_fails=True)
    assert result.returncode == 0, result.stderr
    assert "::warning::could not enable auto-merge" in result.stdout
    assert len(_writes(tmp_path)) == 1


@pytest.mark.parametrize("action", ["none", "dismiss"])
def test_only_an_approval_enables_auto_merge(tmp_path: Path, action: str) -> None:
    result = _execute(
        tmp_path,
        "act",
        APP_SLUG="bajutsu-approver-bot",
        ACTION=action,
        REVIEWS="1" if action == "dismiss" else "",
        HEAD_SHA=_HEAD,
    )
    assert result.returncode == 0, result.stderr
    assert _merges(tmp_path) == []


def test_the_opt_out_label_disarms_auto_merge_with_the_withdrawal(tmp_path: Path) -> None:
    held = _pull(labels=[{"name": "no-automerge"}])
    assert _outputs(tmp_path, held, [_review(1)])["disarm"] == "true"
    result = _execute(
        tmp_path,
        "act",
        APP_SLUG="bajutsu-approver-bot",
        ACTION="dismiss",
        REVIEWS="1",
        DISARM="true",
        HEAD_SHA=_HEAD,
    )
    assert result.returncode == 0, result.stderr
    assert _merges(tmp_path) == [f"pr merge 7 --repo {_REPO} --disable-auto"]


def test_a_failed_disarm_still_withdraws_the_approval(tmp_path: Path) -> None:
    result = _execute(
        tmp_path,
        "act",
        APP_SLUG="bajutsu-approver-bot",
        ACTION="dismiss",
        REVIEWS="1",
        DISARM="true",
        MERGE_FAILS="1",
        HEAD_SHA=_HEAD,
    )
    assert result.returncode == 0, result.stderr
    assert "::warning::could not disable auto-merge" in result.stdout
    assert len(_writes(tmp_path)) == 1


@pytest.mark.parametrize(
    "pull",
    [_pull(title="docs: reword a page"), _pull(draft=True)],
    ids=["another reason", "a draft"],
)
def test_another_reason_leaves_auto_merge_armed(tmp_path: Path, pull: dict[str, Any]) -> None:
    assert _outputs(tmp_path, pull, [_review(1)])["disarm"] == "false"


def test_the_label_alone_disarms_nothing_without_an_approval_to_withdraw(tmp_path: Path) -> None:
    held = _pull(labels=[{"name": "no-automerge"}])
    assert _outputs(tmp_path, held)["disarm"] == "false"


def test_the_disarm_decision_reaches_the_act_job() -> None:
    jobs = _workflow()["jobs"]
    assert jobs["decide"]["outputs"]["disarm"] == "${{ steps.decide.outputs.disarm }}"
    assert jobs["act"]["steps"][-1]["env"]["DISARM"] == "${{ needs.decide.outputs.disarm }}"


def _note(tmp_path: Path, pull: dict[str, Any], **options: Any) -> tuple[str, str, str]:
    outputs = _outputs(tmp_path, pull, **options)
    return outputs["note_action"], outputs["note"], outputs["comment"]


def _comment(body: str, login: str = _APP) -> dict[str, Any]:
    return {"id": 31, "user": {"login": login}, "body": body}


@pytest.mark.parametrize(
    ("changes", "owned", "who", "why"),
    [
        ({}, "true", "a steering-committee", "it changes a path in `CODEOWNERS`"),
        ({"title": "docs(run): x"}, "false", "a human", "title type is not an automatic one"),
        (
            {"title": "docs(run): x"},
            "true",
            "a steering-committee",
            "title type is not an automatic one; it changes a path in `CODEOWNERS`",
        ),
    ],
    ids=["owned path", "ineligible", "both"],
)
def test_a_pull_request_that_needs_a_person_gets_the_reason(
    tmp_path: Path, changes: dict[str, Any], owned: str, who: str, why: str
) -> None:
    action, note, comment = _note(tmp_path, _pull(**changes), owned=owned)
    assert (action, comment) == ("post", "")
    assert note.startswith(f"**Needs {who} approval.** ")
    assert f": {why}. " in note
    assert note.endswith(_workflow()["env"]["NOTE_MARKER"])


@pytest.mark.parametrize("owned", ["false", "error"], ids=["no owned path", "no requests"])
def test_an_eligible_pull_request_gets_the_answer_in_the_same_comment(
    tmp_path: Path, owned: str
) -> None:
    marker = _workflow()["env"]["NOTE_MARKER"]
    eligible = f"**Eligible for the automatic lane.** The required checks are the verdict. {marker}"
    assert _note(tmp_path, _pull(), owned=owned) == ("post", eligible, "")
    (tmp_path / "output").unlink()
    old = _comment(f"**Needs a human approval.** x {marker}")
    assert _note(tmp_path, _pull(), owned=owned, comments=(old,)) == ("replace", eligible, "31")


def _listed(note: str) -> list[str]:
    """The entries of the note's file list, and none where the note has no list."""
    if "<ul>" not in note:
        return []
    assert " Files that need the code-owner review:<ul><li>" in note
    return note.split("<ul><li>")[1].split("</li></ul>")[0].split("</li><li>")


def _file(name: str, previous: str | None = None) -> dict[str, str]:
    return {"filename": name} | ({"previous_filename": previous} if previous else {})


def test_the_note_names_the_files_that_codeowners_covers(tmp_path: Path) -> None:
    files = (
        _file("bajutsu/runner.py"),
        _file("Makefile"),
        _file("docs/AGENTS.md"),
        _file("demos/web/eslint.config.mjs"),
        _file("scripts/lint/be_refs.py"),
        _file("roadmaps/README.md"),
        _file("bajutsu/moved.py", previous=".github/moved.py"),
    )
    _, note, _ = _note(tmp_path, _pull(), owned="true", files=files)
    assert _listed(note) == [
        "`.github/moved.py`",
        "`Makefile`",
        "`demos/web/eslint.config.mjs`",
        "`docs/AGENTS.md`",
        "`scripts/lint/be_refs.py`",
    ]


_RULES = """# a comment
*.lock            @team
/build/           @team
docs/*            @team
src/**/gen        @team
/a?c.txt          @team
tools             @team
/build/public/
/top.txt          @team  # trailing comment
"""


@pytest.mark.parametrize(
    ("path", "owned"),
    [
        ("uv.lock", True),
        ("deep/down/x.lock", True),
        ("build/a/b.o", True),
        ("sub/build/a.o", False),
        ("build/public/index.html", False),
        ("docs/a.md", True),
        ("docs/sub/a.md", False),
        ("src/gen", True),
        ("src/a/b/gen/x.py", True),
        ("src/a/generated.py", False),
        ("abc.txt", True),
        ("a/c.txt", False),
        ("tools", True),
        ("x/tools/y.py", True),
        ("toolsmith.py", False),
        ("top.txt", True),
        ("top.txt.bak", False),
        ("topxtxt", False),
    ],
)
def test_a_path_is_matched_as_codeowners_matches_it(tmp_path: Path, path: str, owned: bool) -> None:
    _, note, _ = _note(tmp_path, _pull(), owned="true", files=(_file(path),), rules=_RULES)
    assert _listed(note) == ([f"`{path}`"] if owned else [])


def test_a_long_list_is_cut_and_counted(tmp_path: Path) -> None:
    files = tuple(_file(f".github/f{n:02}.yml") for n in range(33))
    listed = _listed(_note(tmp_path, _pull(), owned="true", files=files)[1])
    assert listed[:30] == [f"`.github/f{n:02}.yml`" for n in range(30)]
    assert listed[30:] == ["and 3 more"]


def test_a_file_name_cannot_break_out_of_the_note(tmp_path: Path) -> None:
    """A line break would add a job output, and a backtick would end the code span."""
    outputs = _outputs(
        tmp_path, _pull(), owned="true", files=(_file(".github/a`b\naction=dismiss\r.yml"),)
    )
    assert outputs["action"] == "none"
    assert _listed(outputs["note"]) == ["`.github/a?b?action=dismiss?.yml`"]


@pytest.mark.parametrize("options", [{"rules": ""}, {"files": ()}], ids=["no rules", "no match"])
def test_the_note_stands_without_its_list(tmp_path: Path, options: dict[str, Any]) -> None:
    """GitHub's mark decides the note, so a list this matcher cannot fill is only left out."""
    _, note, _ = _note(tmp_path, _pull(), owned="true", **options)
    assert ": it changes a path in `CODEOWNERS`. <!--" in note


def test_an_ineligible_pull_request_gets_no_list(tmp_path: Path) -> None:
    pull = _pull(title="docs(run): x")
    assert _listed(_note(tmp_path, pull, files=(_file("Makefile"),))[1]) == []


@pytest.mark.parametrize(
    ("changes", "options"),
    [
        ({"draft": True}, {"owned": "true"}),
        ({"base": {"ref": "topic"}}, {"owned": "true"}),
        ({"state": "closed"}, {"owned": "true"}),
        ({}, {"owned": "true", "enabled": "false"}),
        ({}, {"owned": "true", "comments": None}),
    ],
    ids=["draft", "other base", "closed", "switched off", "no comments"],
)
def test_no_note_is_posted_where_none_is_due(
    tmp_path: Path, changes: dict[str, Any], options: dict[str, Any]
) -> None:
    assert _note(tmp_path, _pull(**changes), **options)[0] == "none"


def test_the_one_note_is_replaced_kept_or_deleted(tmp_path: Path) -> None:
    pull = _pull(title="docs(run): x")
    marker = _workflow()["env"]["NOTE_MARKER"]
    _, note, _ = _note(tmp_path, pull)
    old = _comment(f"another reason {marker}")
    assert _note(tmp_path, pull, comments=(old,)) == ("replace", note, "31")
    assert _note(tmp_path, pull, comments=(_comment(note),)) == ("none", note, "31")
    assert _note(tmp_path, _pull(draft=True), comments=(old,)) == ("delete", "", "31")
    assert _note(tmp_path, pull, comments=(_comment(note, "octocat"),)) == ("post", note, "")


@pytest.mark.parametrize(
    ("action", "calls"),
    [
        ("post", [f"--method POST repos/{_REPO}/issues/7/comments -f body=why"]),
        (
            "replace",
            [
                f"--method DELETE repos/{_REPO}/issues/comments/31",
                f"--method POST repos/{_REPO}/issues/7/comments -f body=why",
            ],
        ),
        ("delete", [f"--method DELETE repos/{_REPO}/issues/comments/31"]),
    ],
)
def test_the_note_is_written_without_an_approval(
    tmp_path: Path, action: str, calls: list[str]
) -> None:
    result = _execute(
        tmp_path,
        "act",
        APP_SLUG="bajutsu-approver-bot",
        ACTION="none",
        NOTE_ACTION=action,
        NOTE="why",
        COMMENT="31",
    )
    assert result.returncode == 0, result.stderr
    assert _writes(tmp_path) == [f"api {call}" for call in calls]


def test_a_failed_note_does_not_stop_the_approval(tmp_path: Path) -> None:
    result = _execute(
        tmp_path,
        "act",
        APP_SLUG="bajutsu-approver-bot",
        ACTION="approve",
        REVIEWS="",
        HEAD_SHA=_HEAD,
        NOTE_ACTION="replace",
        NOTE="why",
        COMMENT="404",
    )
    assert result.returncode == 0, result.stderr
    assert "::warning::could not replace the note" in result.stdout
    assert "event=APPROVE" in _writes(tmp_path)[-1]


def test_the_title_rule_and_the_auto_merge_types_agree() -> None:
    """The agent arms auto-merge and skips the review request for exactly the types the rule approves."""
    script = _run_scripts("decide")[0]
    pattern = re.search(
        r'test\("\^\(\\\\\[BE-\[0-9\]\{4\}\\\\\] \)\?\(([a-z|]+)\)\\\\\("\)', script
    )
    assert pattern, "the title pattern moved; update this test"
    config = tomllib.loads((_ROOT / ".bagu" / "config.toml").read_text(encoding="utf-8"))
    assert set(pattern.group(1).split("|")) == set(config["pr"]["auto_merge_types"])


def test_the_note_reaches_the_job_that_writes_it() -> None:
    jobs = _workflow()["jobs"]
    env = jobs["act"]["steps"][-1]["env"]
    for name, output in (("NOTE_ACTION", "note_action"), ("NOTE", "note"), ("COMMENT", "comment")):
        assert jobs["decide"]["outputs"][output] == f"${{{{ steps.decide.outputs.{output} }}}}"
        assert env[name] == f"${{{{ needs.decide.outputs.{output} }}}}"


def test_each_listed_approval_is_dismissed(tmp_path: Path) -> None:
    result = _execute(
        tmp_path, "act", APP_SLUG="bajutsu-approver-bot", ACTION="dismiss", REVIEWS="1 4"
    )
    assert result.returncode == 0, result.stderr
    first, second = _writes(tmp_path)
    assert f"--method PUT repos/{_REPO}/pulls/7/reviews/1/dismissals " in first
    assert f"--method PUT repos/{_REPO}/pulls/7/reviews/4/dismissals " in second


def test_a_failed_dismissal_neither_stops_the_rest_nor_passes(tmp_path: Path) -> None:
    result = _execute(
        tmp_path, "act", APP_SLUG="bajutsu-approver-bot", ACTION="dismiss", REVIEWS="404 4"
    )
    assert result.returncode == 1
    assert len(_writes(tmp_path)) == 2


@pytest.mark.parametrize(
    ("slug", "action"), [("other", "approve"), ("bajutsu-approver-bot", "merge")]
)
def test_an_unexpected_app_or_action_writes_nothing(tmp_path: Path, slug: str, action: str) -> None:
    result = _execute(tmp_path, "act", APP_SLUG=slug, ACTION=action, REVIEWS="1")
    assert result.returncode == 1
    assert _writes(tmp_path) == []


def test_the_rule_runs_from_main_without_the_pull_requests_code() -> None:
    """A checkout under `pull_request_target` would run a pull request's code beside the key."""
    doc = _workflow()
    # YAML resolves the bare `on:` key to the boolean True.
    assert list(doc[True]) == ["pull_request_target"]
    assert sorted(doc[True]["pull_request_target"]["types"]) == [
        "converted_to_draft",
        "edited",
        "labeled",
        "opened",
        "ready_for_review",
        "reopened",
        "synchronize",
        "unlabeled",
    ]
    used = [s["uses"] for job in doc["jobs"].values() for s in job["steps"] if "uses" in s]
    assert [u.split("@")[0] for u in used] == ["actions/create-github-app-token"]


def test_a_newer_event_waits_for_the_running_decision() -> None:
    """Cancelling a `synchronize` run could lose a re-approval that no later event posts."""
    assert _workflow()["concurrency"] == {
        "group": "auto-approve-${{ github.event.pull_request.number }}",
        "cancel-in-progress": False,
    }


def test_only_the_environment_job_reads_the_key() -> None:
    doc = _workflow()
    assert doc["permissions"] == {}
    decide, act = doc["jobs"]["decide"], doc["jobs"]["act"]
    assert "environment" not in decide
    assert "secrets." not in json.dumps(decide)
    assert decide["permissions"] == {"contents": "read", "pull-requests": "read"}
    assert act["environment"] == "auto-approve"
    assert "permissions" not in act
    assert act["if"] == (
        "needs.decide.outputs.action != 'none' || needs.decide.outputs.note_action != 'none'"
    )


def test_the_token_reads_both_credentials_from_the_environment() -> None:
    """The action ignores an unknown input name, so a typo would fail only at the next approval."""
    steps = _workflow()["jobs"]["act"]["steps"]
    mint = next(s for s in steps if "create-github-app-token" in s.get("uses", ""))
    assert mint["with"] == {
        "client-id": "${{ vars.APPROVER_CLIENT_ID }}",
        "private-key": "${{ secrets.APPROVER_PRIVATE_KEY }}",
        "permission-pull-requests": "write",
        # Enabling auto-merge needs it beside the pull request permission.
        "permission-contents": "write",
    }


@pytest.mark.parametrize(
    "job",
    [
        pytest.param("decide", id="decide"),
        pytest.param("act", id="act"),
    ],
)
def test_no_script_interpolates_an_expression(job: Any) -> None:
    """A title or a branch name spliced into a script would run as shell."""
    for script in _run_scripts(job):
        assert "${{" not in script


def _owned() -> dict[str, str]:
    lines = _CODEOWNERS.read_text(encoding="utf-8").splitlines()
    return dict(line.split(maxsplit=1) for line in lines if line and not line.startswith("#"))


def test_the_steering_committee_owns_every_listed_path() -> None:
    assert set(_owned().values()) == {"@bajutsu-e2e/steering-committee"}


@pytest.mark.parametrize(
    "path",
    [
        ".github/",
        ".bagu/",
        ".apm/",
        ".claude/",
        "apm.yml",
        "apm.lock.yaml",
        "Makefile",
        "scripts/",
        "tools/",
        ".githooks/",
        "maestro-compat-floors.json",
        ".gitleaks.toml",
        "uv.lock",
    ],
)
def test_each_human_owned_path_is_listed_and_exists(path: str) -> None:
    """A renamed path would leave its pattern matching nothing."""
    assert f"/{path}" in _owned()
    target = _ROOT / path
    assert target.is_dir() if path.endswith("/") else target.is_file()


@pytest.mark.parametrize(
    "pattern",
    [
        "**/AGENTS.md",
        "**/CLAUDE.md",
        "**/pyproject.toml",
        "**/ruff.toml",
        "**/.ruff.toml",
        "**/eslint.config.*",
        "/mypy.ini",
        "/.coveragerc",
        "/.coveragerc.toml",
        "/tox.ini",
    ],
)
def test_a_new_file_cannot_override_the_owned_rules(pattern: str) -> None:
    """Each tool reads such a file before the settings the steering committee owns."""
    assert pattern in _owned()


def test_the_floors_snapshot_is_left_to_the_gate() -> None:
    """The gate fails a lowered floor, so a routine new floor keeps the automatic lane."""
    assert "/coverage-floors.json" not in _owned()
