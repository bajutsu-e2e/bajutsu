"""BE-0576 unit 5: a run signed with an API key imports as `verified`, and serve refuses a forged
claim instead of taking the caller's word."""

from __future__ import annotations

import io
import json
import zipfile
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from _run_import import RUN_ID, SCENARIO_YAML, manifest, real_run, run_zip
from _shared import FakeObjectStore
from sqlalchemy import Engine, text

from bajutsu.common.report.archive import archive_run_dir
from bajutsu.common.run_identity.digest_scope import DIGEST_SUFFIXES
from bajutsu.common.run_identity.executor import Executor
from bajutsu.common.run_identity.run_signature import check_signature, sign_run
from bajutsu.common.run_identity.signing import parse_signing_key
from bajutsu.serve import api_keys
from bajutsu.serve import operations as ops
from bajutsu.serve.server.artifacts import ObjectStorageArtifactStore
from bajutsu.serve.server.db import SqlRepository
from bajutsu.serve.server.db.api_key_record import ApiKeyRecord
from bajutsu.serve.server.models import Base
from bajutsu.serve.state import ServeState
from bajutsu.serve.uploads import run_bundle

_REFUSED_KEY = "the run's signing key is not valid for this organization"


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


def _issue(
    repo: SqlRepository,
    org: str = "default",
    *,
    expires_in: timedelta = timedelta(days=30),
    signs: bool = True,
) -> tuple[str, str]:
    """Store a key and return `(key id, seed)`."""
    key = api_keys.new_key()
    repo.create_api_key(
        ApiKeyRecord(
            id=key.id,
            org_id=org,
            name="ci key",
            role="editor",
            secret_hash=key.secret_hash,
            expires_at=datetime.now(UTC) + expires_in,
            public_key=key.public_key if signs else None,
        )
    )
    parsed = parse_signing_key(key.signing_key)
    assert parsed is not None
    return parsed


def _signed_zip_of(run_dir: Path, key: tuple[str, str], out: Path) -> Path:
    manifest = sign_run(run_dir, key_id=key[0], seed=key[1])
    out.write_bytes(
        archive_run_dir(run_dir, replace={"manifest.json": json.dumps(manifest).encode()})
    )
    return out


def _signed_zip(tmp_path: Path, key: tuple[str, str], name: str = "run.zip") -> Path:
    return _signed_zip_of(real_run(tmp_path / "laptop"), key, tmp_path / name)


def _rewrite(path: Path, edit: Callable[[str, bytes], bytes]) -> None:
    """Re-zip *path* with every entry passed through *edit*, as a client could."""
    with zipfile.ZipFile(path) as zf:
        entries = {n: edit(n, zf.read(n)) for n in zf.namelist()}
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)


def _refusals(repo: SqlRepository, monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    seen: list[dict[str, Any]] = []
    monkeypatch.setattr(repo, "record_audit", lambda **kw: seen.append(kw))
    return seen


def test_a_run_signed_by_a_key_of_the_org_imports_as_verified(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, repo = _hosted(serve_engine, tmp_path)
    key = _issue(repo)
    body, status = ops.import_run(state, _signed_zip(tmp_path, key), actor="editor")

    assert status == 200, body
    row = repo.get_run(RUN_ID)
    assert row is not None
    assert row.executor is not None
    assert row.executor["trust"] == "verified"
    assert (row.executor["kind"], row.executor["id"]) == ("apiKey", key[0])
    # The key vouches under its own name; whoever ran it stays on record, as a claim.
    assert row.original_executor is not None
    assert row.original_executor["trust"] == "declared"


def test_the_uploader_is_the_authenticated_caller_and_kept_beside_a_different_executor(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, repo = _hosted(serve_engine, tmp_path)
    key = _issue(repo)
    assert ops.import_run(state, _signed_zip(tmp_path, key), actor="editor")[1] == 200
    manifest = json.loads(state.artifacts.open_bytes(f"{RUN_ID}/manifest.json") or b"{}")
    uploader = manifest["provenance"]["uploader"]
    assert (uploader["kind"], uploader["id"], uploader["trust"]) == (
        "user",
        "editor",
        "authenticated",
    )


def test_an_unsigned_claim_is_stored_as_declared_whatever_the_upload_says(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, repo = _hosted(serve_engine, tmp_path)
    run_dir = real_run(tmp_path / "laptop")
    path = run_dir / "manifest.json"
    manifest = json.loads(path.read_text())
    forged = {"kind": "user", "id": "boss", "label": "boss", "trust": "verified"}
    manifest["provenance"] = {
        **manifest.get("provenance", {}),
        "executor": forged,
        "originalExecutor": {**forged, "trust": "authenticated"},
        "uploader": forged,
    }
    path.write_text(json.dumps(manifest))

    assert ops.import_run(state, run_zip(run_dir, tmp_path / "run.zip"), actor="editor")[1] == 200

    row = repo.get_run(RUN_ID)
    assert row is not None
    assert row.executor == {**forged, "trust": "declared"}
    assert row.original_executor == {**forged, "trust": "declared"}
    stored = json.loads(state.artifacts.open_bytes(f"{RUN_ID}/manifest.json") or b"{}")
    assert stored["provenance"]["uploader"]["id"] == "editor"


def test_a_signed_run_must_name_its_own_run_id(
    serve_engine: Callable[..., Engine], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The zip's directory name is not signed, so a manifest with no run id could be reimported as any."""
    state, repo = _hosted(serve_engine, tmp_path)
    key = _issue(repo)
    refusals = _refusals(repo, monkeypatch)
    run_dir = real_run(tmp_path / "laptop")
    path = run_dir / "manifest.json"
    doc = json.loads(path.read_text())
    doc.pop("runId", None)
    path.write_text(json.dumps(doc))

    body, status = ops.import_run(
        state, _signed_zip_of(run_dir, key, tmp_path / "x.zip"), actor="editor"
    )

    assert status == 400
    assert "must name its own run id" in str(body)
    assert repo.get_run(RUN_ID) is None
    assert refusals


def test_a_run_without_an_executor_stays_unknown(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    state, repo = _hosted(serve_engine, tmp_path)
    run_dir = real_run(tmp_path / "laptop")
    path = run_dir / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest.get("provenance", {}).pop("executor", None)
    path.write_text(json.dumps(manifest))

    assert ops.import_run(state, run_zip(run_dir, tmp_path / "run.zip"), actor="editor")[1] == 200
    row = repo.get_run(RUN_ID)
    assert row is not None
    assert row.executor is None


def test_signing_a_run_with_no_executor_invents_no_ran_as_identity(tmp_path: Path) -> None:
    run_dir = real_run(tmp_path / "laptop")
    path = run_dir / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest.get("provenance", {}).pop("executor", None)
    path.write_text(json.dumps(manifest))
    key = parse_signing_key(api_keys.new_key().signing_key) or ("", "")

    signed = sign_run(run_dir, key_id=key[0], seed=key[1])

    assert "originalExecutor" not in signed["provenance"]


@pytest.mark.parametrize(
    ("what", "edit"),
    [
        ("a swapped screenshot", lambda n, d: b"\x89PNG-swapped" if n.endswith(".png") else d),
        (
            "an edited verdict",
            lambda n, d: (
                json.dumps({**json.loads(d), "ok": not json.loads(d)["ok"]}).encode()
                if n.endswith("manifest.json")
                else d
            ),
        ),
    ],
)
def test_a_signed_run_that_was_changed_afterwards_is_refused_and_audited(
    serve_engine: Callable[..., Engine],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    what: str,
    edit: Callable[[str, bytes], bytes],
) -> None:
    state, repo = _hosted(serve_engine, tmp_path)
    key = _issue(repo)
    audits = _refusals(repo, monkeypatch)
    path = _signed_zip(tmp_path, key)
    _rewrite(path, edit)

    _, status = ops.import_run(state, path, actor="editor")

    assert status == 400, what
    assert repo.get_run(RUN_ID) is None
    assert [a["action"] for a in audits] == ["run.import.refused"]


@pytest.mark.parametrize("problem", ["other-org", "revoked", "expired", "unknown", "cannot-sign"])
def test_a_signature_serve_cannot_vouch_for_is_refused_with_one_answer(
    serve_engine: Callable[..., Engine], tmp_path: Path, problem: str
) -> None:
    state, repo = _hosted(serve_engine, tmp_path)
    if problem == "other-org":
        key = _issue(repo, "acme")
    elif problem == "expired":
        key = _issue(repo, expires_in=timedelta(days=-1))
    elif problem == "cannot-sign":
        key = _issue(repo, signs=False)
    elif problem == "unknown":
        key = parse_signing_key(api_keys.new_key().signing_key) or ("", "")
    else:
        key = _issue(repo)
        assert repo.revoke_api_key(key[0], org_id="default", at=datetime.now(UTC))

    body, status = ops.import_run(state, _signed_zip(tmp_path, key), actor="editor")

    assert (status, body) == (400, {"error": _REFUSED_KEY})
    assert repo.get_run(RUN_ID) is None


def test_a_signature_is_refused_when_the_server_keeps_no_keys(tmp_path: Path) -> None:
    key = parse_signing_key(api_keys.new_key().signing_key) or ("", "")
    state = ServeState(runs_dir=tmp_path / "runs")
    body, status = ops.import_run(state, _signed_zip(tmp_path, key), actor=None)
    assert status == 400
    assert "cannot check a signed run" in body["error"]


def test_the_executor_must_be_the_key_that_signed(tmp_path: Path) -> None:
    run_dir = real_run(tmp_path / "laptop")
    seed_id = parse_signing_key(api_keys.new_key().signing_key) or ("", "")
    pair = api_keys.new_key()
    parsed = parse_signing_key(pair.signing_key) or ("", "")
    manifest = sign_run(run_dir, key_id=parsed[0], seed=parsed[1])
    assert check_signature(manifest, run_dir, pair.public_key) is None
    manifest["provenance"]["executor"]["id"] = seed_id[0]
    assert check_signature(manifest, run_dir, pair.public_key) == (
        "the run's executor is not the key that signed it"
    )


def test_signing_again_keeps_the_identity_the_run_first_had(tmp_path: Path) -> None:
    run_dir = real_run(tmp_path / "laptop")
    first = api_keys.new_key()
    second = api_keys.new_key()
    one = parse_signing_key(first.signing_key) or ("", "")
    two = parse_signing_key(second.signing_key) or ("", "")
    signed = sign_run(run_dir, key_id=one[0], seed=one[1])
    original = signed["provenance"]["originalExecutor"]
    (run_dir / "manifest.json").write_text(json.dumps(signed))

    again = sign_run(run_dir, key_id=two[0], seed=two[1])

    assert again["provenance"]["originalExecutor"] == original
    assert Executor.parse(again["provenance"]["executor"]).key_id == two[0]  # type: ignore[union-attr]
    assert check_signature(again, run_dir, second.public_key) is None


def test_signing_leaves_the_run_on_disk_as_it_ran(tmp_path: Path) -> None:
    run_dir = real_run(tmp_path / "laptop")
    before = (run_dir / "manifest.json").read_bytes()
    key = parse_signing_key(api_keys.new_key().signing_key) or ("", "")
    sign_run(run_dir, key_id=key[0], seed=key[1])
    assert (run_dir / "manifest.json").read_bytes() == before


def test_the_import_keeps_exactly_the_file_types_a_signed_digest_covers() -> None:
    """Narrowing what serve keeps breaks old signatures; widening it would keep unsigned files."""
    assert DIGEST_SUFFIXES == run_bundle._PASSIVE_SUFFIXES


def test_the_signed_archive_unzips_to_the_signed_manifest(tmp_path: Path) -> None:
    key = parse_signing_key(api_keys.new_key().signing_key) or ("", "")
    path = _signed_zip(tmp_path, key)
    with zipfile.ZipFile(io.BytesIO(path.read_bytes())) as zf:
        manifest = json.loads(zf.read(f"{RUN_ID}/manifest.json"))
    assert manifest["provenance"]["executor"]["keyId"] == key[0]


def test_a_null_provenance_key_the_producer_wrote_survives_the_import(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    """Only the keys serve itself rewrites are removed, so a signed run's canonical form holds."""
    state, repo = _hosted(serve_engine, tmp_path)
    key = _issue(repo)
    run_dir = real_run(tmp_path / "laptop")
    path = run_dir / "manifest.json"
    doc = json.loads(path.read_text())
    doc.setdefault("provenance", {})["configSource"] = None
    path.write_text(json.dumps(doc))
    zip_path = _signed_zip_of(run_dir, key, tmp_path / "null.zip")

    assert ops.import_run(state, zip_path, actor="editor")[1] == 200
    stored = json.loads(state.artifacts.open_bytes(f"{RUN_ID}/manifest.json") or b"{}")
    assert "configSource" in stored["provenance"]
    assert stored["provenance"]["configSource"] is None


def test_a_stored_signed_run_downloads_and_imports_again(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    """What serve rewrites on import (trust, source, uploader, dropped active files) is not signed."""
    first, repo = _hosted(serve_engine, tmp_path / "a")
    key = _issue(repo)
    # A hand-built tree that holds one file the import drops, so this exercises a digest that must
    # ignore it for the stored run to verify a second time.
    run_dir = tmp_path / "laptop" / RUN_ID
    run_dir.mkdir(parents=True)
    (run_dir / "manifest.json").write_text(manifest(runId=RUN_ID), encoding="utf-8")
    (run_dir / "scenario.yaml").write_text(SCENARIO_YAML, encoding="utf-8")
    (run_dir / "shot.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
    (run_dir / "hierarchy.xml").write_text("<hierarchy/>", encoding="utf-8")  # dropped on import
    signed = sign_run(run_dir, key_id=key[0], seed=key[1])
    first_zip = tmp_path / "first.zip"
    first_zip.write_bytes(
        archive_run_dir(run_dir, replace={"manifest.json": json.dumps(signed).encode()})
    )
    assert ops.import_run(first, first_zip, actor="editor")[1] == 200
    artifact = first.artifacts.archive(RUN_ID)
    assert artifact is not None
    assert artifact.body is not None
    again = tmp_path / "again.zip"
    again.write_bytes(artifact.body)

    # Another server of the same organization: it holds the key's public half and its own object
    # store. The database is shared in the Postgres lane, so the first copy's row is removed.
    with repo._engine.begin() as conn:
        conn.execute(text("DELETE FROM runs WHERE id = :id"), {"id": RUN_ID})
    second = ServeState(runs_dir=tmp_path / "b" / "runs", repository=repo)
    second.object_store = FakeObjectStore()
    second.artifacts = ObjectStorageArtifactStore(second.object_store, prefix="artifacts/")

    body, status = ops.import_run(second, again, actor="editor")

    assert status == 200, body
    row = repo.get_run(RUN_ID)
    assert row is not None
    assert row.executor is not None
    assert row.executor["trust"] == "verified"


def test_a_signed_manifest_that_cannot_be_canonicalized_is_a_refusal_not_a_crash(
    tmp_path: Path,
) -> None:
    run_dir = real_run(tmp_path / "laptop")
    pair = api_keys.new_key()
    parsed = parse_signing_key(pair.signing_key) or ("", "")
    manifest = sign_run(run_dir, key_id=parsed[0], seed=parsed[1])
    manifest["provenance"]["note"] = "\ud800"  # a lone surrogate does not encode
    assert check_signature(manifest, run_dir, pair.public_key) == (
        "the run's signature does not verify"
    )


@pytest.mark.parametrize("claimed", ["\ud800", "not-a-key-id"])
def test_a_key_id_that_is_no_keys_shape_is_the_same_refusal(
    serve_engine: Callable[..., Engine], tmp_path: Path, claimed: str
) -> None:
    state, repo = _hosted(serve_engine, tmp_path)
    run_dir = real_run(tmp_path / "laptop")
    key = _issue(repo)
    manifest = sign_run(run_dir, key_id=key[0], seed=key[1])
    executor = manifest["provenance"]["executor"]
    executor["keyId"] = executor["id"] = claimed
    path = tmp_path / "run.zip"
    path.write_bytes(
        archive_run_dir(run_dir, replace={"manifest.json": json.dumps(manifest).encode()})
    )

    body, status = ops.import_run(state, path, actor="editor")

    assert (status, body) == (400, {"error": _REFUSED_KEY})
