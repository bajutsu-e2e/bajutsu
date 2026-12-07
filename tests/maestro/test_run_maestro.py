"""`bajutsu run --maestro` and `--maestro-dump` through the run body (BE-0567)."""

from __future__ import annotations

from pathlib import Path

import pytest
from run_cli import RUN_APP
from typer.testing import CliRunner, Result


def _invoke(tmp_path: Path, body: str, *args: str) -> Result:
    flow = tmp_path / "flow.yaml"
    flow.write_text(f"appId: com.example.app\n---\n{body}", encoding="utf-8")
    config = tmp_path / "bajutsu.config.yaml"
    config.write_text(
        "targets:\n  demo:\n    platform: ios\n    subject: { id: com.example.app }\n",
        encoding="utf-8",
    )
    return CliRunner().invoke(
        RUN_APP,
        ["--maestro", str(flow), "--target", "demo", "--config", str(config), *args],
    )


def test_dump_prints_the_scenario_and_runs_nothing(tmp_path: Path) -> None:
    result = _invoke(tmp_path, "- tapOn: Go\n", "--maestro-dump", "--maestro-timeout", "2")
    assert result.exit_code == 0, result.output
    assert result.stdout.startswith("- name: flow\n")
    assert "timeout: 2.0" in result.stdout
    assert "strictness divergence" in result.stderr


def test_an_unsupported_command_exits_before_any_device(tmp_path: Path) -> None:
    result = _invoke(tmp_path, "- evalScript: ${1}\n", "--udid", "no-such-device")
    assert result.exit_code == 2
    assert "evalScript" in result.stderr
    assert "nothing was run" in result.stderr


def test_a_translated_flow_runs_through_the_ordinary_runner(tmp_path: Path) -> None:
    runs = tmp_path / "runs"
    result = _invoke(
        tmp_path, "- back\n", "--backend", "fake", "--runs-dir", str(runs), "--no-network"
    )
    assert result.exit_code == 0, result.output
    assert list(runs.glob("*/manifest.json"))


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--scenario", "x.yaml"], "cannot be combined"),
        (["--maestro-timeout", "0"], "must be positive"),
        (["--maestro-while-max", "0"], "at least 1"),
    ],
)
def test_contradictory_flags_are_refused(tmp_path: Path, args: list[str], message: str) -> None:
    result = _invoke(tmp_path, "- back\n", *args)
    assert result.exit_code == 2
    assert message in result.stderr


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--maestro-dump", "--target", "demo"], "need --maestro"),
        (["--maestro", "missing.yaml"], "needs --target"),
        (["--maestro", "missing.yaml", "--target", "demo"], "flow not found"),
    ],
)
def test_flags_that_cannot_resolve_a_flow_are_refused(args: list[str], message: str) -> None:
    result = CliRunner().invoke(RUN_APP, args)
    assert result.exit_code == 2
    assert message in result.stderr


def test_a_file_that_is_not_a_flow_exits_2(tmp_path: Path) -> None:
    result = _invoke(tmp_path, "- : [\n")
    assert result.exit_code == 2
    assert "not valid YAML" in result.stderr
