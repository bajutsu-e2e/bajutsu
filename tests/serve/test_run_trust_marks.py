"""BE-0581 unit 4: the history row carries the `bound` mark and the chain note, and the list filters
by trust level."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from _run_import import RUN_ID, real_run
from _shared import FakeObjectStore, project
from sqlalchemy import Engine

from bajutsu import serve as srv
from bajutsu.common.report.archive import archive_run_dir
from bajutsu.common.report.manifest import executor_summary, history_summary
from bajutsu.common.run_identity.step_chain import record_hashes
from bajutsu.serve import operations as ops
from bajutsu.serve.operations import runs_payload
from bajutsu.serve.operations.run_chain import chain_reported, link_ci_chain
from bajutsu.serve.server.artifacts import ObjectStorageArtifactStore
from bajutsu.serve.server.db import RunRecord, SqlRepository
from bajutsu.serve.server.models import Base
from bajutsu.serve.state import ServeState

HASH = "a" * 64
CI = {
    "repository": "acme/app",
    "workflowRef": "w@refs/heads/main",
    "checkRunId": "42",
    "bound": True,
}


def test_a_vetted_manifest_shows_the_ci_job_and_the_chain_note_and_an_unvetted_one_does_not() -> (
    None
):
    prov = {
        "ciAttestation": {**CI, "token": "must-not-show", "sha": 5},
        "chainCheck": {"compared": True, "records": 7},
    }
    manifest = {"scenarios": [], "provenance": prov}

    shown = executor_summary(manifest, vetted=True)

    assert shown["ciAttestation"] == CI
    assert shown["chainCheck"] == {"compared": True, "records": 7}
    assert "ciAttestation" not in history_summary(manifest)
    assert "chainCheck" not in history_summary(manifest)


def test_a_malformed_note_is_left_out() -> None:
    prov = {"ciAttestation": {"bound": True}, "chainCheck": {"compared": "yes"}}
    assert executor_summary({"provenance": prov}, vetted=True) == {}


def _repo(serve_engine: Callable[..., Engine]) -> SqlRepository:
    engine = serve_engine()
    Base.metadata.create_all(engine)
    repo = SqlRepository(engine)
    repo.ensure_org("default", slug="default", name="Default")
    return repo


def _record(repo: SqlRepository, run_id: str, trust: str | None, *, bound: bool = False) -> None:
    summary: dict[str, Any] = {"id": run_id, "ok": True, "scenarios": [], "passed": 0, "total": 0}
    executor = {"kind": "apiKey", "id": "k", "label": "k", "trust": trust} if trust else None
    if executor:
        summary["executor"] = executor
    if bound:
        summary["ciAttestation"] = {**CI, "bound": True}
    repo.record_run(
        RunRecord(
            id=run_id, org_id="default", status="done", ok=True, summary=summary, executor=executor
        )
    )


def test_the_list_filters_by_trust_level_and_the_bound_mark(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    repo = _repo(serve_engine)
    _record(repo, "r1", "attested")
    _record(repo, "r2", "verified")
    _record(repo, "r3", "declared", bound=True)
    _record(repo, "r4", None)
    scn_dir, cfg, runs = project(tmp_path)
    state = srv.ServeState(
        scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path, repository=repo
    )

    def ids(**query: str) -> list[str]:
        body, status = runs_payload(state, **query)
        assert status == 200
        return sorted(r["id"] for r in body)

    assert ids() == ["r1", "r2", "r3", "r4"]
    assert ids(trust="attested") == ["r1"]
    assert ids(trust="verified") == ["r2"]
    assert ids(trust="bound") == ["r3"]  # the mark is not a rank: r3 stays `declared`
    assert ids(trust="unknown") == ["r4"]
    assert ids(trust="authenticated") == []


def _state(serve_engine: Callable[..., Engine], tmp_path: Path) -> tuple[ServeState, SqlRepository]:
    repo = _repo(serve_engine)
    state = ServeState(runs_dir=tmp_path / "runs", repository=repo)
    state.object_store = FakeObjectStore()
    state.artifacts = ObjectStorageArtifactStore(state.object_store, prefix="artifacts/")
    return state, repo


def _stored_provenance(state: ServeState) -> dict[str, Any]:
    manifest = json.loads(state.artifacts.open_bytes(f"{RUN_ID}/manifest.json") or b"{}")
    prov: dict[str, Any] = manifest["provenance"]
    return prov


def _zip(run: Path, out: Path) -> Path:
    out.write_bytes(archive_run_dir(run))
    return out


def test_an_import_notes_that_it_compared_the_reported_hashes(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, repo = _state(serve_engine, tmp_path)
    run = real_run(tmp_path / "src")
    manifest = json.loads((run / "manifest.json").read_text())
    for scenario in manifest["scenarios"]:
        key = f"{scenario['evidence_prefix']}/{scenario['sid']}"
        hashes = record_hashes(scenario, run)[:-1]
        repo.put_run_chain_hashes("job", [(key, i, h) for i, h in enumerate(hashes)])
    repo.link_run_chain("job", RUN_ID, "default")

    body, status = ops.import_run(state, _zip(run, tmp_path / "a.zip"), actor=None)

    assert status == 200, body
    reported = sum(len(h) for h in repo.get_run_chain_hashes(RUN_ID, "default").values())
    assert reported > 0
    assert _stored_provenance(state)["chainCheck"] == {"compared": True, "records": reported}


def test_an_import_with_no_reported_hashes_notes_that_nothing_was_compared(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, _ = _state(serve_engine, tmp_path)
    run = real_run(tmp_path / "src")
    manifest = json.loads((run / "manifest.json").read_text())
    manifest.setdefault("provenance", {})["chainCheck"] = {"compared": True}  # an uploader's claim
    zip_path = tmp_path / "b.zip"
    zip_path.write_bytes(
        archive_run_dir(run, replace={"manifest.json": json.dumps(manifest).encode()})
    )

    assert ops.import_run(state, zip_path, actor=None)[1] == 200
    assert _stored_provenance(state)["chainCheck"] == {"compared": False}


def _ci_chain(state: ServeState, actor: str | None, **body: Any) -> tuple[Any, int]:
    return ops.ci_chain(state, body, actor=actor, machine_org="default")


def test_only_a_machine_session_reports_hashes_for_its_org(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, repo = _state(serve_engine, tmp_path)
    records = [{"key": "/a", "i": 0, "h": HASH}]

    assert _ci_chain(state, "editor", runId=RUN_ID, records=records)[1] == 403
    assert _ci_chain(state, None, runId=RUN_ID, records=records)[1] == 403
    assert _ci_chain(state, "repo:acme/app", runId=RUN_ID, records=records) == ({"ok": True}, 200)
    # Filed under the repository, and the run's own only once that repository's import links them.
    assert repo.get_run_chain_hashes(RUN_ID, "default") == {}
    link_ci_chain(state, "default", "repo:other/app", RUN_ID)
    assert repo.get_run_chain_hashes(RUN_ID, "default") == {}
    link_ci_chain(state, "default", "repo:acme/app", RUN_ID)
    assert repo.get_run_chain_hashes(RUN_ID, "default") == {"/a": {0: HASH}}
    assert repo.get_run_chain_hashes(RUN_ID, "other") == {}


def test_the_ci_route_validates_the_run_id_and_each_record(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, _ = _state(serve_engine, tmp_path)
    actor = "repo:acme/app"
    good = [{"key": "/a", "i": 0, "h": HASH}]

    assert _ci_chain(state, actor, runId="../x", records=good)[1] == 400
    assert _ci_chain(state, actor, runId=3, records=good)[1] == 400
    assert (
        _ci_chain(state, actor, runId=RUN_ID, records=[{"key": "/a", "i": 0, "h": "no"}])[1] == 400
    )
    assert _ci_chain(state, actor, runId=RUN_ID, records="x")[1] == 400


def test_a_ci_job_that_dropped_a_step_after_reporting_it_is_refused(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, _ = _state(serve_engine, tmp_path)
    run = real_run(tmp_path / "src")
    manifest = json.loads((run / "manifest.json").read_text())
    for scenario in manifest["scenarios"]:
        key = f"{scenario['evidence_prefix']}/{scenario['sid']}"
        records = [
            {"key": key, "i": i, "h": h} for i, h in enumerate(record_hashes(scenario, run)[:-1])
        ]
        assert _ci_chain(state, "repo:acme/app", runId=RUN_ID, records=records)[1] == 200
    del manifest["scenarios"][0]["steps"][0]
    zip_path = tmp_path / "c.zip"
    zip_path.write_bytes(
        archive_run_dir(run, replace={"manifest.json": json.dumps(manifest).encode()})
    )

    body, status = ops.import_run(state, zip_path, actor="repo:acme/app", machine_org="default")

    assert status == 400
    assert "record 0 of scenario" in body["error"]


def test_hashes_another_repository_reported_never_refuse_this_jobs_import(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, _ = _state(serve_engine, tmp_path)
    run = real_run(tmp_path / "src")
    planted = [{"key": "/x", "i": 0, "h": HASH}]
    assert _ci_chain(state, "repo:evil/app", runId=RUN_ID, records=planted)[1] == 200

    body, status = ops.import_run(
        state, _zip(run, tmp_path / "d.zip"), actor="repo:acme/app", machine_org="default"
    )

    assert status == 200, body


def test_a_serve_with_no_database_keeps_no_step_hashes() -> None:
    state = ServeState(runs_dir=Path("runs"))
    body, status = ops.ci_chain(state, {}, actor="repo:acme/app", machine_org="default")
    assert status == 503, body
    assert not chain_reported(state, "default", RUN_ID)


def test_a_chain_note_keeps_only_a_positive_integer_count() -> None:
    def shown(records: object) -> object:
        note = {"chainCheck": {"compared": True, "records": records}}
        return executor_summary({"provenance": note}, vetted=True)["chainCheck"]

    assert shown(3) == {"compared": True, "records": 3}
    assert shown(True) == {"compared": True}
    assert shown(0) == {"compared": True}
    assert shown("3") == {"compared": True}


def test_an_unknown_trust_value_is_refused(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    scn_dir, cfg, runs = project(tmp_path)
    state = srv.ServeState(
        scenarios_dir=scn_dir,
        config=cfg,
        runs_dir=runs,
        cwd=tmp_path,
        repository=_repo(serve_engine),
    )
    body, status = runs_payload(state, trust="atested")
    assert status == 400 and "trust" in body["error"]


def test_a_chain_note_that_compared_nothing_is_kept() -> None:
    note = {"chainCheck": {"compared": False}}
    assert executor_summary({"provenance": note}, vetted=True)["chainCheck"] == {"compared": False}
