"""An execution environment's own signature over the run it executed (BE-0581).

A BE-0576 signature proves a key of the org vouches for a run, and any holder of such a key can sign
evidence for a run that never executed. An attestation narrows that to a registered worker or
runner: the machine that ran the scenarios holds an Ed25519 key the org registered only for it, and
signs the finished manifest and the content digest. Serve then checks the signature against the
public key it stored at registration.

The signature covers the org and the deployment it was made for, so a signed zip cannot be replayed
on another org or deployment where the same key is registered. It is pure packaging: nothing here
touches a verdict, and the scenario hash excludes the block.
"""

from __future__ import annotations

import base64
import binascii
import copy
import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from bajutsu.common.run_identity.executor import (
    ATTESTATION_KEY,
    CHAIN_CHECK_KEY,
    CI_ATTESTATION_KEY,
    EXECUTOR_KEY,
    ORIGINAL_EXECUTOR_KEY,
    SERVE_SET_ATTESTATION_FIELDS,
    UPLOADER_KEY,
)
from bajutsu.common.run_identity.run_signature import MANIFEST, content_digest
from bajutsu.common.run_identity.signing import sign, valid_key_id, verify
from bajutsu.common.run_meta.files import RunArtifactReader

_logger = logging.getLogger(__name__)

EXECUTOR_TOKEN_PREFIX: Final = "bajutsuexec1"  # noqa: S105 - a format marker, not a password
# Where `bajutsu run` reads the token: an environment variable, never an argument, so the seed stays
# out of shell history and process listings.
EXECUTOR_KEY_VARIABLE: Final = "BAJUTSU_EXECUTOR_KEY"

# What serve sets on import, or what another signer rewrites, so none of it is signed: the `executor`
# and `uploader` blocks change after the run (BE-0576), and `trust` and `executorName` are the
# server's verdict on the block, not the signer's claim.
UNSIGNED_BLOCK_FIELDS: Final = ("signature", *SERVE_SET_ATTESTATION_FIELDS)


@dataclass(frozen=True)
class ExecutorCredential:
    """What the machine that ran the scenarios holds: its identity, its place, and its signing seed."""

    executor_id: str
    org_id: str
    deployment: str
    seed: str


def format_executor_key(credential: ExecutorCredential) -> str:
    """The one-time token registration returns. The seed is in it, so it is shown once, never stored."""
    doc = {
        "id": credential.executor_id,
        "org": credential.org_id,
        "deployment": credential.deployment,
        "seed": credential.seed,
    }
    body = base64.urlsafe_b64encode(json.dumps(doc, sort_keys=True).encode()).decode().rstrip("=")
    return f"{EXECUTOR_TOKEN_PREFIX}.{body}"


def parse_executor_key(value: str) -> ExecutorCredential | None:
    """The credential in *value*, or None when it does not have the token's shape."""
    prefix, _, body = value.strip().partition(".")
    if prefix != EXECUTOR_TOKEN_PREFIX or not body:
        return None
    try:
        doc = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except (binascii.Error, ValueError, RecursionError):
        # Deep nesting passes the base64 step and then exhausts the JSON parser.
        return None
    if not isinstance(doc, dict):
        return None
    ident, org, deployment, seed = (doc.get(k) for k in ("id", "org", "deployment", "seed"))
    if not valid_key_id(ident) or not all(isinstance(v, str) and v for v in (org, deployment)):
        return None
    if not isinstance(seed, str) or parse_seed(seed) is None:
        return None
    return ExecutorCredential(str(ident), str(org), str(deployment), seed)


def parse_seed(value: str) -> str | None:
    """The signing seed in *value* (64 hex characters, whitespace around it ignored), or None."""
    seed = value.strip()
    return seed if len(seed) == 64 and _is_hex(seed) else None


def valid_public_key(value: object) -> bool:
    """Whether *value* is an Ed25519 public key in hex, before serve stores it."""
    return isinstance(value, str) and len(value) == 64 and _is_hex(value)


def _is_hex(value: str) -> bool:
    try:
        bytes.fromhex(value)
    except ValueError:
        return False
    return True


def canonical_attested_manifest(manifest: dict[str, Any]) -> bytes:
    """The bytes an attestation covers: the manifest without the blocks others rewrite after the run."""
    doc = copy.deepcopy(manifest)
    prov = doc.get("provenance")
    if isinstance(prov, dict):
        for key in (
            EXECUTOR_KEY,
            ORIGINAL_EXECUTOR_KEY,
            UPLOADER_KEY,
            CI_ATTESTATION_KEY,
            CHAIN_CHECK_KEY,
            "source",
        ):
            prov.pop(key, None)
        block = prov.get(ATTESTATION_KEY)
        if isinstance(block, dict):
            for field in UNSIGNED_BLOCK_FIELDS:
                block.pop(field, None)
    return json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def attest_run(run_dir: Path, credential: ExecutorCredential) -> dict[str, Any]:
    """The run's manifest with an attestation signed by *credential*; *run_dir* stays untouched.

    Raises:
        ValueError: The run has no readable manifest.
    """
    try:
        manifest = json.loads(RunArtifactReader(run_dir).read_bytes(MANIFEST))
    except (OSError, ValueError) as e:
        raise ValueError(f"{run_dir} has no readable {MANIFEST}") from e
    if not isinstance(manifest, dict):
        raise ValueError(f"{run_dir}/{MANIFEST} is not a JSON object")  # noqa: TRY004 - one error for callers
    existing = manifest.get("provenance")
    prov: dict[str, Any] = dict(existing) if isinstance(existing, dict) else {}
    block: dict[str, str] = {
        "executorId": credential.executor_id,
        "orgId": credential.org_id,
        "deployment": credential.deployment,
        "contentDigest": content_digest(run_dir),
    }
    prov[ATTESTATION_KEY] = block
    manifest["provenance"] = prov
    block["signature"] = sign(credential.seed, canonical_attested_manifest(manifest))
    return manifest


def attestation_block(manifest: dict[str, Any]) -> dict[str, Any] | None:
    """The manifest's attestation, or None when it carries none."""
    prov = manifest.get("provenance")
    block = prov.get(ATTESTATION_KEY) if isinstance(prov, dict) else None
    return block if isinstance(block, dict) else None


def attestation_executor_id(manifest: dict[str, Any]) -> str | None:
    """The executor id the attestation claims to be signed by."""
    block = attestation_block(manifest)
    ident = block.get("executorId") if block is not None else None
    return ident if isinstance(ident, str) else None


def check_attestation(
    manifest: dict[str, Any], run_dir: Path, public_key: str, *, org_id: str, deployment: str
) -> str | None:
    """Why the attestation does not hold for *public_key* here, or None when it does.

    It holds only for the org and deployment it was signed for and the files now on disk.
    """
    block = attestation_block(manifest)
    fields = ("executorId", "orgId", "deployment", "contentDigest", "signature")
    if block is None or not all(isinstance(block.get(f), str) and block[f] for f in fields):
        return "the run's attestation is incomplete"
    if block["orgId"] != org_id or block["deployment"] != deployment:
        return "the run's attestation was made for another organization or deployment"
    if block["contentDigest"] != content_digest(run_dir):
        return "the run's files do not match its attested digest"
    try:
        message = canonical_attested_manifest(manifest)
    except (ValueError, RecursionError):
        # A lone surrogate does not encode, and nesting can pass the parser and still not copy.
        return "the run's attestation does not verify"
    if not verify(public_key, message, block["signature"]):
        return "the run's attestation does not verify"
    return None


def attest_in_place(run_dir: Path) -> bool:
    """Sign the finished run's manifest when this machine holds an executor key (BE-0581).

    Returns whether the manifest now carries an attestation. A missing key is the ordinary case and
    stays silent; a key that is set but unusable is logged, and the run is left unsigned, because a
    signing problem never changes what a run reports.
    """
    value = os.environ.get(EXECUTOR_KEY_VARIABLE, "")
    if not value.strip():
        return False
    credential = parse_executor_key(value)
    if credential is None:
        _logger.warning(
            "$%s is not an executor key, so the run is not attested", EXECUTOR_KEY_VARIABLE
        )
        return False
    try:
        manifest = attest_run(run_dir, credential)
        from bajutsu.common.evidence.redaction import Redactor
        from bajutsu.common.evidence.sink import RunArtifactWriter

        RunArtifactWriter(run_dir, Redactor(None)).write_json(MANIFEST, manifest)
    except Exception:  # noqa: BLE001  # no signing failure may touch the verdict already decided
        # Anything: a broken `cryptography` install and a pathological manifest both raise outside
        # OSError and ValueError, and no signing failure may touch the verdict this run already decided.
        _logger.warning("could not attest the run in %s", run_dir, exc_info=True)
        return False
    return True
