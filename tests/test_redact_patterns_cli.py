"""`bajutsu run` with `redact.patterns`: what leaves the run besides its artifacts (BE-0539)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from run_cli import invoke
from typer.testing import CliRunner, Result

from bajutsu.cli import app
from bajutsu.common.platform_lifecycle import ReadinessResult
from bajutsu.serve.jobs import _RUN_ID_RE

_ADDRESS = "alice@example.com"


@pytest.fixture(autouse=True)
def _ready_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    # The fake backend never shows a screen, so the launch wait would run to its timeout.
    monkeypatch.setattr(
        "bajutsu.common.runner.launch.await_ready",
        lambda *_a, **_k: ReadinessResult(True, "skipped", 0.0),
    )


def _run(tmp_path: Path, config: str, scenario: str, *flags: str) -> Result:
    (tmp_path / "bajutsu.config.yaml").write_text(config, encoding="utf-8")
    (tmp_path / "s.yaml").write_text(scenario, encoding="utf-8")
    return invoke(
        CliRunner(),
        app,
        [
            *("run", "--target", "site", "--scenario", str(tmp_path / "s.yaml")),
            *("--backend", "fake", "--config", str(tmp_path / "bajutsu.config.yaml")),
            *("--runs-dir", str(tmp_path / "runs"), *flags),
        ],
    )


def test_printed_and_ci_text_is_masked_while_the_verdict_line_still_names_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    # The digit rule matches the run id, which only a pass over whole printed lines would rewrite.
    config = (
        "defaults:\n"
        "  evidence:\n"
        "    redact:\n"
        "      patterns:\n"
        "        - {name: email, regex: '[a-z]+@[a-z]+\\.com'}\n"
        "        - {name: digits, regex: '[0-9]{8}'}\n"
        "targets:\n"
        "  site: {platform: web, subject: {url: 'http://127.0.0.1:9/'}}\n"
    )
    scenario = f"- name: sign in\n  steps:\n    - tap: {{ label: {_ADDRESS} }}\n"

    result = _run(tmp_path, config, scenario, "--progress")

    assert result.exit_code == 1, result.output
    assert _ADDRESS not in result.output
    assert "[masked:email]" in result.output
    assert _ADDRESS not in summary.read_text(encoding="utf-8")
    verdict = next(line for line in result.output.splitlines() if line.startswith("FAIL  "))
    found = _RUN_ID_RE.search(verdict)
    assert found is not None
    manifest_path = tmp_path / "runs" / found.group(1) / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["runId"] == found.group(1)
    assert manifest["redactionRules"]["email"] > 0


def test_two_targets_defining_one_rule_differently_stop_the_run(tmp_path: Path) -> None:
    def target(name: str, regex: str) -> str:
        return (
            f"  {name}:\n"
            "    platform: web\n"
            "    subject: {url: 'http://127.0.0.1:9/'}\n"
            f"    evidence: {{redact: {{patterns: [{{name: id, regex: '{regex}'}}]}}}}\n"
        )

    config = "targets:\n" + target("site", "a+") + target("admin", "b+")
    scenario = "- name: both\n  targets: [site, admin]\n  steps:\n    - tap: { id: ok }\n      target: admin\n"

    result = _run(tmp_path, config, scenario)

    assert result.exit_code == 2, result.output
    assert "'site' and 'admin' declare rule 'id'" in result.output
    assert not (tmp_path / "runs").exists()
