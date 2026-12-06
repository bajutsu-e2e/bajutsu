"""The pre-run check for the `websocket` step's package (BE-0533 unit 4).

A run whose scenarios hold a `websocket` step stops before any hook or scenario when the package is
absent, wherever in the scenario or the target's hooks the step sits.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
import typer

from bajutsu.common.config import Effective, WebConfig
from bajutsu.common.scenario import Redact, Scenario
from bajutsu.run import cli as run_cli
from bajutsu.run import extras

_WS = {"websocket": {"url": "ws://x", "until": {"text": {"contains": "a"}}, "timeout": 1}}
_TAP = {"tap": {"id": "go"}}


def _eff(**defaults: Any) -> Effective:
    eff = Effective(
        target="web",
        platform_config=WebConfig(base_url="https://x.test"),
        backend=["playwright"],
        locale="en_US",
        launch_env={},
        launch_args=[],
        id_namespaces=[],
        reserved_namespaces=[],
        capture=[],
        redact=Redact(),
    )
    return replace(eff, run_defaults=replace(eff.run_defaults, **defaults))


def _scenario(**body: Any) -> Scenario:
    return Scenario.model_validate({"name": "s", "steps": [_TAP], **body})


@pytest.mark.parametrize(
    "body",
    [
        {"steps": [_WS]},
        {"setup": [_WS]},
        {"cleanup": [{"on": "always", "steps": [_WS]}]},
        {"steps": [{"if": {"condition": {"exists": {"id": "a"}}, "then": [_WS]}}]},
        {"steps": [{"if": {"condition": {"exists": {"id": "a"}}, "else": [_WS]}}]},
        {"steps": [{"forEach": {"sel": {"id": "a"}, "as": "i", "steps": [_WS]}}]},
        {"steps": [{"web": {"within": {"id": "w"}, "steps": [_WS]}}]},
        {"steps": [{"app": {"bundleId": "com.example.a", "steps": [_WS]}}]},
    ],
)
def test_a_websocket_step_is_found_wherever_a_step_can_sit(body: dict[str, Any]) -> None:
    assert extras.uses_websocket([_scenario(**body)], {"web": _eff()})


def test_a_scenario_without_one_uses_none() -> None:
    assert not extras.uses_websocket([_scenario()], {"web": _eff()})


def test_a_target_hook_step_counts() -> None:
    setup = Scenario.model_validate({"name": "x", "steps": [_WS]}).steps
    assert extras.uses_websocket([_scenario()], {"web": _eff(setup=setup)})


def test_the_problem_names_the_install_command(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(extras, "websocket_extra_missing", lambda: True)
    message = extras.websocket_problem([_scenario(steps=[_WS])], {"web": _eff()})
    assert message is not None and "pip install 'bajutsu[websocket]'" in message


def test_no_problem_when_the_package_is_present_or_unused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(extras, "websocket_extra_missing", lambda: False)
    assert extras.websocket_problem([_scenario(steps=[_WS])], {"web": _eff()}) is None
    monkeypatch.setattr(extras, "websocket_extra_missing", lambda: True)
    assert extras.websocket_problem([_scenario()], {"web": _eff()}) is None


def test_the_package_probe_does_not_import_it() -> None:
    # `find_spec` answers without running the package, so the probe is safe on a slim install.
    assert extras.websocket_extra_missing() is False


def test_the_run_exits_2_before_any_hook(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    monkeypatch.setattr(extras, "websocket_extra_missing", lambda: True)
    with pytest.raises(typer.Exit) as exc:
        run_cli._require_extras_or_exit([_scenario(steps=[_WS])], {"web": _eff()})
    assert exc.value.exit_code == 2
    assert "bajutsu[websocket]" in capsys.readouterr().err
    run_cli._require_extras_or_exit([_scenario()], {"web": _eff()})


def test_a_target_hook_cleanup_rule_and_interrupt_handler_count() -> None:
    from bajutsu.common.scenario import CleanupRule, Interrupt

    steps = Scenario.model_validate({"name": "x", "steps": [_WS]}).steps
    cleanup = [CleanupRule.model_validate({"on": "always", "steps": [_WS]})]
    interrupt = Interrupt.model_validate({"condition": {"exists": {"id": "a"}}, "steps": [_WS]})
    assert steps
    assert extras.uses_websocket([_scenario()], {"web": _eff(cleanup=cleanup)})
    assert extras.uses_websocket([_scenario()], {"web": _eff(interrupts=[interrupt])})
