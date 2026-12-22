"""The names a config may read from the environment, by its source (`secret_scope`)."""

from __future__ import annotations

import pytest

from bajutsu.common.agents import anthropic_client
from bajutsu.common.agents.ai_config import AiConfig
from bajutsu.common.capability import command_gate
from bajutsu.common.capability.command_policy import CommandExecution, CommandPolicy
from bajutsu.common.capability.secret_scope import (
    JOB_SECRET_NAMES_ENV,
    config_named_env,
    is_scoped,
    job_secret_names_value,
    withheld_names,
)
from bajutsu.serve.jobs import _spawn_env
from bajutsu.serve.state import Job

_ENV = {
    "WORKER_OWN": "w",
    "APP_PASSWORD": "p",
    JOB_SECRET_NAMES_ENV: job_secret_names_value(["APP_PASSWORD", "NOT_SET"]),
}


@pytest.mark.parametrize(
    ("source", "modes", "scoped"),
    [
        ("operator", {}, False),
        # A worker that distrusts the operator-labelled config scopes it like any other.
        ("operator", {"operator": "deny"}, True),
        ("", {}, False),
        ("uploaded", {}, True),
        ("remote", {}, True),
        ("uploaded", {"uploaded": "deny"}, True),
        ("uploaded", {"uploaded": "allow"}, False),
        ("remote", {"uploaded": "allow"}, True),
        ("elsewhere", {"uploaded": "allow", "remote": "allow"}, True),
    ],
)
def test_scope_follows_the_source_and_the_workers_mode(
    source: str, modes: dict[str, str], scoped: bool
) -> None:
    assert is_scoped(source, CommandExecution.model_validate(modes)) is scoped


def test_a_scoped_source_reads_only_the_listed_names() -> None:
    assert config_named_env("uploaded", CommandExecution(), _ENV) == {"APP_PASSWORD": "p"}


def test_a_trusted_source_reads_the_whole_environment() -> None:
    assert config_named_env("operator", CommandExecution(), _ENV) is _ENV


@pytest.mark.parametrize("listed", [None, "", "not json", '{"WORKER_OWN": 1}', '"WORKER_OWN"'])
def test_a_missing_or_malformed_list_reads_nothing(listed: str | None) -> None:
    env = {"WORKER_OWN": "w"} | ({} if listed is None else {JOB_SECRET_NAMES_ENV: listed})
    assert config_named_env("uploaded", CommandExecution(), env) == {}


def test_a_name_with_a_separator_lists_only_itself() -> None:
    env = {"WORKER_OWN": "w", JOB_SECRET_NAMES_ENV: job_secret_names_value(["A,WORKER_OWN"])}
    assert config_named_env("uploaded", CommandExecution(), env) == {}


def test_spawn_env_lists_the_jobs_own_secret_names(monkeypatch: pytest.MonkeyPatch) -> None:
    # An inherited list never widens the job's: the spawn always writes its own.
    monkeypatch.setenv(JOB_SECRET_NAMES_ENV, job_secret_names_value(["WORKER_OWN"]))
    monkeypatch.setenv("WORKER_OWN", "w")
    env = _spawn_env(Job(secret_env={"APP_PASSWORD": "p"}))
    assert config_named_env("uploaded", CommandExecution(), env) == {"APP_PASSWORD": "p"}
    assert config_named_env("uploaded", CommandExecution(), _spawn_env(Job())) == {}


def _install(source: str) -> None:
    command_gate.install(command_gate.CommandGate(policy=CommandPolicy(source=source)))  # type: ignore[arg-type]


def test_key_env_under_a_scoped_source_does_not_read_the_workers_own_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WORKER_OWN", "w")
    monkeypatch.delenv(JOB_SECRET_NAMES_ENV, raising=False)
    _install("uploaded")
    ai = AiConfig(key_env="WORKER_OWN", base_url="http://127.0.0.1:9/")
    assert anthropic_client.api_key(ai) is None
    # The message names the policy, and reads the same whether or not the worker sets the name.
    with pytest.raises(RuntimeError, match="WORKER_OWN: not among this job's stored secrets") as e:
        anthropic_client.make_client(ai=ai)
    monkeypatch.delenv("WORKER_OWN")
    with pytest.raises(RuntimeError) as unset:
        anthropic_client.make_client(ai=ai)
    assert str(e.value) == str(unset.value) and "uploaded source" in str(e.value)


def test_an_unset_key_under_a_trusted_source_is_reported_as_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ABSENT_KEY", raising=False)
    with pytest.raises(RuntimeError, match=r"\$ABSENT_KEY is unset"):
        anthropic_client.make_client(ai=AiConfig(key_env="ABSENT_KEY"))


def test_withheld_names_are_the_declared_names_the_job_does_not_list() -> None:
    names = ["APP_PASSWORD", "WORKER_OWN", "NEVER_SET", "WORKER_OWN"]
    assert withheld_names(names, "uploaded", CommandExecution(), _ENV) == [
        "WORKER_OWN",
        "NEVER_SET",
    ]
    assert withheld_names(names, "operator", CommandExecution(), _ENV) == []


def test_key_env_under_a_scoped_source_reads_the_jobs_own_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ORG_KEY", "k")
    monkeypatch.setenv(JOB_SECRET_NAMES_ENV, job_secret_names_value(["ORG_KEY"]))
    _install("uploaded")
    assert anthropic_client.api_key(AiConfig(key_env="ORG_KEY")) == "k"


def test_key_env_reads_the_environment_for_the_operator_and_for_the_default_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WORKER_OWN", "w")
    monkeypatch.setenv(anthropic_client.ANTHROPIC_KEY_ENV, "default-key")
    monkeypatch.delenv(JOB_SECRET_NAMES_ENV, raising=False)
    assert anthropic_client.api_key(AiConfig(key_env="WORKER_OWN")) == "w"  # no gate: operator
    _install("uploaded")
    assert anthropic_client.api_key(None) == "default-key"


def test_unbound_records_and_notices_name_each_source_once() -> None:
    from bajutsu.common.capability.secret_scope import unbound_notices, unbound_records

    records = unbound_records(["A", "B"], "uploaded")
    assert records == [
        {"name": "A", "source": "uploaded"},
        {"name": "B", "source": "uploaded"},
    ]
    [notice] = unbound_notices(records)
    assert notice.startswith("secrets left unbound: A, B: ") and "uploaded source" in notice
    assert unbound_notices("garbage") == [] and unbound_notices(["garbage"]) == []
    assert unbound_notices([{"name": "A"}, {"source": "uploaded"}]) == []
    # One notice per source: a second source adds a second notice.
    assert len(unbound_notices([*records, {"name": "C", "source": "remote"}])) == 2
