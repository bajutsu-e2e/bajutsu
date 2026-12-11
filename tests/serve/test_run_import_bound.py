"""BE-0581 unit 2: a run a CI job uploads is compared with the session's verified claims, and earns
`bound` only from a workflow the org registered."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from _run_import import RUN_ID, real_run
from _shared import FakeObjectStore
from pydantic import ValidationError
from sqlalchemy import Engine

from bajutsu.common.report.archive import archive_run_dir
from bajutsu.serve import operations as ops
from bajutsu.serve.orgs import AllowedRepository, OrgConfig
from bajutsu.serve.server.artifacts import ObjectStorageArtifactStore
from bajutsu.serve.server.db import SqlRepository
from bajutsu.serve.server.models import Base
from bajutsu.serve.state import ServeState

ACTOR = "repo:acme/app"
WORKFLOW = "acme/app/.github/workflows/e2e.yml@refs/heads/main"
JOB = {
    "runId": "900",
    "checkRunId": "42",
    "ref": "refs/heads/main",
    "workflowRef": WORKFLOW,
    "sha": "abc1234def",
}
REGISTERED = {"repository": "acme/app", "workflowRef": WORKFLOW, "ref": "refs/heads/main"}


def _hosted(
    serve_engine: Callable[..., Engine], tmp_path: Path, roster: list[dict[str, Any]]
) -> tuple[ServeState, SqlRepository]:
    engine = serve_engine()
    Base.metadata.create_all(engine)
    repo = SqlRepository(engine)
    repo.ensure_org("default", slug="default", name="default")
    repo.set_org_membership(
        "default",
        members=[],
        github_orgs=[],
        github_teams=[],
        editor_teams=[],
        allowed_repositories=[{**e, "attest": e.get("attest", False)} for e in roster],
    )
    state = ServeState(runs_dir=tmp_path / "runs", repository=repo)
    state.object_store = FakeObjectStore()
    state.artifacts = ObjectStorageArtifactStore(state.object_store, prefix="artifacts/")
    return state, repo


def _zip(tmp_path: Path, **provenance: Any) -> Path:
    run = real_run(tmp_path / "ci")
    manifest = json.loads((run / "manifest.json").read_text())
    manifest.setdefault("provenance", {}).update(provenance)
    zip_path = tmp_path / "run.zip"
    zip_path.write_bytes(
        archive_run_dir(run, replace={"manifest.json": json.dumps(manifest).encode()})
    )
    return zip_path


def _stored(state: ServeState) -> dict[str, Any]:
    manifest: dict[str, Any] = json.loads(
        state.artifacts.open_bytes(f"{RUN_ID}/manifest.json") or b"{}"
    )
    provenance: dict[str, Any] = manifest["provenance"]
    return provenance


def _import(
    state: ServeState, zip_path: Path, job: dict[str, str] | None = None
) -> tuple[Any, int]:
    return ops.import_run(
        state, zip_path, actor=ACTOR, machine_org="default", ci_job=JOB if job is None else job
    )


def test_a_registered_workflow_earns_bound_and_its_claims_are_stored(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, _ = _hosted(serve_engine, tmp_path, [{**REGISTERED, "attest": True}])

    body, status = _import(state, _zip(tmp_path))

    assert status == 200, body
    block = _stored(state)["ciAttestation"]
    assert block["bound"] is True
    assert block["repository"] == "acme/app" and block["checkRunId"] == "42"
    assert block["workflowRef"] == WORKFLOW and block["sha"] == "abc1234def"


def test_an_unregistered_workflow_imports_without_bound(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, _ = _hosted(serve_engine, tmp_path, [REGISTERED])

    assert _import(state, _zip(tmp_path))[1] == 200
    assert _stored(state)["ciAttestation"]["bound"] is False


def test_a_job_outside_the_registered_workflow_gets_no_bound(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, _ = _hosted(serve_engine, tmp_path, [{**REGISTERED, "attest": True}])

    other = {**JOB, "workflowRef": "acme/app/.github/workflows/evil.yml@refs/heads/main"}
    assert _import(state, _zip(tmp_path), other)[1] == 200
    assert _stored(state)["ciAttestation"]["bound"] is False


def test_an_upload_that_is_not_a_machine_session_stores_no_attestation(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, _ = _hosted(serve_engine, tmp_path, [{**REGISTERED, "attest": True}])

    assert ops.import_run(state, _zip(tmp_path), actor="editor")[1] == 200
    assert "ciAttestation" not in _stored(state)


def test_a_forged_attestation_in_the_zip_is_not_kept(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, _ = _hosted(serve_engine, tmp_path, [REGISTERED])
    zip_path = _zip(tmp_path, ciAttestation={"bound": True, "repository": "evil/x"})

    assert ops.import_run(state, zip_path, actor="editor")[1] == 200
    assert "ciAttestation" not in _stored(state)


@pytest.mark.parametrize(
    "executor",
    [
        {"kind": "ciJob", "id": "acme/app#41", "label": "acme/app#41", "trust": "declared"},
        {"kind": "ciJob", "id": "other/repo#42", "label": "x", "trust": "declared"},
    ],
)
def test_a_run_claiming_another_job_is_refused(
    serve_engine: Callable[..., Engine], tmp_path: Path, executor: dict[str, str]
) -> None:
    state, _ = _hosted(serve_engine, tmp_path, [{**REGISTERED, "attest": True}])

    body, status = _import(state, _zip(tmp_path, executor=executor))

    assert status == 400
    assert "CI job claim" in body["error"]


def test_a_job_claim_on_the_replaced_executor_is_checked_too(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, _ = _hosted(serve_engine, tmp_path, [{**REGISTERED, "attest": True}])
    local = {"kind": "local", "id": "local", "label": "local CLI", "trust": "declared"}
    replaced = {"kind": "ciJob", "id": "acme/app#41", "label": "x", "trust": "declared"}

    body, status = _import(state, _zip(tmp_path, executor=local, originalExecutor=replaced))

    assert status == 400
    assert "CI job claim" in body["error"]


def test_a_matching_executor_does_not_hide_a_foreign_original_claim(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, _ = _hosted(serve_engine, tmp_path, [{**REGISTERED, "attest": True}])
    this_job = {"kind": "ciJob", "id": "acme/app#42", "label": "x", "trust": "declared"}
    foreign = {"kind": "ciJob", "id": "other/repo#1", "label": "x", "trust": "declared"}

    body, status = _import(state, _zip(tmp_path, executor=this_job, originalExecutor=foreign))

    assert status == 400
    assert "CI job claim" in body["error"]


def test_a_refused_job_is_audited(serve_engine: Callable[..., Engine], tmp_path: Path) -> None:
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from bajutsu.serve.server.models import AuditLog

    state, repo = _hosted(serve_engine, tmp_path, [{**REGISTERED, "attest": True}])
    executor = {"kind": "ciJob", "id": "acme/app#41", "label": "x", "trust": "declared"}
    assert _import(state, _zip(tmp_path, executor=executor))[1] == 400

    with Session(repo._engine) as session:
        row = session.scalars(select(AuditLog).where(AuditLog.action == "run.import.refused")).one()
        assert "CI job claim" in row.detail["reason"]


def test_the_stored_block_sits_outside_both_signatures(tmp_path: Path) -> None:
    from bajutsu.common.run_identity.attestation import (
        ExecutorCredential,
        attest_run,
        check_attestation,
    )
    from bajutsu.common.run_identity.run_signature import check_signature, sign_run
    from bajutsu.common.run_identity.signing import generate_signing_pair

    # The block serve stores sits outside both signatures, so a stored run still verifies.
    block = {"ciAttestation": {"repository": "acme/app", "bound": True}}
    run = real_run(tmp_path / "signed")
    seed, public_key = generate_signing_pair()
    signed = sign_run(run, key_id="k" * 16, seed=seed)
    signed["provenance"].update(block)
    assert check_signature(signed, run, public_key) is None

    credential = ExecutorCredential("e" * 16, "default", "default", seed)
    attested = attest_run(run, credential)
    attested["provenance"].update(block)
    assert (
        check_attestation(attested, run, public_key, org_id="default", deployment="default") is None
    )


def test_a_stored_run_that_carries_its_block_imports_again(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, _ = _hosted(serve_engine, tmp_path, [{**REGISTERED, "attest": True}])
    carried = {"repository": "someone/else", "bound": False, "sha": "0"}

    body, status = _import(state, _zip(tmp_path, ciAttestation=carried))

    assert status == 200, body
    block = _stored(state)["ciAttestation"]
    assert (block["repository"], block["bound"]) == ("acme/app", True)


def test_a_run_claiming_this_job_is_accepted(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, _ = _hosted(serve_engine, tmp_path, [{**REGISTERED, "attest": True}])
    executor = {"kind": "ciJob", "id": "Acme/App#42", "label": "x", "trust": "declared"}

    assert _import(state, _zip(tmp_path, executor=executor))[1] == 200


def test_a_source_commit_that_differs_from_the_jobs_is_refused(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, _ = _hosted(serve_engine, tmp_path, [{**REGISTERED, "attest": True}])
    other = {"demo": {"appSource": {"commit": "ffff000"}}}

    body, status = _import(state, _zip(tmp_path, targets=other))

    assert status == 400
    assert "source commit" in body["error"]


def test_a_matching_source_commit_is_accepted(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, _ = _hosted(serve_engine, tmp_path, [{**REGISTERED, "attest": True}])
    same = {"demo": {"appSource": {"commit": "abc1234def0123456789"}}}

    assert _import(state, _zip(tmp_path, targets=same))[1] == 200


@pytest.mark.parametrize(
    "entry",
    [
        {"repository": "acme/app", "attest": True},
        {"repository": "acme/app", "workflowRef": "w", "attest": True},
        {"repository": "acme/app", "ref": "refs/heads/main", "attest": True},
    ],
)
def test_attest_needs_a_workflow_and_a_ref_or_environment(entry: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        AllowedRepository.model_validate(entry)


def test_attest_with_an_environment_is_enough() -> None:
    entry = {"repository": "acme/app", "workflowRef": "w", "environment": "prod", "attest": True}
    assert AllowedRepository.model_validate(entry).attest is True
    assert (
        OrgConfig.model_validate({"allowedRepositories": [entry]}).allowed_repositories[0].attest
        is True
    )
