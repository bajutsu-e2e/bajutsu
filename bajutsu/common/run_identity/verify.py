"""Check a finished run's provenance without serve (BE-0581 unit 4).

Serve checks a run's signatures, attestation, and step chain on import. This repeats those checks
from the run directory alone, with a public key the caller supplies, so a reader who does not trust
the server can still test the evidence. It reads files and never touches a verdict.

A signature check needs the key to check it against, and the files carry none: a run that is signed
but has no key supplied reports `skipped`, never `pass`. The chain check proves internal
consistency only. Comparing it with the hashes a runner reported while it executed is serve's job.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Literal

from bajutsu.common.run_identity.attestation import attestation_block, check_attestation
from bajutsu.common.run_identity.executor import EXECUTOR_KEY, Executor
from bajutsu.common.run_identity.run_signature import MANIFEST, check_signature, content_digest
from bajutsu.common.run_identity.step_chain import CHAIN_KEY, check_chain
from bajutsu.common.run_meta.files import RunArtifactReader

Status = Literal["pass", "fail", "skipped", "absent"]

_PROVENANCE: Final = "provenance"


@dataclass(frozen=True)
class Check:
    """One check's name, its outcome, and the reason when it did not pass."""

    name: str
    status: Status
    detail: str = ""


@dataclass(frozen=True)
class VerifyReport:
    checks: tuple[Check, ...]

    @property
    def ok(self) -> bool:
        """Whether no check failed. A skipped or absent check is not a failure."""
        return all(c.status != "fail" for c in self.checks)


def verify_run(
    run_dir: Path,
    *,
    api_key_public: str | None = None,
    executor_public: str | None = None,
    org_id: str | None = None,
    deployment: str | None = None,
) -> VerifyReport:
    """Check *run_dir*'s digest, signature, attestation, and step chain.

    *org_id* and *deployment* pin where an attestation must have been made; left out, the check
    holds the attestation to the values it names itself, which proves the signature and not the place.

    Raises:
        ValueError: The run has no readable manifest.
    """
    manifest = _read_manifest(run_dir)
    return VerifyReport(
        (
            _digest_check(manifest, run_dir),
            _signature_check(manifest, run_dir, api_key_public),
            _attestation_check(manifest, run_dir, executor_public, org_id, deployment),
            _chain_check(manifest, run_dir),
        )
    )


def _read_manifest(run_dir: Path) -> dict[str, Any]:
    try:
        manifest = json.loads(RunArtifactReader(run_dir).read_bytes(MANIFEST))
    except (OSError, ValueError) as e:
        raise ValueError(f"{run_dir} has no readable {MANIFEST}") from e
    if not isinstance(manifest, dict):
        raise ValueError(f"{run_dir}/{MANIFEST} is not a JSON object")  # noqa: TRY004 - one error for callers
    return manifest


def _claimed_digests(manifest: dict[str, Any]) -> list[str]:
    prov = manifest.get(_PROVENANCE)
    out: list[str] = []
    if isinstance(prov, dict):
        signed = Executor.parse(prov.get(EXECUTOR_KEY))
        if signed is not None and signed.content_digest is not None:
            out.append(signed.content_digest)
    block = attestation_block(manifest)
    if block is not None and isinstance(block.get("contentDigest"), str):
        out.append(block["contentDigest"])
    return out


def _digest_check(manifest: dict[str, Any], run_dir: Path) -> Check:
    claimed = _claimed_digests(manifest)
    if not claimed:
        return Check("digest", "absent", "the run records no content digest")
    actual = content_digest(run_dir)
    if any(c != actual for c in claimed):
        return Check("digest", "fail", "the run's files do not match the digest it records")
    return Check("digest", "pass")


def _signature_check(manifest: dict[str, Any], run_dir: Path, public_key: str | None) -> Check:
    prov = manifest.get(_PROVENANCE)
    claimed = Executor.parse(prov.get(EXECUTOR_KEY)) if isinstance(prov, dict) else None
    if claimed is None or claimed.signature is None:
        return Check("signature", "absent", "no API key signed the run")
    if public_key is None:
        return Check("signature", "skipped", "pass --api-key-public to check it")
    reason = check_signature(manifest, run_dir, public_key)
    return Check("signature", "pass") if reason is None else Check("signature", "fail", reason)


def _attestation_check(
    manifest: dict[str, Any],
    run_dir: Path,
    public_key: str | None,
    org_id: str | None,
    deployment: str | None,
) -> Check:
    block = attestation_block(manifest)
    if block is None:
        return Check("attestation", "absent", "no execution environment signed the run")
    if public_key is None:
        return Check("attestation", "skipped", "pass --executor-public to check it")
    org = org_id or str(block.get("orgId", ""))
    place = deployment or str(block.get("deployment", ""))
    reason = check_attestation(manifest, run_dir, public_key, org_id=org, deployment=place)
    return Check("attestation", "pass") if reason is None else Check("attestation", "fail", reason)


def _chain_check(manifest: dict[str, Any], run_dir: Path) -> Check:
    prov = manifest.get(_PROVENANCE)
    if not isinstance(prov, dict) or CHAIN_KEY not in prov:
        return Check("chain", "absent", "the run records no step chain")
    result = check_chain(manifest, run_dir)
    if not result.ok:
        return Check("chain", "fail", result.reason)
    return Check(
        "chain", "pass", "internally consistent; serve compares it with the reported hashes"
    )
