"""The cross-command bring-up helpers consolidated into `cli/_shared.py` (BE-0260)."""

from __future__ import annotations

from collections.abc import Callable

import pytest
import typer

from bajutsu.cli._shared import (
    _build_alert_guard,
    _build_alert_locator,
    _claim_device_or_exit,
    _load_device_worker_or_exit,
    _select_actuator_or_exit,
    close_pools,
    resolve_system_alert_handling_flag,
)
from bajutsu.common.agents.ai_redaction import ai_redactor
from bajutsu.common.config import Effective, load_config, resolve
from bajutsu.common.runner.types import Lease, LeaseFn
from bajutsu.common.scenario import Scenario


def _eff(
    spec: str = ("targets:\n  x:\n    platform: ios\n    subject: {id: com.x}\n"),
) -> Effective:
    return resolve(load_config(spec), "x")


def test_select_actuator_or_exit_returns_actuator_and_backends() -> None:
    actuator, backends = _select_actuator_or_exit("fake", _eff(), [])
    assert actuator == "fake"
    assert backends == ["fake"]


def test_select_actuator_or_exit_exits_2_on_unknown_backend() -> None:
    with pytest.raises(typer.Exit) as excinfo:
        _select_actuator_or_exit("bogus", _eff(), [])
    assert excinfo.value.exit_code == 2


def test_claim_device_or_exit_returns_config_actuator_and_device() -> None:
    eff, actuator, udid = _claim_device_or_exit(
        _eff(), _load_device_worker_or_exit(None), "fake", "booted"
    )
    assert (eff.target, actuator, udid) == ("x", "fake", "booted")


def test_build_alert_guard_no_op_without_credential(monkeypatch: pytest.MonkeyPatch) -> None:
    # The deliberate BE-0260 alignment: with no AI credential the guard no-ops (returns None)
    # instead of constructing a client that would fall back to a hosted default.
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    eff = _eff()
    assert _build_alert_locator(eff, ai_redactor(eff)) is None
    assert _build_alert_guard(eff, ai_redactor(eff), "") is None


def test_build_alert_guard_binds_dismiss_when_credential_present(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    eff = _eff()
    guard = _build_alert_guard(eff, ai_redactor(eff), "")
    assert callable(guard)


def test_build_alert_guard_no_op_under_provider_none(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # BE-0394: the kill switch holds *with the key present in the environment* — the difference from
    # the unset-key case above, and the whole point of committing the policy to the config. The note
    # names the setting rather than an env var to export.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    eff = _eff(
        "targets:\n  x:\n    platform: ios\n    subject: {id: com.x}\n    ai: {provider: none}\n"
    )
    assert _build_alert_locator(eff, ai_redactor(eff)) is None
    assert _build_alert_guard(eff, ai_redactor(eff), "") is None
    out = capsys.readouterr().out
    assert "ai.provider: none" in out
    # And it says outright that nothing will be cleared. Only `record` / `crawl` reach here since
    # BE-0402, and neither has a native path to fall back on, so the note must not imply one.
    assert "no system prompt will be cleared" in out


def test_build_alert_guard_names_the_bedrock_model_gap(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Bedrock authenticates with AWS credentials but still needs a model id; with none set the guard
    # no-ops and says which setting is missing, distinct from the Anthropic-key note above.
    monkeypatch.setenv("BAJUTSU_AI_PROVIDER", "bedrock")
    monkeypatch.delenv("BAJUTSU_BEDROCK_MODEL", raising=False)
    eff = _eff()
    assert _build_alert_locator(eff, ai_redactor(eff)) is None
    out = capsys.readouterr().out
    assert "no Bedrock model id is set" in out
    assert "no system prompt will be cleared" in out


def test_credential_gap_message_for_provider_none_names_the_setting() -> None:
    # The message `record` / `crawl` / `triage --ai` print before exiting 2: the setting, and how to
    # re-enable an AI path — never "set $ANTHROPIC_API_KEY", which would not lift the switch.
    from bajutsu.cli._shared import _credential_gap_message
    from bajutsu.common.ai.disabled import DISABLED

    eff = _eff(
        "targets:\n  x:\n    platform: ios\n    subject: {id: com.x}\n    ai: {provider: none}\n"
    )
    msg = _credential_gap_message(DISABLED, eff)
    assert "ai.provider: none" in msg and "ANTHROPIC_API_KEY" not in msg


def test_credential_gap_message_names_the_secret_scope_for_the_key_gap_alone() -> None:
    # A gap of another kind (a missing CLI, say) is not a secret-scope decision, whatever
    # `ai.keyEnv` the config also carries.
    from bajutsu.cli._shared import _credential_gap_message
    from bajutsu.common.capability import command_gate
    from bajutsu.common.capability.command_policy import CommandPolicy

    command_gate.install(command_gate.CommandGate(policy=CommandPolicy(source="uploaded")))
    eff = _eff(
        "targets:\n  x:\n    platform: ios\n    subject: {id: com.x}\n    ai: {keyEnv: FOO}\n"
    )
    assert "FOO: not among this job's stored secrets" in _credential_gap_message(
        "anthropic-key", eff
    )
    assert "stored secrets" not in _credential_gap_message("claude-code-cli-missing", eff)


def test_resolve_system_alert_handling_flag_resolves_against_each_command_default() -> None:
    # The `--alert-handling` / `--dismiss-alerts` aliases this once merged were deleted (BE-0401),
    # so the flag resolves against the unset behavior each command asks for: `run` leaves it None
    # (each scenario's own value applies), `record` / `crawl` pass default=True.
    assert resolve_system_alert_handling_flag(True) is True
    assert resolve_system_alert_handling_flag(False) is False
    assert resolve_system_alert_handling_flag(None) is None
    assert resolve_system_alert_handling_flag(None, default=True) is True
    assert resolve_system_alert_handling_flag(False, default=True) is False


def test_default_config_is_the_single_config_source_constant() -> None:
    # `_shared` re-exports the constant rather than owning a second copy, so a rename of the
    # default config filename lands once in `config_source` (BE-0251).
    from bajutsu.cli import _shared
    from bajutsu.common import config_source

    assert _shared.DEFAULT_CONFIG is config_source.DEFAULT_CONFIG


# --- close_pools: never mask a bring-up error, but still surface a genuine teardown defect ----


def _pool_pair(shutdown: Callable[[], None]) -> dict[str, tuple[LeaseFn, Callable[[], None]]]:
    def _lease_unused(eff: Effective, s: Scenario) -> Lease:
        raise AssertionError("this pool's lease is never called in a teardown-only test")

    return {"fake": (_lease_unused, shutdown)}


def test_close_pools_raises_the_first_teardown_defect_when_nothing_else_is_in_flight() -> None:
    def boom() -> None:
        raise RuntimeError("wiring defect")

    with pytest.raises(RuntimeError, match="wiring defect"):
        close_pools(_pool_pair(boom))


def test_close_pools_mid_run_swallows_and_warns_instead_of_raising(
    capsys: pytest.CaptureFixture[str],
) -> None:
    def boom() -> None:
        raise RuntimeError("wiring defect")

    close_pools(_pool_pair(boom), mid_run=True)  # must not raise
    assert "wiring defect" in capsys.readouterr().err


def _raise_the_real_failure() -> None:
    def boom() -> None:
        raise RuntimeError("teardown defect")

    try:
        raise ValueError("the real failure")
    finally:
        close_pools(_pool_pair(boom))  # mid_run not passed — self-detects via sys.exc_info()


def test_close_pools_never_masks_an_exception_already_propagating(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # BE-0428 regression: called from a `finally` while a different exception unwinds, raising the
    # first teardown defect would silently replace it — even with `mid_run` left at its default.
    with pytest.raises(ValueError, match="the real failure"):
        _raise_the_real_failure()
    assert "teardown defect" in capsys.readouterr().err
