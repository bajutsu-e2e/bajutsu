"""Compare a run's step chain with the hashes its runner reported while it ran (BE-0581 unit 3).

The runner of a supervised run prints each step's hash as the step ends, and a worker relays them
to serve. A manifest is checked against that second copy, so a signer who dropped, edited, or
reordered a step after serve saw it is found at the first record that differs. A run nobody
supervised, or one whose reports serve never received, has nothing to compare with and is let
through: the hashes only ever add a refusal.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from bajutsu.common.run_identity.step_chain import (
    RESTART,
    first_difference,
    record_hashes,
    scenario_key,
)
from bajutsu.serve.authz import _record_audit
from bajutsu.serve.helpers import valid_run_id, valid_sha256
from bajutsu.serve.sessions.principal import machine_repository
from bajutsu.serve.state import ServeState

_logger = logging.getLogger(__name__)


def chain_mismatch(
    state: ServeState, org: str, run_id: str, manifest: dict[str, Any], run_dir: Path
) -> str | None:
    """Why *manifest* disagrees with the hashes reported for *run_id*, or None when it does not.

    Names the first record that differs. An index past the end of the manifest's chain, or a
    reported scenario the manifest no longer holds, means a step was dropped after serve saw it.
    """
    if state.repository is None:
        return None
    reported = state.repository.get_run_chain_hashes(run_id, org)
    if not reported:
        return None
    scenarios = manifest.get("scenarios")
    held = {
        scenario_key(s): s
        for s in (scenarios if isinstance(scenarios, list) else [])
        if isinstance(s, dict)
    }
    for key, hashes in reported.items():
        scenario = held.get(key)
        if scenario is not None and _failed_before_any_step(scenario):
            # A scenario the runner failed before its first step, after an earlier attempt had
            # reported some: the retry never started a chain, so the old hashes have no counterpart.
            continue
        if scenario is None:
            return f"scenario {key!r} reported its steps while the run executed, but the manifest has none"
        index = first_difference(hashes, record_hashes(scenario, run_dir))
        if index is not None:
            return (
                f"record {index} of scenario {key!r} does not match the step hash "
                "the runner reported while it ran"
            )
    return None


def chain_reported(state: ServeState, org: str, run_id: str) -> int:
    """How many hashes the runner reported for *run_id*, so a reader sees how much was compared."""
    if state.repository is None:
        return 0
    held = state.repository.get_run_chain_hashes(run_id, org)
    return sum(len(hashes) for hashes in held.values())


def _failed_before_any_step(scenario: dict[str, Any]) -> bool:
    phases = ("before_outcomes", "steps", "expect_results", "after_outcomes")
    return scenario.get("ok") is False and not any(scenario.get(p) for p in phases)


def audit_mismatch(state: ServeState, org: str, run_id: str, reason: str) -> None:
    """Record a mismatch found on a run that had already finished, which cannot be refused."""
    _logger.warning("run %s: %s", run_id, reason)
    try:
        _record_audit(state, None, org, "run.chain.mismatch", run_id, {"reason": reason})
    except Exception:
        _logger.error("found a step chain mismatch but could not audit it", exc_info=True)


# What one chain post may carry: a run of a few hundred steps flushes in a handful of posts.
WORKER_CHAIN_MAX_RECORDS = 500
_CHAIN_KEY_MAX = 512
_CHAIN_INDEX_MAX = 1_000_000


def chain_records(raw: Any) -> list[tuple[str, int, str]] | None:
    """The ``(key, index, hash)`` triples of a chain post, or None when any record is malformed."""
    if not isinstance(raw, list) or len(raw) > WORKER_CHAIN_MAX_RECORDS:
        return None
    records: list[tuple[str, int, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            return None
        key, index, digest = item.get("key"), item.get("i"), item.get("h")
        if (
            not isinstance(key, str)
            or len(key) > _CHAIN_KEY_MAX
            or not isinstance(index, int)
            or isinstance(index, bool)
            or not RESTART <= index <= _CHAIN_INDEX_MAX
            or not isinstance(digest, str)
            or not valid_sha256(digest)
        ):
            return None
        records.append((key, index, digest))
    return records


# A job that reports hashes but never reaches an import leaves rows nothing will link; they go
# after this long, which is well past any job's own length.
UNLINKED_CHAIN_RETENTION = timedelta(days=7)


def prune_unlinked_chain(state: ServeState) -> None:
    """Drop the reported hashes of jobs that never reached an import, as each report arrives."""
    if state.repository is not None:
        state.repository.prune_unlinked_chain_hashes(datetime.now(UTC) - UNLINKED_CHAIN_RETENTION)


def ci_chain_job(org: str, repository: str, run_id: str) -> str:
    """The job key a CI repository's reported hashes of *run_id* are filed under."""
    return f"ci:{org}:{repository}:{run_id}"


def link_ci_chain(state: ServeState, org: str, actor: str | None, run_id: str) -> None:
    """Make the hashes the uploading session's repository reported the run's, ahead of the comparison."""
    repository = machine_repository(actor)
    if repository is not None and state.repository is not None:
        state.repository.link_run_chain(ci_chain_job(org, repository, run_id), run_id, org)


def ci_chain(
    state: ServeState, body: dict[str, Any], *, actor: str | None, machine_org: str | None
) -> tuple[dict[str, Any], int]:
    """Keep the step hashes a CI job's own `bajutsu run` reports while it executes (BE-0581).

    Only a machine session may post, since the hashes it sends are what the job's later upload is
    compared with. They are filed under the session's org, repository, and the run id they name, and the
    import of that repository's job links them, so no other job can make them its run's hashes.
    They are stored as they came, never read back into the run.
    """
    repository = machine_repository(actor)
    if repository is None:
        return {"error": "only a CI job's machine session reports step hashes"}, 403
    if state.repository is None:
        return {"error": "this server keeps no step hashes"}, 503
    run_id = body.get("runId")
    if not isinstance(run_id, str) or not valid_run_id(run_id):
        return {"error": "runId must be a run id"}, 400
    records = chain_records(body.get("records"))
    if records is None:
        return {"error": "records must be a list of {key, i, h} within the route's bounds"}, 400
    org = state.org_for(actor, machine_org)
    # Not linked to the run yet: only the import of the job that reported them links and compares
    # them, so another repository's job cannot plant hashes that a run of its own would meet.
    state.repository.put_run_chain_hashes(ci_chain_job(org, repository, run_id), records)
    prune_unlinked_chain(state)
    return {"ok": True}, 200
