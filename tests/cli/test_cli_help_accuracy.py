"""Option help text must state what the code accepts and requires (issue #2848)."""

from __future__ import annotations

import typer.main

from bajutsu.cli import app


def _help(command: str, flag: str) -> str:
    cmd = typer.main.get_command(app).commands[command]  # type: ignore[attr-defined]
    return next(p.help or "" for p in cmd.params if flag in p.opts)


def test_run_backend_help_does_not_promise_a_fallback_list() -> None:
    help_text = _help("run", "--backend")
    assert "first available" not in help_text
    assert "comma" not in help_text
    assert "one value" in help_text


def test_triage_flaky_and_ai_help_state_the_requirement() -> None:
    assert "--ai" in _help("triage", "--flaky")
    assert "--flaky" in _help("triage", "--ai")
