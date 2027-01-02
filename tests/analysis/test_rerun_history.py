"""History views skip a `run --rerun-failed` run unless asked, and the DB mirrors `rerunOf` (BE-0531)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from typer.testing import CliRunner

from bajutsu.analysis.flakiness import rank_flakiness
from bajutsu.cli import app
from bajutsu.serve.jobs import record_run_row
from bajutsu.serve.server.db import RunRecord, SqlRepository
from bajutsu.serve.server.models import Base

runner = CliRunner()


def _write_run(runs: Path, run_id: str, *, ok: bool, rerun_of: str | None = None) -> None:
    run = runs / run_id
    run.mkdir(parents=True)
    manifest: dict[str, object] = {
        "runId": run_id,
        "ok": ok,
        "backend": "fake",
        "provenance": {"scenarioHash": "sha256:a"},
        "scenarios": [{"scenario": "login", "ok": ok, "duration_s": 1.0}],
    }
    if rerun_of is not None:
        manifest["rerunOf"] = rerun_of
    (run / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


@pytest.fixture
def history(tmp_path: Path) -> Path:
    # The first run did not pass; the rerun after an environment repair did.
    _write_run(tmp_path, "20260101-000000", ok=False)
    _write_run(tmp_path, "20260102-000000", ok=True, rerun_of="20260101-000000")
    return tmp_path


def test_flakiness_skips_the_rerun_unless_asked(history: Path) -> None:
    default = json.loads(
        runner.invoke(app, ["flakiness", "--history", str(history), "--json"]).stdout
    )
    counted = json.loads(
        runner.invoke(
            app, ["flakiness", "--history", str(history), "--json", "--include-reruns"]
        ).stdout
    )

    assert [s["runs"] for s in default["scenarios"]] == [1]
    assert [s["classification"] for s in counted["scenarios"]] == ["flaky"]


def test_stats_counts_the_rerun_only_when_asked(history: Path) -> None:
    default = runner.invoke(app, ["stats", "--runs", str(history), "--json"])
    counted = runner.invoke(app, ["stats", "--runs", str(history), "--json", "--include-reruns"])

    assert "runs: 1" in runner.invoke(app, ["stats", "--runs", str(history)]).stdout
    assert default.exit_code == counted.exit_code == 0
    assert json.loads(default.stdout) != json.loads(counted.stdout)


def test_audit_history_counts_the_rerun_only_when_asked(history: Path) -> None:
    default = runner.invoke(app, ["audit", "--history", str(history), "--json"])
    counted = runner.invoke(app, ["audit", "--history", str(history), "--json", "--include-reruns"])

    assert default.exit_code == counted.exit_code == 0
    assert json.loads(default.stdout) != json.loads(counted.stdout)


def test_rank_flakiness_skips_a_record_that_reruns_another_and_does_not_count_it_skipped() -> None:
    runs = [
        RunRecord(id="r1", org_id="o", status="done", ok=False, scenario_hash="sha256:a"),
        RunRecord(
            id="r2", org_id="o", status="done", ok=True, scenario_hash="sha256:a", rerun_of="r1"
        ),
    ]

    default = rank_flakiness(runs)
    counted = rank_flakiness(runs, include_reruns=True)

    assert default.skipped == 0
    assert [s.runs for s in default.scenarios] == [1]
    assert [s.runs for s in counted.scenarios] == [2]


def test_the_database_mirrors_rerun_of_and_an_older_row_reads_as_an_ordinary_run(
    tmp_path: Path,
) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'serve.sqlite'}")
    Base.metadata.create_all(engine)
    repo = SqlRepository(engine)
    repo.ensure_org("default", slug="default", name="Default")
    manifest = {"runId": "r2", "ok": True, "rerunOf": "r1", "scenarios": []}

    record_run_row(
        repo, run_id="r2", org="default", actor=None, label=None, ok=True, manifest=manifest
    )
    record_run_row(
        repo, run_id="r1", org="default", actor=None, label=None, ok=False, manifest=None
    )

    assert repo.get_run("r2").rerun_of == "r1"  # type: ignore[union-attr]
    assert repo.get_run("r1").rerun_of is None  # type: ignore[union-attr]


def test_the_database_flakiness_view_skips_the_rerun(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = f"sqlite:///{tmp_path / 'serve.sqlite'}"
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    repo = SqlRepository(engine)
    repo.ensure_org("default", slug="default", name="Default")
    for run_id, ok, rerun_of in [("20260101-000000", False, None), ("20260102-000000", True, "x")]:
        repo.record_run(
            RunRecord(
                id=run_id,
                org_id="default",
                status="done",
                ok=ok,
                summary={"scenarios": ["login"]},
                scenario_hash="sha256:a",
                rerun_of=rerun_of,
            )
        )
    monkeypatch.setenv("BAJUTSU_DATABASE_URL", url)

    default = json.loads(runner.invoke(app, ["flakiness", "--json"]).stdout)
    counted = json.loads(runner.invoke(app, ["flakiness", "--json", "--include-reruns"]).stdout)

    assert [s["runs"] for s in default["scenarios"]] == [1]
    assert [s["classification"] for s in counted["scenarios"]] == ["flaky"]
