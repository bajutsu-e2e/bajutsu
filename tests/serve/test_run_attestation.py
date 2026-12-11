"""BE-0581: an executor key signs what its machine ran, bound to an org and a deployment."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from _run_import import real_run

from bajutsu.common.run_identity.attestation import (
    EXECUTOR_KEY_VARIABLE,
    ExecutorCredential,
    attest_in_place,
    attest_run,
    check_attestation,
    format_executor_key,
    parse_executor_key,
)
from bajutsu.common.run_identity.executor import ATTESTATION_KEY
from bajutsu.common.run_identity.run_signature import check_signature, sign_run
from bajutsu.common.run_identity.signing import generate_signing_pair
from bajutsu.serve.jobs import _record_provenance
from bajutsu.serve.state import ServeState
from bajutsu.serve.state.job import Job

_ID = "0123456789abcdef"


def _credential(org: str = "acme", deployment: str = "prod") -> tuple[ExecutorCredential, str]:
    seed, public = generate_signing_pair()
    return ExecutorCredential(_ID, org, deployment, seed), public


def test_the_executor_token_round_trips() -> None:
    credential, _ = _credential()
    assert parse_executor_key(format_executor_key(credential)) == credential


@pytest.mark.parametrize(
    "value",
    ["", "bajutsuexec1", "bajutsuexec1.!!", "other.eyJ9", "bajutsuexec1.W10", "bajutsu_x_y"],
)
def test_a_string_without_the_token_shape_does_not_parse(value: str) -> None:
    assert parse_executor_key(value) is None


def test_an_attestation_holds_for_its_org_deployment_and_files(tmp_path: Path) -> None:
    credential, public = _credential()
    run = real_run(tmp_path)
    manifest = attest_run(run, credential)
    assert check_attestation(manifest, run, public, org_id="acme", deployment="prod") is None


def test_an_attestation_is_refused_on_another_org_or_deployment(tmp_path: Path) -> None:
    credential, public = _credential()
    run = real_run(tmp_path)
    manifest = attest_run(run, credential)
    other_org = check_attestation(manifest, run, public, org_id="rival", deployment="prod")
    other_site = check_attestation(manifest, run, public, org_id="acme", deployment="staging")
    assert other_org is not None and "another organization or deployment" in other_org
    assert other_site is not None and "another organization or deployment" in other_site


def test_an_attestation_fails_when_a_file_or_the_manifest_changes(tmp_path: Path) -> None:
    credential, public = _credential()
    run = real_run(tmp_path)
    manifest = attest_run(run, credential)
    manifest["ok"] = not manifest["ok"]
    assert "does not verify" in str(
        check_attestation(manifest, run, public, org_id="acme", deployment="prod")
    )
    manifest["ok"] = not manifest["ok"]
    (run / "extra.json").write_text("{}")
    assert "do not match" in str(
        check_attestation(manifest, run, public, org_id="acme", deployment="prod")
    )


def test_an_attestation_fails_for_another_public_key(tmp_path: Path) -> None:
    credential, _ = _credential()
    _, stranger = generate_signing_pair()
    run = real_run(tmp_path)
    manifest = attest_run(run, credential)
    reason = check_attestation(manifest, run, stranger, org_id="acme", deployment="prod")
    assert reason is not None and "does not verify" in reason


def test_what_serve_rewrites_after_the_run_is_not_signed(tmp_path: Path) -> None:
    credential, public = _credential()
    run = real_run(tmp_path)
    manifest = attest_run(run, credential)
    prov = manifest["provenance"]
    prov["executor"] = {"kind": "local", "id": "x", "label": "x", "trust": "declared"}
    prov["uploader"] = {"kind": "user", "id": "u", "label": "u", "trust": "authenticated"}
    prov["source"] = "import"
    prov[ATTESTATION_KEY].update({"trust": "attested", "executorName": "ci-box"})
    assert check_attestation(manifest, run, public, org_id="acme", deployment="prod") is None


def test_an_incomplete_attestation_is_refused(tmp_path: Path) -> None:
    credential, public = _credential()
    run = real_run(tmp_path)
    manifest = attest_run(run, credential)
    del manifest["provenance"][ATTESTATION_KEY]["signature"]
    reason = check_attestation(manifest, run, public, org_id="acme", deployment="prod")
    assert reason == "the run's attestation is incomplete"


def test_attesting_leaves_the_run_on_disk_as_it_ran(tmp_path: Path) -> None:
    credential, _ = _credential()
    run = real_run(tmp_path)
    before = (run / "manifest.json").read_bytes()
    attest_run(run, credential)
    assert (run / "manifest.json").read_bytes() == before


def test_a_machine_with_an_executor_key_attests_in_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    credential, public = _credential()
    run = real_run(tmp_path)
    monkeypatch.setenv(EXECUTOR_KEY_VARIABLE, format_executor_key(credential))
    assert attest_in_place(run) is True
    manifest = json.loads((run / "manifest.json").read_text())
    assert check_attestation(manifest, run, public, org_id="acme", deployment="prod") is None


def test_a_machine_without_a_key_leaves_the_manifest_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = real_run(tmp_path)
    before = (run / "manifest.json").read_bytes()
    monkeypatch.delenv(EXECUTOR_KEY_VARIABLE, raising=False)
    assert attest_in_place(run) is False
    assert (run / "manifest.json").read_bytes() == before


def test_an_unusable_key_is_logged_and_the_run_stays_unsigned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    run = real_run(tmp_path)
    before = (run / "manifest.json").read_bytes()
    monkeypatch.setenv(EXECUTOR_KEY_VARIABLE, "not-a-token")
    assert attest_in_place(run) is False
    assert (run / "manifest.json").read_bytes() == before
    assert EXECUTOR_KEY_VARIABLE in caplog.text


def _worker_job(run_dir: Path) -> tuple[ServeState, Job]:
    state = ServeState(config=None, runs_dir=run_dir.parent, cwd=run_dir.parent.parent)
    return state, Job(
        cmd=["x"], run_id=run_dir.name, provenance={"source": "upload", "sha256": "z"}
    )


def test_a_job_that_rewrites_the_manifest_signs_it_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    credential, public = _credential()
    run = real_run(tmp_path / "runs")
    monkeypatch.setenv(EXECUTOR_KEY_VARIABLE, format_executor_key(credential))
    assert attest_in_place(run)
    state, job = _worker_job(run)

    _record_provenance(state, job)

    manifest = json.loads((run / "manifest.json").read_text())
    assert manifest["provenance"]["sha256"] == "z"
    assert check_attestation(manifest, run, public, org_id="acme", deployment="prod") is None


def test_a_job_on_a_machine_without_the_key_drops_the_stale_attestation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    credential, _ = _credential()
    run = real_run(tmp_path / "runs")
    monkeypatch.setenv(EXECUTOR_KEY_VARIABLE, format_executor_key(credential))
    assert attest_in_place(run)
    monkeypatch.delenv(EXECUTOR_KEY_VARIABLE)
    state, job = _worker_job(run)

    _record_provenance(state, job)

    manifest = json.loads((run / "manifest.json").read_text())
    assert ATTESTATION_KEY not in manifest["provenance"]


def test_an_api_key_signature_survives_what_serve_stamps_on_an_attestation(
    tmp_path: Path,
) -> None:
    credential, _ = _credential()
    run = real_run(tmp_path)
    stored = attest_run(run, credential)
    stored["provenance"][ATTESTATION_KEY].update({"trust": "attested", "executorName": "ci-box"})
    (run / "manifest.json").write_text(json.dumps(stored))
    seed, public = generate_signing_pair()

    signed = sign_run(run, key_id="0123456789abcdef", seed=seed)
    # Serve stamps its verdict after the signature was made, as it does on every import.
    signed["provenance"][ATTESTATION_KEY].update({"trust": "attested", "executorName": "renamed"})

    assert check_signature(signed, run, public) is None


def test_a_broken_signing_install_never_reaches_the_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    credential, _ = _credential()
    run = real_run(tmp_path)
    before = (run / "manifest.json").read_bytes()
    monkeypatch.setenv(EXECUTOR_KEY_VARIABLE, format_executor_key(credential))

    def broken(*_args: object, **_kwargs: object) -> None:
        raise ImportError("cryptography is half installed")

    monkeypatch.setattr("bajutsu.common.run_identity.attestation.attest_run", broken)

    assert attest_in_place(run) is False
    assert (run / "manifest.json").read_bytes() == before
    assert "could not attest" in caplog.text


def test_a_deeply_nested_token_is_a_malformed_key_not_a_crash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import base64

    raw = b"[" * 100_000 + b"]" * 100_000
    # Pins the premise: at this depth the parser itself raises, so the fix is what returns None.
    with pytest.raises(RecursionError):
        json.loads(raw)
    nested = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    token = f"bajutsuexec1.{nested}"
    assert parse_executor_key(token) is None

    run = real_run(tmp_path)
    monkeypatch.setenv(EXECUTOR_KEY_VARIABLE, token)
    assert attest_in_place(run) is False
    assert EXECUTOR_KEY_VARIABLE in caplog.text
