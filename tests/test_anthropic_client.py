"""Tests for the Anthropic SDK client factory (bajutsu/agents/anthropic_client.py).

The factory constructs the Anthropic SDK client for the resolved provider (api-key / bedrock / ant)
so the provider is swappable without touching the call sites; the `ant` path reads its bearer token
from the Anthropic CLI. These pin the client construction and the `ant` credential probe; the
provider-agnostic model / effort / language resolution lives in `test_ai_config.py`, and the
cross-provider credential dispatch in `test_ai_backend.py`. The bedrock branch is skipped when the
anthropic[bedrock] extra (boto3) isn't installed.
"""

from __future__ import annotations

import shutil
import subprocess
import sys

import pytest

from bajutsu.common.agents import ai_config as aic
from bajutsu.common.agents import anthropic_client as ac


def test_make_client_returns_injected_client() -> None:
    sentinel = object()
    assert ac.make_client(sentinel) is sentinel


def test_make_client_anthropic(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(aic.PROVIDER_ENV, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    import anthropic

    assert isinstance(ac.make_client(), anthropic.Anthropic)


def test_make_client_anthropic_missing_sdk_raises_actionable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # On a base install (no `ai` extra, BE-0111) the SDK is absent; a Claude-using command must fail
    # with an install hint, not a raw ModuleNotFoundError. Setting sys.modules['anthropic'] = None
    # makes `import anthropic` raise ImportError without uninstalling the SDK from the gate's venv.
    monkeypatch.delenv(aic.PROVIDER_ENV, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setitem(sys.modules, "anthropic", None)
    with pytest.raises(RuntimeError, match=r"bajutsu\[ai\]"):
        ac.make_client()


def test_make_client_bedrock(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("boto3")  # provided by the anthropic[bedrock] extra
    monkeypatch.setenv(aic.PROVIDER_ENV, "bedrock")
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIA_TEST")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test_secret")
    from anthropic import AnthropicBedrock

    assert isinstance(ac.make_client(), AnthropicBedrock)


def test_make_client_bedrock_missing_extra_raises_actionable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import anthropic

    monkeypatch.setenv(aic.PROVIDER_ENV, "bedrock")
    monkeypatch.delattr(
        anthropic, "AnthropicBedrock"
    )  # `from anthropic import AnthropicBedrock` now fails
    with pytest.raises(RuntimeError, match=r"--extra bedrock"):
        ac.make_client()


def test_ant_token_result_runs_the_cli_and_strips_its_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[list[str]] = []

    def fake_run(cmd: list[str], **_kw: object) -> subprocess.CompletedProcess[str]:
        seen.append(cmd)
        return subprocess.CompletedProcess(cmd, 3, stdout=" tok \n", stderr=" boom \n")

    monkeypatch.setattr(subprocess, "run", fake_run)

    assert ac._ant_token_result() == (3, "tok", "boom")
    assert seen == [[ac.ANT_BINARY, "auth", "print-credentials", "--access-token"]]


def test_make_client_ant_reports_a_wedged_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(aic.PROVIDER_ENV, "ant")
    monkeypatch.setattr(shutil, "which", lambda _exe: "/usr/local/bin/ant")

    def hang() -> tuple[int, str, str]:
        raise subprocess.TimeoutExpired("ant", 30)

    monkeypatch.setattr(ac, "_ant_token_result", hang)
    with pytest.raises(RuntimeError, match=r"could not run the `ant` CLI"):
        ac.make_client()


def test_ant_credential_gap_treats_a_wedged_cli_as_no_credential(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda _exe: "/usr/local/bin/ant")

    def fail() -> tuple[int, str, str]:
        raise OSError("exec failed")

    monkeypatch.setattr(ac, "_ant_token_result", fail)
    assert ac.ant_credential_gap() == ac.ANT_CLI_UNAUTHENTICATED


# BE-0163: the `ant` provider reads a bearer token from the Anthropic CLI (probed via subprocess,
# injected here so the tests need no real `ant` install) and passes it to the SDK as auth_token —
# the `Authorization: Bearer` header — rather than an api_key.


def test_make_client_ant_uses_the_cli_bearer_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(aic.PROVIDER_ENV, "ant")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(shutil, "which", lambda _exe: "/usr/local/bin/ant")
    monkeypatch.setattr(ac, "_ant_token_result", lambda: (0, "oauth-tok-test", ""))
    client = ac.make_client()
    import anthropic

    assert isinstance(client, anthropic.Anthropic)
    assert client.auth_token == "oauth-tok-test"  # bearer token, not api_key


def test_make_client_ant_honors_the_config_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(aic.PROVIDER_ENV, "ant")
    monkeypatch.setattr(shutil, "which", lambda _exe: "/usr/local/bin/ant")
    monkeypatch.setattr(ac, "_ant_token_result", lambda: (0, "oauth-tok-test", ""))
    client = ac.make_client(ai=aic.AiConfig(base_url="https://gw.internal/v1"))

    assert str(client.base_url).rstrip("/") == "https://gw.internal/v1"
    assert client.auth_token == "oauth-tok-test"


def test_key_env_falls_back_to_the_default_name_without_a_config_override() -> None:
    assert ac.key_env(None) == ac.ANTHROPIC_KEY_ENV
    assert ac.key_env(aic.AiConfig()) == ac.ANTHROPIC_KEY_ENV
    assert ac.key_env(aic.AiConfig(key_env="MY_GATEWAY_KEY")) == "MY_GATEWAY_KEY"


def test_make_client_ant_fails_closed_when_binary_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(aic.PROVIDER_ENV, "ant")
    monkeypatch.setattr(shutil, "which", lambda _exe: None)
    with pytest.raises(RuntimeError, match=r"ant auth login"):
        ac.make_client()


def test_make_client_ant_fails_closed_when_unauthenticated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(aic.PROVIDER_ENV, "ant")
    monkeypatch.setattr(shutil, "which", lambda _exe: "/usr/local/bin/ant")
    monkeypatch.setattr(ac, "_ant_token_result", lambda: (1, "", "not logged in"))
    with pytest.raises(RuntimeError, match=r"no active credential"):
        ac.make_client()


def test_make_client_uses_config_base_url_and_key_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(aic.PROVIDER_ENV, raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("MY_GATEWAY_KEY", "sk-gw-test")
    ai = aic.AiConfig(base_url="https://gw.internal/v1", key_env="MY_GATEWAY_KEY")
    client = ac.make_client(ai=ai)
    import anthropic

    assert isinstance(client, anthropic.Anthropic)
    assert str(client.base_url).rstrip("/") == "https://gw.internal/v1"
    assert client.api_key == "sk-gw-test"


def test_make_client_fails_closed_when_key_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    # The factory itself fails closed: with the key var unset it must raise, never hand the SDK
    # api_key=None (which it would backfill from ANTHROPIC_API_KEY, defeating a custom keyEnv).
    monkeypatch.delenv(aic.PROVIDER_ENV, raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("MY_GATEWAY_KEY", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-default")  # a default key that must NOT leak in
    with pytest.raises(RuntimeError, match=r"MY_GATEWAY_KEY"):
        ac.make_client(ai=aic.AiConfig(key_env="MY_GATEWAY_KEY"))


# The `ant` half of the Anthropic adapter's credential check (BE-0163), kept beside the token IO it
# probes; the cross-provider dispatch that reaches it lives in `bajutsu.common.ai` (test_ai_backend.py).


def test_ant_credential_gap_missing_binary(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda _exe: None)
    assert ac.ant_credential_gap() == ac.ANT_CLI_MISSING


def test_ant_credential_gap_unauthenticated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda _exe: "/usr/local/bin/ant")
    monkeypatch.setattr(ac, "_ant_token_result", lambda: (1, "", "not logged in"))
    assert ac.ant_credential_gap() == ac.ANT_CLI_UNAUTHENTICATED


def test_ant_credential_gap_authenticated_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda _exe: "/usr/local/bin/ant")
    monkeypatch.setattr(ac, "_ant_token_result", lambda: (0, "oauth-tok-test", ""))
    assert ac.ant_credential_gap() is None
