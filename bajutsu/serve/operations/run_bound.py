"""Bind an imported run to the CI job that uploaded it (BE-0581 unit 2).

Serve verified the identity token once, at the OIDC exchange, and the machine session carries the
job's claims (BE-0460). An import compares the run's own CI claims with that session, and stores the
verified claims beside the run so a reader sees them without trusting the manifest. The `bound` mark
goes only to a workflow the org registered with `attest`, since a token proves who uploaded and says
nothing about the content. Nothing here reads the token, and nothing touches a verdict.
"""

from __future__ import annotations

from typing import Any, Final

from bajutsu.common.run_identity.executor import (
    EXECUTOR_KEY,
    ORIGINAL_EXECUTOR_KEY,
    Executor,
    ci_job_executor,
)
from bajutsu.serve.oidc import WorkloadClaims
from bajutsu.serve.orgs import OrgConfig
from bajutsu.serve.sessions.principal import machine_repository

# The session fields a stored attestation keeps, under the names the job record uses.
_CLAIM_FIELDS: Final = ("workflowRef", "ref", "environment", "sha", "runId", "checkRunId")

_MISMATCH = "the run's CI job claim does not match the job that uploaded it"
_COMMIT_MISMATCH = "the run's source commit does not match the commit of the job that uploaded it"


def workload_of(repository: str, ci_job: dict[str, str]) -> WorkloadClaims:
    """The pipeline a machine session names, rebuilt from its identity and stored job record."""
    return WorkloadClaims(
        repository=repository,
        environment=ci_job.get("environment"),
        ref=ci_job.get("ref"),
        workflow_ref=ci_job.get("workflowRef"),
        run_id=ci_job.get("runId"),
        run_attempt=ci_job.get("runAttempt"),
        check_run_id=ci_job.get("checkRunId"),
        sha=ci_job.get("sha"),
        triggered_by=ci_job.get("triggeredBy"),
    )


def ci_attestation(
    org: OrgConfig | None,
    actor: str | None,
    ci_job: dict[str, str] | None,
    manifest: dict[str, Any],
) -> tuple[dict[str, Any] | None, str | None]:
    """The block to store for a run a CI job uploaded, or why the run is refused.

    Returns ``(None, None)`` for an upload that is not from a machine session, which has nothing to
    bind. A session without a job record keeps no claims to compare, so it stores none.
    """
    repository = machine_repository(actor)
    if repository is None or not ci_job:
        return None, None
    workload = workload_of(repository, ci_job)
    wanted = _job_id(workload).lower()
    if any(claim.lower() != wanted for claim in _claimed_jobs(manifest)):
        return None, _MISMATCH
    if not _commit_agrees(manifest, workload.sha):
        return None, _COMMIT_MISMATCH
    block: dict[str, Any] = {"repository": repository}
    block.update({k: ci_job[k] for k in _CLAIM_FIELDS if k in ci_job})
    block["bound"] = org is not None and org.attests_workload(workload)
    return block, None


def _job_id(workload: WorkloadClaims) -> str:
    return ci_job_executor(workload.repository, workload.check_run_id, run_id=workload.run_id).id


def _claimed_jobs(manifest: dict[str, Any]) -> list[str]:
    """Every CI job id the run names: on the executor it carries and on the one it replaced."""
    prov = manifest.get("provenance")
    if not isinstance(prov, dict):
        return []
    found: list[str] = []
    for key in (EXECUTOR_KEY, ORIGINAL_EXECUTOR_KEY):
        executor = Executor.parse(prov.get(key))
        if executor is not None and executor.kind == "ciJob":
            found.append(executor.id)
    return found


def _commit_agrees(manifest: dict[str, Any], sha: str | None) -> bool:
    """Whether the source commit the run recorded (BE-0506) is the one the job built.

    A run that records none, or a session that carries none, has nothing to contradict.
    """
    if not sha:
        return True
    recorded = _recorded_commits(manifest)
    if not recorded:
        return True
    wanted = sha.lower()
    return any(c.startswith(wanted) or wanted.startswith(c) for c in recorded)


def _recorded_commits(manifest: dict[str, Any]) -> list[str]:
    prov = manifest.get("provenance")
    targets = prov.get("targets") if isinstance(prov, dict) else None
    if not isinstance(targets, dict):
        return []
    found: list[str] = []
    for stamp in targets.values():
        source = stamp.get("appSource") if isinstance(stamp, dict) else None
        commit = source.get("commit") if isinstance(source, dict) else None
        # A gap is not a string commit, so it is skipped rather than compared.
        if isinstance(commit, str) and commit:
            found.append(commit.lower())
    return found
