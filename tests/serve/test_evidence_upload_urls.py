"""Tests for the presigned evidence-upload endpoint (BE-0110 serve path).

`generate_upload_urls` is the control-plane operation behind ``POST /api/runs/<run_id>/upload-urls``:
the server holds the evidence store's credentials and hands the worker holding a job's lease one
presigned PUT URL per file, so the worker uploads a run's evidence over plain HTTP with no cloud
credentials of its own. The server owns the bucket, base prefix and the job's per-run prefix, and
validates the run id and each file path so a worker can't escape the run's key namespace.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from _evidence_uploads import FakeStore, leased_state, org_repo, upload_body, upload_target
from _shared import _post, _serve, project

from bajutsu import serve as srv
from bajutsu.common.run_meta.object_store import EvidenceTarget
from bajutsu.serve import bootstrap
from bajutsu.serve import operations as ops
from bajutsu.serve.server.db import RunRecord
from bajutsu.serve.state import ServeState

_RUN_ID = "20260702-143000"


def test_no_evidence_store_configured_returns_no_urls(tmp_path: Path) -> None:
    state = leased_state(tmp_path, evidence=None)
    payload, status = ops.generate_upload_urls(state, _RUN_ID, upload_body("00-login/after.png"))
    assert status == 200
    assert payload == {"urls": {}}


def test_signs_one_put_url_per_file_keyed_under_the_jobs_prefix_and_run_id(tmp_path: Path) -> None:
    state = leased_state(tmp_path, evidence=upload_target(), evidence_prefix="main/abc1234/")
    payload, status = ops.generate_upload_urls(
        state, _RUN_ID, upload_body("00-login/after.png", "manifest.json")
    )
    assert status == 200
    assert payload["urls"] == {
        "00-login/after.png": (
            "https://signed.example/evidence/acme/main/abc1234/20260702-143000/00-login/after.png"
            "?ct=image/png"
        ),
        "manifest.json": (
            "https://signed.example/evidence/acme/main/abc1234/20260702-143000/manifest.json"
            "?ct=application/json"
        ),
    }


def test_a_prefix_in_the_request_is_ignored(tmp_path: Path) -> None:
    state = leased_state(tmp_path, evidence=upload_target())
    payload, status = ops.generate_upload_urls(
        state, _RUN_ID, upload_body("manifest.json", evidence_prefix="main/elsewhere/")
    )
    assert status == 200
    assert payload["urls"]["manifest.json"].startswith(
        "https://signed.example/evidence/acme/20260702-143000/manifest.json"
    )


@pytest.mark.parametrize(
    ("prefix", "key"),
    [
        ("", "evidence/20260702-143000/"),
        ("main", "evidence/main/20260702-143000/"),
        ("acme-web/", "evidence/acme-web/20260702-143000/"),
        ("main/acme/", "evidence/main/acme/20260702-143000/"),
    ],
)
def test_the_default_org_keeps_the_layout_without_an_org_segment(
    tmp_path: Path, prefix: str, key: str
) -> None:
    state = leased_state(tmp_path, evidence=upload_target(), evidence_prefix=prefix, org="default")
    payload, status = ops.generate_upload_urls(state, _RUN_ID, upload_body("manifest.json"))
    assert status == 200
    assert payload["urls"]["manifest.json"].startswith(f"https://signed.example/{key}manifest.json")


@pytest.mark.parametrize("prefix", ["acme", "acme/", "acme/main/", "./acme/"])
def test_a_default_org_prefix_inside_another_orgs_partition_is_refused(
    tmp_path: Path, prefix: str
) -> None:
    state = leased_state(tmp_path, evidence=upload_target(), evidence_prefix=prefix, org="default")
    payload, status = ops.generate_upload_urls(state, _RUN_ID, upload_body("manifest.json"))
    assert status == 400
    assert "urls" not in payload


def test_a_default_org_run_id_naming_another_org_is_refused(tmp_path: Path) -> None:
    state = leased_state(tmp_path, evidence=upload_target(), org="default")
    _, status = ops.generate_upload_urls(state, "acme", upload_body("manifest.json"))
    assert status == 400


def test_a_deleted_orgs_partition_is_still_refused(tmp_path: Path) -> None:
    state = leased_state(tmp_path, evidence=upload_target(), evidence_prefix="gone/", org="default")
    assert state.repository is not None
    assert state.repository.create_org(slug="gone", name="gone")
    assert state.repository.soft_delete_org("gone", at=datetime.now(UTC))
    _, status = ops.generate_upload_urls(state, _RUN_ID, upload_body("manifest.json"))
    assert status == 400


def test_another_org_may_use_an_org_name_inside_its_own_partition(tmp_path: Path) -> None:
    state = leased_state(tmp_path, evidence=upload_target(), evidence_prefix="other/")
    payload, status = ops.generate_upload_urls(state, _RUN_ID, upload_body("manifest.json"))
    assert status == 200
    assert payload["urls"]["manifest.json"].startswith(
        f"https://signed.example/evidence/acme/other/{_RUN_ID}/"
    )


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({"files": ["manifest.json"]}, 400),
        ({"job_id": "j1", "files": ["manifest.json"]}, 400),
        ({"worker_id": "w1", "files": ["manifest.json"]}, 400),
        ({"job_id": "nope", "worker_id": "w1", "files": ["manifest.json"]}, 404),
        ({"job_id": "j1", "worker_id": "w2", "files": ["manifest.json"]}, 409),
    ],
    ids=["neither", "no-worker", "no-job", "unknown-job", "another-worker"],
)
def test_signing_needs_the_lease(tmp_path: Path, body: dict[str, object], expected: int) -> None:
    state = leased_state(tmp_path, evidence=upload_target())
    payload, status = ops.generate_upload_urls(state, _RUN_ID, body)
    assert status == expected
    assert "urls" not in payload


def test_a_finished_job_no_longer_signs(tmp_path: Path) -> None:
    state = leased_state(tmp_path, evidence=upload_target())
    assert state.repository is not None
    assert state.repository.complete_job("j1", result={"ok": True}, worker_id="w1")
    _, status = ops.generate_upload_urls(state, _RUN_ID, upload_body("manifest.json"))
    assert status == 409


@pytest.mark.parametrize("org", ["other", "acme"])
def test_a_job_with_no_assigned_id_cannot_name_a_recorded_run(tmp_path: Path, org: str) -> None:
    state = leased_state(tmp_path, evidence=upload_target())
    assert state.repository is not None
    state.repository.record_run(RunRecord(id=_RUN_ID, org_id=org, status="done"))
    _, status = ops.generate_upload_urls(state, _RUN_ID, upload_body("manifest.json"))
    assert status == 409


def test_no_database_means_no_lease_to_sign_under(tmp_path: Path) -> None:
    state = ServeState(runs_dir=tmp_path / "runs")
    state.evidence = upload_target()
    _, status = ops.generate_upload_urls(state, _RUN_ID, upload_body("manifest.json"))
    assert status == 503


def test_invalid_run_id_is_rejected(tmp_path: Path) -> None:
    state = leased_state(tmp_path, evidence=upload_target())
    _, status = ops.generate_upload_urls(state, "../etc", upload_body("manifest.json"))
    assert status == 400


@pytest.mark.parametrize("prefix", ["../../secret/", "/abs/"])
def test_an_unsafe_job_prefix_is_rejected(tmp_path: Path, prefix: str) -> None:
    state = leased_state(tmp_path, evidence=upload_target(), evidence_prefix=prefix)
    _, status = ops.generate_upload_urls(state, _RUN_ID, upload_body("manifest.json"))
    assert status == 400


def test_file_path_traversal_is_rejected(tmp_path: Path) -> None:
    state = leased_state(tmp_path, evidence=upload_target())
    _, status = ops.generate_upload_urls(state, _RUN_ID, upload_body("../../etc/passwd"))
    assert status == 400


def test_files_must_be_a_list(tmp_path: Path) -> None:
    state = leased_state(tmp_path, evidence=upload_target())
    _, status = ops.generate_upload_urls(
        state, _RUN_ID, {"job_id": "j1", "worker_id": "w1", "files": "manifest.json"}
    )
    assert status == 400


def test_a_non_string_file_entry_is_rejected(tmp_path: Path) -> None:
    state = leased_state(tmp_path, evidence=upload_target())
    _, status = ops.generate_upload_urls(state, _RUN_ID, upload_body("manifest.json", 123))
    assert status == 400


def test_http_upload_urls_route_signs_urls(tmp_path: Path) -> None:
    # The route is reachable through the real stdlib handler, not just the operation (BE-0110).
    server, port = _serve(leased_state(tmp_path, evidence=upload_target()))
    try:
        status, resp = _post(port, f"/api/runs/{_RUN_ID}/upload-urls", upload_body("manifest.json"))
        assert status == 200
        assert resp["urls"]["manifest.json"].startswith(
            "https://signed.example/evidence/acme/20260702-143000/manifest.json"
        )
    finally:
        server.shutdown()
        server.server_close()


def test_start_run_rejects_an_unsafe_evidence_prefix(tmp_path: Path) -> None:
    scn_dir, cfg, runs = project(tmp_path)
    server, port = _serve(
        srv.ServeState(scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path)
    )
    try:
        status, resp = _post(
            port,
            "/api/run",
            {"scenario": "smoke.yaml", "target": "demo", "evidence_prefix": "../escape/"},
        )
        assert status == 400 and "evidence_prefix" in resp["error"]
    finally:
        server.shutdown()
        server.server_close()


def test_start_run_rejects_a_prefix_inside_another_orgs_partition(tmp_path: Path) -> None:
    scn_dir, cfg, runs = project(tmp_path)
    state = srv.ServeState(
        scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path, repository=org_repo()
    )
    state.evidence = upload_target()
    payload, status = ops.start_run(
        state, {"scenario": "smoke.yaml", "target": "demo", "evidence_prefix": "acme/"}
    )
    assert status == 400
    assert payload == {"error": "evidence_prefix is inside another org's partition"}


def test_build_state_holds_the_evidence_target(tmp_path: Path) -> None:
    # The serve wiring carries the CLI-resolved evidence target onto the state unchanged.
    target = EvidenceTarget(store=FakeStore(), base_prefix="evidence/")
    state = bootstrap._build_state(
        runs_dir=tmp_path / "runs",
        config=None,
        scenarios_dir=None,
        root=tmp_path,
        baselines_dir=None,
        max_concurrent=4,
        token=None,
        evidence=target,
    )
    assert state.evidence is target


@pytest.mark.parametrize(
    ("objects", "failure", "want"),
    [
        ({}, None, 200),
        ({"evidence/initech-web/r/a.png": b""}, None, 200),
        ({"evidence/initech/r/a.png": b""}, None, 409),
        ({}, OSError("denied"), 503),
    ],
)
def test_create_org_refuses_a_slug_the_evidence_store_already_holds(
    tmp_path: Path, objects: dict[str, bytes], failure: Exception | None, want: int
) -> None:
    store = FakeStore(objects)
    store.fail_with = failure
    repository = org_repo()
    state = leased_state(tmp_path, evidence=EvidenceTarget(store=store, base_prefix="evidence/"))
    state.repository = repository

    _, status = ops.create_org(state, {"slug": "initech"})

    assert status == want
    assert ("initech" in {org.slug for org in repository.list_orgs()}) is (want == 200)


def test_create_org_still_reports_a_taken_slug_as_taken(tmp_path: Path) -> None:
    store = FakeStore({"evidence/acme/r/a.png": b""})
    state = leased_state(tmp_path, evidence=EvidenceTarget(store=store, base_prefix="evidence/"))
    state.repository = org_repo()

    payload, status = ops.create_org(state, {"slug": "acme"})

    assert status == 409 and "already exists" in payload["error"]
