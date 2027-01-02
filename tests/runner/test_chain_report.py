"""The step hashes a supervised run reports while it executes (BE-0581 unit 3).

A worker that supervises a run asks for them through the environment. Each hash must equal the one
the manifest's own chain yields, since serve compares the two on import.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from _runner import _eff, _lease

from bajutsu.common.run_identity.step_chain import (
    CHAIN_LINE_PREFIX,
    REPORT_ENV,
    RESTART,
    first_difference,
    parse_chain_line,
    record_hashes,
)
from bajutsu.common.runner import run_and_report
from bajutsu.common.runner.options import EvidenceDirs, RunOptions
from bajutsu.common.scenario import Scenario


def _scenarios() -> list[Scenario]:
    return [
        Scenario.model_validate(
            {
                "name": "a",
                "setup": [{"tap": {"id": "ok"}}],
                "steps": [{"tap": {"id": "ok"}}, {"tap": {"id": "missing"}}],
                "expect": [{"exists": {"id": "ok"}}],
                "cleanup": [{"on": "always", "steps": [{"tap": {"id": "ok"}}]}],
            }
        )
    ]


def _reported(out: str) -> dict[str, dict[int, str]]:
    held: dict[str, dict[int, str]] = {}
    for line in out.split("\n"):
        if (parsed := parse_chain_line(line)) is not None:
            key, index, digest = parsed
            if index != RESTART:  # serve keeps no marker, only what follows it
                held.setdefault(key, {})[index] = digest
    return held


def test_a_supervised_run_reports_the_hashes_its_manifest_chain_holds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(REPORT_ENV, "1")
    _, manifest = run_and_report(_eff(), _scenarios(), _lease, tmp_path / "runs", "run1")
    held = _reported(capsys.readouterr().out)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    [scenario] = data["scenarios"]
    expected = record_hashes(scenario, manifest.parent)
    [(key, reported)] = held.items()
    assert key == f"/{scenario['sid']}"
    # Every record but the closing one, which the manifest alone holds, is reported in order.
    assert sorted(reported) == list(range(len(expected) - 1))
    assert first_difference(reported, expected) is None


def test_an_ordinary_run_prints_no_chain_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv(REPORT_ENV, raising=False)
    run_and_report(_eff(), _scenarios(), _lease, tmp_path / "runs", "run1")
    assert CHAIN_LINE_PREFIX not in capsys.readouterr().out


def test_a_dropped_step_is_found_at_its_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(REPORT_ENV, "1")
    _, manifest = run_and_report(_eff(), _scenarios(), _lease, tmp_path / "runs", "run1")
    [reported] = _reported(capsys.readouterr().out).values()
    scenario = json.loads(manifest.read_text(encoding="utf-8"))["scenarios"][0]
    del scenario["steps"][0]
    assert first_difference(reported, record_hashes(scenario, manifest.parent)) == 1


def test_an_expect_assertion_and_a_matrix_pass_are_chained_under_their_own_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(REPORT_ENV, "1")
    passing = Scenario.model_validate(
        {"name": "p", "steps": [{"tap": {"id": "ok"}}], "expect": [{"exists": {"id": "ok"}}]}
    )
    _, manifest = run_and_report(_eff(), [passing], _lease, tmp_path / "runs", "run1")
    [reported] = _reported(capsys.readouterr().out).values()
    scenario = json.loads(manifest.read_text(encoding="utf-8"))["scenarios"][0]
    expected = record_hashes(scenario, manifest.parent)
    # The step, the `expect` assertion, and the closing record only the manifest holds.
    assert (len(reported), len(expected)) == (2, 3)
    assert first_difference(reported, expected) is None


def test_an_attempt_starts_with_a_restart_marker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(REPORT_ENV, "1")
    run_and_report(_eff(), _scenarios(), _lease, tmp_path / "runs", "run1")
    parsed = [parse_chain_line(line) for line in capsys.readouterr().out.split("\n")]
    assert [p[1] for p in parsed if p is not None][:2] == [RESTART, 0]


def test_a_redacted_field_name_does_not_split_the_runtime_view_from_the_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # `redact.fields` masks every key of that name in the manifest, `target` included; the runtime
    # hash has to see the same masked record or serve would refuse an honest run.
    monkeypatch.setenv(REPORT_ENV, "1")
    scenario = Scenario.model_validate(
        {
            "name": "r",
            "redact": {"fields": ["target"]},
            "steps": [{"tap": {"id": "ok"}}],
        }
    )
    _, manifest = run_and_report(_eff(), [scenario], _lease, tmp_path / "runs", "run1")
    [reported] = _reported(capsys.readouterr().out).values()
    data = json.loads(manifest.read_text(encoding="utf-8"))["scenarios"][0]
    assert first_difference(reported, record_hashes(data, manifest.parent)) is None


def test_a_matrix_pass_reports_the_key_the_manifest_files_its_chain_under(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from bajutsu.common.run_identity.step_chain import scenario_key
    from bajutsu.common.runner import run_all, run_matrix_and_report

    monkeypatch.setenv(REPORT_ENV, "1")
    scenarios = _scenarios()

    def run_pass(engine: str, run_dir: Path) -> list:  # type: ignore[type-arg]
        return run_all(
            _eff(),
            scenarios,
            _lease,
            dirs=EvidenceDirs(
                run_dir=run_dir,
            ),
            options=RunOptions(
                evidence_prefix=engine,
            ),
        )

    _, manifest = run_matrix_and_report(
        _eff(), scenarios, ["chrome"], run_pass, tmp_path / "runs", "run1"
    )
    reported = _reported(capsys.readouterr().out)
    scenario = json.loads(manifest.read_text(encoding="utf-8"))["scenarios"][0]
    assert list(reported) == [scenario_key(scenario)]
    assert (
        first_difference(reported[scenario_key(scenario)], record_hashes(scenario, manifest.parent))
        is None
    )
