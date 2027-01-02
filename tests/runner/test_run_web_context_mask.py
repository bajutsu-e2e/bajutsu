"""Every command that runs hooks masks one a web context reads, with no `mask: true` (BE-0529).

The names travel from the CLI to the hook runner; a pass-through dropped along the way would copy a
live session into the run's evidence while every unit test of the two ends stayed green.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from run_cli import invoke
from typer.testing import CliRunner

from bajutsu.cli import app
from bajutsu.cli._shared import _start_hooks_or_exit
from bajutsu.common.config import load_config, resolve
from bajutsu.common.platform_lifecycle import ReadinessResult

_TOKEN = "s3cr3t-session-token"


@pytest.fixture(autouse=True)
def _ready_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    # The fake backend never shows a screen, so the launch wait would run to its timeout.
    monkeypatch.setattr(
        "bajutsu.common.runner.launch.await_ready",
        lambda *_a, **_k: ReadinessResult(True, "skipped", 0.0),
    )


def _config(tmp_path: Path) -> Path:
    script = tmp_path / "login.sh"
    script.write_text(
        f'#!/bin/sh\necho "token={_TOKEN}" > "$BAJUTSU_OUTPUT"\necho issued {_TOKEN}\n',
        encoding="utf-8",
    )
    script.chmod(0o755)
    config = tmp_path / "bajutsu.config.yaml"
    config.write_text(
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
    return config


def _leaks(run_dir: Path) -> list[Path]:
    files = [p for p in run_dir.rglob("*") if p.is_file()]
    assert any(p.name == "login.log" for p in files)
    return [p for p in files if _TOKEN.encode() in p.read_bytes()]


def test_a_hook_a_context_cookie_reads_leaves_no_token_in_the_evidence(tmp_path: Path) -> None:
    config = _config(tmp_path)
    (tmp_path / "s.yaml").write_text(
        "scenarios:\n  - name: s\n    steps: []\n    expect:\n      - exists:\n          id: none\n          negate: true\n",
        encoding="utf-8",
    )

    result = invoke(
        CliRunner(),
        app,
        [
            *("run", "--target", "site", "--scenario", str(tmp_path / "s.yaml")),
            *("--backend", "fake", "--config", str(config)),
            *("--runs-dir", str(tmp_path / "runs")),
        ],
    )

    assert result.exit_code == 0, result.output
    (manifest,) = (tmp_path / "runs").glob("*/manifest.json")
    assert _leaks(manifest.parent) == []


def test_the_hook_start_record_crawl_repl_and_audit_share_masks_it_too(tmp_path: Path) -> None:
    config = _config(tmp_path)
    eff = resolve(load_config(config.read_text(encoding="utf-8")), "site")
    run_dir = tmp_path / "runs" / "record-1"

    session = _start_hooks_or_exit(
        eff, run_id="record-1", runs_dir=tmp_path / "runs", run_dir=run_dir
    )

    assert session is not None
    assert _leaks(run_dir) == []
    session.after_run("success")
