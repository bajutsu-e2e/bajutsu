"""Tests for `bajutsu doctor --scenario --capabilities-only` (BE-0330).

The mode answers one question with no device at hand: does the chosen backend support every
construct the scenario uses? It must stop before the device provider, the environment gate, and the
screen probe, so a scenario drafted from source alone gets a verdict on its own merits rather than
an exit 1 for the device nobody booted. Those three seams are made to blow up here, so reaching any
of them fails the test loudly.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from bajutsu.cli import app

runner = CliRunner()

_ANDROID = "targets:\n  demo:\n    platform: android\n    subject: {id: com.example.app}\n"


def _no_device(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail on any step that needs a device, and report `adb` as present for actuator selection."""

    def boom(*_a: object, **_k: object) -> object:
        raise AssertionError("--capabilities-only must not reach a device")

    monkeypatch.setattr("bajutsu.cli.commands.doctor.probe_screen", boom)
    monkeypatch.setattr("bajutsu.cli.commands.doctor._device_udid_or_exit", boom)
    monkeypatch.setattr("bajutsu.common.capability.preflight.doctor_environment_checks", boom)
    import shutil

    real_which = shutil.which
    monkeypatch.setattr(
        shutil,
        "which",
        lambda cmd, *a, **k: "/usr/bin/adb" if cmd == "adb" else real_which(cmd, *a, **k),
    )


def _invoke(tmp_path: Path, steps: str, *extra: str) -> tuple[int, str]:
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(_ANDROID, encoding="utf-8")
    scenario = tmp_path / "draft.yaml"
    scenario.write_text(f"- name: draft\n  steps:\n{steps}", encoding="utf-8")
    args = ["doctor", "--target", "demo", "--backend", "adb", "--config", str(cfg)]
    r = runner.invoke(app, [*args, "--scenario", str(scenario), "--capabilities-only", *extra])
    return r.exit_code, r.stdout


def test_a_supported_scenario_passes_with_no_device(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_device(monkeypatch)
    code, out = _invoke(tmp_path, "    - tap: { id: ok }\n")
    assert code == 0
    assert "capability preflight:" in out
    assert "✓ adb supports every construct" in out
    assert "environment:" not in out


def test_an_unsupported_construct_exits_1_with_no_device(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`selectOption` is web-only, so an Android draft that uses it fails the mode on its own."""
    _no_device(monkeypatch)
    code, out = _invoke(
        tmp_path, "    - selectOption: { sel: { id: nav.theme }, option: midnight }\n"
    )
    assert code == 1
    assert "✘ [draft]" in out
    assert "selectOption" in out


def test_the_mode_needs_a_scenario(tmp_path: Path) -> None:
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(_ANDROID, encoding="utf-8")
    r = runner.invoke(
        app, ["doctor", "--target", "demo", "--config", str(cfg), "--capabilities-only"]
    )
    assert r.exit_code == 2
    assert "--capabilities-only needs --scenario" in r.stdout


def test_the_mode_excludes_environment_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_device(monkeypatch)
    code, out = _invoke(tmp_path, "    - tap: { id: ok }\n", "--environment-only")
    assert code == 2
    assert "excludes --environment-only" in out


def test_a_backend_foreign_to_the_target_exits_2_with_no_device(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The config gate runs before the capability check, so a web backend on Android is a 2."""
    _no_device(monkeypatch)
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(_ANDROID, encoding="utf-8")
    scenario = tmp_path / "draft.yaml"
    scenario.write_text("- name: draft\n  steps:\n    - tap: { id: ok }\n", encoding="utf-8")
    r = runner.invoke(
        app,
        [
            *("doctor", "--target", "demo", "--backend", "web", "--config", str(cfg)),
            *("--scenario", str(scenario), "--capabilities-only"),
        ],
    )
    assert r.exit_code == 2, r.stdout


def test_a_url_udid_is_refused_as_every_other_command_refuses_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_device(monkeypatch)
    code, out = _invoke(tmp_path, "    - tap: { id: ok }\n", "--udid", "https://grid:4723")
    assert code == 2, out
    assert "no longer takes a URL" in out
