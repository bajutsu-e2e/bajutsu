"""`bajutsu run` masks a hook that a web context reads, with no `mask: true` on the entry (BE-0529).

The names travel from the CLI to the hook runner; a pass-through dropped along the way would copy a
live session into the run's evidence while every unit test of the two ends stayed green.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from run_cli import invoke
from typer.testing import CliRunner

from bajutsu.cli import app
from bajutsu.common.platform_lifecycle import ReadinessResult

_TOKEN = "s3cr3t-session-token"


@pytest.fixture(autouse=True)
def _ready_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    # The fake backend never shows a screen, so the launch wait would run to its timeout.
    monkeypatch.setattr(
        "bajutsu.common.runner.launch.await_ready",
        lambda *_a, **_k: ReadinessResult(True, "skipped", 0.0),
    )


def test_a_hook_a_context_cookie_reads_leaves_no_token_in_the_evidence(tmp_path: Path) -> None:
    script = tmp_path / "login.sh"
    script.write_text(
        f'#!/bin/sh\necho "token={_TOKEN}" > "$BAJUTSU_OUTPUT"\necho issued {_TOKEN}\n',
        encoding="utf-8",
    )
    script.chmod(0o755)
    (tmp_path / "bajutsu.config.yaml").write_text(
        "targets:\n"
        "  site:\n"
        "    platform: web\n"
        "    subject:\n"
        "      url: 'http://127.0.0.1:9/'\n"
        "      context: {cookies: [{name: session, value: '${hooks.login.token}'}]}\n"
        "    hooks:\n"
        f"      beforeRun: [{{name: login, cmd: '{script}'}}]\n",
        encoding="utf-8",
    )
    (tmp_path / "s.yaml").write_text("scenarios:\n  - name: s\n    steps: []\n", encoding="utf-8")

    result = invoke(
        CliRunner(),
        app,
        [
            *("run", "--target", "site", "--scenario", str(tmp_path / "s.yaml")),
            *("--backend", "fake", "--config", str(tmp_path / "bajutsu.config.yaml")),
            *("--runs-dir", str(tmp_path / "runs")),
        ],
    )

    assert result.exit_code == 0, result.output
    (run_dir,) = (tmp_path / "runs").glob("*/manifest.json")
    files = [p for p in run_dir.parent.rglob("*") if p.is_file()]
    assert any(p.name == "login.log" for p in files)
    assert [p for p in files if _TOKEN.encode() in p.read_bytes()] == []
