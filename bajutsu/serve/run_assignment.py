"""Which run id a worker's job may name.

A worker writes a run's files and its history row under the id it names, so the server decides that
id: it assigns one to each lease attempt of a job that runs `bajutsu run` on the worker, a crawl's is
the run directory its command names, and any other job may name only an id no run or job holds.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bajutsu.common.capability.worker_capability import BATCH_PROVIDERS
from bajutsu.serve.capabilities import environment_capability
from bajutsu.serve.state.job import cmd_kind

if TYPE_CHECKING:
    from bajutsu.serve.server.db import Repository

# The job spec's key for the id assigned to the current lease attempt.
ASSIGNED_RUN_ID_KEY = "assigned_run_id"


def resolves_to_batch(spec: Mapping[str, Any], advertised: Iterable[str]) -> bool:
    """Whether a worker advertising *advertised* turns *spec*'s run intent into a cloud batch
    (`resolve_run_intent`, BE-0484)."""
    tokens = set(advertised)
    return spec.get("intent") is not None and any(
        environment_capability(provider) in tokens for provider in BATCH_PROVIDERS
    )


def assigns_run_id(spec: Mapping[str, Any], advertised: Iterable[str]) -> bool:
    """Whether a lease of *spec* by a worker advertising *advertised* makes a `run` on that worker.

    A cloud-batch run's id is minted on the remote device, so the server cannot assign it.
    """
    if spec.get("batch") is not None:
        return False
    if spec.get("intent") is not None:
        return not resolves_to_batch(spec, advertised)
    return cmd_kind(list(spec.get("cmd") or [])) == "run"


def crawl_run_id(cmd: list[str]) -> str | None:
    """The run id a crawl command writes into (its `--out` directory), or None for another command."""
    if cmd_kind(cmd) != "crawl" or "--out" not in cmd[:-1]:
        return None
    return Path(cmd[cmd.index("--out") + 1]).name


def run_id_refusal(
    repository: Repository, job_id: str, spec: Mapping[str, Any], run_id: str
) -> str | None:
    """Why the job *job_id* may not name *run_id*, or None when it may.

    The id a job owns stays acceptable however often it is named, a run already recorded under it
    included, since one attempt names it for each upload and again with its result.
    """
    owned = spec.get(ASSIGNED_RUN_ID_KEY) or crawl_run_id(list(spec.get("cmd") or []))
    if owned:
        if run_id == owned:
            return None
        return (
            f"run id {run_id!r} is not the one assigned to this job ({owned!r}); "
            "update the worker to the server's version"
        )
    if repository.run_id_taken(run_id, job_id=job_id):
        return f"run id {run_id!r} is already held by another run"
    return None
