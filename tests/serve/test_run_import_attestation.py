"""BE-0581 units 1 and 5: a registered executor's signature stores `attested`, and serve refuses a
forged or replayed one."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from _run_import import RUN_ID, real_run
from _shared import FakeObjectStore
from sqlalchemy import Engine

from bajutsu.common.report.archive import archive_run_dir
from bajutsu.common.run_identity.attestation import (
    EXECUTOR_KEY_VARIABLE,
    ExecutorCredential,
    attest_in_place,
    attest_run,
    format_executor_key,
)
from bajutsu.common.run_identity.run_signature import sign_run
from bajutsu.common.run_identity.signing import generate_signing_pair
from bajutsu.serve import operations as ops
from bajutsu.serve.executors import DEPLOYMENT_VARIABLE
from bajutsu.serve.server.artifacts import ObjectStorageArtifactStore
from bajutsu.serve.server.db import RunExecutorRecord, SqlRepository
from bajutsu.serve.server.models import Base
from bajutsu.serve.state import ServeState

_NOT_REGISTERED = "the run's executor is not registered for this organization"


def _hosted(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> tuple[ServeState, SqlRepository]:
    engine = serve_engine()
    Base.metadata.create_all(engine)
    repo = SqlRepository(engine)
    for org in ("default", "acme"):
        repo.ensure_org(org, slug=org, name=org)
    repo.upsert_user("editor", org_id="default", github_login="editor", email="e@x", role="editor")
    state = ServeState(runs_dir=tmp_path / "runs", repository=repo)
    state.object_store = FakeObjectStore()
    state.artifacts = ObjectStorageArtifactStore(state.object_store, prefix="artifacts/")
    return state, repo


def _register(state: ServeState, org: str = "default") -> ExecutorCredential:
    """Register a new environment the way a machine does: it makes the pair, serve gets the public half."""
    seed, public_key = generate_signing_pair()
    body, status = ops.create_run_executor(
        state, org, {"name": "ci box", "kind": "runner", "publicKey": public_key}
    )
    assert status == 200, body
    assert "seed" not in json.dumps(body) and "executorKey" not in body
    return ExecutorCredential(body["id"], body["org"], body["deployment"], seed)


def _zip(run: Path, out: Path, credential: ExecutorCredential) -> Path:
    manifest = attest_run(run, credential)
    out.write_bytes(archive_run_dir(run, replace={"manifest.json": json.dumps(manifest).encode()}))
    return out


def test_a_run_attested_by_a_registered_executor_imports_as_attested(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, repo = _hosted(serve_engine, tmp_path)
    credential = _register(state)
    zip_path = _zip(real_run(tmp_path / "ci"), tmp_path / "run.zip", credential)

    body, status = ops.import_run(state, zip_path, actor="editor")

    assert status == 200, body
    row = repo.get_run(RUN_ID)
    assert row is not None and row.executor is not None
    assert (row.executor["kind"], row.executor["id"], row.executor["trust"]) == (
        "executor",
        credential.executor_id,
        "attested",
    )
    assert row.executor["label"] == "ci box"
    # The claim the CLI stamped stays on record, as the claim it is.
    assert row.original_executor is not None
    assert row.original_executor["trust"] == "declared"
    manifest = json.loads(state.artifacts.open_bytes(f"{RUN_ID}/manifest.json") or b"{}")
    assert manifest["provenance"]["attestation"]["trust"] == "attested"


def test_a_machine_that_holds_the_key_attests_the_run_it_finished(
    serve_engine: Callable[..., Engine], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state, repo = _hosted(serve_engine, tmp_path)
    credential = _register(state)
    monkeypatch.setenv(EXECUTOR_KEY_VARIABLE, format_executor_key(credential))
    run = real_run(tmp_path / "worker")
    assert attest_in_place(run)
    zip_path = tmp_path / "run.zip"
    zip_path.write_bytes(archive_run_dir(run))

    assert ops.import_run(state, zip_path, actor="editor")[1] == 200
    row = repo.get_run(RUN_ID)
    assert row is not None and row.executor is not None
    assert row.executor["trust"] == "attested"


def test_a_run_attested_and_signed_by_an_api_key_keeps_the_key_and_ranks_attested(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    from bajutsu.common.run_identity.signing import parse_signing_key
    from bajutsu.serve import api_keys
    from bajutsu.serve.server.db.api_key_record import ApiKeyRecord

    state, repo = _hosted(serve_engine, tmp_path)
    credential = _register(state)
    key = api_keys.new_key()
    repo.create_api_key(
        ApiKeyRecord(
            id=key.id,
            org_id="default",
            name="ci key",
            role="editor",
            secret_hash=key.secret_hash,
            expires_at=datetime(2999, 1, 1, tzinfo=UTC),
            public_key=key.public_key,
        )
    )
    parsed = parse_signing_key(key.signing_key)
    assert parsed is not None
    run = real_run(tmp_path / "ci")
    attested = attest_run(run, credential)
    (run / "manifest.json").write_text(json.dumps(attested))
    signed = sign_run(run, key_id=parsed[0], seed=parsed[1])
    zip_path = tmp_path / "run.zip"
    zip_path.write_bytes(
        archive_run_dir(run, replace={"manifest.json": json.dumps(signed).encode()})
    )

    assert ops.import_run(state, zip_path, actor="editor")[1] == 200
    row = repo.get_run(RUN_ID)
    assert row is not None and row.executor is not None
    assert (row.executor["kind"], row.executor["id"], row.executor["trust"]) == (
        "apiKey",
        key.id,
        "attested",
    )


def _refused(state: ServeState, zip_path: Path, reason: str) -> None:
    body, status = ops.import_run(state, zip_path, actor="editor")
    assert status == 400, body
    assert body == {"error": reason}


def test_an_unregistered_other_org_or_revoked_executor_gets_one_refusal(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, repo = _hosted(serve_engine, tmp_path)
    seed, _ = generate_signing_pair()
    ghost = ExecutorCredential("0123456789abcdef", "default", "default", seed)
    _refused(state, _zip(real_run(tmp_path / "a"), tmp_path / "a.zip", ghost), _NOT_REGISTERED)

    foreign = _register(state, "acme")
    forged = ExecutorCredential(foreign.executor_id, "default", "default", foreign.seed)
    _refused(state, _zip(real_run(tmp_path / "b"), tmp_path / "b.zip", forged), _NOT_REGISTERED)

    own = _register(state)
    assert ops.revoke_run_executor(state, "default", own.executor_id)[1] == 200
    _refused(state, _zip(real_run(tmp_path / "c"), tmp_path / "c.zip", own), _NOT_REGISTERED)
    assert repo.get_run(RUN_ID) is None


def test_a_signature_made_for_another_deployment_or_org_is_refused(
    serve_engine: Callable[..., Engine], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state, _ = _hosted(serve_engine, tmp_path)
    credential = _register(state)
    reason = "the run's attestation was made for another organization or deployment"
    other_site = ExecutorCredential(credential.executor_id, "default", "elsewhere", credential.seed)
    zip_path = _zip(real_run(tmp_path / "a"), tmp_path / "a.zip", other_site)
    _refused(state, zip_path, reason)
    # The same zip lands where its deployment is the one it was signed for.
    monkeypatch.setenv(DEPLOYMENT_VARIABLE, "elsewhere")
    assert ops.import_run(state, zip_path, actor="editor")[1] == 200


def test_a_swapped_file_or_forged_signature_is_refused_and_audited(
    serve_engine: Callable[..., Engine], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state, repo = _hosted(serve_engine, tmp_path)
    seen: list[dict[str, Any]] = []
    monkeypatch.setattr(repo, "record_audit", lambda **kw: seen.append(kw))
    credential = _register(state)
    run = real_run(tmp_path / "ci")
    zip_path = _zip(run, tmp_path / "run.zip", credential)
    (run / "scenario.yaml").write_text((run / "scenario.yaml").read_text())
    (run / "extra.json").write_text("{}")
    manifest = attest_run(real_run(tmp_path / "other"), credential)
    tampered = tmp_path / "t.zip"
    tampered.write_bytes(
        archive_run_dir(run, replace={"manifest.json": json.dumps(manifest).encode()})
    )

    _refused(state, tampered, "the run's files do not match its attested digest")
    assert any(e["action"] == "run.import.refused" for e in seen)
    assert zip_path.exists()


def test_a_replayed_run_id_cannot_overwrite_stored_evidence(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, repo = _hosted(serve_engine, tmp_path)
    credential = _register(state)
    first = _zip(real_run(tmp_path / "a"), tmp_path / "a.zip", credential)
    assert ops.import_run(state, first, actor="editor")[1] == 200
    stored = repo.get_run(RUN_ID)

    run = real_run(tmp_path / "b")
    (run / "notes.txt").write_text("different evidence")
    second = _zip(run, tmp_path / "b.zip", credential)
    body, status = ops.import_run(state, second, actor="editor")

    assert status == 409, body
    assert repo.get_run(RUN_ID) == stored


def test_an_attested_run_must_name_its_own_run_id(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, _ = _hosted(serve_engine, tmp_path)
    credential = _register(state)
    run = real_run(tmp_path / "ci")
    # The bundle reader refuses a *different* id before the attestation is checked, so the
    # attestation's own check is reached only by a manifest that names no run at all.
    unnamed = json.loads((run / "manifest.json").read_text())
    del unnamed["runId"]
    (run / "manifest.json").write_text(json.dumps(unnamed))
    manifest = attest_run(run, credential)
    zip_path = tmp_path / "run.zip"
    zip_path.write_bytes(
        archive_run_dir(run, replace={"manifest.json": json.dumps(manifest).encode()})
    )

    body, status = ops.import_run(state, zip_path, actor="editor")

    assert status == 400, body
    assert body == {"error": "an attested run must name its own run id in manifest.json"}


def test_an_attested_run_naming_another_id_is_refused_by_the_bundle_reader(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, _ = _hosted(serve_engine, tmp_path)
    run = real_run(tmp_path / "ci")
    manifest = attest_run(run, _register(state))
    manifest["runId"] = "someone-elses-run"
    zip_path = tmp_path / "run.zip"
    zip_path.write_bytes(
        archive_run_dir(run, replace={"manifest.json": json.dumps(manifest).encode()})
    )

    body, status = ops.import_run(state, zip_path, actor="editor")

    assert status == 400, body
    assert body == {"error": "manifest.json names a different run than its directory"}


def test_the_registry_lists_revokes_and_validates(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, repo = _hosted(serve_engine, tmp_path)
    _, public = generate_signing_pair()
    ok = {"name": "x", "kind": "runner", "publicKey": public}
    assert ops.create_run_executor(state, "default", {**ok, "name": ""})[1] == 400
    assert ops.create_run_executor(state, "default", {**ok, "kind": "laptop"})[1] == 400
    assert ops.create_run_executor(state, "nope", ok)[1] == 404
    for bad in (None, "", "zz" * 32, public[:-2], 7):
        assert ops.create_run_executor(state, "default", {**ok, "publicKey": bad})[1] == 400
    credential = _register(state)

    listed, status = ops.list_run_executors(state, "default")
    assert status == 200
    assert [e["id"] for e in listed["executors"]] == [credential.executor_id]
    # Neither the public key nor the seed leaves the listing.
    assert "publicKey" not in json.dumps(listed)
    stored = repo.get_run_executor(credential.executor_id)
    assert isinstance(stored, RunExecutorRecord) and stored.public_key

    assert ops.revoke_run_executor(state, "acme", credential.executor_id)[1] == 404
    assert ops.revoke_run_executor(state, "default", credential.executor_id)[1] == 200
    assert ops.list_run_executors(state, "default")[0] == {"executors": []}
    revoked = repo.get_run_executor(credential.executor_id)
    assert revoked is not None and revoked.revoked_at is not None


def test_the_registry_needs_a_database(tmp_path: Path) -> None:
    state = ServeState(runs_dir=tmp_path / "runs")
    _, public = generate_signing_pair()
    body = {"name": "x", "kind": "runner", "publicKey": public}
    assert ops.create_run_executor(state, "default", body)[1] == 409
