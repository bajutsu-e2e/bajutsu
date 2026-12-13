"""Who executed a run, and how far that claim can be believed (BE-0576).

Pure metadata about a run: it never enters the scenario hash, a step, or an assertion, so it cannot
change a verdict. The `trust` level records how the value was obtained, not whether the run passed.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Literal

ExecutorKind = Literal["user", "apiKey", "ciJob", "local", "executor"]
Trust = Literal["attested", "verified", "authenticated", "declared", "unknown"]

EXECUTOR_KEY: Final = "executor"
ORIGINAL_EXECUTOR_KEY: Final = "originalExecutor"
# Set by the server that authenticated an import, never by the upload (BE-0576).
UPLOADER_KEY: Final = "uploader"
# An executor environment's signature block (BE-0581), and the fields serve stamps on it on import,
# which no signature covers so that a stored run can be exported and imported again.
ATTESTATION_KEY: Final = "attestation"
SERVE_SET_ATTESTATION_FIELDS: Final = ("trust", "executorName")
# The CI job serve verified as the uploader (BE-0581). Serve alone writes it and no signature covers it,
# so a manifest read anywhere else can carry any value here and a reader must not trust it.
CI_ATTESTATION_KEY: Final = "ciAttestation"
# Serve's note that it compared the run's step chain with the hashes the runner reported while it ran
# (BE-0581). Serve alone writes it and no signature covers it, for the reason `ciAttestation` is not.
CHAIN_CHECK_KEY: Final = "chainCheck"

KINDS: Final[tuple[ExecutorKind, ...]] = ("user", "apiKey", "ciJob", "local", "executor")
TRUSTS: Final[tuple[Trust, ...]] = (
    "attested",
    "verified",
    "authenticated",
    "declared",
    "unknown",
)

# What the CLI stamps on a run it executed. A run recorded before this item carries no executor.
LOCAL_ID: Final = "local"


@dataclass(frozen=True)
class Executor:
    """The principal a run is attributed to.

    `id` is stable (a user id, an API key id, or `<repository>#<check_run_id>`); `label` is display
    text only, and never an email address because the block leaves the server in a zip export.
    The three signature fields are set only on a run a key signed.
    """

    kind: ExecutorKind
    id: str
    label: str
    trust: Trust
    key_id: str | None = None
    content_digest: str | None = None
    signature: str | None = None

    def to_dict(self) -> dict[str, str]:
        doc = {"kind": self.kind, "id": self.id, "label": self.label, "trust": self.trust}
        if self.key_id is not None:
            doc["keyId"] = self.key_id
        if self.content_digest is not None:
            doc["contentDigest"] = self.content_digest
        if self.signature is not None:
            doc["signature"] = self.signature
        return doc

    def unsigned(self) -> Executor:
        """The same identity without the signature fields: the shape `originalExecutor` keeps."""
        return Executor(self.kind, self.id, self.label, self.trust)

    @staticmethod
    def parse(doc: object) -> Executor | None:
        """Read a manifest block back, or None when it is absent or not a well-formed claim."""
        if not isinstance(doc, Mapping):
            return None
        kind, ident, label, trust = (doc.get(k) for k in ("kind", "id", "label", "trust"))
        if kind not in KINDS or trust not in TRUSTS:
            return None
        if not isinstance(ident, str) or not ident or not isinstance(label, str):
            return None
        extras = (doc.get("keyId"), doc.get("contentDigest"), doc.get("signature"))
        if any(e is not None and not isinstance(e, str) for e in extras):
            return None
        return Executor(kind, ident, label, trust, *extras)


def local_executor() -> Executor:
    """The stamp a CLI-run scenario carries until a server or a signing key says otherwise."""
    return Executor("local", LOCAL_ID, "local CLI", "declared")


def user_executor(user_id: str, label: str) -> Executor:
    return Executor("user", user_id, label, "authenticated")


def api_key_executor(key_id: str, name: str, *, trust: Trust = "authenticated") -> Executor:
    return Executor("apiKey", key_id, name, trust)


def registered_executor(executor_id: str, name: str) -> Executor:
    """An execution environment the org registered (BE-0581), vouched for by its own key."""
    return Executor("executor", executor_id, name, "attested")


def ci_job_executor(
    repository: str, check_run_id: str | None, *, run_id: str | None = None
) -> Executor:
    """A CI job, named by its repository and the job's `check_run_id` (BE-0460).

    Falls back to the workflow `run_id` when the token carried no check run, and to the repository
    alone when it carried neither, so the id stays stable for one job.
    """
    job = check_run_id or run_id
    ident = f"{repository}#{job}" if job else repository
    return Executor("ciJob", ident, ident, "authenticated")
