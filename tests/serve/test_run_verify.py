"""BE-0581 unit 4: `bajutsu verify` repeats serve's checks from the run directory and a supplied key."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from _run_import import real_run
from typer.testing import CliRunner

from bajutsu.cli import app
from bajutsu.common.run_identity.attestation import ExecutorCredential, attest_run
from bajutsu.common.run_identity.run_signature import sign_run
from bajutsu.common.run_identity.signing import generate_signing_pair
from bajutsu.common.run_identity.step_chain import compute_chain
from bajutsu.common.run_identity.verify import VerifyReport, verify_run

_ID = "0123456789abcdef"


def _write(run: Path, manifest: dict[str, Any]) -> None:
    (run / "manifest.json").write_text(json.dumps(manifest))


def _with_chain(run: Path) -> dict[str, Any]:
    manifest: dict[str, Any] = json.loads((run / "manifest.json").read_text())
    chain = compute_chain(manifest, run).to_dict()
    manifest.setdefault("provenance", {})["chain"] = chain
    _write(run, manifest)
    return manifest


def _status(report: VerifyReport, name: str) -> str:
    return next(c.status for c in report.checks if c.name == name)


def test_an_unsigned_run_with_a_consistent_chain_passes(tmp_path: Path) -> None:
    run = real_run(tmp_path)
    _with_chain(run)

    report = verify_run(run)

    assert report.ok
    assert _status(report, "chain") == "pass"
    assert _status(report, "signature") == "absent"
    assert _status(report, "attestation") == "absent"
    assert _status(report, "digest") == "absent"


def test_a_run_with_no_chain_reports_it_absent(tmp_path: Path) -> None:
    run = real_run(tmp_path)
    manifest = json.loads((run / "manifest.json").read_text())
    manifest.get("provenance", {}).pop("chain", None)
    _write(run, manifest)
    assert _status(verify_run(run), "chain") == "absent"


def test_a_step_dropped_and_not_rechained_fails_the_chain(tmp_path: Path) -> None:
    run = real_run(tmp_path)
    manifest = _with_chain(run)
    del manifest["scenarios"][0]["steps"][0]
    _write(run, manifest)

    report = verify_run(run)

    assert not report.ok
    assert _status(report, "chain") == "fail"


def test_an_api_key_signature_needs_its_key_and_checks_against_it(tmp_path: Path) -> None:
    run = real_run(tmp_path)
    seed, public = generate_signing_pair()
    _write(run, sign_run(run, key_id=_ID, seed=seed))

    assert _status(verify_run(run), "signature") == "skipped"
    assert verify_run(run).ok
    good = verify_run(run, api_key_public=public)
    assert _status(good, "signature") == "pass" and _status(good, "digest") == "pass"
    _, other = generate_signing_pair()
    assert _status(verify_run(run, api_key_public=other), "signature") == "fail"


def test_an_attestation_is_held_to_the_org_and_deployment_the_caller_pins(tmp_path: Path) -> None:
    run = real_run(tmp_path)
    seed, public = generate_signing_pair()
    _write(run, attest_run(run, ExecutorCredential(_ID, "acme", "prod", seed)))

    assert _status(verify_run(run), "attestation") == "skipped"
    assert _status(verify_run(run, executor_public=public), "attestation") == "pass"
    pinned = verify_run(run, executor_public=public, org_id="acme", deployment="prod")
    assert _status(pinned, "attestation") == "pass"
    elsewhere = verify_run(run, executor_public=public, org_id="acme", deployment="staging")
    assert _status(elsewhere, "attestation") == "fail"


def test_a_swapped_file_fails_the_digest(tmp_path: Path) -> None:
    run = real_run(tmp_path)
    seed, _ = generate_signing_pair()
    _write(run, attest_run(run, ExecutorCredential(_ID, "acme", "prod", seed)))
    shot = next(p for p in run.rglob("*.png"))
    shot.write_bytes(b"forged")

    assert _status(verify_run(run), "digest") == "fail"


def test_a_run_without_a_manifest_raises(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="no readable"):
        verify_run(tmp_path)


def test_the_command_exits_one_on_a_failed_check_and_two_without_a_run(tmp_path: Path) -> None:
    run = real_run(tmp_path)
    manifest = _with_chain(run)
    ok = CliRunner().invoke(app, ["verify", str(run)])
    assert ok.exit_code == 0, ok.output
    assert "ok    chain" in ok.output

    del manifest["scenarios"][0]["steps"][0]
    _write(run, manifest)
    bad = CliRunner().invoke(app, ["verify", str(run)])
    assert bad.exit_code == 1
    assert "FAIL  chain" in bad.output

    assert CliRunner().invoke(app, ["verify", str(tmp_path / "nope")]).exit_code == 2
