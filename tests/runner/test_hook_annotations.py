"""Tests for `annotate` / `files` on a hook entry: a review note that never touches the verdict (BE-0546)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from _runner import _eff, _lease
from pydantic import ValidationError

from bajutsu.common.capability.command_gate import CommandGate
from bajutsu.common.capability.command_policy import CommandExecution, CommandPolicy, NamedCommand
from bajutsu.common.capability.route_tokens import report_annotations
from bajutsu.common.config import HookCommand, HookPhases
from bajutsu.common.config.schema.hooks import Hooks
from bajutsu.common.evidence.redaction import Redactor
from bajutsu.common.evidence.sink import RunArtifactWriter
from bajutsu.common.report.html import html_report
from bajutsu.common.runner import hook_commands as hc
from bajutsu.common.runner.hook_commands import HookRunner, hook_record_dicts, raw_root
from bajutsu.common.runner.hook_session import HookSession, phases_of
from bajutsu.common.runner.pipeline import run_all
from bajutsu.common.scenario import Redact, Scenario
from bajutsu.common.scenario.models.evidence.redact import RedactPattern
from bajutsu.serve.operations.reads import is_annotation_path


def _script(tmp_path: Path, name: str, body: str) -> str:
    path = tmp_path / name
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(0o755)
    return str(path)


def _ctx(**kw: object) -> hc.HookContext:
    return hc.HookContext(run_id="20260101-000000", target="web", **kw)  # type: ignore[arg-type]


def _runner(
    tmp_path: Path, secrets: list[str] | None = None, **kw: object
) -> tuple[HookRunner, Path]:
    run_dir = tmp_path / "runs" / "20260101-000000"
    writer = RunArtifactWriter(run_dir, Redactor(Redact(), secrets or []))
    raw = raw_root(tmp_path / "runs", "20260101-000000")
    return HookRunner(raw_dir=raw, base_dir=tmp_path, writer=writer, **kw), run_dir  # type: ignore[arg-type]


# --- load-time checks ---------------------------------------------------------------------------


def test_annotate_must_be_a_non_empty_name() -> None:
    with pytest.raises(ValidationError, match="non-empty"):
        HookCommand(cmd="true", annotate="  ")


def test_files_need_an_annotation_to_show_in() -> None:
    with pytest.raises(ValidationError, match="needs `annotate`"):
        HookCommand(cmd="true", files=["out.html"])


def test_an_empty_file_path_is_refused() -> None:
    with pytest.raises(ValidationError, match="empty path"):
        HookCommand(cmd="true", annotate="A", files=[""])


@pytest.mark.parametrize("key", ["beforeRun", "beforeScenario"])
def test_a_before_list_cannot_carry_an_annotation(key: str) -> None:
    with pytest.raises(ValidationError, match="cannot set `annotate`"):
        Hooks.model_validate({key: [{"cmd": "true", "annotate": "A"}]})


def test_an_after_list_accepts_an_annotation() -> None:
    hooks = Hooks.model_validate(
        {"afterScenario": [{"cmd": "true", "annotate": "A", "files": ["x"]}]}
    )
    assert hooks.after_scenario[0].annotate == "A"


# --- the ending stays off the verdict ------------------------------------------------------------


def test_a_nonzero_exit_of_an_annotated_entry_is_shown_not_failed(tmp_path: Path) -> None:
    runner, _ = _runner(tmp_path)
    entry = HookCommand(cmd=_script(tmp_path, "a.sh", "exit 3"), annotate="Review")
    result = runner.run_list("afterRun", [entry], _ctx(verdict="success"))
    assert result.ok
    [record] = result.records
    assert (record.annotate, record.exit_code, record.failure) == ("Review", 3, None)


def test_the_same_exit_fails_an_entry_without_the_key(tmp_path: Path) -> None:
    runner, _ = _runner(tmp_path)
    entry = HookCommand(cmd=_script(tmp_path, "a.sh", "exit 3"))
    assert not runner.run_list("afterRun", [entry], _ctx(verdict="success")).ok


def test_a_timeout_of_an_annotated_entry_is_shown_not_failed(tmp_path: Path) -> None:
    runner, _ = _runner(tmp_path)
    entry = HookCommand(cmd=_script(tmp_path, "s.sh", "sleep 30"), annotate="Slow", timeout=0.3)
    result = runner.run_list("afterRun", [entry], _ctx(verdict="success"))
    assert result.ok
    [record] = result.records
    assert record.timed_out and record.exit_code is None and record.failure is None


def test_a_malformed_output_file_still_fails_an_annotated_entry(tmp_path: Path) -> None:
    runner, _ = _runner(tmp_path)
    entry = HookCommand(
        cmd=_script(tmp_path, "m.sh", 'echo "not key value" > $BAJUTSU_OUTPUT'), annotate="A"
    )
    result = runner.run_list("afterRun", [entry], _ctx(verdict="success"))
    assert not result.ok and "malformed" in result.reason


def test_an_entry_that_cannot_start_still_fails(tmp_path: Path) -> None:
    runner, _ = _runner(tmp_path)
    entry = HookCommand(cmd=str(tmp_path / "missing.sh"), annotate="A")
    assert not runner.run_list("afterRun", [entry], _ctx(verdict="success")).ok


def test_a_refused_annotated_entry_still_fails_and_collects_nothing(tmp_path: Path) -> None:
    gate = CommandGate(
        policy=CommandPolicy(source="uploaded", execution=CommandExecution(uploaded="deny"))
    )
    runner, run_dir = _runner(tmp_path, gate=gate)
    entry = HookCommand(cmd="true", annotate="A", files=["x.txt"])
    result = runner.run_list("afterRun", [entry], _ctx(verdict="success"))
    assert not result.ok
    assert not (run_dir / "annotations").exists()


# --- attached files ------------------------------------------------------------------------------


def test_a_named_file_is_copied_with_secrets_masked(tmp_path: Path) -> None:
    runner, run_dir = _runner(tmp_path, secrets=["s3cr3t"])
    (tmp_path / "findings.html").write_text("<p>token=s3cr3t</p>", encoding="utf-8")
    entry = HookCommand(
        cmd=_script(tmp_path, "a.sh", "exit 1"), annotate="Layout", files=["findings.html"]
    )
    result = runner.run_list("afterRun", [entry], _ctx(verdict="success"))
    [record] = result.records
    [attached] = record.files
    assert attached["uninspected"] is False
    copied = run_dir / str(attached["path"])
    assert str(attached["path"]).startswith("annotations/")
    assert "s3cr3t" not in copied.read_text()


def test_text_with_an_undecodable_byte_is_still_masked(tmp_path: Path) -> None:
    runner, run_dir = _runner(tmp_path, secrets=["s3cr3t"])
    (tmp_path / "report.txt").write_bytes(b"caf\xe9 token=s3cr3t\n")
    entry = HookCommand(cmd=_script(tmp_path, "a.sh", "exit 0"), annotate="A", files=["report.txt"])
    [attached] = runner.run_list("afterRun", [entry], _ctx(verdict="success")).records[0].files
    assert attached["uninspected"] is False
    assert "s3cr3t" not in (run_dir / str(attached["path"])).read_text()


def test_two_files_that_would_share_a_name_never_overwrite_each_other(tmp_path: Path) -> None:
    runner, run_dir = _runner(tmp_path)
    for d, body in [("a", "one"), ("b", "two"), ("c", "three")]:
        (tmp_path / d).mkdir()
        (tmp_path / d / ("2-x.txt" if d == "b" else "x.txt")).write_text(body, encoding="utf-8")
    entry = HookCommand(
        cmd=_script(tmp_path, "a.sh", "exit 0"),
        annotate="A",
        files=["a/x.txt", "b/2-x.txt", "c/x.txt"],
    )
    files = runner.run_list("afterRun", [entry], _ctx(verdict="success")).records[0].files
    paths = [str(f["path"]) for f in files]
    assert len(set(paths)) == 3
    assert sorted((run_dir / p).read_text() for p in paths) == ["one", "three", "two"]


def test_a_binary_file_is_copied_as_it_is_and_marked_uninspected(tmp_path: Path) -> None:
    runner, run_dir = _runner(tmp_path)
    payload = bytes([0x89, 0x50, 0xFF, 0xFE, 0x00, 0x01])
    (tmp_path / "shot.png").write_bytes(payload)
    entry = HookCommand(
        cmd=_script(tmp_path, "a.sh", "exit 0"), annotate="Diff", files=["shot.png"]
    )
    [record] = runner.run_list("afterRun", [entry], _ctx(verdict="success")).records
    [attached] = record.files
    assert attached["uninspected"] is True
    assert (run_dir / str(attached["path"])).read_bytes() == payload


def test_a_missing_file_is_reported_and_leaves_the_verdict_alone(tmp_path: Path) -> None:
    runner, _ = _runner(tmp_path)
    entry = HookCommand(cmd=_script(tmp_path, "a.sh", "exit 0"), annotate="A", files=["nope.html"])
    result = runner.run_list("afterRun", [entry], _ctx(verdict="success"))
    assert result.ok
    [attached] = result.records[0].files
    assert attached["name"] == "nope.html" and "does not exist" in str(attached["skipped"])


def test_a_symbolic_link_is_never_followed(tmp_path: Path) -> None:
    runner, _ = _runner(tmp_path)
    (tmp_path / "secret.txt").write_text("host content", encoding="utf-8")
    (tmp_path / "link.txt").symlink_to(tmp_path / "secret.txt")
    entry = HookCommand(cmd=_script(tmp_path, "a.sh", "exit 0"), annotate="A", files=["link.txt"])
    [attached] = runner.run_list("afterRun", [entry], _ctx(verdict="success")).records[0].files
    assert "skipped" in attached


def test_bajutsu_variables_in_a_path_expand(tmp_path: Path) -> None:
    runner, run_dir = _runner(tmp_path)
    (tmp_path / "a11y-web.txt").write_text("ok", encoding="utf-8")
    entry = HookCommand(
        cmd=_script(tmp_path, "a.sh", "exit 0"), annotate="A", files=["a11y-$BAJUTSU_TARGET.txt"]
    )
    [attached] = runner.run_list("afterRun", [entry], _ctx(verdict="success")).records[0].files
    assert (run_dir / str(attached["path"])).read_text() == "ok"


def test_files_are_not_read_where_the_policy_will_not_run_the_command(tmp_path: Path) -> None:
    # Under `named` the worker runs no command line on the host, but a `use` entry still runs, so
    # the gate that keeps a config from pulling files off the worker is the one that must hold.
    gate = CommandGate(
        policy=CommandPolicy(source="uploaded", execution=CommandExecution(uploaded="named"))
    )
    config = tmp_path / "config"
    config.mkdir()
    probe = _script(tmp_path, "probe.sh", "exit 0")  # outside the config's directory
    run_dir = tmp_path / "runs" / "20260101-000000"
    runner = HookRunner(
        raw_dir=raw_root(tmp_path / "runs", "20260101-000000"),
        base_dir=config,
        writer=RunArtifactWriter(run_dir, Redactor(Redact(), [])),
        gate=gate,
        named_commands={"probe": NamedCommand(path=probe)},
    )
    (tmp_path / "x.txt").write_text("host", encoding="utf-8")
    entry = HookCommand(use="probe", annotate="A", files=[str(tmp_path / "x.txt")])
    result = runner.run_list("afterRun", [entry], _ctx(verdict="success"))
    assert result.ok, result.reason
    [attached] = result.records[0].files
    assert "policy" in str(attached["skipped"])
    assert not (run_dir / "annotations").exists()


def test_a_file_that_grows_past_the_cap_is_refused_not_buffered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(hc, "_ANNOTATION_FILE_LIMIT", 8)
    runner, run_dir = _runner(tmp_path)
    (tmp_path / "big.txt").write_text("0123456789", encoding="utf-8")
    entry = HookCommand(cmd=_script(tmp_path, "a.sh", "exit 0"), annotate="A", files=["big.txt"])
    [attached] = runner.run_list("afterRun", [entry], _ctx(verdict="success")).records[0].files
    assert "skipped" in attached and not (run_dir / "annotations").exists()
    assert hc._read_regular_bytes(tmp_path / "big.txt", 10) == b"0123456789"
    assert hc._read_regular_bytes(tmp_path / "big.txt", 9) is None


# --- the manifest record and the report ----------------------------------------------------------


def _records(tmp_path: Path) -> list[dict[str, object]]:
    runner, _ = _runner(tmp_path)
    (tmp_path / "f.html").write_text("<b>x</b>", encoding="utf-8")
    entries = [
        HookCommand(cmd=_script(tmp_path, "a.sh", "exit 2"), annotate="<Layout>", files=["f.html"]),
        HookCommand(cmd=_script(tmp_path, "b.sh", "exit 0"), annotate="Slow"),
        HookCommand(cmd=_script(tmp_path, "c.sh", "exit 0")),
    ]
    return hook_record_dicts(runner.run_list("afterRun", entries, _ctx(verdict="success")).records)


def test_the_manifest_record_carries_name_ending_and_files(tmp_path: Path) -> None:
    first, second, plain = _records(tmp_path)
    assert first["annotate"] == "<Layout>" and first["exitCode"] == 2
    assert first["files"] and "failure" not in first
    assert second["exitCode"] == 0
    assert "annotate" not in plain


def test_the_panel_reads_only_annotated_entries_from_the_manifest(tmp_path: Path) -> None:
    rows = report_annotations(_records(tmp_path))
    assert [r["name"] for r in rows] == ["<Layout>", "Slow"]
    assert rows[0]["ending"] == "exit code 2"
    assert report_annotations(None) == []


def test_the_report_draws_a_neutral_escaped_panel_that_counts_for_nothing(tmp_path: Path) -> None:
    rows = report_annotations(_records(tmp_path))
    html = html_report("r1", [], None, annotations=rows)
    assert "Annotations (not part of the verdict)" in html
    assert "&lt;Layout&gt;" in html and "<Layout>" not in html
    assert "exit code 2" in html and "0 failed" in html


# --- the verdict never moves ---------------------------------------------------------------------


def test_an_annotation_leaves_the_verdict_exactly_as_it_was(tmp_path: Path) -> None:
    # The isolation the item promises: the same scenario four times, ended with no entry, exit 0,
    # exit 1, and a timeout. Everything the verdict reads must match across all four.
    def run(entry: HookCommand | None) -> tuple[Any, ...]:
        phases = HookPhases(after_scenario=[entry] if entry is not None else [])
        eff = replace(_eff(), hooks=phases, base_dir=tmp_path)
        session = HookSession(
            runner=HookRunner(raw_dir=raw_root(tmp_path / "runs", "r1"), base_dir=tmp_path),
            phases=phases_of({"demo": eff}),
            run_id="r1",
        )
        scenario = Scenario.model_validate({"name": "demo", "steps": [{"tap": {"id": "ok"}}]})
        [r] = run_all(eff, [scenario], _lease, hooks=session)
        return (r.ok, [(s.ok, s.reason) for s in r.steps], r.failure)

    def entry(name: str, body: str, **kw: object) -> HookCommand:
        return HookCommand(cmd=_script(tmp_path, name, body), annotate="Review", **kw)  # type: ignore[arg-type]

    baseline = run(None)
    assert baseline[0] is True
    assert run(entry("z.sh", "exit 0")) == baseline
    assert run(entry("o.sh", "exit 1")) == baseline
    assert run(entry("t.sh", "sleep 30", timeout=0.3)) == baseline


# --- serving -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("rel", "expected"),
    [
        ("r1/annotations/afterRun/web/0/f.html", True),
        ("r1/hooks/afterRun/web/0.log", False),
        ("r1/ANNOTATIONS/afterRun/web/0/f.html", True),
        ("r1/annotations", False),
        ("annotations/x.html", False),
    ],
)
def test_only_files_under_a_runs_annotations_directory_are_sandboxed(
    rel: str, expected: bool
) -> None:
    assert is_annotation_path(rel) is expected


def test_the_panel_names_the_reason_when_a_failing_entry_also_left_an_exit_code(
    tmp_path: Path,
) -> None:
    runner, _ = _runner(tmp_path)
    entries = [
        HookCommand(
            cmd=_script(tmp_path, "m.sh", 'echo "bad line" > $BAJUTSU_OUTPUT'), annotate="Malformed"
        ),
        HookCommand(cmd=str(tmp_path / "missing.sh"), annotate="Missing"),
    ]
    records = hook_record_dicts(
        runner.run_list("afterRun", entries, _ctx(verdict="success")).records
    )
    malformed, missing = report_annotations(records)
    assert "malformed" in str(malformed["ending"])
    assert "could not start" in str(missing["ending"])
    assert "exitCode" not in records[1]


def test_a_row_lands_in_the_section_that_shares_its_prefix_and_index() -> None:
    # A `--browsers` run files the same scenario under each engine, so index 1 occurs twice.
    def scenario(prefix: str) -> Any:
        from bajutsu.common.orchestrator.types.run_result import RunResult

        r = RunResult(scenario=f"s-{prefix}", ok=True, steps=[])
        r.sid = "01-x"
        r.engine = prefix
        return r

    rows = [
        {
            "name": "A",
            "entry": "e",
            "scenario": 1,
            "evidencePrefix": "webkit",
            "ending": "exit code 0",
            "files": [],
        }
    ]
    html = html_report("r1", [scenario("chromium"), scenario("webkit")], None, annotations=rows)
    assert html.count("Annotations (not part of the verdict)") == 1
    first, second = html.split("s-webkit", 1)
    assert "exit code 0" not in first.split("s-chromium", 1)[1] and "exit code 0" in second


def test_the_panel_words_a_timeout_and_skips_what_is_not_a_record() -> None:
    rows = report_annotations(
        [
            "not a record",
            {"entry": "slow", "annotate": "Slow", "timedOut": True},
            {"entry": "gone", "annotate": "Gone", "skipped": True},
        ]
    )
    assert [(r["name"], r["ending"]) for r in rows] == [("Slow", "timed out")]


def test_a_run_level_row_names_the_scenario_it_could_not_be_placed_under() -> None:
    rows: list[dict[str, Any]] = [
        {
            "name": "A",
            "entry": "e",
            "scenario": 3,
            "evidencePrefix": "webkit",
            "ending": "exit code 1",
            "files": [],
        },
        {
            "name": "B",
            "entry": "e",
            "scenario": None,
            "evidencePrefix": "",
            "ending": "exit code 0",
            "files": [],
        },
    ]
    html = html_report("r1", [], None, annotations=rows)
    assert 'muted">scenario 3 / webkit</span>' in html
    assert html.count('muted">scenario ') == 1  # the unplaced-scenario-less row stays unlabelled


def test_a_redaction_rule_cannot_detach_a_row_from_its_scenario(tmp_path: Path) -> None:
    # `prefix` joins a row to its section, so the report's masking pass must leave it alone while
    # still masking the free text beside it (BE-0539).
    from bajutsu.common.report.html import write_html_and_junit

    run_dir = tmp_path / "run"
    writer = RunArtifactWriter(
        run_dir,
        Redactor(Redact(patterns=[RedactPattern(name="t", regex="acme", replace="[masked]")]), []),
    )
    provenance: dict[str, object] = {
        "hooks": [
            {
                "list": "afterScenario",
                "entry": "e",
                "target": "web",
                "scenario": 1,
                "annotate": "Review",
                "evidencePrefix": "tenant-acme",
                "exitCode": 1,
            }
        ]
    }
    from bajutsu.common.orchestrator.types.run_result import RunResult

    result = RunResult(scenario="login", ok=True, steps=[])
    result.sid = "01-login"
    result.engine = "tenant-acme"
    write_html_and_junit(run_dir, "r1", [result], provenance=provenance, writer=writer)
    html = (run_dir / "report.html").read_text()
    section = html.split('class="scn"', 1)[1]
    assert "exit code 1" in section.split("</details>", 1)[0]


def test_the_manifest_keeps_the_join_key_under_a_redaction_rule() -> None:
    # The offline re-render rebuilds its rows from `manifest.json`, which is masked with the same
    # scope, so the stored prefix must survive a rule that matches it.
    from bajutsu.common.evidence.patterns import RUN_DOCUMENT

    redactor = Redactor(Redact(patterns=[RedactPattern(name="t", regex="acme", replace="[x]")]), [])
    records = [{"list": "afterScenario", "annotate": "A", "evidencePrefix": "tenant-acme"}]
    masked = redactor.mask_tree(records, RUN_DOCUMENT)
    assert masked[0]["evidencePrefix"] == "tenant-acme"
