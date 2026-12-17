"""Tests for the static determinism audit (bajutsu/analysis/audit.py, BE-0049).

The audit is a pure, device-free, AI-free function of a scenario: it grades each selector on the
stability ladder (id > label/traits > index/coordinates), flags over-loose waits, and flags
coordinate gestures. It never runs the scenario and never decides pass/fail.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import typer
from typer.testing import CliRunner

import bajutsu.analysis.cli.audit as audit_command
from bajutsu.analysis import audit as analysis_audit
from bajutsu.analysis.audit import (
    AuditReport,
    audit_scenario,
    longitudinal,
    referenced_ids,
    render,
    render_longitudinal,
    render_repeat,
    repeat_diff,
    scenario_matchable_ids,
)
from bajutsu.cli import app
from bajutsu.common.assertions import AssertionResult
from bajutsu.common.devices import errors as device_errors
from bajutsu.common.orchestrator import RunResult, StepOutcome
from bajutsu.common.runner.hook_commands import HookPhaseResult
from bajutsu.common.scenario import load_expanded_scenarios, load_scenarios

runner = CliRunner()


# --- repeat-and-diff (dynamic determinism audit, BE-0049) ---


def _run(
    ok: bool, steps: list[StepOutcome], expect: list[AssertionResult] | None = None
) -> RunResult:
    return RunResult(scenario="s", ok=ok, steps=steps, expect_results=expect or [])


def test_repeat_diff_identical_runs_are_deterministic() -> None:
    runs = [_run(True, [StepOutcome(index=0, action="tap", ok=True)]) for _ in range(3)]
    report = repeat_diff(runs)
    assert report.deterministic and report.runs == 3 and report.divergences == []


def test_repeat_diff_single_run_is_trivially_deterministic() -> None:
    # Nothing to compare against — not "flaky", just unproven; reported as deterministic.
    assert repeat_diff([_run(True, [])]).deterministic


def test_repeat_diff_flags_varying_step_verdict() -> None:
    report = repeat_diff(
        [
            _run(True, [StepOutcome(index=0, action="tap", ok=True)]),
            _run(False, [StepOutcome(index=0, action="tap", ok=False, reason="not found")]),
        ]
    )
    assert not report.deterministic
    assert any("step 0 (tap)" in d for d in report.divergences)


def test_repeat_diff_flags_varying_assertion_even_when_step_ok_matches() -> None:
    ok = StepOutcome(
        index=0, action="assert", ok=True, assertion_results=[AssertionResult(True, "exists", "x")]
    )
    bad = StepOutcome(
        index=0, action="assert", ok=True, assertion_results=[AssertionResult(False, "exists", "x")]
    )
    report = repeat_diff([_run(True, [ok]), _run(True, [bad])])
    assert not report.deterministic
    assert any("assertion 0 (exists)" in d for d in report.divergences)


def test_repeat_diff_flags_varying_step_count() -> None:
    report = repeat_diff(
        [
            _run(True, [StepOutcome(index=0, action="tap", ok=True)]),
            _run(False, []),
        ]
    )
    assert not report.deterministic
    assert any("step count" in d for d in report.divergences)


def test_repeat_diff_flags_varying_scenario_level_assertion() -> None:
    # Same steps, but a scenario-level `expect` assertion flips between runs.
    report = repeat_diff(
        [
            _run(True, [], [AssertionResult(True, "exists", "x")]),
            _run(True, [], [AssertionResult(False, "exists", "x")]),
        ]
    )
    assert not report.deterministic
    assert any("expect 0 (exists)" in d for d in report.divergences)


def test_repeat_diff_reports_flaky_when_only_action_shape_differs() -> None:
    # Verdicts and counts all agree, but the step *action* differs between runs — the signature
    # still diverges, so it must be reported as flaky rather than swallowed.
    report = repeat_diff(
        [
            _run(True, [StepOutcome(index=0, action="tap", ok=True)]),
            _run(True, [StepOutcome(index=0, action="swipe", ok=True)]),
        ]
    )
    assert not report.deterministic
    assert any("differed across repeats" in d for d in report.divergences)
    # The fallback is pure — it must not imply attached evidence (repeat_diff has none).
    assert not any("evidence" in d for d in report.divergences)


def test_repeat_diff_flags_varying_step_assertion_count() -> None:
    # A step keeps its verdict but emits a different number of assertion results across runs.
    one = StepOutcome(
        index=0, action="assert", ok=True, assertion_results=[AssertionResult(True, "exists", "x")]
    )
    two = StepOutcome(
        index=0,
        action="assert",
        ok=True,
        assertion_results=[
            AssertionResult(True, "exists", "x"),
            AssertionResult(True, "value", "y"),
        ],
    )
    report = repeat_diff([_run(True, [one]), _run(True, [two])])
    assert not report.deterministic
    assert any("step 0 assertion count varied" in d for d in report.divergences)


def test_repeat_diff_flags_varying_expect_count() -> None:
    # The scenario-level expect block has a different length across runs.
    report = repeat_diff(
        [
            _run(True, [], [AssertionResult(True, "exists", "x")]),
            _run(
                True,
                [],
                [AssertionResult(True, "exists", "x"), AssertionResult(True, "value", "y")],
            ),
        ]
    )
    assert not report.deterministic
    assert any("expect-assertion count varied" in d for d in report.divergences)


def test_render_repeat_marks_classification() -> None:
    det = render_repeat(repeat_diff([_run(True, []), _run(True, [])]))
    assert "deterministic" in det.lower()
    flaky = render_repeat(repeat_diff([_run(True, []), _run(False, [])]))
    assert "flaky" in flaky.lower()


# --- longitudinal view (mine accumulated runs by scenario hash, BE-0049) ---


def _manifest(
    scenario_hash: str | None, ok: bool, names: tuple[str, ...] = ("s",)
) -> dict[str, Any]:
    """A minimal manifest dict — the parsed shape `longitudinal` reads (provenance + verdict)."""
    m: dict[str, Any] = {"ok": ok, "scenarios": [{"scenario": n, "ok": ok} for n in names]}
    if scenario_hash is not None:
        m["provenance"] = {"scenarioHash": scenario_hash}
    return m


def test_longitudinal_flaky_when_verdict_flips_at_constant_hash() -> None:
    # Same fingerprint, a verdict that flips across runs — true flakiness, not an edit.
    report = longitudinal([_manifest("sha256:a", True), _manifest("sha256:a", False)])
    assert report.skipped == 0
    (h,) = report.histories
    assert h.scenario_hash == "sha256:a"
    assert h.runs == 2 and h.passed == 1 and h.failed == 1
    assert h.pass_rate == 0.5
    assert h.classification == "flaky"


def test_longitudinal_single_run_is_unproven() -> None:
    # One run can't be diffed against anything — unproven, not flaky (mirrors repeat_diff K<2).
    (h,) = longitudinal([_manifest("sha256:a", True)]).histories
    assert h.runs == 1 and h.classification == "unproven"


def test_longitudinal_all_pass_is_deterministic() -> None:
    report = longitudinal([_manifest("sha256:a", True), _manifest("sha256:a", True)])
    (h,) = report.histories
    assert h.passed == 2 and h.failed == 0 and h.pass_rate == 1.0
    assert h.classification == "deterministic"


def test_longitudinal_separates_distinct_hashes() -> None:
    # Editing the scenario changes the hash → a separate group; neither looks flaky.
    report = longitudinal(
        [_manifest("sha256:a", True), _manifest("sha256:a", True), _manifest("sha256:b", False)]
    )
    assert len(report.histories) == 2
    assert {h.scenario_hash for h in report.histories} == {"sha256:a", "sha256:b"}
    assert all(h.classification != "flaky" for h in report.histories)


def test_longitudinal_skips_runs_without_provenance() -> None:
    # Older runs carry no scenarioHash, so they can't be grouped by identity — counted, not grouped.
    report = longitudinal([_manifest(None, True), _manifest("sha256:a", True)])
    assert report.skipped == 1
    assert len(report.histories) == 1


def test_longitudinal_keys_by_scenario_name() -> None:
    report = longitudinal(
        [
            _manifest("sha256:a", True, names=("login",)),
            _manifest("sha256:a", False, names=("login",)),
        ]
    )
    (h,) = report.histories
    assert h.name == "login" and h.scenario_hash == "sha256:a"


def test_longitudinal_localizes_the_flaky_scenario_within_a_run() -> None:
    # A run stamps one fingerprint over its whole suite; per-scenario keying pins which one flaked.
    a_pass_b_pass = {
        "ok": True,
        "provenance": {"scenarioHash": "sha256:a"},
        "scenarios": [{"scenario": "login", "ok": True}, {"scenario": "pay", "ok": True}],
    }
    a_pass_b_fail = {
        "ok": False,
        "provenance": {"scenarioHash": "sha256:a"},
        "scenarios": [{"scenario": "login", "ok": True}, {"scenario": "pay", "ok": False}],
    }
    report = longitudinal([a_pass_b_pass, a_pass_b_fail])
    by_name = {h.name: h.classification for h in report.histories}
    assert by_name == {"login": "deterministic", "pay": "flaky"}


def test_longitudinal_sorts_flaky_first() -> None:
    report = longitudinal(
        [
            _manifest("sha256:stable", True),
            _manifest("sha256:stable", True),
            _manifest("sha256:flaky", True),
            _manifest("sha256:flaky", False),
        ]
    )
    assert report.histories[0].scenario_hash == "sha256:flaky"


def test_render_longitudinal_marks_flaky() -> None:
    out = render_longitudinal(
        longitudinal([_manifest("sha256:a", True), _manifest("sha256:a", False)])
    )
    assert "flaky" in out.lower()


def test_cli_history_reports_flaky_and_exits_zero(tmp_path: Path) -> None:
    # A runs dir with the same scenario hash passing then failing is flagged flaky, exit 0 (advisory).
    runs = tmp_path / "runs"
    for i, ok in enumerate((True, False)):
        d = runs / f"run-{i}"
        d.mkdir(parents=True)
        (d / "manifest.json").write_text(json.dumps(_manifest("sha256:a", ok)), encoding="utf-8")
    result = runner.invoke(app, ["audit", "--history", str(runs)])
    assert result.exit_code == 0
    assert "flaky" in result.output.lower()


def test_cli_history_json(tmp_path: Path) -> None:
    runs = tmp_path / "runs"
    d = runs / "run-0"
    d.mkdir(parents=True)
    (d / "manifest.json").write_text(json.dumps(_manifest("sha256:a", True)), encoding="utf-8")
    result = runner.invoke(app, ["audit", "--history", str(runs), "--json"])
    assert result.exit_code == 0
    payload = json.loads(result.output)
    h = payload["histories"][0]
    # classification / pass_rate are real fields, so tooling reading the JSON gets the verdict.
    assert h["scenario_hash"] == "sha256:a"
    assert h["classification"] == "unproven" and h["pass_rate"] == 1.0


def test_cli_history_missing_dir_exits_two(tmp_path: Path) -> None:
    result = runner.invoke(app, ["audit", "--history", str(tmp_path / "nope")])
    assert result.exit_code == 2


def test_cli_history_with_scenario_is_usage_error(tmp_path: Path) -> None:
    # --history mines past runs; a positional scenario can't filter it, so combining them is a usage
    # error rather than silently ignoring the scenario the user passed.
    runs = tmp_path / "runs"
    runs.mkdir()
    scn = tmp_path / "s.yaml"
    scn.write_text("- name: x\n  steps: []\n", encoding="utf-8")
    result = runner.invoke(app, ["audit", str(scn), "--history", str(runs)])
    assert result.exit_code == 2 and "--history" in result.output


def test_cli_history_skips_non_utf8_manifest(tmp_path: Path) -> None:
    # A manifest that isn't valid UTF-8 carries no usable provenance; it's skipped like a malformed
    # one rather than crashing the whole longitudinal view on one bad file.
    runs = tmp_path / "runs"
    bad = runs / "run-bad"
    bad.mkdir(parents=True)
    (bad / "manifest.json").write_bytes(b"\xff\xfe not valid utf-8")
    good = runs / "run-good"
    good.mkdir(parents=True)
    (good / "manifest.json").write_text(json.dumps(_manifest("sha256:a", True)), encoding="utf-8")
    result = runner.invoke(app, ["audit", "--history", str(runs), "--json"])
    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert [h["scenario_hash"] for h in payload["histories"]] == ["sha256:a"]


def _audit_project(tmp_path: Path) -> tuple[Path, Path]:
    """A scenario file + a minimal config with a `demo` target, for the --repeat CLI path."""
    scn = tmp_path / "s.yaml"
    scn.write_text("- name: x\n  steps:\n    - tap: { id: home.start }\n", encoding="utf-8")
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        ("targets:\n  demo:\n    platform: ios\n    subject: {id: com.example.demo}\n"),
        encoding="utf-8",
    )
    return scn, cfg


def test_repeat_one_exits_two(tmp_path: Path) -> None:
    # --repeat 1 can't be diffed; it's a usage error, not a silent fall-through to the static audit.
    scn, _ = _audit_project(tmp_path)
    result = runner.invoke(app, ["audit", str(scn), "--repeat", "1"])
    assert result.exit_code == 2 and "K>=2" in result.output


def test_repeat_cli_requires_target(tmp_path: Path) -> None:
    # --repeat without --target can't reach a device, so it exits 2 before touching any backend.
    scn, _ = _audit_project(tmp_path)
    result = runner.invoke(app, ["audit", str(scn), "--repeat", "2"])
    assert result.exit_code == 2 and "--repeat needs --target" in result.output


def test_repeat_cli_rejects_a_multi_target_scenario(tmp_path: Path) -> None:
    # BE-0428: `run_all` itself refuses a scenario declaring 2+ targets too, but only after this
    # command's own device/server startup already ran (a bare ValueError, uncaught here) — so
    # `_repeat_audit` checks it first, exiting 2 cleanly before any of that startup cost.
    scn = tmp_path / "cross.yaml"
    scn.write_text(
        "- name: cross-target\n"
        "  targets: [demo, other]\n"
        "  steps:\n"
        "    - target: demo\n"
        "      tap: { id: home.start }\n",
        encoding="utf-8",
    )
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        ("targets:\n  demo:\n    platform: ios\n    subject: {id: com.example.demo}\n"),
        encoding="utf-8",
    )
    result = runner.invoke(
        app,
        ["audit", str(scn), "--repeat", "2", "--target", "demo", "--config", str(cfg)],
    )
    assert result.exit_code == 2
    assert "not yet implemented" in result.output
    assert "cross-target" in result.output


def test_repeat_cli_rejects_a_target_mismatched_single_declared_target(tmp_path: Path) -> None:
    # BE-0428 regression: a scenario declaring exactly one target must run against that one — the
    # multi-target guard above only covers two or more. Without this check, `--target web` on a
    # scenario declaring `targets: [ios]` would pass every other check (a lone declared target's
    # steps are always valid against it) and silently repeat-and-diff against the wrong platform.
    scn = tmp_path / "single.yaml"
    scn.write_text(
        "- name: single-target\n"
        "  targets: [ios]\n"
        "  steps:\n"
        "    - target: ios\n"
        "      tap: { id: home.start }\n",
        encoding="utf-8",
    )
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        (
            "targets:\n"
            "  ios:\n"
            "    platform: ios\n"
            "    subject: {id: com.example.ios}\n"
            "  web:\n"
            "    platform: web\n"
            "    subject: {url: 'http://x/'}\n"
        ),
        encoding="utf-8",
    )
    result = runner.invoke(
        app,
        ["audit", str(scn), "--repeat", "2", "--target", "web", "--config", str(cfg)],
    )
    assert result.exit_code == 2
    assert "web" in result.output
    assert "single-target" in result.output


def test_repeat_cli_allows_a_matching_single_declared_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The membership check must not reject the scenario's own declared target — only a mismatch.
    # The stub keeps the host's booted Simulators out of the gate (issue #2158).
    monkeypatch.setattr(
        "bajutsu.common.backend_cli.simctl.resolve_udid", lambda u, run=None: "FAKE-UDID"
    )
    scn = tmp_path / "single.yaml"
    scn.write_text(
        "- name: single-target\n"
        "  targets: [demo]\n"
        "  steps:\n"
        "    - target: demo\n"
        "      tap: { id: home.start }\n",
        encoding="utf-8",
    )
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        ("targets:\n  demo:\n    platform: ios\n    subject: {id: com.example.demo}\n"),
        encoding="utf-8",
    )
    result = runner.invoke(
        app,
        ["audit", str(scn), "--repeat", "2", "--target", "demo", "--config", str(cfg)],
    )
    # Fails past the membership check (no device on this gate) rather than being rejected by it.
    assert "declared targets" not in result.output


def test_repeat_cli_rejects_a_bad_target_config_hook(tmp_path: Path) -> None:
    # BE-0428: a config-level `hooks.setup` step carrying a `target` that a 0-target scenario
    # would reject must exit 2 cleanly, not crash with a raw traceback from deep inside `run_all`
    # — the multi-target guard above only covers `len(targets) >= 2`.
    scn = tmp_path / "s.yaml"
    scn.write_text("- name: x\n  steps:\n    - tap: { id: home.start }\n", encoding="utf-8")
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        (
            "targets:\n"
            "  demo:\n"
            "    platform: ios\n"
            "    subject: {id: com.example.demo}\n"
            "    hooks:\n"
            "      setup:\n"
            "      - target: web\n"
            "        tap: {id: home.start}\n"
        ),
        encoding="utf-8",
    )
    result = runner.invoke(
        app,
        ["audit", str(scn), "--repeat", "2", "--target", "demo", "--config", str(cfg)],
    )
    assert result.exit_code == 2
    assert "config-level before/after hook" in result.output
    assert "declares no targets" in result.output


def test_repeat_cli_unavailable_backend_exits_two(tmp_path: Path) -> None:
    # An unknown / unavailable actuator fails the preflight (no simctl/browser) and exits 2.
    scn, cfg = _audit_project(tmp_path)
    result = runner.invoke(
        app,
        [
            "audit",
            str(scn),
            "--repeat",
            "2",
            "--target",
            "demo",
            "--backend",
            "nope",
            "--config",
            str(cfg),
        ],
    )
    assert result.exit_code == 2 and "does not match the target's platform" in result.output


def test_repeat_audit_still_stops_the_server_when_shutdown_raises(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """BE-0342: `shutdown()` can now raise a lease's stashed end-of-lease wiring defect. Unlike
    `run`, `audit` has no *outer* `finally` holding `stop_server` — the inner `try/finally` nesting
    around `shutdown()` is the only thing keeping such a defect from leaking the target's
    `launchServer` process for every audit after it."""
    scn, cfg = _audit_project(tmp_path)
    scenarios = load_expanded_scenarios(scn, config_dir=scn.parent)
    stopped: list[bool] = []

    class _FakeEnv:
        def resolve_device(self, udid: str) -> str:
            return udid

    def fake_device_pool(
        udids: list[str], backends: list[str], eff: object, run_dir: Path
    ) -> tuple[object, object]:
        def shutdown() -> None:
            raise AttributeError("no close on this driver")

        return object(), shutdown

    class _FakeHooks:
        """Stands in for the run's hook session: `after_run` is the teardown audit must still run.

        It returns a real phase result, since `audit` reads it to report a teardown that failed.
        """

        def after_run(self, verdict: str) -> HookPhaseResult:
            stopped.append(True)
            return HookPhaseResult()

    def fake_start_hooks_or_exit(eff: object, **_kw: object) -> object:
        return _FakeHooks()

    monkeypatch.setattr(
        audit_command,
        "_select_actuator_or_exit",
        lambda backend, eff, available, worker=None: ("fake", ["fake"]),
    )
    monkeypatch.setattr(audit_command, "environment_for", lambda actuator, udid: _FakeEnv())
    monkeypatch.setattr(audit_command, "device_pool", fake_device_pool)
    monkeypatch.setattr(audit_command, "_start_hooks_or_exit", fake_start_hooks_or_exit)
    monkeypatch.setattr(audit_command, "run_all", lambda *a, **k: [])
    monkeypatch.setattr(analysis_audit, "repeat_diff", lambda runs: object())

    with pytest.raises(AttributeError, match="no close on this driver"):
        audit_command._repeat_audit(scenarios, 2, "demo", "", "booted", str(cfg), False)

    assert stopped == [True]  # the afterRun teardown still ran despite shutdown() raising


def test_repeat_audit_keeps_the_device_error_when_shutdown_raises_too(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A lease's stashed teardown defect, raised by `shutdown()` in the `finally`, must not replace
    the device failure already in flight: the operator still gets its message and exit 2, and the
    defect is warned about instead."""
    scn, cfg = _audit_project(tmp_path)
    scenarios = load_expanded_scenarios(scn, config_dir=scn.parent)
    stopped: list[bool] = []

    class _FakeEnv:
        def resolve_device(self, udid: str) -> str:
            return udid

    def fake_device_pool(
        udids: list[str], backends: list[str], eff: object, run_dir: Path
    ) -> tuple[object, object]:
        def shutdown() -> None:
            raise AttributeError("no close on this driver")

        return object(), shutdown

    class _FakeHooks:
        def after_run(self, verdict: str) -> HookPhaseResult:
            stopped.append(True)
            return HookPhaseResult()

    def fake_start_hooks_or_exit(eff: object, **_kw: object) -> object:
        return _FakeHooks()

    def failing_run_all(*_a: object, **_k: object) -> list[object]:
        raise device_errors.DeviceError("no device could be leased")

    monkeypatch.setattr(
        audit_command,
        "_select_actuator_or_exit",
        lambda backend, eff, available, worker=None: ("fake", ["fake"]),
    )
    monkeypatch.setattr(audit_command, "environment_for", lambda actuator, udid: _FakeEnv())
    monkeypatch.setattr(audit_command, "device_pool", fake_device_pool)
    monkeypatch.setattr(audit_command, "_start_hooks_or_exit", fake_start_hooks_or_exit)
    monkeypatch.setattr(audit_command, "run_all", failing_run_all)

    with pytest.raises(typer.Exit) as exc:
        audit_command._repeat_audit(scenarios, 2, "demo", "", "booted", str(cfg), False)

    assert exc.value.exit_code == 2
    captured = capsys.readouterr()
    assert "no device could be leased" in captured.out
    assert "no close on this driver" in captured.err
    assert stopped == [True]


# --- remaining usage-error branches + _read_manifests (BE-0117) ---


def test_cli_history_with_repeat_is_usage_error(tmp_path: Path) -> None:
    # --history reads past runs; --repeat executes new ones. Asking for both is a usage error.
    runs = tmp_path / "runs"
    runs.mkdir()
    result = runner.invoke(app, ["audit", "--history", str(runs), "--repeat", "2"])
    assert result.exit_code == 2
    assert "--history" in result.output and "--repeat" in result.output


def test_cli_no_scenario_no_history_is_usage_error() -> None:
    result = runner.invoke(app, ["audit"])
    assert result.exit_code == 2
    assert "audit needs a scenario file" in result.output


def test_cli_scenario_load_failure_exits_two(tmp_path: Path) -> None:
    # Valid YAML whose content is not a valid scenario (missing `name`): the loader raises a
    # ValidationError (a ValueError), turned into a clean exit 2.
    bad = tmp_path / "bad.yaml"
    bad.write_text("- steps:\n    - tap: { id: ok }\n", encoding="utf-8")
    result = runner.invoke(app, ["audit", str(bad)])
    assert result.exit_code == 2
    assert "failed to load scenario" in result.output


def test_cli_audit_malformed_yaml_exits_two(tmp_path: Path) -> None:
    # YAML that does not parse at all (unclosed flow mapping): the loader normalizes the parse's
    # yaml.YAMLError into a ValueError, so audit's guard turns it into the same clean exit 2 as a
    # structurally-invalid scenario — not an uncaught traceback with exit 1 (BE-0150).
    bad = tmp_path / "broken.yaml"
    bad.write_text("- name: a\n  steps: { id\n", encoding="utf-8")
    result = runner.invoke(app, ["audit", str(bad)])
    assert result.exit_code == 2
    assert "failed to load scenario" in result.output


def test_read_manifests_skips_non_dirs_missing_and_non_dict(tmp_path: Path) -> None:
    from bajutsu.cli._shared import read_manifests

    runs = tmp_path / "runs"
    runs.mkdir()
    (runs / "loose.txt").write_text("x", encoding="utf-8")  # not a directory → skipped
    (runs / "no-manifest").mkdir()  # a run dir without manifest.json → skipped
    listy = runs / "list-manifest"
    listy.mkdir()
    (listy / "manifest.json").write_text(json.dumps([1, 2, 3]), encoding="utf-8")  # non-dict → skip
    good = runs / "good"
    good.mkdir()
    (good / "manifest.json").write_text(json.dumps({"runId": "r1"}), encoding="utf-8")

    assert read_manifests(runs) == [{"runId": "r1"}]


def _audit(yaml: str) -> AuditReport:
    [scenario] = load_scenarios(yaml)
    return audit_scenario(scenario)


def test_all_id_selectors_grade_stable() -> None:
    report = _audit(
        "- name: x\n  steps:\n"
        "    - tap: { id: home.start }\n"
        "    - type: { text: a@b.com, into: { id: auth.email } }\n"
        "  expect:\n"
        "    - exists: { id: home.title }\n"
    )
    assert report.grade == "Stable"
    assert report.stability == 1.0
    assert report.stable == 3 and report.moderate == 0 and report.fragile == 0
    assert report.findings == []


def test_label_selector_is_moderate() -> None:
    report = _audit("- name: x\n  steps:\n    - tap: { label: Submit }\n")
    assert report.grade == "Moderate"
    assert report.moderate == 1 and report.stable == 0
    assert any(f.kind == "moderate-selector" for f in report.findings)


def test_index_selector_is_fragile() -> None:
    report = _audit("- name: x\n  steps:\n    - tap: { label: Row, index: 2 }\n")
    assert report.grade == "Fragile"
    assert report.fragile == 1
    assert any(f.kind == "fragile-selector" and "index" in f.detail for f in report.findings)


def test_index_makes_a_selector_fragile_even_with_id_matches() -> None:
    # `index` is nth-of-many regardless of the other fields, so it dominates the tier.
    report = _audit("- name: x\n  steps:\n    - tap: { idMatches: 'row.*', index: 1 }\n")
    assert report.grade == "Fragile"
    assert report.fragile == 1 and report.stable == 0


def test_within_scope_is_graded_too() -> None:
    # a stable outer id scoped within a fragile (index) container still carries a determinism risk
    report = _audit(
        "- name: x\n  steps:\n    - tap: { id: row.open, within: { label: List, index: 2 } }\n"
    )
    assert report.fragile == 1  # the nested within selector
    assert report.stable == 1  # the outer id
    assert report.grade == "Fragile"


def test_no_selectors_renders_cleanly() -> None:
    report = _audit("- name: x\n  steps:\n    - swipe: { from: [0.5, 0.8], to: [0.5, 0.2] }\n")
    assert report.selectors == 0
    assert "stability: n/a (no selectors)" in render(report)


def test_coordinate_swipe_is_flagged_and_fragile() -> None:
    report = _audit("- name: x\n  steps:\n    - swipe: { from: [0.5, 0.8], to: [0.5, 0.2] }\n")
    assert report.grade == "Fragile"
    assert any(f.kind == "coordinate-gesture" for f in report.findings)


def test_directional_swipe_on_an_id_is_stable() -> None:
    report = _audit("- name: x\n  steps:\n    - swipe: { on: { id: list }, direction: up }\n")
    assert report.grade == "Stable"
    assert report.stable == 1


def test_directional_drag_on_an_id_is_stable() -> None:
    # `drag` is a selector-bearing action too (BE-0227); the audit walks its `on` id like swipe's.
    report = _audit("- name: x\n  steps:\n    - drag: { on: { id: divider }, direction: left }\n")
    assert report.grade == "Stable"
    assert report.stable == 1


def test_referenced_ids_includes_drag_targets() -> None:
    # An id reached only through a `drag` step must still register in the coverage map, or it
    # escapes the audit the way swipe/pinch/rotate targets don't (BE-0227).
    scenarios = load_scenarios(
        "- name: x\n  steps:\n    - drag: { on: { id: gest.divider }, direction: left }\n"
    )
    assert referenced_ids(scenarios[0]) == {"gest.divider"}


def test_referenced_ids_includes_scroll_targets_and_containers() -> None:
    # Both a `scroll` step's target and its `within` container must register in the coverage map,
    # or an id reached only through a scroll escapes the audit (BE-0326).
    scenarios = load_scenarios(
        "- name: x\n  steps:\n"
        "    - scroll: { to: { id: notice.row.20 }, within: { id: notice.list } }\n"
    )
    assert referenced_ids(scenarios[0]) == {"notice.row.20", "notice.list"}


def test_referenced_ids_reaches_inside_a_group() -> None:
    # A `group:` step is compile-time-only and gone by `run`, but the editor audits the scenario's
    # live (unexpanded) text — an id reached only through a `group` must still register, or it
    # escapes the audit the same way BE-0227's drag targets once did.
    scenarios = load_scenarios(
        "- name: x\n  steps:\n    - group: { name: login, steps: [{ tap: { id: auth.submit } }] }\n"
    )
    assert referenced_ids(scenarios[0]) == {"auth.submit"}


def test_referenced_ids_reaches_setup_cleanup_and_interrupt_steps() -> None:
    # The coverage map (BE-0050) and impact analysis (BE-0321) share the audit's selector walk, so
    # an id written only outside `steps` must register with them too.
    scenarios = load_scenarios(
        "- name: x\n"
        "  setup:\n    - tap: { id: s.setup }\n"
        "  cleanup:\n    - on: always\n      steps: [{ tap: { id: s.cleanup } }]\n"
        "  interrupts:\n    - condition: { exists: { id: s.dialog } }\n"
        "      steps: [{ tap: { id: s.dismiss } }]\n"
        "  steps:\n    - tap: { id: s.main }\n",
    )
    ids = referenced_ids(scenarios[0])
    assert {"s.setup", "s.cleanup", "s.dismiss", "s.main"} <= ids
    assert scenario_matchable_ids(scenarios[0]) >= {"s.setup", "s.cleanup", "s.dismiss"}


def test_loose_wait_inside_a_group_is_flagged() -> None:
    report = _audit(
        "- name: x\n  steps:\n"
        "    - group: { name: g, steps: [{ wait: { until: screenChanged, timeout: 5 } }] }\n"
    )
    assert any(f.kind == "loose-wait" for f in report.findings)


def test_loose_wait_is_flagged() -> None:
    report = _audit(
        "- name: x\n  steps:\n"
        "    - tap: { id: home.start }\n"
        "    - wait: { until: screenChanged, timeout: 5 }\n"
    )
    # the id tap is stable, but the screenChanged wait waits for no concrete condition
    assert any(f.kind == "loose-wait" for f in report.findings)
    assert report.grade == "Moderate"


def test_concrete_waits_are_not_flagged() -> None:
    report = _audit(
        "- name: x\n  steps:\n"
        "    - wait: { for: { id: home.title }, timeout: 5 }\n"
        "    - wait: { until: { gone: { id: spinner } }, timeout: 3 }\n"
    )
    assert report.findings == []
    assert report.grade == "Stable"


def test_assertion_selectors_are_graded() -> None:
    report = _audit(
        "- name: x\n  steps:\n    - tap: { id: a }\n  expect:\n"
        "    - value: { sel: { label: Total }, equals: '10' }\n"
        "    - enabled: { id: submit }\n"
    )
    # tap id + enabled id = stable; the value's label selector = moderate
    assert report.stable == 2 and report.moderate == 1
    assert report.grade == "Moderate"


def test_control_flow_nested_steps_are_graded() -> None:
    report = _audit(
        "- name: x\n  steps:\n"
        "    - if:\n"
        "        condition: { exists: { id: gate } }\n"
        "        then:\n"
        "          - tap: { index: 0 }\n"
    )
    # the nested index tap is reached and graded fragile
    assert report.fragile == 1
    assert report.grade == "Fragile"


def test_render_is_human_readable() -> None:
    report = _audit("- name: checkout\n  steps:\n    - tap: { label: Buy }\n")
    text = render(report)
    assert "checkout" in text
    assert "grade: Moderate" in text
    assert "Buy" in text or "label" in text


def test_cli_audits_a_file_and_exits_zero(tmp_path: Path) -> None:
    scn = tmp_path / "s.yaml"
    scn.write_text("- name: x\n  steps:\n    - tap: { label: Submit }\n", encoding="utf-8")
    result = runner.invoke(app, ["audit", str(scn)])
    assert result.exit_code == 0  # advisory: never gates, even with findings
    assert "grade: Moderate" in result.output


def test_cli_json_output(tmp_path: Path) -> None:
    scn = tmp_path / "s.yaml"
    scn.write_text("- name: x\n  steps:\n    - tap: { id: ok }\n", encoding="utf-8")
    result = runner.invoke(app, ["audit", str(scn), "--json"])
    assert result.exit_code == 0
    [report] = json.loads(result.output)
    assert report["grade"] == "Stable"
    assert report["stable"] == 1


def test_cli_missing_file_exits_two(tmp_path: Path) -> None:
    result = runner.invoke(app, ["audit", str(tmp_path / "nope.yaml")])
    assert result.exit_code == 2
    assert "scenario not found" in result.output


def test_referenced_ids_uses_only_the_primary_candidate() -> None:
    # A cross-platform selector (BE-0221) lists several id spellings of one logical id. Coverage
    # buckets by `namespace_of` (splits on `.`), so only the primary (SPEC, dotted) candidate is a
    # referenced id — an underscore alternate would register as a spurious off-namespace id.
    scenarios = load_scenarios(
        "- name: x\n  steps:\n    - tap: { id: [stable.refresh, stable_refresh] }\n"
        "  expect:\n    - count: { sel: { idMatches: [stable.row.*, stable_row_*] }, atLeast: 1 }\n"
    )
    assert referenced_ids(scenarios[0]) == {"stable.refresh", "stable.row.*"}


def test_repeat_cli_rejects_an_unresolvable_hook_token(tmp_path: Path) -> None:
    # BE-0501: a token naming no visible hook fails before any device work, as `run` does.
    scn, cfg = _audit_project(tmp_path)
    scn.write_text(
        "- name: x\n  hooks: {beforeScenario: [{name: card, cmd: x}]}\n"
        "  steps:\n    - type: {text: '${hooks.nope.id}', into: {id: a}}\n",
        encoding="utf-8",
    )
    argv = ["audit", str(scn), "--repeat", "2", "--target", "demo", "--config", str(cfg)]
    result = runner.invoke(app, argv)
    assert result.exit_code == 2
    assert "names no hook" in result.output


def test_repeat_runs_a_scenario_s_own_commands_every_time(tmp_path: Path) -> None:
    # BE-0501: audit replays the scenario, so its preparation runs before each repeat.
    seen = tmp_path / "seen.txt"
    script = tmp_path / "seed.sh"
    script.write_text(f"#!/bin/sh\necho x >> {seen}\nexit 3\n", encoding="utf-8")
    script.chmod(0o755)
    scn = tmp_path / "s.yaml"
    scn.write_text(
        f"- name: x\n  hooks: {{beforeScenario: [{{cmd: '{script}'}}]}}\n"
        "  steps:\n    - tap: { id: home.start }\n",
        encoding="utf-8",
    )
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        "targets:\n  demo:\n    platform: web\n    subject: {url: 'http://127.0.0.1:8/'}\n",
        encoding="utf-8",
    )
    argv = ["audit", str(scn), "--repeat", "2", "--target", "demo", "--backend", "fake"]
    result = runner.invoke(app, [*argv, "--config", str(cfg)])
    assert seen.read_text().split() == ["x", "x"], result.output


@pytest.mark.usefixtures("virtual_deadlines")
def test_a_failed_after_run_of_a_repeat_audit_is_reported_and_exits_2(tmp_path: Path) -> None:
    # A teardown that did not hold exits 2, as it does for `run` (BE-0491); `audit` reporting it and
    # exiting 0 would leave whatever a `beforeRun` hook started undone with nobody told.
    scn = tmp_path / "s.yaml"
    scn.write_text("- name: x\n  steps: []\n", encoding="utf-8")
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        "targets:\n"
        "  demo:\n"
        "    platform: ios\n"
        "    subject: {id: com.example.demo}\n"
        "    hooks:\n"
        "      beforeRun: [{name: seed, cmd: 'true'}]\n"
        "      afterRun: [{name: teardown, cmd: 'false'}]\n",
        encoding="utf-8",
    )
    result = runner.invoke(
        app,
        [
            "audit",
            str(scn),
            "--repeat",
            "2",
            "--target",
            "demo",
            "--backend",
            "fake",
            "--config",
            str(cfg),
        ],
    )
    assert result.exit_code == 2, result.output
    assert "afterRun failed" in result.output and "teardown" in result.output


def test_setup_and_cleanup_steps_are_graded_like_steps() -> None:
    report = _audit(
        "- name: x\n"
        "  setup:\n"
        "    - swipe: { from: [0.5, 0.8], to: [0.5, 0.2] }\n"
        "    - tap: { index: 2, label: Foo }\n"
        "  cleanup:\n"
        "    - on: always\n"
        "      steps:\n"
        "        - wait: { until: screenChanged, timeout: 5 }\n"
        "  steps:\n"
        "    - tap: { id: ok }\n"
    )
    kinds = {f.kind for f in report.findings}
    assert "coordinate-gesture" in kinds
    assert "loose-wait" in kinds
    assert (report.selectors, report.stable, report.fragile) == (2, 1, 1)
    assert report.grade == "Fragile"
    # Each finding names the list it was written in, so a reviewer knows which one to open.
    assert {f.where for f in report.findings if f.kind == "coordinate-gesture"} == {"setup: swipe"}
    assert any(f.where.startswith("setup: tap") for f in report.findings)
    assert any(f.where == "cleanup: wait" for f in report.findings)


def test_sleep_and_wait_findings_name_their_step_list() -> None:
    report = _audit(
        "- name: x\n"
        "  setup:\n    - wait: { until: settled, timeout: 5 }\n"
        "  cleanup:\n    - on: always\n"
        "      steps: [{ sleep: { seconds: 8, reason: the modal animates out } }]\n"
        "  steps:\n    - sleep: { seconds: 1, reason: debounce }\n"
    )
    assert {f.where for f in report.findings if f.kind == "fixed-sleep"} == {
        "cleanup: sleep",
        "sleep",
    }
    assert {f.where for f in report.findings if f.kind == "cycle-settle"} == {"setup: wait"}
