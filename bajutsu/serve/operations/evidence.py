"""Presigned evidence-upload serve operation (BE-0110 serve path).

The control plane holds the evidence store's credentials; a worker asks for a presigned PUT URL per
file and uploads over plain HTTP, so it needs no cloud credentials of its own. Like the artifact
uploads (`worker_uploads.py`), signing is tied to the lease on a job: the org and the per-run prefix
come from that job, and the run id and each file path are validated, so a worker can't write outside
the run's key namespace. Keys are partitioned by org with the same `org_prefix` as run artifacts.
"""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from bajutsu.serve.helpers import valid_relative_key, valid_run_id
from bajutsu.serve.operations.presign import sign_put_urls
from bajutsu.serve.operations.worker_uploads import held_job
from bajutsu.serve.orgs import DEFAULT_ORG
from bajutsu.serve.run_assignment import run_id_refusal
from bajutsu.serve.server.object_store import org_prefix
from bajutsu.serve.state import ServeState

if TYPE_CHECKING:
    # Type-only: `server.db` loads SQLAlchemy, which the default serve path never does.
    from bajutsu.serve.server.db.repository import Repository


def in_another_org_partition(repository: Repository, org: str, relative_key: str) -> bool:
    """Whether *org*'s *relative_key*, under the evidence base, lands in another org's partition.

    Only the default org can: its partition is the base itself, while every other org's keys start
    with its own ``<org>/``. A soft-deleted org counts, since its objects are still there.
    """
    if org != DEFAULT_ORG:
        return False
    # Segment-wise, so `./acme` and `acme//x` match and `acme-web` does not.
    key = "".join(f"{part}/" for part in PurePosixPath(relative_key).parts)
    return any(
        key.startswith(f"{other.id}/")
        for other in repository.list_orgs(include_deleted=True)
        if other.id != DEFAULT_ORG
    )


def generate_upload_urls(
    state: ServeState, run_id: str, body: dict[str, Any]
) -> tuple[dict[str, Any], int]:
    """Issue one presigned PUT URL per file for uploading *run_id*'s evidence.

    Keys nest as ``<base_prefix><org>/<evidence_prefix><run_id>/<file>`` — the server's base prefix,
    the leased job's org (no segment for the default org), the job's optional per-run prefix (which
    selects the cloud lifecycle policy), then the run id, so runs never collide. Returns empty ``urls``
    when no evidence store is configured, so a worker can always ask and simply upload nothing.

    The job may name only the run id `run_id_refusal` allows it, and never one another org's
    recorded run holds.

    Args:
        run_id: the run whose evidence is uploaded; must be a safe path segment.
        body: ``{"job_id", "worker_id", "files": [<relative path>, ...]}`` — the worker's leased job
            and id, and the relative file paths to sign.

    Returns:
        ``({"urls": {file: url, ...}}, 200)``, or an error payload: 400 for a missing id or an
        unsafe run id, prefix, or file path or a default-org key inside another org's partition, 404
        for an unknown job, 409 when the worker does not hold the job's lease, the run id belongs to
        another org, or the job may not name it, and 503 when no database is wired to read the lease
        from.
    """
    target = state.evidence
    if target is None:
        return {"urls": {}}, 200
    info, err = held_job(state, body.get("job_id"), body.get("worker_id"))
    if err is not None:
        return err
    assert info is not None and state.repository is not None  # `held_job` found the job in it
    if not valid_run_id(run_id):
        return {"error": "invalid runId"}, 400
    org = info.get("org_id") or DEFAULT_ORG
    recorded = state.repository.get_run(run_id)
    if recorded is not None and recorded.org_id != org:
        return {"error": "run id is held by another org"}, 409
    if refused := run_id_refusal(
        state.repository, str(body["job_id"]), info.get("spec") or {}, run_id
    ):
        return {"error": refused}, 409
    evidence_prefix = str(info["spec"].get("evidence_prefix") or "")
    if not valid_relative_key(evidence_prefix, allow_empty=True):
        return {"error": "invalid evidence_prefix"}, 400
    if evidence_prefix and not evidence_prefix.endswith("/"):
        evidence_prefix += "/"
    # Checked here as well as at enqueue: the org can be created while the job waits.
    if in_another_org_partition(state.repository, org, f"{evidence_prefix}{run_id}"):
        return {"error": "evidence key is inside another org's partition"}, 400
    prefix = f"{org_prefix(target.base_prefix, org)}{evidence_prefix}{run_id}/"
    urls, sign_err = sign_put_urls(target.store, prefix, body.get("files"))
    if sign_err is not None:
        return sign_err
    return {"urls": urls}, 200
