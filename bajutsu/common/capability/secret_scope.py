"""Which environment variables a config may name: the secret scope of one run.

A config names environment variables whose values the run then uses: `evidence.secrets` binds each
as `${secrets.<NAME>}`, and `ai.keyEnv` names the variable that holds the provider key. On a
terminal the config is the operator's own, and so is the environment it names. A job a server or a
worker runs for a config from another source shares the worker's environment with the worker's own
settings, so there the names a config may read are the ones the job was given: the org's stored
secrets, which the process that spawns the job lists in `JOB_SECRET_NAMES_ENV`.

The scope follows the worker's `commandExecution` policy (BE-0492). A source whose mode is `allow`
already runs its commands in the worker's environment, so the same trust covers the names it reads.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable, Mapping

from bajutsu.common.capability.command_policy import CONFIG_SOURCES, CommandExecution

# Set by the process that spawns a job, to a JSON list of the variables the job's own secrets were
# laid under. A config cannot set it: no config field writes the run's own environment.
JOB_SECRET_NAMES_ENV = "BAJUTSU_JOB_SECRET_NAMES"  # noqa: S105 — a variable name, not a value


def job_secret_names_value(names: Iterable[str]) -> str:
    """The `JOB_SECRET_NAMES_ENV` value that lists *names*."""
    return json.dumps(sorted(set(names)))


def _job_secret_names(environ: Mapping[str, str]) -> frozenset[str]:
    """The names `JOB_SECRET_NAMES_ENV` lists; a missing or malformed value lists none."""
    try:
        names = json.loads(environ.get(JOB_SECRET_NAMES_ENV) or "[]")
    except ValueError:
        return frozenset()
    if not isinstance(names, list):
        return frozenset()
    return frozenset(n for n in names if isinstance(n, str))


def is_scoped(source: str, execution: CommandExecution) -> bool:
    """Whether a config from *source* reads only the job's own secrets on this worker.

    The mode decides for every source, the operator's included: a worker that sets `operator` to
    anything but `allow` does not trust that config with its environment either. An unknown source
    never gains trust, so it is scoped like an uploaded config.
    """
    if not source:
        return False
    if source not in CONFIG_SOURCES:
        return True
    return execution.mode_for(source) != "allow"


def config_named_env(
    source: str, execution: CommandExecution, environ: Mapping[str, str] | None = None
) -> Mapping[str, str]:
    """The environment a variable name written in a config from *source* reads.

    Args:
        source: Where the run's config came from.
        execution: The worker's `commandExecution` modes.
        environ: The process environment; `os.environ` when None.

    Returns:
        The whole environment for a trusted source, else only the variables the job's own secrets
        were laid under.
    """
    env = os.environ if environ is None else environ
    if not is_scoped(source, execution):
        return env
    return {name: env[name] for name in _job_secret_names(env) if name in env}


def withheld_names(
    names: Iterable[str],
    source: str,
    execution: CommandExecution,
    environ: Mapping[str, str] | None = None,
) -> list[str]:
    """The *names* a config from *source* declares that the scope keeps it from reading.

    A name is withheld when the job's own secrets do not list it, whether or not this worker sets
    it, so the answer says nothing about the worker's environment.
    """
    if not is_scoped(source, execution):
        return []
    listed = _job_secret_names(os.environ if environ is None else environ)
    return [name for name in dict.fromkeys(names) if name not in listed]


def refusal(names: Iterable[str], source: str) -> str:
    """The line that tells a reader why *names* stay unread under a config from *source*."""
    return (
        f"{', '.join(names)}: not among this job's stored secrets, and a config from the "
        f"{source} source reads no other variable (worker.yaml commandExecution)"
    )


# The manifest provenance key the names left unbound live under.
UNBOUND_SECRETS_KEY = "unboundSecrets"


def unbound_records(names: Iterable[str], source: str) -> list[dict[str, str]]:
    """The `unboundSecrets` provenance entries for *names*: each name with the config source.

    Names only, never values, and nothing about whether the worker sets the variable.
    """
    return [{"name": name, "source": source} for name in names]


def unbound_notices(records: object) -> list[str]:
    """One report notice per source, read from a manifest's `unboundSecrets`.

    Anything that is not a list of `{name, source}` records yields no notice.
    """
    if not isinstance(records, list):
        return []
    by_source: dict[str, list[str]] = {}
    for record in records:
        if not isinstance(record, dict):
            continue
        name, source = record.get("name"), record.get("source")
        if isinstance(name, str) and isinstance(source, str):
            by_source.setdefault(source, []).append(name)
    return [
        f"secrets left unbound: {refusal(names, source)}" for source, names in by_source.items()
    ]
