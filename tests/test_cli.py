"""Tests for the CLI error/loading paths (the device paths need a Simulator).

These exercise the config / target / credential error paths, which exit cleanly (code 2) before any
device work — so they run anywhere, with or without Xcode. The one backend-availability test forces
an unknown backend explicitly rather than leaning on the host's toolchain.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

import pytest
from run_cli import invoke
from typer.testing import CliRunner

from bajutsu.cli import app
from bajutsu.cli._shared import _resolve_browser, _resolve_language
from bajutsu.common.config import Effective, IosConfig, WebConfig, load_config, resolve
from bajutsu.common.runner import RunOptions
from bajutsu.common.scenario import Scenario
from bajutsu.common.scenario.models.assertions import Assertion, VisualMatch
from bajutsu.common.scenario.models.steps import Step
from bajutsu.run.cli import (
    _apply_touch_markers,
    _arm_mock_swaps,
    _channel_available_for,
    _visual_asserting_scenarios,
)
from bajutsu.serve import _cli_flags as cli_flags

runner = CliRunner()


def test_cli_module_getattr_rejects_an_unknown_name() -> None:
    # `bajutsu.cli.app` is built lazily (PEP 562, module `__getattr__`) so that reaching it from a
    # feature module mid-import (e.g. `bajutsu.analysis.cli.audit` needing `bajutsu.cli._shared`)
    # never recurses into a not-yet-registered command — see the module docstring. Any other name
    # still fails the normal way: AttributeError, not a silent None.
    import bajutsu.cli as cli_module

    with pytest.raises(AttributeError, match="nonexistent_attr"):
        cli_module.nonexistent_attr  # noqa: B018


SCENARIO = """
- name: demo
  steps:
    - tap: { id: home.title }
"""


def _write(tmp_path: Path) -> tuple[Path, Path]:
    """Lay out a config + scenarios under tmp_path and return (config, standalone scenario).

    Three apps exercise the config-driven `run`/`record` paths: `demo` has a scenarios dir
    with one file, `bare` has none, `empty` points at an empty dir. The scenarios paths are
    absolute so the config resolves them regardless of the test process's cwd."""
    scn_dir = tmp_path / "scenarios"
    scn_dir.mkdir()
    (scn_dir / "demo.yaml").write_text(SCENARIO, encoding="utf-8")
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        (
            "targets:\n"
            "  demo:\n"
            "    platform: ios\n"
            "    subject:\n"
            "      id: com.example.demo\n"
            "      idNamespaces: [home]\n"
            f"    paths: {{scenarios: {scn_dir}}}\n"
            "  bare:\n"
            "    platform: ios\n"
            "    subject:\n"
            "      id: com.example.bare\n"
            "      idNamespaces: [home]\n"
            "  empty:\n"
            "    platform: ios\n"
            "    subject:\n"
            "      id: com.example.empty\n"
            "      idNamespaces: [home]\n"
            f"    paths: {{scenarios: {empty_dir}}}\n"
        ),
        encoding="utf-8",
    )
    scn = tmp_path / "s.yaml"
    scn.write_text(SCENARIO, encoding="utf-8")
    return cfg, scn


def _argv(
    command: str, *, cfg: Path, scn: Path, out: Path, app: str, backend: str = ""
) -> list[str]:
    """The argv for *command* against *app*, carrying each command's own required flags. Used by the
    error-path tests that only differ by command (unknown target / no available backend)."""
    base = {
        "run": ["run", "--scenario", str(scn), "--target", app],
        "record": ["record", "--out", str(out), "--target", app, "--goal", "x"],
        "doctor": ["doctor", "--target", app],
        "crawl": ["crawl", "--target", app],
    }[command]
    if backend:
        base += ["--backend", backend]
    return [*base, "--config", str(cfg)]


@pytest.mark.parametrize("command", ["run", "record", "doctor", "crawl"])
def test_unknown_app_exits_cleanly(tmp_path: Path, command: str) -> None:
    cfg, scn = _write(tmp_path)
    r = invoke(
        runner, app, _argv(command, cfg=cfg, scn=scn, out=tmp_path / "rec.yaml", app="ghost")
    )
    assert r.exit_code == 2
    assert "unknown target" in r.output


# BE-0047 fail-closed: an AI entry point with no usable credential exits 2 with a clear, provider-
# specific message and never constructs an SDK client that would fall back to a hosted default.


def test_record_fails_closed_without_credential(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("bajutsu.cli.load_dotenv", lambda *a, **k: None)  # no .env key leak-in
    monkeypatch.delenv("BAJUTSU_AI_PROVIDER", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    # If a client were ever constructed it would fail loudly here, proving it never is.
    monkeypatch.setattr(
        "anthropic.Anthropic",
        lambda *a, **k: pytest.fail("client constructed despite missing credential"),
    )
    cfg, _ = _write(tmp_path)
    r = invoke(
        runner,
        app,
        [
            "record",
            "--out",
            str(tmp_path / "rec.yaml"),
            "--target",
            "demo",
            "--goal",
            "x",
            "--no-system-alert-handling",
            "--config",
            str(cfg),
        ],
    )
    assert r.exit_code == 2
    assert "no AI credential" in r.output and "ANTHROPIC_API_KEY" in r.output


def test_record_fails_closed_uses_configured_key_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The message names the env var from ai.keyEnv, not the default — the user's configured source.
    monkeypatch.setattr("bajutsu.cli.load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("MY_GATEWAY_KEY", raising=False)
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        (
            "defaults:\n"
            "  ai: {keyEnv: MY_GATEWAY_KEY}\n"
            "targets:\n"
            "  demo:\n"
            "    platform: ios\n"
            "    subject:\n"
            "      id: com.example.demo\n"
            "      idNamespaces: [home]\n"
        ),
        encoding="utf-8",
    )
    r = invoke(
        runner,
        app,
        [
            "record",
            "--out",
            str(tmp_path / "rec.yaml"),
            "--target",
            "demo",
            "--goal",
            "x",
            "--no-system-alert-handling",
            "--config",
            str(cfg),
        ],
    )
    assert r.exit_code == 2
    assert "MY_GATEWAY_KEY" in r.output


def _kill_switch_config(tmp_path: Path) -> Path:
    """A config whose `defaults.ai` disables every AI path (BE-0394)."""
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        (
            "defaults:\n"
            "  ai: {provider: none}\n"
            "targets:\n"
            "  demo:\n"
            "    platform: ios\n"
            "    subject:\n"
            "      id: com.example.demo\n"
            "      idNamespaces: [home]\n"
        ),
        encoding="utf-8",
    )
    return cfg


def test_record_refuses_under_provider_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # BE-0394: the kill switch refuses *with the key present*, and the message names the setting
    # rather than an env var to export — exporting one would not lift it.
    monkeypatch.setattr("bajutsu.cli.load_dotenv", lambda *a, **k: None)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setattr(
        "anthropic.Anthropic",
        lambda *a, **k: pytest.fail("client constructed despite ai.provider: none"),
    )
    r = invoke(
        runner,
        app,
        [
            "record",
            "--out",
            str(tmp_path / "rec.yaml"),
            "--target",
            "demo",
            "--goal",
            "x",
            "--no-system-alert-handling",
            "--config",
            str(_kill_switch_config(tmp_path)),
        ],
    )
    assert r.exit_code == 2
    assert "ai.provider: none" in r.output


def test_triage_ai_refuses_under_provider_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The same refusal on the investigation path (BE-0394): the run's verdict is already decided, so
    # the switch costs nothing deterministic — it only keeps the failure evidence off a model.
    monkeypatch.setattr("bajutsu.cli.load_dotenv", lambda *a, **k: None)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setattr(
        "anthropic.Anthropic",
        lambda *a, **k: pytest.fail("client constructed despite ai.provider: none"),
    )
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "manifest.json").write_text(
        '{"scenarios": [{"scenario": "s", "ok": false, "failure": "boom", "steps": []}]}',
        encoding="utf-8",
    )
    r = invoke(
        runner,
        app,
        [
            "triage",
            str(run_dir),
            "--ai",
            "--target",
            "demo",
            "--config",
            str(_kill_switch_config(tmp_path)),
        ],
    )
    assert r.exit_code == 2
    assert "ai.provider: none" in r.output


def test_triage_ai_fails_closed_without_credential(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("bajutsu.cli.load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("BAJUTSU_AI_PROVIDER", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(
        "anthropic.Anthropic",
        lambda *a, **k: pytest.fail("client constructed despite missing credential"),
    )
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "manifest.json").write_text(
        '{"scenarios": [{"scenario": "s", "ok": false, "failure": "boom", "steps": []}]}',
        encoding="utf-8",
    )
    r = invoke(runner, app, ["triage", str(run_dir), "--ai"])
    assert r.exit_code == 2
    assert "no AI credential" in r.output


def test_credential_gap_messages_for_ant_are_actionable() -> None:
    # The ant provider's fail-closed messages (BE-0163) name the fix, mirroring bedrock's.
    from bajutsu.cli._shared import _credential_gap_message
    from bajutsu.common.agents.anthropic_client import ANT_CLI_MISSING, ANT_CLI_UNAUTHENTICATED
    from bajutsu.common.config import load_config, resolve

    eff = resolve(
        load_config("targets:\n  demo:\n    platform: ios\n    subject: {id: com.x}\n"), "demo"
    )
    assert "ant auth login" in _credential_gap_message(ANT_CLI_MISSING, eff)
    assert "ant auth login" in _credential_gap_message(ANT_CLI_UNAUTHENTICATED, eff)


def test_legacy_app_flag_is_rejected(tmp_path: Path) -> None:
    # Hard cutover (BE-0057): there is no `--app` alias — the old flag exits 2 (unknown option).
    cfg, scn = _write(tmp_path)
    r = invoke(
        runner, app, ["run", "--scenario", str(scn), "--app", "sample", "--config", str(cfg)]
    )
    assert r.exit_code == 2


@pytest.mark.parametrize("command", ["run", "record", "doctor"])
def test_no_backend_available_exits_cleanly(
    tmp_path: Path, command: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # An unknown backend is never available -> clean exit 2, independent of PATH. (crawl has its own
    # test below: it additionally checks the run dir isn't created by the gate.)
    # record/system-alert-handling now fail closed first (BE-0047), so give it a credential to reach
    # the backend gate this test exercises.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    cfg, scn = _write(tmp_path)
    r = invoke(
        runner,
        app,
        _argv(command, cfg=cfg, scn=scn, out=tmp_path / "rec.yaml", app="demo", backend="nope"),
    )
    assert r.exit_code == 2
    assert "does not match the target's platform" in r.output


def test_record_exposes_token_budget_flags() -> None:
    # BE-0194 §3: the record CLI surfaces the loop's max_steps / with_screenshot knobs. Introspect
    # the command's declared options rather than the rendered `--help` text — Rich formats help in an
    # environment-dependent way (terminal width, TTY detection), so its output is not a stable
    # substring to assert on.
    import typer.main

    record_cmd = typer.main.get_command(app).commands["record"]  # type: ignore[attr-defined]
    flags = {opt for p in record_cmd.params for opt in (*p.opts, *p.secondary_opts)}
    assert "--max-steps" in flags
    assert "--no-screenshot" in flags


@pytest.mark.parametrize("platform", ["ios", "android"])
def test_run_on_the_fake_backend_passes_on_any_target_platform(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, platform: str
) -> None:
    # Issue #2208: the fake backend is device-free, so a non-iOS target used to crash at lease time
    # in the iOS-only relauncher before any step ran.
    from bajutsu.common.platform_lifecycle import ReadinessResult

    # The empty fake screen never settles, so skip the readiness wait's ceiling (not under test).
    monkeypatch.setattr(
        "bajutsu.common.runner.launch.await_ready",
        lambda *_a, **_k: ReadinessResult(True, "skipped", 0.0),
    )
    scn = tmp_path / "ok.yaml"
    scn.write_text(
        "- name: ok\n  steps: []\n  expect:\n    - exists:\n        id: none\n        negate: true\n",
        encoding="utf-8",
    )
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        f"targets:\n  demo:\n    platform: {platform}\n    subject: {{id: com.example.demo}}\n",
        encoding="utf-8",
    )
    r = invoke(
        runner,
        app,
        [
            "run",
            "--scenario",
            str(scn),
            "--target",
            "demo",
            "--backend",
            "fake",
            "--config",
            str(cfg),
            "--runs-dir",
            str(tmp_path / "runs"),
        ],
    )
    assert r.exit_code == 0, r.output


def test_run_missing_config(tmp_path: Path) -> None:
    r = invoke(runner, app, ["run", "--target", "demo", "--config", str(tmp_path / "nope.yaml")])
    assert r.exit_code == 2
    assert "config not found" in r.output


def test_run_missing_scenario(tmp_path: Path) -> None:
    cfg, _ = _write(tmp_path)
    r = invoke(
        runner,
        app,
        [
            "run",
            "--scenario",
            str(tmp_path / "missing.yaml"),
            "--target",
            "demo",
            "--config",
            str(cfg),
        ],
    )
    assert r.exit_code == 2
    assert "scenario not found" in r.output


def test_run_reads_configured_dir(tmp_path: Path) -> None:
    # No --scenario: run loads the app's configured scenarios dir, then hits the backend gate.
    cfg, _ = _write(tmp_path)
    r = invoke(runner, app, ["run", "--target", "demo", "--backend", "nope", "--config", str(cfg)])
    assert r.exit_code == 2
    assert "does not match the target's platform" in r.output


def test_run_no_scenarios_dir(tmp_path: Path) -> None:
    cfg, _ = _write(tmp_path)
    r = invoke(runner, app, ["run", "--target", "bare", "--config", str(cfg)])
    assert r.exit_code == 2
    assert "no scenarios dir" in r.output


def test_run_empty_scenarios_dir(tmp_path: Path) -> None:
    cfg, _ = _write(tmp_path)
    r = invoke(runner, app, ["run", "--target", "empty", "--config", str(cfg)])
    assert r.exit_code == 2
    assert "no scenarios found" in r.output


def test_record_no_scenarios_dir(tmp_path: Path) -> None:
    # No --out and the app has no scenarios dir -> can't decide where to write.
    cfg, _ = _write(tmp_path)
    r = invoke(runner, app, ["record", "--target", "bare", "--goal", "x", "--config", str(cfg)])
    assert r.exit_code == 2
    assert "no scenarios dir" in r.output


def _fake_run(tmp_path: Path, *, tags: str = "") -> tuple[Path, Path]:
    """A fake-backend config + a one-step scenario, for driving `run` through to its verdict
    device-free. The tap targets an element absent from the fake's (empty) screen, so the run
    reaches a deterministic FAIL — enough to exercise the whole command body up to the verdict."""
    scn = tmp_path / "s.yaml"
    tag_line = f"  tags: [{tags}]\n" if tags else ""
    scn.write_text(
        f"- name: demo\n{tag_line}  steps:\n    - tap: {{ id: home.title }}\n", encoding="utf-8"
    )
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        (
            "targets:\n"
            "  demo:\n"
            "    platform: ios\n"
            "    subject:\n"
            "      id: com.example.demo\n"
            "      idNamespaces: [home]\n"
        ),
        encoding="utf-8",
    )
    return cfg, scn


def test_record_writes_the_authored_scenario(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The record command's option handling and output-path selection, device- and AI-free: the
    # authoring loop, driver launch, and launchServer are the external boundaries, stubbed here so
    # the surrounding command body (target/browser/out resolution, then the file write) is covered.
    # A dummy key clears the credential gate and --no-system-alert-handling skips the alert guard, so
    # no model client is ever built on this deterministic path.
    import bajutsu.record.cli as rec
    from bajutsu.common.scenario import load_scenarios

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    authored = load_scenarios("- name: authored\n  steps:\n    - tap: { id: home.title }\n")[0]
    monkeypatch.setattr(
        "bajutsu.common.backend_cli.simctl.resolve_udid", lambda u, run=None: "FAKE-UDID"
    )
    monkeypatch.setattr(rec, "make_agent", lambda *a, **k: object())
    monkeypatch.setattr(rec, "launch_driver", lambda *a, **k: (object(), None))
    monkeypatch.setattr("bajutsu.cli._shared._start_hooks_or_exit", lambda *a, **k: None)
    monkeypatch.setattr(rec, "record_loop", lambda *a, **k: authored)

    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        (
            "targets:\n"
            "  demo:\n"
            "    platform: ios\n"
            "    subject:\n"
            "      id: com.example.demo\n"
            "      idNamespaces: [home]\n"
        ),
        encoding="utf-8",
    )
    out = tmp_path / "rec.yaml"
    r = invoke(
        runner,
        app,
        [
            "record",
            "--target",
            "demo",
            "--backend",
            "fake",
            "--goal",
            "do x",
            "--out",
            str(out),
            "--no-system-alert-handling",
            "--config",
            str(cfg),
        ],
    )
    assert r.exit_code == 0
    assert "recorded 1 steps" in r.output
    # record announces the resolved AI provider and model up front (here the defaults). Disclosure is
    # per-provider (BE-0176 follow-up): the Anthropic SDK has no reasoning-effort knob, so its line
    # names only provider and model — never an "effort" that would not take effect.
    assert "AI: api-key" in r.output
    assert "model claude-opus-4-8" in r.output
    assert "effort" not in r.output
    assert out.is_file() and "name: authored" in out.read_text(encoding="utf-8")


def test_record_needs_human_handoff_exits_3(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # BE-0179: a needs-human turn with no responder (the CI / non-interactive path) is a clean,
    # labeled non-zero exit — distinct from the credential/device exit 2 — never a hang or a guess.
    import bajutsu.record.cli as rec
    from bajutsu.common.analytics import usage
    from bajutsu.common.handoff import HumanHandoffUnavailable

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setattr(
        "bajutsu.common.backend_cli.simctl.resolve_udid", lambda u, run=None: "FAKE-UDID"
    )
    monkeypatch.setattr(rec, "make_agent", lambda *a, **k: object())
    monkeypatch.setattr(rec, "launch_driver", lambda *a, **k: (object(), None))
    monkeypatch.setattr("bajutsu.cli._shared._start_hooks_or_exit", lambda *a, **k: None)

    def _needs_human(*_a: object, **_k: object) -> object:
        usage.record({"input_tokens": 7, "output_tokens": 3})
        raise HumanHandoffUnavailable("solve the CAPTCHA")

    monkeypatch.setattr(rec, "record_loop", _needs_human)

    cfg = _fake_record_config(tmp_path)
    r = invoke(
        runner,
        app,
        [
            "record",
            "--target",
            "demo",
            "--backend",
            "fake",
            "--goal",
            "log in",
            "--out",
            str(tmp_path / "rec.yaml"),
            "--no-system-alert-handling",
            "--config",
            str(cfg),
        ],
    )
    assert r.exit_code == 3
    assert "needs human handoff" in r.output and "re-record interactively" in r.output
    assert "AI usage: 10 tokens over 1 call" in r.output  # the spend up to the handoff


def test_record_incomplete_exits_1_and_writes_no_scenario(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A recording the agent never finished has no assertion, so the file it would write passes in
    # `run` whatever the app does: the command writes nothing and exits non-zero instead.
    import bajutsu.record.cli as rec
    from bajutsu.common.analytics import usage
    from bajutsu.common.scenario import Step
    from bajutsu.record.loop import RecordingIncomplete

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setattr(
        "bajutsu.common.backend_cli.simctl.resolve_udid", lambda u, run=None: "FAKE-UDID"
    )
    monkeypatch.setattr(rec, "make_agent", lambda *a, **k: object())
    monkeypatch.setattr(rec, "launch_driver", lambda *a, **k: (object(), None))
    monkeypatch.setattr("bajutsu.cli._shared._start_hooks_or_exit", lambda *a, **k: None)

    def _never_finishes(*_a: object, **_k: object) -> object:
        # The spend of an unfinished recording is still reported.
        usage.record({"input_tokens": 7, "output_tokens": 3})
        raise RecordingIncomplete(
            "the agent did not finish within 30 turns",
            [Step.model_validate({"tap": {"id": "go"}})],
        )

    monkeypatch.setattr(rec, "record_loop", _never_finishes)

    out = tmp_path / "rec.yaml"
    r = invoke(
        runner,
        app,
        [
            "record",
            "--target",
            "demo",
            "--backend",
            "fake",
            "--goal",
            "log in",
            "--out",
            str(out),
            "--no-system-alert-handling",
            "--config",
            str(_fake_record_config(tmp_path)),
        ],
    )
    assert r.exit_code == 1
    assert "recording incomplete (the agent did not finish within 30 turns)" in r.output
    assert "after 1 step(s)" in r.output and "no scenario written" in r.output
    assert "recorded" not in r.output  # the success line never prints
    assert "AI usage: 10 tokens over 1 call" in r.output
    assert not out.exists()


def _fake_record_config(tmp_path: Path) -> Path:
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        (
            "targets:\n"
            "  demo:\n"
            "    platform: ios\n"
            "    subject:\n"
            "      id: com.example.demo\n"
            "      idNamespaces: [home]\n"
        ),
        encoding="utf-8",
    )
    return cfg


def test_record_device_error_exits_2(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A device failure while bringing the app up is reported and exits 2, not an uncaught traceback.
    import bajutsu.record.cli as rec
    from bajutsu.common.backend_cli import simctl as _simctl

    def no_device(*_a: object, **_k: object) -> object:
        raise _simctl.DeviceError("no booted simulator")

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")  # clear the credential gate
    monkeypatch.setattr(
        "bajutsu.common.backend_cli.simctl.resolve_udid", lambda u, run=None: "FAKE-UDID"
    )
    monkeypatch.setattr(rec, "make_agent", lambda *a, **k: object())
    monkeypatch.setattr("bajutsu.cli._shared._start_hooks_or_exit", lambda *a, **k: None)
    monkeypatch.setattr(rec, "launch_driver", no_device)
    r = invoke(
        runner,
        app,
        [
            "record",
            "--target",
            "demo",
            "--backend",
            "fake",
            "--goal",
            "do x",
            "--out",
            str(tmp_path / "rec.yaml"),
            "--no-system-alert-handling",
            "--config",
            str(_fake_record_config(tmp_path)),
        ],
    )
    assert r.exit_code == 2
    assert "no booted simulator" in r.output


def _stub_execution(
    monkeypatch: pytest.MonkeyPatch, *, results: list[object], manifest: Path
) -> None:
    """Stub the runner boundary so the `run` command body runs device-free and deterministically.

    The command's dispatch, verdict, and post-verdict logic is what these tests cover; the pool and
    the pipeline it hands off to are exercised in `tests/runner/`. Stubbing them here also keeps the
    test off `simctl` (udid resolution) and off the GitHub-Actions summary side effect, so it passes
    identically on the Linux gate and locally.
    """
    monkeypatch.setattr(
        "bajutsu.common.backend_cli.simctl.resolve_udid", lambda u, run=None: "FAKE-UDID"
    )
    monkeypatch.delenv(
        "GITHUB_ACTIONS", raising=False
    )  # keep github.emit a no-op (no summary write)
    monkeypatch.setattr(
        "bajutsu.run.dispatch.device_pool", lambda *a, **k: (object(), lambda: None)
    )
    monkeypatch.setattr("bajutsu.run.dispatch.run_and_report", lambda *a, **k: (results, manifest))


def _manifest_at(tmp_path: Path) -> Path:
    manifest = tmp_path / "runs" / "20260101-000000" / "manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("{}", encoding="utf-8")
    return manifest


def _run_argv(cfg: Path, scn: Path, tmp_path: Path, *extra: str) -> list[str]:
    return [
        "run",
        "--scenario",
        str(scn),
        "--target",
        "demo",
        "--backend",
        "fake",
        *extra,
        "--config",
        str(cfg),
        "--runs-dir",
        str(tmp_path / "runs"),
    ]


def test_run_reports_pass_and_exits_zero(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The command body dispatches to the runner, then prints the machine-only verdict: all results
    # ok -> PASS on stdout and exit 0.
    from bajutsu.common.orchestrator import RunResult

    manifest = _manifest_at(tmp_path)
    _stub_execution(monkeypatch, results=[RunResult("demo", True, [])], manifest=manifest)
    cfg, scn = _fake_run(tmp_path)
    r = invoke(runner, app, _run_argv(cfg, scn, tmp_path, "--no-system-alert-handling"))
    assert r.exit_code == 0
    assert r.output.startswith(f"PASS  {manifest}")


def test_run_reports_fail_and_exits_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A single failing result flips the verdict: FAIL on stdout and exit 1 (no LLM on this path).
    from bajutsu.common.orchestrator import RunResult

    manifest = _manifest_at(tmp_path)
    _stub_execution(
        monkeypatch, results=[RunResult("demo", False, [], failure="boom")], manifest=manifest
    )
    cfg, scn = _fake_run(tmp_path)
    r = invoke(runner, app, _run_argv(cfg, scn, tmp_path, "--erase", "--no-system-alert-handling"))
    assert r.exit_code == 1
    assert r.output.startswith("FAIL")


def test_run_zip_writes_artifact_after_the_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # --zip packages the finished run into runs/<id>.zip strictly after the verdict, so it can't
    # affect pass/fail (BE-0060). The archive is a plain walk of the run dir, so a populated dir is
    # all it needs.
    from bajutsu.common.orchestrator import RunResult

    manifest = _manifest_at(tmp_path)
    (manifest.parent / "report.html").write_text("<html></html>", encoding="utf-8")
    _stub_execution(monkeypatch, results=[RunResult("demo", True, [])], manifest=manifest)
    cfg, scn = _fake_run(tmp_path)
    r = invoke(runner, app, _run_argv(cfg, scn, tmp_path, "--zip", "--no-system-alert-handling"))
    assert r.exit_code == 0  # the verdict stands, unaffected by the post-run zip
    assert (manifest.parent.parent / f"{manifest.parent.name}.zip").is_file()


def test_run_trace_driver_flag_reaches_run_and_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `--trace-driver` (BE-0415) threads through `_RunPlan` to `run_and_report`'s own `trace_driver`
    # kwarg. `_stub_execution` replaces `run_and_report` outright (see its own docstring), so the
    # only way to prove the flag actually reaches it — rather than just being parsed — is to swap in
    # a fake that records its kwargs, the way `tests/runner/test_pipeline.py`'s own trace_driver
    # tests prove the pipeline side end to end without any CLI stubbing.
    from bajutsu.common.orchestrator import RunResult

    manifest = _manifest_at(tmp_path)
    calls: list[dict[str, Any]] = []

    def _fake_run_and_report(*_args: object, **kwargs: object) -> tuple[list[RunResult], Path]:
        calls.append(kwargs)
        return [RunResult("demo", True, [])], manifest

    monkeypatch.setattr(
        "bajutsu.common.backend_cli.simctl.resolve_udid", lambda u, run=None: "FAKE-UDID"
    )
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(
        "bajutsu.run.dispatch.device_pool", lambda *a, **k: (object(), lambda: None)
    )
    monkeypatch.setattr("bajutsu.run.dispatch.run_and_report", _fake_run_and_report)

    cfg, scn = _fake_run(tmp_path)
    r = invoke(
        runner, app, _run_argv(cfg, scn, tmp_path, "--trace-driver", "--no-system-alert-handling")
    )
    assert r.exit_code == 0
    assert calls[0]["options"].trace_driver is True


def test_run_without_trace_driver_flag_defaults_to_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bajutsu.common.orchestrator import RunResult

    manifest = _manifest_at(tmp_path)
    calls: list[dict[str, Any]] = []

    def _fake_run_and_report(*_args: object, **kwargs: object) -> tuple[list[RunResult], Path]:
        calls.append(kwargs)
        return [RunResult("demo", True, [])], manifest

    monkeypatch.setattr(
        "bajutsu.common.backend_cli.simctl.resolve_udid", lambda u, run=None: "FAKE-UDID"
    )
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(
        "bajutsu.run.dispatch.device_pool", lambda *a, **k: (object(), lambda: None)
    )
    monkeypatch.setattr("bajutsu.run.dispatch.run_and_report", _fake_run_and_report)

    cfg, scn = _fake_run(tmp_path)
    r = invoke(runner, app, _run_argv(cfg, scn, tmp_path, "--no-system-alert-handling"))
    assert r.exit_code == 0
    assert calls[0]["options"].trace_driver is False


@pytest.mark.parametrize(
    ("provider", "key"),
    [(None, None), (None, "sk-test"), ("bedrock", None)],
)
def test_run_never_consults_an_ai_credential(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider: str | None, key: str | None
) -> None:
    """BE-0402: `run` reaches no model under any flag, so it asks about no credential either.

    Before, the alert guard's vision fallback was built here, and the three cases below each printed
    their own note about it — a missing Anthropic key, a Bedrock provider with no model id, and a key
    that was actually present (which built the client). Now none of them says anything, and the run
    is the same deterministic run in all three: the Claude-free claim holds by construction rather
    than by which variables the shell happens to export.
    """
    from bajutsu.common.orchestrator import RunResult

    monkeypatch.setattr("bajutsu.cli.load_dotenv", lambda *a, **k: None)
    for name, value in (("BAJUTSU_AI_PROVIDER", provider), ("ANTHROPIC_API_KEY", key)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    monkeypatch.delenv("BAJUTSU_BEDROCK_MODEL", raising=False)
    monkeypatch.setattr(
        "anthropic.Anthropic",
        lambda *a, **k: pytest.fail("run constructed an AI client"),
    )
    _stub_execution(
        monkeypatch, results=[RunResult("demo", True, [])], manifest=_manifest_at(tmp_path)
    )
    cfg, scn = _fake_run(tmp_path)
    r = invoke(runner, app, _run_argv(cfg, scn, tmp_path))
    assert r.exit_code == 0
    assert "alert guard" not in r.output
    assert "ANTHROPIC_API_KEY" not in r.output
    assert "Bedrock" not in r.output


def test_run_tag_no_match_exits_2(tmp_path: Path) -> None:
    # --tag selects across the fully-expanded set; when nothing matches it's a usage error (exit 2),
    # surfaced before any device work.
    cfg, scn = _fake_run(tmp_path, tags="smoke")
    r = invoke(
        runner,
        app,
        [
            "run",
            "--scenario",
            str(scn),
            "--target",
            "demo",
            "--backend",
            "fake",
            "--tag",
            "nightly",
            "--config",
            str(cfg),
            "--runs-dir",
            str(tmp_path / "runs"),
        ],
    )
    assert r.exit_code == 2
    assert "no scenarios match" in r.output


def test_run_browsers_matrix_is_web_only(tmp_path: Path) -> None:
    # --browsers is a web-only axis: a multi-engine matrix on a non-web backend is caught up front
    # (exit 2), not after building a pool that would ignore the engine list (BE-0076).
    cfg, scn = _fake_run(tmp_path)
    r = invoke(
        runner,
        app,
        [
            "run",
            "--scenario",
            str(scn),
            "--target",
            "demo",
            "--backend",
            "fake",
            "--browsers",
            "chromium,firefox",
            "--config",
            str(cfg),
            "--runs-dir",
            str(tmp_path / "runs"),
        ],
    )
    assert r.exit_code == 2
    assert "web-only" in r.output


def test_check_target_membership_passes_a_targetless_scenario() -> None:
    from bajutsu.run.cli import _check_target_membership

    scenarios = [Scenario.model_validate({"name": "s", "steps": [{"tap": {"id": "a"}}]})]
    _check_target_membership(scenarios, "demo", explicit=True)  # no exception


def test_check_target_membership_passes_when_target_is_one_of_the_declared_names() -> None:
    from bajutsu.run.cli import _check_target_membership

    scenarios = [
        Scenario.model_validate(
            {
                "name": "cross-target",
                "targets": ["app", "web"],
                "steps": [{"target": "app", "tap": {"id": "a"}}],
            }
        )
    ]
    _check_target_membership(scenarios, "web", explicit=True)  # matching any declared name is fine


def test_check_target_membership_exits_2_on_a_stale_flag(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # A `--target` left over from editing the scenario must fail loudly rather than be ignored:
    # silently selecting a target the file no longer expects is the outcome BE-0428 rules out.
    import typer

    from bajutsu.run.cli import _check_target_membership

    scenarios = [
        Scenario.model_validate(
            {
                "name": "cross-target",
                "targets": ["app", "web"],
                "steps": [{"target": "app", "tap": {"id": "a"}}],
            }
        )
    ]
    with pytest.raises(typer.Exit) as exc:
        _check_target_membership(scenarios, "staging", explicit=True)
    assert exc.value.exit_code == 2
    out = capsys.readouterr().out
    assert "cross-target" in out
    assert "staging" in out


def test_check_target_membership_skips_a_primary_this_command_derived() -> None:
    # Only an *explicit* flag is checked. A batch's primary comes from the first file, and a later
    # file may legitimately declare a disjoint target set, so checking it would reject a valid run.
    from bajutsu.run.cli import _check_target_membership

    scenarios = [
        Scenario.model_validate(
            {"name": "a", "targets": ["app"], "steps": [{"target": "app", "tap": {"id": "x"}}]}
        ),
        Scenario.model_validate(
            {"name": "b", "targets": ["web"], "steps": [{"target": "web", "tap": {"id": "x"}}]}
        ),
    ]
    _check_target_membership(scenarios, "app", explicit=False)  # no exception


def test_reject_legacy_without_target_names_every_orphan(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Without `--target`, a scenario declaring no targets has nothing to resolve one from — it
    # would otherwise silently borrow the primary another file declared.
    import typer

    from bajutsu.run.checks import _reject_legacy_without_target

    scenarios = [
        Scenario.model_validate(
            {"name": "a-self", "targets": ["app"], "steps": [{"target": "app", "tap": {"id": "x"}}]}
        ),
        Scenario.model_validate({"name": "b-legacy", "steps": [{"tap": {"id": "x"}}]}),
        Scenario.model_validate({"name": "c-legacy", "steps": [{"tap": {"id": "x"}}]}),
    ]
    with pytest.raises(typer.Exit) as exc:
        _reject_legacy_without_target(scenarios, "app", explicit=False)
    assert exc.value.exit_code == 2
    out = capsys.readouterr().out
    assert "b-legacy" in out
    assert "c-legacy" in out
    assert "a-self" not in out  # a self-declaring scenario is never an orphan


def test_reject_legacy_without_target_is_inert_when_target_was_given() -> None:
    # With `--target`, a legacy scenario resolves from it exactly as it always has.
    from bajutsu.run.checks import _reject_legacy_without_target

    scenarios = [Scenario.model_validate({"name": "b-legacy", "steps": [{"tap": {"id": "x"}}]})]
    _reject_legacy_without_target(scenarios, "demo", explicit=True)  # no exception


def test_run_rejects_a_stale_target_flag_end_to_end(tmp_path: Path) -> None:
    # BE-0428 end to end: the run must stop before any device work when `--target` names a target
    # the scenario's own `targets` no longer lists.
    cfg, _ = _fake_run(tmp_path)
    scn = tmp_path / "cross.yaml"
    scn.write_text(
        "- name: cross-target\n"
        "  targets: [other]\n"
        "  steps:\n"
        "    - target: other\n"
        "      tap: { id: home.title }\n",
        encoding="utf-8",
    )
    r = invoke(
        runner,
        app,
        [
            "run",
            "--scenario",
            str(scn),
            "--target",
            "demo",
            "--backend",
            "fake",
            "--config",
            str(cfg),
            "--runs-dir",
            str(tmp_path / "runs"),
        ],
    )
    assert r.exit_code == 2
    assert "cross-target" in r.output
    assert "demo" in r.output


def test_a_pool_too_small_for_the_scenario_still_releases_every_device(tmp_path: Path) -> None:
    # BE-0428 regression: `_resolve_multi_target_workers` can exit 2 well after every target's
    # device was already acquired — that rejection must still release them, the same as any other
    # error reached inside `run`'s own `try`, rather than leaking every one of them silently.
    import bajutsu.common.runner.device_provider as dp
    from bajutsu.common.platform_lifecycle import ProvisionProfile

    released: list[str] = []

    class _CountingLocal:
        def acquire(self, eff: Effective, requested_udid: str) -> dp.DeviceLease:
            name = eff.target

            def _release() -> None:
                released.append(name)

            return dp.DeviceLease(
                udid_spec=requested_udid, provision=ProvisionProfile(), release=_release
            )

    # The config names no provider (BE-0452), so the counting one stands in for the built-in local.
    dp._ensure_builtins()
    builtin_local = dp._PROVIDERS["local"]
    dp.register("local", _CountingLocal())
    try:
        cfg = tmp_path / "bajutsu.config.yaml"
        cfg.write_text(
            (
                "targets:\n"
                "  app:\n"
                "    platform: ios\n"
                "    subject: {id: com.example.app}\n"
                "  other:\n"
                "    platform: ios\n"
                "    subject: {id: com.example.other}\n"
            ),
            encoding="utf-8",
        )
        scn = tmp_path / "cross.yaml"
        scn.write_text(
            "- name: cross-target\n"
            "  targets: [app, other]\n"
            "  steps:\n"
            "    - target: app\n"
            "      tap: { id: home.title }\n"
            "    - target: other\n"
            "      tap: { id: home.title }\n",
            encoding="utf-8",
        )
        # Both targets resolve to the "fake" actuator and thus share one pool; a single `--udid`
        # gives that pool exactly one lane for a scenario that needs two.
        r = invoke(
            runner,
            app,
            [
                "run",
                "--scenario",
                str(scn),
                "--backend",
                "fake",
                "--udid",
                "UD-1",
                "--config",
                str(cfg),
                "--runs-dir",
                str(tmp_path / "runs"),
            ],
        )
        assert r.exit_code == 2
        assert "--udid" in r.output
        assert sorted(released) == ["app", "other"]
    finally:
        dp.register("local", builtin_local)


def test_run_rejects_a_bad_target_config_hook_end_to_end(tmp_path: Path) -> None:
    # BE-0428: a config-level `hooks.setup` step carrying a `target` that a 0-target scenario in
    # this suite would reject must exit 2 cleanly, not crash with a raw traceback from deep inside
    # `run_all` — the multi-target guard above only covers `len(targets) >= 2`.
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        (
            "targets:\n"
            "  demo:\n"
            "    platform: ios\n"
            "    subject: {id: com.example.demo}\n"
            "    hooks:\n"
            "      setup:\n"
            "      - target: web\n"
            "        tap: {id: home.start}\n"
        ),
        encoding="utf-8",
    )
    scn = tmp_path / "s.yaml"
    scn.write_text("- name: demo\n  steps:\n    - tap: { id: home.title }\n", encoding="utf-8")
    r = invoke(
        runner,
        app,
        [
            "run",
            "--scenario",
            str(scn),
            "--target",
            "demo",
            "--backend",
            "fake",
            "--config",
            str(cfg),
            "--runs-dir",
            str(tmp_path / "runs"),
        ],
    )
    assert r.exit_code == 2
    assert "config-level before/after hook" in r.output
    assert "declares no targets" in r.output


def test_run_rejects_extract_body_in_a_target_config_hook(tmp_path: Path) -> None:
    # A target config's hooks are read as bare steps, so the BE-0516 removal message has to reach
    # an author through that path too, not only through a scenario file.
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        (
            "targets:\n"
            "  demo:\n"
            "    platform: ios\n"
            "    subject: {id: com.example.demo}\n"
            "    hooks:\n"
            "      setup:\n"
            "      - http:\n"
            "          url: https://api.test/data\n"
            "          extractBody:\n"
            "          - {var: a, path: p1}\n"
        ),
        encoding="utf-8",
    )
    scn = tmp_path / "s.yaml"
    scn.write_text("- name: demo\n  steps:\n    - tap: { id: home.title }\n", encoding="utf-8")
    r = invoke(
        runner,
        app,
        [
            "run",
            "--scenario",
            str(scn),
            "--target",
            "demo",
            "--backend",
            "fake",
            "--config",
            str(cfg),
            "--runs-dir",
            str(tmp_path / "runs"),
        ],
    )
    assert r.exit_code == 1  # refused while the config loads
    assert "extractBody was removed" in str(r.exception)


@pytest.mark.usefixtures("virtual_deadlines")
def test_run_tag_filtering_away_a_multi_target_scenario_lets_the_rest_run(
    tmp_path: Path,
) -> None:
    # BE-0428: the guard runs after `_filter_scenarios`, so `--tag` selecting away the only
    # multi-target scenario in a suite still lets an ordinary scenario in the same file run —
    # rather than a suite-wide exit 2 just because *some* file in it declares `targets`.
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        (
            "targets:\n"
            "  demo:\n"
            "    platform: ios\n"
            "    subject:\n"
            "      id: com.example.demo\n"
            "      idNamespaces: [home]\n"
        ),
        encoding="utf-8",
    )
    scn = tmp_path / "s.yaml"
    scn.write_text(
        "- name: demo\n"
        "  tags: [smoke]\n"
        "  steps:\n"
        "    - tap: { id: home.title }\n"
        "- name: cross-target\n"
        "  tags: [cross]\n"
        "  targets: [demo, other]\n"
        "  steps:\n"
        "    - target: demo\n"
        "      tap: { id: home.title }\n",
        encoding="utf-8",
    )
    r = invoke(
        runner,
        app,
        [
            "run",
            "--scenario",
            str(scn),
            "--target",
            "demo",
            "--backend",
            "fake",
            "--tag",
            "smoke",
            "--config",
            str(cfg),
            "--runs-dir",
            str(tmp_path / "runs"),
        ],
    )
    # Reaches the fake driver's deterministic verdict (FAIL: `home.title` is absent from its empty
    # screen) rather than being turned away at the multi-target guard (exit 2).
    assert r.exit_code == 1
    assert "not yet implemented" not in r.output


def _suite_dir_with_a_cross_target_file(tmp_path: Path) -> Path:
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        (
            "targets:\n"
            "  demo:\n"
            "    platform: ios\n"
            "    subject:\n"
            "      id: com.example.demo\n"
            "      idNamespaces: [home]\n"
            "    paths: {scenarios: scenarios}\n"
        ),
        encoding="utf-8",
    )
    suite = tmp_path / "scenarios"
    suite.mkdir()
    (suite / "a.yaml").write_text(
        "- name: demo\n  steps:\n    - tap: { id: home.title }\n", encoding="utf-8"
    )
    (suite / "b_cross.yaml").write_text(
        "- name: cross-target\n"
        "  tags: [multi-target]\n"
        "  targets: [demo, other]\n"
        "  steps:\n"
        "    - target: demo\n"
        "      tap: { id: home.title }\n",
        encoding="utf-8",
    )
    return cfg


@pytest.mark.usefixtures("virtual_deadlines")
def test_run_scenarios_dir_excluding_a_cross_target_file_runs_the_rest(tmp_path: Path) -> None:
    # The showcase lanes run the whole scenarios dir with `--exclude multi-target`; the
    # self-declaring check runs after that selection, so the excluded file no longer turns the
    # whole suite away with exit 2.
    cfg = _suite_dir_with_a_cross_target_file(tmp_path)
    r = invoke(
        runner,
        app,
        [
            "run",
            "--target",
            "demo",
            "--backend",
            "fake",
            "--exclude",
            "multi-target",
            "--config",
            str(cfg),
            "--runs-dir",
            str(tmp_path / "runs"),
        ],
    )
    # The fake driver's deterministic FAIL (`home.title` is absent from its empty screen), not the
    # scenarios-dir rejection's exit 2.
    assert r.exit_code == 1
    assert "declares its own targets" not in r.output


def test_run_scenarios_dir_still_refuses_a_selected_cross_target_file(tmp_path: Path) -> None:
    cfg = _suite_dir_with_a_cross_target_file(tmp_path)
    r = invoke(
        runner,
        app,
        [
            "run",
            "--target",
            "demo",
            "--backend",
            "fake",
            "--config",
            str(cfg),
            "--runs-dir",
            str(tmp_path / "runs"),
        ],
    )
    assert r.exit_code == 2
    assert "b_cross.yaml declares its own targets" in r.output


def test_run_scenarios_dir_names_the_file_of_a_data_driven_cross_target_scenario(
    tmp_path: Path,
) -> None:
    # A data row renames the scenario (`cross-target [row 1: k=a]`), so the refusal names the file
    # from its source stem rather than from the scenario's name.
    cfg = _suite_dir_with_a_cross_target_file(tmp_path)
    (tmp_path / "scenarios" / "b_cross.yaml").write_text(
        "- name: cross-target\n"
        "  targets: [demo, other]\n"
        "  data: [{ k: a }]\n"
        "  steps:\n"
        "    - target: demo\n"
        "      tap: { id: home.title }\n",
        encoding="utf-8",
    )
    r = invoke(
        runner,
        app,
        [
            "run",
            "--target",
            "demo",
            "--backend",
            "fake",
            "--config",
            str(cfg),
            "--runs-dir",
            str(tmp_path / "runs"),
        ],
    )
    assert r.exit_code == 2
    assert "b_cross.yaml declares its own targets" in r.output


def test_codegen_rejects_a_multi_target_scenario(tmp_path: Path) -> None:
    # BE-0428: every generator emits against this run's single --target, so a multi-target
    # scenario's step would silently lose which target it names — refused instead of emitting a
    # plausible-looking test that acts on the wrong app.
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        (
            "targets:\n"
            "  demo:\n"
            "    platform: ios\n"
            "    subject:\n"
            "      id: com.example.demo\n"
            "      idNamespaces: [home]\n"
        ),
        encoding="utf-8",
    )
    scn = tmp_path / "cross.yaml"
    scn.write_text(
        "- name: cross-target\n"
        "  targets: [demo, other]\n"
        "  steps:\n"
        "    - target: demo\n"
        "      tap: { id: home.title }\n",
        encoding="utf-8",
    )
    r = invoke(runner, app, ["codegen", str(scn), "--target", "demo", "--config", str(cfg)])
    assert r.exit_code == 2
    assert "cannot emit a multi-target scenario" in r.output
    assert "cross-target" in r.output


@pytest.mark.parametrize(
    "text",
    ["steps:\n  - tap: { id: ok, bogus: 1 }\n", "steps:\n  - tap: { id: ok\n"],
    ids=["schema", "yaml-syntax"],
)
def test_codegen_reports_an_invalid_scenario_without_a_traceback(tmp_path: Path, text: str) -> None:
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        (
            "targets:\n"
            "  demo:\n"
            "    platform: ios\n"
            "    subject:\n"
            "      id: com.example.demo\n"
            "      idNamespaces: [home]\n"
        ),
        encoding="utf-8",
    )
    scn = tmp_path / "bad.yaml"
    scn.write_text(text, encoding="utf-8")
    r = invoke(runner, app, ["codegen", str(scn), "--target", "demo", "--config", str(cfg)])
    assert r.exit_code == 2
    assert "failed to load scenario" in r.output
    assert "Traceback" not in r.output
    assert r.exception is None or isinstance(r.exception, SystemExit)


def _web_eff(browser: str) -> Effective:
    cfg = load_config(
        "targets:\n"
        "  web:\n"
        "    platform: web\n"
        f"    subject: {{url: 'http://x/'}}\n"
        "    runsOn:\n"
        f"      browser: {{kind: {browser}}}\n"
    )
    return resolve(cfg, "web")


def _browser_of(eff: Effective) -> str:
    assert isinstance(eff.platform_config, WebConfig)
    return eff.platform_config.browser


def test_resolve_browser_flag_overrides_config() -> None:
    # Precedence (BE-0076): an explicit --browser flag wins over the target's config.
    eff = _web_eff("firefox")  # config says firefox
    assert _browser_of(_resolve_browser(eff, "webkit")) == "webkit"  # flag wins


def test_resolve_browser_empty_flag_keeps_config() -> None:
    # No flag: the resolved config value (here firefox) stands.
    assert _browser_of(_resolve_browser(_web_eff("firefox"), "")) == "firefox"


def test_resolve_browser_default_is_chromium() -> None:
    # No flag and no config: chromium, today's behaviour.
    eff = resolve(
        load_config("targets:\n  web:\n    platform: web\n    subject: {url: 'http://x/'}\n"), "web"
    )
    assert _browser_of(_resolve_browser(eff, "")) == "chromium"


def test_resolve_language_flag_overrides_config() -> None:
    # BE-0188: an explicit --language flag wins over the target's `ai.language` config.
    cfg = load_config(
        "defaults:\n  ai: {language: en}\ntargets:\n  s:\n    platform: ios\n    subject: {id: com.x}\n"
    )
    eff = resolve(cfg, "s")
    assert eff.ai is not None and eff.ai.language == "en"  # config says en
    overridden = _resolve_language(eff, "ja")
    assert overridden.ai is not None and overridden.ai.language == "ja"  # flag wins


def test_resolve_language_flag_is_normalized() -> None:
    # BE-0188: the flag is normalized (strip + lowercase) like the config/serve paths, so the three
    # input surfaces agree on `JA` / ` ja `.
    eff = resolve(load_config("targets:\n  s:\n    platform: ios\n    subject: {id: com.x}\n"), "s")
    overridden = _resolve_language(eff, " JA ")
    assert overridden.ai is not None and overridden.ai.language == "ja"


def test_resolve_language_empty_flag_keeps_config() -> None:
    cfg = load_config(
        "defaults:\n  ai: {language: ja}\ntargets:\n  s:\n    platform: ios\n    subject: {id: com.x}\n"
    )
    eff = resolve(cfg, "s")
    kept = _resolve_language(eff, "")  # no flag
    assert kept.ai is not None and kept.ai.language == "ja"


def test_resolve_language_flag_without_ai_config() -> None:
    # No `ai:` block at all: the flag still applies, constructing the config it overrides.
    eff = resolve(load_config("targets:\n  s:\n    platform: ios\n    subject: {id: com.x}\n"), "s")
    assert eff.ai is None
    overridden = _resolve_language(eff, "ja")
    assert overridden.ai is not None and overridden.ai.language == "ja"


@pytest.mark.parametrize("command", ["record", "crawl"])
def test_unknown_language_exits_cleanly(tmp_path: Path, command: str) -> None:
    # An unknown --language exits 2 before reaching an AI path (BE-0188), with a usable hint.
    cfg, scn = _write(tmp_path)
    argv = _argv(command, cfg=cfg, scn=scn, out=tmp_path / "rec.yaml", app="demo")
    r = invoke(runner, app, [*argv, "--language", "klingon"])
    assert r.exit_code == 2
    assert "unknown --language" in r.output


@pytest.mark.parametrize("command", ["run", "record"])
def test_unknown_browser_engine_exits_cleanly(tmp_path: Path, command: str) -> None:
    # An unknown --browser engine exits 2 before reaching Playwright (BE-0076), with a usable hint.
    cfg, scn = _write(tmp_path)
    argv = _argv(command, cfg=cfg, scn=scn, out=tmp_path / "rec.yaml", app="demo")
    r = invoke(runner, app, [*argv, "--browser", "safari"])
    assert r.exit_code == 2
    assert "unknown --browser" in r.output


def test_parse_browsers_dedupes_and_validates() -> None:
    # --browsers parses a comma list, trims/drops blanks, and de-dupes while keeping order (BE-0076).
    from bajutsu.run.cli import _parse_browsers

    assert _parse_browsers("chromium, firefox ,webkit") == ["chromium", "firefox", "webkit"]
    assert _parse_browsers("chromium,chromium") == ["chromium"]  # de-duped
    assert _parse_browsers("") == []  # absent → no matrix


def test_the_engine_flags_parse_as_the_target_field_does() -> None:
    # `--browser` / `--browsers` are read by the model of `runsOn.browser.kind` (BE-0452 unit 6).
    import typer

    from bajutsu.cli._shared import parse_engine_flag

    assert parse_engine_flag("--browser", "webkit") == "webkit"
    # BE-0468: the flags take the browser kinds, so an installed Chrome or Edge is nameable.
    assert parse_engine_flag("--browser", "edge") == "edge"
    with pytest.raises(typer.Exit) as exc:
        parse_engine_flag("--browsers", "safari")
    assert exc.value.exit_code == 2


def test_browser_flag_replaces_a_listed_engine_condition() -> None:
    # The flag overrides `runsOn.browser.kind`, so a listed engine stops counting as a condition.
    cfg = load_config(
        "targets:\n"
        "  site:\n"
        "    platform: web\n"
        "    subject: { url: 'http://x/' }\n"
        "    runsOn: { browser: { kind: [chromium, firefox] } }\n"
    )
    eff = resolve(cfg, "site")
    assert "browser.kind" in eff.conditions
    # The flag picks one of the listed browsers; one the list leaves out exits 2 (BE-0468).
    flagged = _resolve_browser(eff, "firefox")
    assert _browser_of(flagged) == "firefox"
    assert "browser.kind" not in flagged.conditions


def test_browsers_matrix_replaces_a_listed_engine_condition(tmp_path: Path) -> None:
    # `--browsers` overrides the field as `--browser` does, so the matrix a target's engine list
    # exists for is not refused as an unsupported condition.
    from bajutsu.run.cli import _resolve_config_and_engines

    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        "targets:\n"
        "  site:\n"
        "    platform: web\n"
        "    subject: { url: 'http://x/' }\n"
        "    runsOn: { browser: { kind: [chromium, webkit] } }\n",
        encoding="utf-8",
    )
    _, eff, _, engines = _resolve_config_and_engines(
        str(cfg),
        "site",
        offline=False,
        require_pinned=False,
        headed=None,
        browser="",
        browsers="chromium,webkit",
    )
    assert engines == ["chromium", "webkit"]
    assert "browser.kind" not in eff.conditions


@pytest.mark.parametrize(
    ("command", "param", "field"),
    [
        ("run", "browser", "runsOn.browser.kind"),
        ("run", "browsers", "runsOn.browser.kind"),
        ("run", "headed", "driver.headless"),
        ("run", "erase", "subject.reinstall"),
        ("run", "system_alert_handling", "`systemAlert` interrupts entries"),
        ("run", "ios_tipkit_handling", "`tipKit` interrupts entry"),
        ("run", "baselines", "paths.baselines"),
        ("run", "schemas", "paths.schemas"),
        ("run", "goldens", "paths.goldens"),
        ("record", "browser", "runsOn.browser.kind"),
        ("record", "headed", "driver.headless"),
        ("repl", "browser", "runsOn.browser.kind"),
        ("repl", "headed", "driver.headless"),
        ("crawl", "headed", "driver.headless"),
    ],
)
def test_flag_help_names_the_field_it_overrides(command: str, param: str, field: str) -> None:
    import importlib

    import typer
    from typer.main import get_command

    one = typer.Typer(add_completion=False)
    one.command()(getattr(importlib.import_module(f"bajutsu.{command}.cli"), command))
    (option,) = [p for p in get_command(one).params if p.name == param]
    assert field in (getattr(option, "help", None) or "")


def test_parse_browsers_rejects_unknown_engine() -> None:
    import typer

    from bajutsu.run.cli import _parse_browsers

    with pytest.raises(typer.Exit) as exc:
        _parse_browsers("chromium,safari")
    assert exc.value.exit_code == 2


def test_browsers_unknown_engine_exits_cleanly(tmp_path: Path) -> None:
    # The matrix flag validates the same way --browser does: an unknown engine exits 2 up front.
    cfg, scn = _write(tmp_path)
    argv = _argv("run", cfg=cfg, scn=scn, out=tmp_path / "rec.yaml", app="demo")
    r = invoke(runner, app, [*argv, "--browsers", "chromium,safari"])
    assert r.exit_code == 2
    assert "safari" in r.output


def test_doctor_web_target_requires_base_url() -> None:
    # Forcing the web backend on a target with no baseUrl (e.g. an iOS target) exits cleanly (2)
    # with a fixable message, rather than constructing a browser with nowhere to navigate.
    import typer

    from bajutsu.cli.commands.doctor import _current_screen
    from bajutsu.common.scenario import Redact

    eff = Effective(
        target="web",
        platform_config=WebConfig(base_url=None),  # web target missing its baseUrl
        backend=["playwright"],
        locale="en_US",
        launch_env={},
        launch_args=[],
        id_namespaces=[],
        capture=[],
        redact=Redact(),
    )
    with pytest.raises(typer.Exit) as exc:
        _current_screen("playwright", "booted", eff)
    assert exc.value.exit_code == 2


def test_doctor_non_web_target_on_playwright_exits_cleanly() -> None:
    # An iOS-shaped target forced onto the playwright screen query exits 2 (fixable config error),
    # not an uncaught TypeError from the web narrowing (BE-0126: the base_url gate runs first).
    import typer

    from bajutsu.cli.commands.doctor import _current_screen
    from bajutsu.common.scenario import Redact

    eff = Effective(
        target="app",
        platform_config=IosConfig(bundle_id="com.example.demo"),
        backend=["playwright"],
        locale="en_US",
        launch_env={},
        launch_args=[],
        id_namespaces=[],
        capture=[],
        redact=Redact(),
    )
    with pytest.raises(typer.Exit) as exc:
        _current_screen("playwright", "booted", eff)
    assert exc.value.exit_code == 2


def test_doctor_xcuitest_uses_a_short_lived_runner_for_screen_query(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from bajutsu.cli.commands.doctor import _current_screen
    from bajutsu.common.drivers import base
    from bajutsu.common.scenario import Redact

    eff = Effective(
        target="app",
        platform_config=IosConfig(bundle_id="com.example.demo"),
        backend=["ios"],
        locale="en_US",
        launch_env={},
        launch_args=[],
        id_namespaces=[],
        capture=[],
        redact=Redact(),
    )
    built: list[str] = []
    el: base.Element = {
        "identifier": "ok",
        "label": "OK",
        "traits": ["button"],
        "value": None,
        "frame": (0.0, 0.0, 10.0, 10.0),
        "nativeZ": None,
    }

    class _FakeDriver:
        name = "xcuitest"

        def query(self) -> list[base.Element]:
            return [el]

    class _FakeEnv:
        def __init__(self, udid: str) -> None:
            built.append(udid)

        def start(self, *_a: object, **_k: object) -> _FakeDriver:
            return _FakeDriver()

        def teardown(self, *_a: object, **_k: object) -> None:
            pass

    # Earlier iOS read the tree with no runner; now (BE-0290) the shared probe brings a
    # short-lived XCUITest runner up. `_current_screen` is a thin adapter over doctor.probe_screen
    # (BE-0199), which resolves the udid then builds that runner via the read-session seam.
    monkeypatch.setattr(
        "bajutsu.common.backend_cli.simctl.resolve_udid", lambda u, run=None: "FAKE-UDID"
    )
    monkeypatch.setattr(
        "bajutsu.common.platform_lifecycle.read_session.environment_for",
        lambda actuator, udid, env_run=None, **_k: _FakeEnv(udid),
    )

    elements = _current_screen("xcuitest", "booted", eff)
    assert elements == [el]
    assert built == ["FAKE-UDID"]  # the runner was built for the resolved udid


def test_xcuitest_runner_summary_reports_the_resolved_source(tmp_path: Path) -> None:
    # BE-0292: doctor discloses which runner tier an xcuitest target would use, without acting on
    # it (no build run, no cache materialized) — pure config inspection.
    from bajutsu.cli.commands.doctor import xcuitest_runner_summary
    from bajutsu.common.config import XcuitestConfig
    from bajutsu.common.scenario import Redact

    runner = tmp_path / "Runner.xctestrun"
    runner.write_bytes(b"")
    eff = Effective(
        target="app",
        platform_config=IosConfig(
            bundle_id="com.example.demo",
            xcuitest=XcuitestConfig(testRunner=str(runner)),
        ),
        backend=["xcuitest"],
        locale="en_US",
        launch_env={},
        launch_args=[],
        id_namespaces=[],
        capture=[],
        redact=Redact(),
    )
    assert xcuitest_runner_summary(eff, "xcuitest") == [f"xcuitest runner: testRunner: {runner}"]


def test_xcuitest_runner_summary_empty_for_other_actuators() -> None:
    # No other backend resolves a runner this way, so there is nothing to disclose.
    from bajutsu.cli.commands.doctor import xcuitest_runner_summary

    eff = resolve(
        load_config("targets:\n  demo:\n    platform: ios\n    subject: {id: com.x}\n"), "demo"
    )
    assert xcuitest_runner_summary(eff, "idb") == []


def _device_target(runner: str = "") -> Effective:
    driver = f", driver: {{ runner: {{ {runner} }} }}" if runner else ""
    return resolve(
        load_config(
            "targets: { demo: { platform: ios, subject: { id: com.x }, runsOn: {ios: {kind: device}}"
            + driver
            + " } }"
        ),
        "demo",
    )


def test_xcuitest_runner_summary_warns_on_a_bundled_toolchain_mismatch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # BE-0292: a target with no testRunner resolves to the bundled runner, so doctor appends a
    # mismatch warning when the host Xcode major differs from the toolchain the bundle recorded.
    from bajutsu.cli.commands import doctor
    from bajutsu.common.config import XcuitestConfig
    from bajutsu.common.platform_lifecycle.environments.xcuitest import _functions as xc
    from bajutsu.common.scenario import Redact

    # A non-None products dir makes `runner_source` report the bundled tier for the first line; the
    # note's own tier check keys on the empty XcuitestConfig (no testRunner), not on this path.
    monkeypatch.setattr(xc, "bundled_products_dir", lambda: tmp_path)
    monkeypatch.setattr(xc, "bundled_runner_build_info", lambda: {"xcode": "16.0", "sdk": "18.0"})
    monkeypatch.setattr(doctor, "_host_toolchain", lambda: ("15.4", "18.0"))
    eff = Effective(
        target="app",
        platform_config=IosConfig(bundle_id="com.example.demo", xcuitest=XcuitestConfig()),
        backend=["xcuitest"],
        locale="en_US",
        launch_env={},
        launch_args=[],
        id_namespaces=[],
        capture=[],
        redact=Redact(),
    )
    lines = doctor.xcuitest_runner_summary(eff, "xcuitest")
    assert lines[0] == "xcuitest runner: bundled (wheel-shipped Simulator runner)"
    assert len(lines) == 2
    assert "⚠" in lines[1]
    assert "Xcode 16.0 (bundled runner) vs 15.4 (host)" in lines[1]
    assert "driver.runner.testRunner" in lines[1]


def _bundled_tier_eff() -> Effective:
    from bajutsu.common.config import XcuitestConfig
    from bajutsu.common.scenario import Redact

    return Effective(
        target="app",
        platform_config=IosConfig(bundle_id="com.example.demo", xcuitest=XcuitestConfig()),
        backend=["xcuitest"],
        locale="en_US",
        launch_env={},
        launch_args=[],
        id_namespaces=[],
        capture=[],
        redact=Redact(),
    )


def test_xcuitest_runner_summary_warns_when_the_bundle_is_stale(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # A dev checkout whose staged bundle
    # no longer matches BajutsuKit's own source gets a note that it will rebuild on the next run —
    # without doctor rebuilding it itself.
    from bajutsu.cli.commands import doctor
    from bajutsu.common.platform_lifecycle.environments import _bundled_runner
    from bajutsu.common.platform_lifecycle.environments.xcuitest import _functions as xc

    monkeypatch.setattr(xc, "bundled_products_dir", lambda: tmp_path)
    monkeypatch.setattr(_bundled_runner, "bundled_products_dir", lambda: tmp_path)
    monkeypatch.setattr(_bundled_runner, "runner_source_present", lambda: True)
    monkeypatch.setattr(_bundled_runner, "source_hash", lambda: "new-hash")
    monkeypatch.setattr(
        _bundled_runner, "bundled_runner_build_info", lambda: {"sourceHash": "old-hash"}
    )
    # bundled_runner_is_stale itself never shells out (unlike ensure_bundled_runner_fresh, which
    # this disclosure path never calls at all); the host-toolchain probe the toolchain-mismatch note
    # makes is a separate, legitimate subprocess call this test leaves untouched.
    monkeypatch.setattr(doctor, "_host_toolchain", lambda: (None, None))

    lines = doctor.xcuitest_runner_summary(_bundled_tier_eff(), "xcuitest")

    assert lines[0] == "xcuitest runner: bundled (wheel-shipped Simulator runner)"
    assert any("stale" in line and "⚠" in line for line in lines[1:])


def test_xcuitest_runner_summary_silent_when_the_bundle_is_fresh(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from bajutsu.cli.commands import doctor
    from bajutsu.common.platform_lifecycle.environments import _bundled_runner
    from bajutsu.common.platform_lifecycle.environments.xcuitest import _functions as xc

    monkeypatch.setattr(xc, "bundled_products_dir", lambda: tmp_path)
    monkeypatch.setattr(_bundled_runner, "bundled_products_dir", lambda: tmp_path)
    monkeypatch.setattr(_bundled_runner, "runner_source_present", lambda: True)
    monkeypatch.setattr(_bundled_runner, "source_hash", lambda: "same-hash")
    monkeypatch.setattr(
        _bundled_runner, "bundled_runner_build_info", lambda: {"sourceHash": "same-hash"}
    )

    lines = doctor.xcuitest_runner_summary(_bundled_tier_eff(), "xcuitest")

    assert lines == ["xcuitest runner: bundled (wheel-shipped Simulator runner)"]


def test_xcuitest_runner_summary_warns_on_a_fresh_clone_with_no_bundle_staged_yet(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A dev checkout that has never run `make runner-bundle` resolves `runner_source` to "none: ...
    # (set driver.runner.testRunner)" — advice that was correct before this change but is now wrong, since
    # ensure_bundled_runner_fresh builds the bundle automatically on the next real run. The staleness
    # note must fire here too, not just for "staged but stale", so doctor doesn't send a contributor
    # on a fresh clone to configure a testRunner they don't actually need.
    from bajutsu.cli.commands import doctor
    from bajutsu.common.platform_lifecycle.environments import _bundled_runner
    from bajutsu.common.platform_lifecycle.environments.xcuitest import _functions as xc

    monkeypatch.setattr(xc, "bundled_products_dir", lambda: None)
    monkeypatch.setattr(_bundled_runner, "bundled_products_dir", lambda: None)
    monkeypatch.setattr(_bundled_runner, "runner_source_present", lambda: True)
    monkeypatch.setattr(_bundled_runner, "source_hash", lambda: "abc123")
    monkeypatch.setattr(_bundled_runner, "bundled_runner_build_info", lambda: None)
    monkeypatch.setattr(doctor, "_host_toolchain", lambda: (None, None))

    lines = doctor.xcuitest_runner_summary(_bundled_tier_eff(), "xcuitest")

    assert (
        lines[0]
        == "xcuitest runner: none: no bundled runner in this build (set driver.runner.testRunner)"
    )
    assert any("stale" in line and "⚠" in line for line in lines[1:])


def test_current_screen_fake_backend_queries_the_driver(monkeypatch: pytest.MonkeyPatch) -> None:
    # For a non-xcuitest actuator, `doctor` scores whatever the driver's query() returns. The fake
    # backend needs no device, so resolving the udid is the only thing to stub away.
    from bajutsu.cli.commands.doctor import _current_screen

    monkeypatch.setattr(
        "bajutsu.common.backend_cli.simctl.resolve_udid", lambda u, run=None: "FAKE-UDID"
    )
    eff = resolve(
        load_config("targets:\n  demo:\n    platform: ios\n    subject: {id: com.x}\n"), "demo"
    )
    assert _current_screen("fake", "booted", eff) == []  # the fake's screen starts empty


def test_check_scenarios_flags_an_unsupported_construct(tmp_path: Path) -> None:
    # A selectOption (native <select>) needs the web-only selectOption capability, which xcuitest
    # lacks — check_scenarios reports it, purely, with no device: the capability set is a static
    # class constant.
    from bajutsu.cli.commands.doctor import check_scenarios
    from bajutsu.common.backends import capabilities_for

    scn = tmp_path / "select.yaml"
    scn.write_text(
        "- name: pick\n  steps:\n    - selectOption: { sel: { id: theme }, option: dark }\n",
        encoding="utf-8",
    )
    reasons = check_scenarios(scn, capabilities_for("xcuitest"))
    assert len(reasons) == 1
    assert "[pick]" in reasons[0] and "selectOption" in reasons[0]


def test_check_scenarios_passes_a_supported_scenario(tmp_path: Path) -> None:
    from bajutsu.cli.commands.doctor import check_scenarios
    from bajutsu.common.backends import capabilities_for

    scn = tmp_path / "ok.yaml"
    scn.write_text("- name: t\n  steps:\n    - tap: { id: home.title }\n", encoding="utf-8")
    # the fake backend can perform every gated construct
    assert check_scenarios(scn, capabilities_for("fake")) == []


def test_check_scenarios_missing_file_raises(tmp_path: Path) -> None:
    from bajutsu.cli.commands.doctor import check_scenarios
    from bajutsu.common.backends import capabilities_for

    with pytest.raises(FileNotFoundError):
        check_scenarios(tmp_path / "nope.yaml", capabilities_for("fake"))


def test_check_scenarios_narrows_on_a_real_ios_device(tmp_path: Path) -> None:
    # BE-0238 Unit 3: doctor's capability check runs against the run-narrowed capabilities, so a real
    # iOS device (runsOn.ios.kind: device) reports a push scenario as unsupported — the
    # same simctl-backed capability the run preflight drops — instead of the stale "supported" the
    # static set gives. Guards doctor against the drift this item's motivation calls out.
    from bajutsu.cli.commands.doctor import check_scenarios
    from bajutsu.common.backends import capabilities_for_run

    scn = tmp_path / "push.yaml"
    scn.write_text(
        "- name: here\n  steps:\n    - push: { payload: { aps: {} } }\n", encoding="utf-8"
    )
    dev = resolve(
        load_config(
            "targets:\n"
            "  demo:\n"
            "    platform: ios\n"
            "    subject: {id: com.x}\n"
            "    runsOn: {ios: {kind: device}}\n"
            "    driver:\n"
            "      runner: {testRunner: Runner.xctestrun}\n"
        ),
        "demo",
    )
    sim = resolve(
        load_config("targets:\n  demo:\n    platform: ios\n    subject: {id: com.x}\n"), "demo"
    )
    reasons = check_scenarios(scn, capabilities_for_run("xcuitest", dev))
    assert len(reasons) == 1 and "push" in reasons[0]
    # The Simulator keeps the simctl-backed capability, so the same scenario is supported there.
    assert check_scenarios(scn, capabilities_for_run("xcuitest", sim)) == []


def test_doctor_scenario_check_reports_an_unsupported_permission_service(tmp_path: Path) -> None:
    # BE-0467 moved `permissions` from the capability set to the settings table; doctor passes the
    # route, so `doctor --scenario` still reports a service the Simulator cannot grant.
    from bajutsu.cli.commands.doctor import check_scenarios
    from bajutsu.common.backends import capabilities_for_run

    scn = tmp_path / "p.yaml"
    scn.write_text(
        "scenarios:\n  - name: notify\n    permissions: {notifications: grant}\n"
        "    steps: [{tap: {id: ok}}]\n"
    )
    sim = resolve(
        load_config("targets:\n  demo:\n    platform: ios\n    subject: {id: com.x}\n"), "demo"
    )
    caps = capabilities_for_run("xcuitest", sim)
    assert check_scenarios(scn, caps) == []
    [reason] = check_scenarios(scn, caps, route=("xcuitest", sim, "booted"))
    assert reason.startswith("[notify]") and "permissions.notifications" in reason


def test_claude_readiness_reachable_with_a_credential(monkeypatch: pytest.MonkeyPatch) -> None:
    # With a resolvable credential the optional Claude section reports "reachable" — a ✓, never the
    # ✗ an environment failure uses (BE-0101). No client is built; availability only reads env.
    from bajutsu.cli.commands.doctor import _claude_readiness

    monkeypatch.delenv("BAJUTSU_AI_PROVIDER", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    eff = resolve(
        load_config("targets:\n  demo:\n    platform: ios\n    subject: {id: com.x}\n"), "demo"
    )
    line = _claude_readiness(eff)
    assert "reachable" in line and "✓" in line


def test_claude_readiness_not_configured_without_a_credential(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # No credential: a neutral "not configured (optional)" line with the en-dash marker, so a user
    # with no AI setup is never told the deterministic path is broken (BE-0101).
    from bajutsu.cli.commands.doctor import _claude_readiness

    monkeypatch.delenv("BAJUTSU_AI_PROVIDER", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    eff = resolve(
        load_config("targets:\n  demo:\n    platform: ios\n    subject: {id: com.x}\n"), "demo"
    )
    line = _claude_readiness(eff)
    assert "not configured (optional)" in line and "–" in line


def test_doctor_fake_backend_scores_the_current_screen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The full doctor path on the fake backend: environment gates pass with no tools, then it scores
    # the (empty) fake screen — Blocked, exit 1 — device-free.
    monkeypatch.setattr(
        "bajutsu.common.backend_cli.simctl.resolve_udid", lambda u, run=None: "FAKE-UDID"
    )
    cfg, _ = _write(tmp_path)
    cfg.write_text(
        (
            "targets:\n"
            "  demo:\n"
            "    platform: ios\n"
            "    subject:\n"
            "      id: com.example.demo\n"
            "      idNamespaces: [home]\n"
        ),
        encoding="utf-8",
    )
    r = invoke(
        runner, app, ["doctor", "--target", "demo", "--backend", "fake", "--config", str(cfg)]
    )
    assert r.exit_code == 1
    assert "grade: Blocked" in r.output


def test_doctor_reports_unreachable_screen_instead_of_crashing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Environment gates pass (tools installed) but the live screen faults — e.g. a web target whose
    # app server is down, so navigating the baseUrl raises DeviceError. doctor must surface it as a
    # fixable error and exit 1, not propagate a stack trace.
    from bajutsu.common.backend_cli import simctl

    # `_current_screen` is replaced wholesale below, so the real udid resolution it would do never
    # runs — no `resolve_udid` stub needed.
    def boom(actuator: str, udid: str, eff: object) -> list[object]:
        raise simctl.DeviceError("web browser fault: ERR_CONNECTION_REFUSED")

    monkeypatch.setattr("bajutsu.cli.commands.doctor._current_screen", boom)
    cfg, _ = _write(tmp_path)
    cfg.write_text(
        (
            "targets:\n"
            "  demo:\n"
            "    platform: ios\n"
            "    subject:\n"
            "      id: com.example.demo\n"
            "      idNamespaces: [home]\n"
        ),
        encoding="utf-8",
    )
    r = invoke(
        runner, app, ["doctor", "--target", "demo", "--backend", "fake", "--config", str(cfg)]
    )
    assert r.exit_code == 1
    assert r.exception is None or isinstance(r.exception, SystemExit)  # no crash, a clean exit
    assert "could not read the screen to score" in r.output
    assert "ERR_CONNECTION_REFUSED" in r.output


def test_doctor_scenario_not_found_exits_2(tmp_path: Path) -> None:
    # A --scenario path that doesn't exist is a usage error surfaced before any capability work.
    cfg, _ = _write(tmp_path)
    cfg.write_text(
        (
            "targets:\n"
            "  demo:\n"
            "    platform: ios\n"
            "    subject:\n"
            "      id: com.example.demo\n"
            "      idNamespaces: [home]\n"
        ),
        encoding="utf-8",
    )
    r = invoke(
        runner,
        app,
        [
            "doctor",
            "--target",
            "demo",
            "--backend",
            "fake",
            "--scenario",
            str(tmp_path / "missing.yaml"),
            "--config",
            str(cfg),
        ],
    )
    assert r.exit_code == 2
    assert "scenario not found" in r.output


def test_serve_refuses_non_loopback_without_token() -> None:
    # Binding a non-loopback host with no token would expose an unauthenticated server (BE-0051).
    r = invoke(runner, app, ["serve", "--host", "0.0.0.0"])
    assert r.exit_code == 2
    assert "without a token" in r.output


def test_serve_loads_the_group_notify_sinks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import bajutsu.serve as srv

    sinks = tmp_path / "sinks.yaml"
    sinks.write_text("groupNotify:\n  - name: github\n    format: github-check\n", "utf-8")
    monkeypatch.setenv("BAJUTSU_GITHUB_APP_ID", "1")
    monkeypatch.setenv("BAJUTSU_GITHUB_APP_PRIVATE_KEY", "pem")
    monkeypatch.setattr("bajutsu.common.github.app.check_app_key", lambda *_a: None)
    captured: dict[str, object] = {}
    monkeypatch.setattr(srv, "serve", lambda **kw: captured.update(kw))  # don't start a server

    r = invoke(runner, app, ["serve", "--group-notify-config", str(sinks)])

    assert r.exit_code == 0, r.output
    assert list(captured["group_sinks"]) == ["github"]  # type: ignore[call-overload]


def test_serve_refuses_a_group_notify_file_it_cannot_honour(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import bajutsu.serve as srv

    sinks = tmp_path / "sinks.yaml"
    sinks.write_text("groupNotify:\n  - name: hook\n    format: webhook\n", "utf-8")
    monkeypatch.setenv("BAJUTSU_GROUP_NOTIFY_CONFIG", str(sinks))
    monkeypatch.setattr(srv, "serve", lambda **kw: pytest.fail("serve must not start"))

    r = invoke(runner, app, ["serve"])

    assert r.exit_code == 2
    assert "hook" in r.output and "webhook" in r.output


def test_serve_emit_launchagent_prints_plist_and_exits() -> None:
    # --emit-launchagent prints a plist and exits 0 without binding a server (BE-0016 Tier A).
    r = invoke(runner, app, ["serve", "--emit-launchagent", "--config", "bajutsu.config.yaml"])
    assert r.exit_code == 0
    assert "<plist" in r.output
    assert "com.bajutsu.serve" in r.output
    assert "bajutsu" in r.output and "serve" in r.output


def test_serve_config_from_git_binds_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `serve --config github:…` materializes the checkout at startup and serves from its root, so
    # the config's relative paths resolve against the fetched tree (BE-0063).
    import bajutsu.common.config_source as cs
    import bajutsu.serve as srv

    checkout = tmp_path / "co"
    checkout.mkdir()
    cfg = checkout / "bajutsu.config.yaml"
    cfg.write_text(
        ("targets:\n  demo:\n    platform: ios\n    subject: {id: com.example.demo}\n"),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        cs, "materialize", lambda spec, **kw: cs.Materialized(cfg, checkout, "sha1")
    )
    captured: dict[str, object] = {}
    monkeypatch.setattr(srv, "serve", lambda **kw: captured.update(kw))  # don't start a server
    r = invoke(runner, app, ["serve", "--config", "github:acme/repo@main"])
    assert r.exit_code == 0
    assert captured["config"] == cfg  # bound to the checkout's config
    assert captured["cwd"] == checkout  # served from the checkout root


def test_serve_config_from_git_failure_exits_2(monkeypatch: pytest.MonkeyPatch) -> None:
    # A Git source that can't be materialized fails startup with a clean one-line error naming the
    # `--config` value, not a traceback, and never reaches the server.
    def fail(spec: object, **kw: object) -> object:
        raise OSError("network unreachable")

    monkeypatch.setattr("bajutsu.common.config_source.materialize", fail)
    started: list[object] = []
    monkeypatch.setattr("bajutsu.serve.serve", lambda **kw: started.append(kw))
    r = invoke(runner, app, ["serve", "--config", "github:acme/repo@main"])
    assert r.exit_code == 2
    assert "--config github:acme/repo@main: network unreachable" in r.output
    assert started == []


def test_serve_local_config_binds_the_config_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A local `--config` in a subdirectory anchors serve's cwd at the config's own directory, not the
    # launch dir, so its relative paths resolve the same wherever serve was started (BE-0242) — the
    # local-config counterpart of the Git bind above. The config lives under a subdir so the config
    # dir differs from any plausible launch dir.
    import bajutsu.serve as srv

    cfg_dir = tmp_path / "proj"
    cfg_dir.mkdir()
    cfg = cfg_dir / "bajutsu.config.yaml"
    cfg.write_text(
        ("targets:\n  demo:\n    platform: ios\n    subject: {id: com.example.demo}\n"),
        encoding="utf-8",
    )
    captured: dict[str, object] = {}
    monkeypatch.setattr(srv, "serve", lambda **kw: captured.update(kw))  # don't start a server
    r = invoke(runner, app, ["serve", "--config", str(cfg)])
    assert r.exit_code == 0
    assert captured["config"] == cfg
    assert captured["cwd"] == cfg_dir  # anchored at the config's directory, not the launch dir


def test_serve_local_relative_config_is_resolved_to_absolute(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A relative `--config` must reach srv.serve as an absolute path: a run job passes it as `--config`
    # to a subprocess launched with cwd=<config's dir>, so a path left relative to serve's launch dir
    # would no longer resolve once cwd moves. Launch from a directory *other* than the config's so a
    # relative path only resolves after `.resolve()` runs — this is what the absolute-path fixture in
    # test_serve_local_config_binds_the_config_directory can't catch (its input is already absolute).
    import bajutsu.serve as srv

    cfg_dir = tmp_path / "proj"
    cfg_dir.mkdir()
    cfg = cfg_dir / "bajutsu.config.yaml"
    cfg.write_text(
        ("targets:\n  demo:\n    platform: ios\n    subject: {id: com.example.demo}\n"),
        encoding="utf-8",
    )
    launch_dir = tmp_path / "elsewhere"
    launch_dir.mkdir()
    monkeypatch.chdir(launch_dir)
    captured: dict[str, object] = {}
    monkeypatch.setattr(srv, "serve", lambda **kw: captured.update(kw))  # don't start a server
    # Path relative to launch_dir, pointing back up into the config's subdir.
    r = invoke(runner, app, ["serve", "--config", "../proj/bajutsu.config.yaml"])
    assert r.exit_code == 0
    config = captured["config"]
    assert isinstance(config, Path) and config.is_absolute()  # survives the cwd rebind
    assert config == cfg
    assert captured["cwd"] == cfg_dir  # still anchored at the config's directory


def test_serve_rejects_invalid_upload_exec() -> None:
    # An unknown --upload-exec mode fails loud at the boundary (BE-0090), never silently defaults.
    r = invoke(runner, app, ["serve", "--upload-exec", "bogus", "--config", "bajutsu.config.yaml"])
    assert r.exit_code == 2
    assert "upload-exec" in r.output


@pytest.mark.parametrize(
    ("args", "env"),
    [
        (["--upload-exec", "reuse"], {}),
        (["--allow-remote-build"], {}),
        ([], {"BAJUTSU_UPLOAD_EXEC": "deny"}),
        ([], {"BAJUTSU_ALLOW_REMOTE_BUILD": "1"}),
    ],
)
def test_serve_refuses_the_removed_command_policy_options(
    monkeypatch: pytest.MonkeyPatch, args: list[str], env: dict[str, str]
) -> None:
    # The worker's worker.yaml decides now (BE-0492); a server-side value would decide nothing, so
    # serve stops and names the new home rather than starting with it silently ignored.
    started: list[object] = []
    monkeypatch.setattr("bajutsu.serve.serve", lambda **kw: started.append(kw))
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    r = invoke(runner, app, ["serve", *args, "--config", "bajutsu.config.yaml"])
    assert r.exit_code == 2
    assert "commandExecution" in r.output and "BE-0492" in r.output
    assert started == []


def test_serve_ignores_an_allow_remote_build_env_that_read_as_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # `false` never asked for a remote build, so it does not stop the server (BE-0492).
    started: list[object] = []
    monkeypatch.setattr("bajutsu.serve.serve", lambda **kw: started.append(kw))
    monkeypatch.setenv("BAJUTSU_ALLOW_REMOTE_BUILD", "false")
    r = invoke(runner, app, ["serve", "--config", "bajutsu.config.yaml"])
    assert r.exit_code == 0 and len(started) == 1


def test_serve_rejects_the_removed_themes_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    # Drop-in themes are gone, so `--themes` is an unknown option rather than a silent no-op.
    started: list[object] = []
    monkeypatch.setattr("bajutsu.serve.serve", lambda **kw: started.append(kw))
    r = invoke(runner, app, ["serve", "--themes", "themes", "--config", "bajutsu.config.yaml"])
    assert r.exit_code == 2
    # The usage error styles the option name, so the escape codes can split `--themes` on a wide
    # terminal; strip them before looking for it.
    assert "--themes" in re.sub(r"\x1b\[[0-9;]*m", "", r.output)
    assert started == []


def test_serve_warns_on_retired_ui_default_theme(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # `ui.default_theme` is no longer read: serve still starts, and a warning says why it is inert.
    cfg = tmp_path / "c.yaml"
    cfg.write_text("ui:\n  default_theme: daylight\n", encoding="utf-8")
    captured: dict[str, object] = {}
    monkeypatch.setattr("bajutsu.serve.serve", lambda **kw: captured.update(kw))
    with caplog.at_level("WARNING", logger="bajutsu.serve.cli.serve"):
        r = invoke(runner, app, ["serve", "--config", str(cfg)])
    assert r.exit_code == 0
    assert "default_theme" not in captured and "themes_dir" not in captured
    assert any("ui.default_theme" in rec.getMessage() for rec in caplog.records)


@pytest.mark.parametrize(
    "body",
    ["targets: {}\n", "- not\n- a mapping\n", "ui: [default_theme]\n", "ui: {: : bad\n"],
)
def test_serve_default_theme_warning_tolerates_other_configs(
    tmp_path: Path, body: str, caplog: pytest.LogCaptureFixture
) -> None:
    # A config without the key, or one the YAML parser rejects, neither warns nor raises.
    from bajutsu.serve.cli.serve import _warn_retired_default_theme

    cfg = tmp_path / "c.yaml"
    cfg.write_text(body, encoding="utf-8")
    with caplog.at_level("WARNING", logger="bajutsu.serve.cli.serve"):
        _warn_retired_default_theme(cfg)
        _warn_retired_default_theme(tmp_path / "missing.yaml")
        _warn_retired_default_theme(None)
    assert caplog.records == []


def test_serve_loopback_detection() -> None:
    from bajutsu.serve.cli.serve import _is_loopback

    assert _is_loopback("127.0.0.1")
    assert _is_loopback("127.0.0.2")  # the whole 127/8 block is loopback
    assert _is_loopback("localhost")
    assert _is_loopback("::1")
    assert _is_loopback("0:0:0:0:0:0:0:1")  # fully-expanded ::1
    assert not _is_loopback("0.0.0.0")
    assert not _is_loopback("192.168.1.10")
    assert not _is_loopback("example.com")  # a non-IP literal (no DNS lookup) -> non-loopback


def test_crawl_no_backend_available(tmp_path: Path) -> None:
    # The backend gate runs before any device work, so an unknown backend exits 2 cleanly and,
    # crucially, before the run dir is created (no stray runs/ side effect from the gate).
    cfg, _ = _write(tmp_path)
    out = tmp_path / "crawlrun"
    r = invoke(
        runner,
        app,
        ["crawl", "--target", "demo", "--backend", "nope", "--out", str(out), "--config", str(cfg)],
    )
    assert r.exit_code == 2
    assert "does not match the target's platform" in r.output
    assert not out.exists()


# --- crawl AI-provider credential gate (BE-0053 / BE-0097) ------------------------------------
# The crawl-specific `_ai_credential_gap` was removed by BE-0097: crawl now uses the shared,
# provider-aware `_require_ai_credential(eff)` from `_shared.py`, and `credential_gap(eff.ai)` is
# tested exhaustively in `test_anthropic_client.py`.


def _no_dotenv(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the credential-gate CLI tests hermetic: stub the @app.callback .env load so a
    developer's local .env can't re-inject ANTHROPIC_API_KEY / a provider, and clear those vars."""
    monkeypatch.setattr("bajutsu.cli.load_dotenv", lambda *a, **k: None)
    for var in (
        "ANTHROPIC_API_KEY",
        "BAJUTSU_AI_PROVIDER",
        "BAJUTSU_BEDROCK_MODEL",
    ):
        monkeypatch.delenv(var, raising=False)


def test_crawl_api_agent_needs_anthropic_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # On the default Anthropic provider the crawl guide requires ANTHROPIC_API_KEY. The gate fires
    # after backend selection (the `fake` actuator is always available) and before any device work,
    # so the run dir is not created.
    _no_dotenv(monkeypatch)
    cfg, _ = _write(tmp_path)
    out = tmp_path / "crawlrun"
    r = invoke(
        runner,
        app,
        ["crawl", "--target", "demo", "--backend", "fake", "--out", str(out), "--config", str(cfg)],
    )
    assert r.exit_code == 2
    assert "ANTHROPIC_API_KEY" in r.output
    assert not out.exists()


def test_crawl_bedrock_does_not_require_anthropic_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The Bedrock fix end-to-end: with the provider set to bedrock + a model id, the crawl passes
    # the credential gate without ANTHROPIC_API_KEY. The device boundary is mocked so the test needs
    # no Simulator — reaching it (the DeviceError below) proves the gate didn't block the crawl.
    import bajutsu.common.backend_cli.simctl as _benv

    _no_dotenv(monkeypatch)
    monkeypatch.setenv("BAJUTSU_AI_PROVIDER", "bedrock")
    monkeypatch.setenv("BAJUTSU_BEDROCK_MODEL", "global.anthropic.claude-opus-4-6-v1")
    monkeypatch.setattr(
        "bajutsu.common.backend_cli.simctl.resolve_udid", lambda u, run=None: "booted"
    )

    def _no_device(*_args: object, **_kwargs: object) -> object:
        raise _benv.DeviceError("device boundary reached (no Simulator in test)")

    monkeypatch.setattr("bajutsu.crawl.cli.launch_driver", _no_device)
    cfg, _ = _write(tmp_path)
    out = tmp_path / "crawlrun"
    r = invoke(
        runner,
        app,
        ["crawl", "--target", "demo", "--backend", "fake", "--out", str(out), "--config", str(cfg)],
    )
    assert r.exit_code == 2
    assert (
        "device boundary reached" in r.output
    )  # passed the credential gate, reached device launch
    assert "ANTHROPIC_API_KEY" not in r.output


def test_crawl_empty_udid_pool_is_a_usage_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # An empty --udid resolves to no device, so the crawl fails loudly (exit 2) with a fixable message
    # instead of crashing later on the first lane (BE-0009 Slice 3 review). Bedrock + model passes the
    # credential gate, so the run reaches the lane-planning guard before any device work.
    _no_dotenv(monkeypatch)
    monkeypatch.setenv("BAJUTSU_AI_PROVIDER", "bedrock")
    monkeypatch.setenv("BAJUTSU_BEDROCK_MODEL", "global.anthropic.claude-opus-4-6-v1")
    cfg, _ = _write(tmp_path)
    r = invoke(
        runner,
        app,
        [
            "crawl",
            "--target",
            "demo",
            "--backend",
            "fake",
            "--udid",
            "",
            "--out",
            str(tmp_path / "crawlrun"),
            "--config",
            str(cfg),
        ],
    )
    assert r.exit_code == 2
    assert "empty pool" in r.output


def test_crawl_bedrock_needs_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # On Bedrock the gate asks for BAJUTSU_BEDROCK_MODEL (the bare Anthropic id is not a valid
    # Bedrock model id), not ANTHROPIC_API_KEY.
    _no_dotenv(monkeypatch)
    monkeypatch.setenv("BAJUTSU_AI_PROVIDER", "bedrock")
    cfg, _ = _write(tmp_path)
    out = tmp_path / "crawlrun"
    r = invoke(
        runner,
        app,
        ["crawl", "--target", "demo", "--backend", "fake", "--out", str(out), "--config", str(cfg)],
    )
    assert r.exit_code == 2
    assert "BAJUTSU_BEDROCK_MODEL" in r.output
    assert "ANTHROPIC_API_KEY" not in r.output
    assert not out.exists()


def test_crawl_web_builds_one_browser_lane_per_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Web has no devices, so `--workers N` launches N browser-process lanes that share one screen
    map (BE-0077) — not the old single-lane pin — and wires the browser-relaunch `recover` hook. The
    browser launch, target server, and crawl engine are mocked so no Chromium is needed."""
    import bajutsu.crawl as crawl_engine

    _no_dotenv(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")  # clear the credential gate (guide is lazy)
    monkeypatch.setattr("bajutsu.cli._shared.ensure_web_runtime", lambda *a, **k: None)
    monkeypatch.setattr("bajutsu.cli._shared.select_actuator", lambda *a, **k: "playwright")
    monkeypatch.setattr("bajutsu.cli._shared._start_hooks_or_exit", lambda *a, **k: None)

    launched = {"n": 0}

    def fake_launch(*_a: object, **_k: object) -> object:
        launched["n"] += 1
        return object(), None  # the engine is mocked, so no driver method is ever called

    monkeypatch.setattr("bajutsu.crawl.cli.launch_driver", fake_launch)

    captured: dict[str, object] = {}

    def fake_crawl(driver: object, reset: object, **kwargs: Any) -> crawl_engine.ScreenMap:
        captured.update(kwargs)
        return crawl_engine.ScreenMap()

    monkeypatch.setattr(crawl_engine, "crawl", fake_crawl)

    # A web target: `--backend` checks against the target's own platform (BE-0452).
    cfg = tmp_path / "web.config.yaml"
    cfg.write_text(
        "targets:\n  demo: { platform: web, subject: { url: 'http://127.0.0.1:1/' } }\n",
        encoding="utf-8",
    )
    out = tmp_path / "crawlrun"
    r = invoke(
        runner,
        app,
        [
            "crawl",
            "--target",
            "demo",
            "--backend",
            "web",
            "--workers",
            "3",
            "--out",
            str(out),
            "--config",
            str(cfg),
        ],
    )
    assert r.exit_code == 0, r.output
    # Like record, crawl announces the resolved AI provider and model up front (BE-0176 follow-up:
    # both commands share `announce_ai`, so neither starts a provider silently). The api-key default
    # is the Anthropic SDK, whose per-provider line names only provider and model — no effort.
    assert "AI: api-key" in r.output
    assert "model claude-opus-4-8" in r.output
    assert "effort" not in r.output
    # Only the primary lane is built eagerly (on the main thread, for bootstrap); the other two are
    # factories the engine calls on each worker's own thread (BE-0077: a Playwright browser must be
    # created on the thread that drives it).
    assert launched["n"] == 1
    extra = captured["extra_workers"]
    assert isinstance(extra, list) and len(extra) == 2  # primary + 2 extra-worker factories = 3
    # Each factory builds a real browser lane when invoked — three lanes in total, not pinned to one.
    for make_lane in extra:
        make_lane()
    assert launched["n"] == 3
    assert captured["recover"] is not None  # the browser-relaunch recover hook is wired for web


def _write_visual_run(runs: Path, run_id: str, *, ok: bool) -> Path:
    import json

    run_dir = runs / run_id
    (run_dir / "00-home").mkdir(parents=True)
    (run_dir / "00-home" / "visual-actual.png").write_bytes(b"PNGDATA")
    manifest = {
        "runId": run_id,
        "ok": ok,
        "scenarios": [
            {
                "scenario": "home",
                "ok": ok,
                "expect_results": [
                    {
                        "ok": ok,
                        "kind": "visual",
                        "detail": "visual ≈ home.png",
                        "reason": "" if ok else "baseline not found: home.png",
                        "visual": {
                            "baseline_name": "home.png",
                            "actual": "00-home/visual-actual.png",
                            "baseline": None,
                            "diff": None,
                            "diff_pct": None,
                            "missing": not ok,
                        },
                    }
                ],
            }
        ],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return run_dir


def test_approve_promotes_failing_visual(tmp_path: Path) -> None:
    run_dir = _write_visual_run(tmp_path / "runs", "20260610-1", ok=False)
    baselines = tmp_path / "baselines"
    r = invoke(runner, app, ["approve", str(run_dir), "--baselines", str(baselines)])
    assert r.exit_code == 0
    assert (baselines / "home.png").read_bytes() == b"PNGDATA"
    assert "approved home.png" in r.output


def test_approve_promotes_element_scoped_crop(tmp_path: Path) -> None:
    """An element-scoped baseline is just the cropped actual — `approve` needs no special-casing."""
    import json

    run_dir = tmp_path / "runs" / "20260610-1"
    (run_dir / "00-home").mkdir(parents=True)
    # The evidence points at the element crop, not the full screenshot.
    (run_dir / "00-home" / "actual-card.png").write_bytes(b"CROPDATA")
    manifest = {
        "runId": "20260610-1",
        "ok": False,
        "scenarios": [
            {
                "scenario": "home",
                "ok": False,
                "expect_results": [
                    {
                        "ok": False,
                        "kind": "visual",
                        "detail": "visual ≈ card.png",
                        "reason": "baseline not found: card.png",
                        "visual": {
                            "baseline_name": "card.png",
                            "actual": "00-home/actual-card.png",
                            "missing": True,
                            "element_scoped": True,
                        },
                    }
                ],
            }
        ],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    baselines = tmp_path / "baselines"
    r = invoke(runner, app, ["approve", str(run_dir), "--baselines", str(baselines)])
    assert r.exit_code == 0
    assert (baselines / "card.png").read_bytes() == b"CROPDATA"  # the crop became the baseline


def test_approve_skips_passing_without_all(tmp_path: Path) -> None:
    run_dir = _write_visual_run(tmp_path / "runs", "20260610-1", ok=True)
    baselines = tmp_path / "baselines"
    r = invoke(runner, app, ["approve", str(run_dir), "--baselines", str(baselines)])
    assert r.exit_code == 1  # nothing to approve (the check passed)
    assert not (baselines / "home.png").exists()
    # --all refreshes the passing baseline too.
    r = invoke(runner, app, ["approve", str(run_dir), "--baselines", str(baselines), "--all"])
    assert r.exit_code == 0
    assert (baselines / "home.png").read_bytes() == b"PNGDATA"


def test_approve_no_run_found(tmp_path: Path) -> None:
    r = invoke(
        runner, app, ["approve", "--baselines", str(tmp_path / "b"), "--runs", str(tmp_path)]
    )
    assert r.exit_code == 2
    assert "no run found" in r.output


def test_serve_server_backend_without_extras_exits_cleanly(monkeypatch: pytest.MonkeyPatch) -> None:
    # A bucket-backed `serve` needs the optional extras; with one missing, it must print an
    # install hint and exit 2 — never a raw ImportError traceback.
    import sys

    monkeypatch.setenv("BAJUTSU_SERVER_STORE", "s3://bkt")
    monkeypatch.setenv("BAJUTSU_S3_REGION", "auto")
    monkeypatch.setitem(sys.modules, "boto3", None)
    r = invoke(runner, app, ["serve"])
    assert r.exit_code == 2
    assert "extra" in r.output.lower()


def test_crawl_continue_and_resume_are_mutually_exclusive(tmp_path: Path) -> None:
    # --continue (the whole remaining frontier) and --resume-src/--resume-key (one pruned branch)
    # contradict, so naming both is rejected up front — before any backend/credential/device setup
    # (BE-0181), so the error is a clean usage message, not a late failure.
    cfg, _ = _write(tmp_path)
    r = invoke(
        runner,
        app,
        [
            "crawl",
            "--target",
            "demo",
            "--continue",
            "--resume-src",
            "fp",
            "--resume-key",
            "k",
            "--config",
            str(cfg),
        ],
    )
    assert r.exit_code == 2
    assert "mutually exclusive" in r.output


def test_worker_help_exits_cleanly() -> None:
    # The worker CLI uses stdlib only (no Redis/RQ since BE-0106), so --help must work without
    # any optional extras installed.
    r = invoke(runner, app, ["worker", "--help"])
    assert r.exit_code == 0
    assert "lease" in r.output.lower() or "poll" in r.output.lower()


def _touch_marker_scenario(name: str = "demo") -> Scenario:
    """A scenario carrying nothing but the launch env the touch-marker flag writes into."""
    return Scenario(name=name, steps=[])


def _channel_always(_scenario: Scenario) -> bool:
    """Availability for a run whose every scenario resolves to `xcuitest` with network on."""
    return True


def _channel_never(_scenario: Scenario) -> bool:
    """Availability for a run no scenario of which can reach the channel (non-iOS, or no network)."""
    return False


def test_touch_markers_flag_sets_the_launch_env() -> None:
    scenarios = [_touch_marker_scenario("a"), _touch_marker_scenario("b")]
    _apply_touch_markers(scenarios, True, channel_available=_channel_always)
    assert [s.preconditions.subject.launch.env["BAJUTSU_TOUCH_MARKERS"] for s in scenarios] == [
        "1",
        "1",
    ]


def test_touch_markers_default_leaves_the_launch_env_alone() -> None:
    """Off unless asked for: the marker is drawn inside the app under test."""
    scenario = _touch_marker_scenario()
    _apply_touch_markers([scenario], False, channel_available=_channel_always)
    assert "BAJUTSU_TOUCH_MARKERS" not in scenario.preconditions.subject.launch.env


def test_touch_markers_does_not_override_a_scenario_that_set_it() -> None:
    scenario = _touch_marker_scenario()
    scenario.preconditions.subject.launch.env["BAJUTSU_TOUCH_MARKERS"] = "0"
    _apply_touch_markers([scenario], True, channel_available=_channel_always)
    assert scenario.preconditions.subject.launch.env["BAJUTSU_TOUCH_MARKERS"] == "0"


def test_touch_markers_leave_the_channel_off_for_a_scenario_that_pinned_markers_off() -> None:
    """A scenario that pinned `BAJUTSU_TOUCH_MARKERS: "0"` draws no markers, so it needs no channel.

    Arming the channel for it anyway would start the app-side poll timer inside a scenario that
    opted out of the markers entirely — exactly what the timer's own cost analysis rules out.
    `demos/showcase/scenarios/golden/golden_xcuitest.yaml` pins the value this way.
    """
    scenario = _touch_marker_scenario("visual one")
    scenario.expect = [Assertion(visual=VisualMatch(baseline="home.png"))]
    scenario.preconditions.subject.launch.env["BAJUTSU_TOUCH_MARKERS"] = "0"
    _apply_touch_markers([scenario], True, channel_available=_channel_always)
    assert scenario.preconditions.subject.launch.env["BAJUTSU_TOUCH_MARKERS"] == "0"
    assert "BAJUTSU_CONTROL_CHANNEL" not in scenario.preconditions.subject.launch.env


def test_touch_markers_leave_markers_off_for_a_scenario_that_declined_the_channel() -> None:
    """Pinning `BAJUTSU_CONTROL_CHANNEL: "0"` must not leave markers drawn with nothing to hide them.

    Without this, a scenario that only declined the channel — leaving `BAJUTSU_TOUCH_MARKERS`
    untouched — would still get markers via the flag's default, fail its own `visual` comparison
    against them, and give no reason why: the one silent-and-wrong failure this channel exists to
    rule out.
    """
    scenario = _touch_marker_scenario("visual one")
    scenario.expect = [Assertion(visual=VisualMatch(baseline="home.png"))]
    scenario.preconditions.subject.launch.env["BAJUTSU_CONTROL_CHANNEL"] = "0"
    _apply_touch_markers([scenario], True, channel_available=_channel_always)
    assert "BAJUTSU_TOUCH_MARKERS" not in scenario.preconditions.subject.launch.env
    assert scenario.preconditions.subject.launch.env["BAJUTSU_CONTROL_CHANNEL"] == "0"


def test_touch_markers_warns_when_a_self_pinned_marker_cannot_be_hidden_declined() -> None:
    """`setdefault` can never turn off a marker the scenario itself pinned to `"1"`.

    A scenario that pins `BAJUTSU_TOUCH_MARKERS: "1"` *and* declines the channel keeps drawing
    markers regardless of what this function decides, so the decline note must not claim they
    stay off — it must warn that nothing here can hide them instead.
    """
    scenario = _touch_marker_scenario("visual one")
    scenario.expect = [Assertion(visual=VisualMatch(baseline="home.png"))]
    scenario.preconditions.subject.launch.env["BAJUTSU_TOUCH_MARKERS"] = "1"
    scenario.preconditions.subject.launch.env["BAJUTSU_CONTROL_CHANNEL"] = "0"
    _apply_touch_markers([scenario], True, channel_available=_channel_always)
    assert scenario.preconditions.subject.launch.env["BAJUTSU_TOUCH_MARKERS"] == "1"
    assert scenario.preconditions.subject.launch.env["BAJUTSU_CONTROL_CHANNEL"] == "0"


def test_touch_markers_warns_when_a_self_pinned_marker_cannot_be_hidden_no_actuator() -> None:
    """The same self-pinned-marker gap on the channel-less (actuator-can't-carry-it) path."""
    scenario = _touch_marker_scenario("visual one")
    scenario.expect = [Assertion(visual=VisualMatch(baseline="home.png"))]
    scenario.preconditions.subject.launch.env["BAJUTSU_TOUCH_MARKERS"] = "1"
    _apply_touch_markers([scenario], True, channel_available=_channel_never)
    assert scenario.preconditions.subject.launch.env["BAJUTSU_TOUCH_MARKERS"] == "1"
    assert "BAJUTSU_CONTROL_CHANNEL" not in scenario.preconditions.subject.launch.env


def test_touch_markers_self_pinned_note_names_the_scenario(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The fourth note fires for a self-pinned, unhideable marker, and names the right scenario."""
    scenario = _touch_marker_scenario("visual one")
    scenario.expect = [Assertion(visual=VisualMatch(baseline="home.png"))]
    scenario.preconditions.subject.launch.env["BAJUTSU_TOUCH_MARKERS"] = "1"
    scenario.preconditions.subject.launch.env["BAJUTSU_CONTROL_CHANNEL"] = "0"

    _apply_touch_markers([scenario], True, channel_available=_channel_always)

    err = capsys.readouterr().err
    assert "nothing here can hide them" in err
    assert "visual one" in err
    # Neither of the other two "stays off" notes fires: this scenario didn't take either of the
    # paths they describe, and claiming it did would misinform the operator reading stderr.
    assert "stays off" not in err


def test_touch_markers_warns_a_self_pinned_channel_will_fail_not_just_go_unhidden() -> None:
    """A scenario pinning *both* keys itself, on a run that can't carry the channel, will fail.

    `_hides_touch_markers` (`orchestrator/loop.py`) reads both launch-env keys with no memory of
    this function's own "can't carry it" verdict — pinning both `"1"` survives the `continue`
    untouched, so the run loop invokes the channel anyway and `apply_capability` fails the
    scenario loudly. That is a materially different outcome from "keeps drawing markers with
    nothing to hide them", so it needs its own note rather than reusing that one.
    """
    scenario = _touch_marker_scenario("visual one")
    scenario.expect = [Assertion(visual=VisualMatch(baseline="home.png"))]
    scenario.preconditions.subject.launch.env["BAJUTSU_TOUCH_MARKERS"] = "1"
    scenario.preconditions.subject.launch.env["BAJUTSU_CONTROL_CHANNEL"] = "1"
    _apply_touch_markers([scenario], True, channel_available=_channel_never)
    assert scenario.preconditions.subject.launch.env["BAJUTSU_TOUCH_MARKERS"] == "1"
    assert scenario.preconditions.subject.launch.env["BAJUTSU_CONTROL_CHANNEL"] == "1"


def test_touch_markers_will_fail_note_names_the_scenario_and_not_the_other_notes(
    capsys: pytest.CaptureFixture[str],
) -> None:
    scenario = _touch_marker_scenario("visual one")
    scenario.expect = [Assertion(visual=VisualMatch(baseline="home.png"))]
    scenario.preconditions.subject.launch.env["BAJUTSU_TOUCH_MARKERS"] = "1"
    scenario.preconditions.subject.launch.env["BAJUTSU_CONTROL_CHANNEL"] = "1"

    _apply_touch_markers([scenario], True, channel_available=_channel_never)

    err = capsys.readouterr().err
    assert "will fail" in err
    assert "visual one" in err
    assert "nothing here can hide them" not in err
    assert "stays off" not in err


def test_touch_markers_arm_the_channel_for_a_scenario_that_compares_a_screenshot() -> None:
    """The markers land in the image a `visual` assertion reads, so the run loop hides them for it.

    Both keys, not the markers alone: the run loop toggles the visualization only for a scenario
    that asked for the channel too, and this is where that pairing is decided (BE-0365 unit 3).
    """
    scenario = _touch_marker_scenario("visual one")
    scenario.expect = [Assertion(visual=VisualMatch(baseline="home.png"))]
    _apply_touch_markers([scenario], True, channel_available=_channel_always)
    assert scenario.preconditions.subject.launch.env["BAJUTSU_TOUCH_MARKERS"] == "1"
    assert scenario.preconditions.subject.launch.env["BAJUTSU_CONTROL_CHANNEL"] == "1"


def test_visual_asserting_scenarios_finds_a_step_level_visual_nested_in_if_and_for_each() -> None:
    """The walk this function does for a step-level `visual` reaches `if` and `forEach` bodies.

    A scenario whose only `visual` sits inside a conditional or a loop must still arm the touch-
    marker channel for it — the same reason a top-level step-level `visual` needs it.
    """
    nested_in_if = Scenario.model_validate(
        {
            "name": "visual in if",
            "steps": [
                {
                    "if": {
                        "condition": {"exists": {"id": "home.title"}},
                        "then": [{"assert": [{"visual": {"baseline": "home.png"}}]}],
                    }
                }
            ],
        }
    )
    nested_in_for_each = Scenario.model_validate(
        {
            "name": "visual in forEach",
            "steps": [
                {
                    "forEach": {
                        "sel": {"id": "row"},
                        "as": "row",
                        "steps": [{"assert": [{"visual": {"baseline": "row.png"}}]}],
                    }
                }
            ],
        }
    )
    visual = _visual_asserting_scenarios([nested_in_if, nested_in_for_each])
    assert visual == {id(nested_in_if), id(nested_in_for_each)}


def test_visual_asserting_scenarios_finds_a_step_level_visual_in_an_interrupt_recovery() -> None:
    """An `interrupts` entry's own recovery `steps` run through the same step machinery as any
    other step (`_run_recovery`), so a step-level `visual` assertion there takes a real capture too.
    """
    in_recovery = Scenario.model_validate(
        {
            "name": "visual in interrupt recovery",
            "steps": [],
            "interrupts": [
                {
                    "condition": {"exists": {"id": "cookie.banner"}},
                    "steps": [{"assert": [{"visual": {"baseline": "home.png"}}]}],
                }
            ],
        }
    )
    assert _visual_asserting_scenarios([in_recovery]) == {id(in_recovery)}


def test_visual_asserting_scenarios_finds_a_step_level_visual_in_before_and_after_phases() -> None:
    """The lifecycle phases (BE-0392) take the full step grammar, so they need the same walk."""
    in_before = Scenario.model_validate(
        {
            "name": "visual in before",
            "setup": [{"assert": [{"visual": {"baseline": "home.png"}}]}],
            "steps": [],
        }
    )
    in_after = Scenario.model_validate(
        {
            "name": "visual in after",
            "steps": [],
            "cleanup": [
                {"on": "always", "steps": [{"assert": [{"visual": {"baseline": "home.png"}}]}]}
            ],
        }
    )
    visual = _visual_asserting_scenarios([in_before, in_after])
    assert visual == {id(in_before), id(in_after)}


def test_visual_asserting_scenarios_finds_a_step_level_visual_nested_in_an_app_block() -> None:
    """An `app:` block's inner steps run on the native driver, so a step-level `visual` there works.

    Unlike `web:` (below), `app:` needs the same marker channel as any other step.
    """
    nested_in_app = Scenario.model_validate(
        {
            "name": "visual in app",
            "steps": [
                {
                    "app": {
                        "bundleId": "com.example.other",
                        "steps": [{"assert": [{"visual": {"baseline": "other.png"}}]}],
                    }
                }
            ],
        }
    )
    assert _visual_asserting_scenarios([nested_in_app]) == {id(nested_in_app)}


def test_visual_asserting_scenarios_ignores_a_step_level_visual_nested_in_a_web_block() -> None:
    """A `web:` block's inner steps run against a `WebContextDriver`, which cannot take a screenshot.

    A step-level `visual` assertion nested there fails loudly at run time on its own
    (`UnsupportedAction`), not by arming a marker channel it has no way to use.
    """
    nested_in_web = Scenario.model_validate(
        {
            "name": "visual in web",
            "steps": [
                {
                    "web": {
                        "within": {"id": "webview"},
                        "steps": [{"assert": [{"visual": {"baseline": "page.png"}}]}],
                    }
                }
            ],
        }
    )
    assert _visual_asserting_scenarios([nested_in_web]) == set()


def test_touch_markers_stay_off_for_a_non_visual_scenario_that_pinned_the_channel(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The flag must never *create* the pair the run loop acts on for a scenario it never decided for.

    A scenario with no `visual` verdict falls outside every partition, so the marker key would be
    written like any other. Where that scenario pinned `BAJUTSU_CONTROL_CHANNEL` to `"1"` itself,
    writing it completes the pair `_hides_touch_markers` reads — and that function reads the launch
    env alone, never `visual` — so the run loop would invoke the channel and `apply_capability`
    would fail a scenario that asked for neither the markers' hiding nor the channel.
    """
    scenario = _touch_marker_scenario("plain one")
    scenario.preconditions.subject.launch.env["BAJUTSU_CONTROL_CHANNEL"] = "1"

    _apply_touch_markers([scenario], True, channel_available=_channel_never)

    assert "BAJUTSU_TOUCH_MARKERS" not in scenario.preconditions.subject.launch.env
    assert scenario.preconditions.subject.launch.env["BAJUTSU_CONTROL_CHANNEL"] == "1"
    err = capsys.readouterr().err
    assert "no `visual` verdict to correct" in err
    assert "plain one" in err


def test_touch_markers_respects_a_target_level_pin_turning_markers_off() -> None:
    """A target's own `launchEnv` counts the same as a scenario's own pin (BE-0365 unit 3 gap).

    `demos/showcase/scenarios/golden/golden_xcuitest.yaml` pins `BAJUTSU_TOUCH_MARKERS: "0"` on
    the scenario itself to opt out; a target can pin the same value for every scenario instead
    (`targets.<name>.launchEnv`). Before `target_launch_env` existed, this function read only the
    scenario's own launch env, so a scenario that set neither key itself was treated as wanting
    markers by default — the opposite of what the target asked for.
    """
    scenario = _touch_marker_scenario("visual one")
    scenario.expect = [Assertion(visual=VisualMatch(baseline="home.png"))]
    _apply_touch_markers(
        [scenario],
        True,
        channel_available=_channel_always,
        target_launch_env={"BAJUTSU_TOUCH_MARKERS": "0"},
    )
    assert "BAJUTSU_TOUCH_MARKERS" not in scenario.preconditions.subject.launch.env
    assert "BAJUTSU_CONTROL_CHANNEL" not in scenario.preconditions.subject.launch.env


def test_touch_markers_a_scenario_own_pin_overrides_the_target_level_one() -> None:
    """The scenario's own launch env still wins: the merge matches the launch's own precedence."""
    scenario = _touch_marker_scenario("visual one")
    scenario.expect = [Assertion(visual=VisualMatch(baseline="home.png"))]
    scenario.preconditions.subject.launch.env["BAJUTSU_TOUCH_MARKERS"] = "1"
    _apply_touch_markers(
        [scenario],
        True,
        channel_available=_channel_always,
        target_launch_env={"BAJUTSU_TOUCH_MARKERS": "0"},
    )
    assert scenario.preconditions.subject.launch.env["BAJUTSU_TOUCH_MARKERS"] == "1"
    assert scenario.preconditions.subject.launch.env["BAJUTSU_CONTROL_CHANNEL"] == "1"


def test_touch_markers_stay_off_for_a_non_visual_pinned_channel_when_available() -> None:
    """Availability does not make it this flag's business to arm a channel nobody asked for.

    The pair would work on an `xcuitest` run — but only against an app built with
    `-DBAJUTSU_ENABLE_CONTROL_CHANNEL`, a gate the armed scenarios take on deliberately and this
    one never did. So the answer is the same one the unavailable case gives.
    """
    scenario = _touch_marker_scenario("plain one")
    scenario.preconditions.subject.launch.env["BAJUTSU_CONTROL_CHANNEL"] = "1"

    _apply_touch_markers([scenario], True, channel_available=_channel_always)

    assert "BAJUTSU_TOUCH_MARKERS" not in scenario.preconditions.subject.launch.env


def test_touch_markers_still_reach_a_visual_scenario_that_pinned_the_channel_on() -> None:
    """The guard must not swallow a scenario that *does* compare a screenshot and asked for it.

    That one is armed, and withholding its markers would lose the very evidence the flag exists to
    produce while printing the "stays off" note beside the armed note — two contradictory answers
    for one scenario.
    """
    scenario = _touch_marker_scenario("visual one")
    scenario.expect = [Assertion(visual=VisualMatch(baseline="home.png"))]
    scenario.preconditions.subject.launch.env["BAJUTSU_CONTROL_CHANNEL"] = "1"
    _apply_touch_markers([scenario], True, channel_available=_channel_always)
    assert scenario.preconditions.subject.launch.env["BAJUTSU_TOUCH_MARKERS"] == "1"


def test_touch_markers_still_land_on_a_non_visual_scenario_that_pinned_the_channel_off() -> None:
    """Only a `"1"` pin can complete the pair, so a scenario declining the channel keeps its markers.

    `_hides_touch_markers` requires both keys to read `"1"`, so writing the marker key beside a
    channel pinned to `"0"` arms nothing — and withholding the markers there would cost the
    investigator the evidence for no reason at all.
    """
    scenario = _touch_marker_scenario("plain one")
    scenario.preconditions.subject.launch.env["BAJUTSU_CONTROL_CHANNEL"] = "0"

    _apply_touch_markers([scenario], True, channel_available=_channel_never)

    assert scenario.preconditions.subject.launch.env["BAJUTSU_TOUCH_MARKERS"] == "1"
    assert scenario.preconditions.subject.launch.env["BAJUTSU_CONTROL_CHANNEL"] == "0"


def test_touch_markers_arm_the_channel_for_a_step_level_visual_assertion() -> None:
    scenario = _touch_marker_scenario()
    scenario.steps = [
        Step.model_validate({"assert": [Assertion(visual=VisualMatch(baseline="home.png"))]})
    ]
    _apply_touch_markers([scenario], True, channel_available=_channel_always)
    assert scenario.preconditions.subject.launch.env["BAJUTSU_CONTROL_CHANNEL"] == "1"


def test_touch_markers_leave_the_channel_off_for_a_scenario_that_reads_no_screenshot() -> None:
    """The channel is armed by need, not by the flag: it starts a timer inside the app under test.

    A run that armed it everywhere would also make the whole run depend on a build setting only the
    screenshot-comparing scenarios actually require.
    """
    visual = _touch_marker_scenario("visual one")
    visual.expect = [Assertion(visual=VisualMatch(baseline="home.png"))]
    plain = _touch_marker_scenario("plain one")

    _apply_touch_markers([visual, plain], True, channel_available=_channel_always)

    assert plain.preconditions.subject.launch.env["BAJUTSU_TOUCH_MARKERS"] == "1"
    assert "BAJUTSU_CONTROL_CHANNEL" not in plain.preconditions.subject.launch.env


def test_touch_markers_fall_back_to_skipping_when_the_channel_cannot_be_carried() -> None:
    """A backend the channel structurally cannot reach gets the pre-BE-0365 behavior, not a wait.

    A `channel_available` that answers False is the caller's own verdict for a non-iOS backend or
    network collection off — arming the channel there would demand an acknowledgement no app will
    ever send, so this scenario's markers stay off entirely rather than failing every run.
    """
    scenario = _touch_marker_scenario("visual one")
    scenario.expect = [Assertion(visual=VisualMatch(baseline="home.png"))]
    _apply_touch_markers([scenario], True, channel_available=_channel_never)
    assert "BAJUTSU_TOUCH_MARKERS" not in scenario.preconditions.subject.launch.env
    assert "BAJUTSU_CONTROL_CHANNEL" not in scenario.preconditions.subject.launch.env


def test_touch_markers_reach_a_non_visual_scenario_even_when_the_channel_is_unavailable() -> None:
    """Only the scenarios that would need the channel fall back; the rest are unaffected."""
    visual = _touch_marker_scenario("visual one")
    visual.expect = [Assertion(visual=VisualMatch(baseline="home.png"))]
    plain = _touch_marker_scenario("plain one")

    _apply_touch_markers([visual, plain], True, channel_available=_channel_never)

    assert "BAJUTSU_TOUCH_MARKERS" not in visual.preconditions.subject.launch.env
    assert plain.preconditions.subject.launch.env["BAJUTSU_TOUCH_MARKERS"] == "1"


def test_touch_markers_decide_availability_per_scenario_not_per_run(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The actuator is chosen per scenario (BE-0240), so the channel's availability is too.

    A `--backend ios,web` run resolves more than one candidate, and a scenario needing a capability
    only the web backend has escalates away from `xcuitest` on its own. Answering once for the whole
    run would arm the channel on that escalated scenario, whose collector deliberately carries none,
    and fail it on a wait nothing will ever answer — where before BE-0365 it simply ran unmarked.
    """
    stays = _touch_marker_scenario("stays on ios")
    stays.expect = [Assertion(visual=VisualMatch(baseline="home.png"))]
    escalates = _touch_marker_scenario("escalates to web")
    escalates.expect = [Assertion(visual=VisualMatch(baseline="home.png"))]

    _apply_touch_markers(
        [stays, escalates], True, channel_available=lambda s: s.name == "stays on ios"
    )

    assert stays.preconditions.subject.launch.env["BAJUTSU_TOUCH_MARKERS"] == "1"
    assert stays.preconditions.subject.launch.env["BAJUTSU_CONTROL_CHANNEL"] == "1"
    assert "BAJUTSU_TOUCH_MARKERS" not in escalates.preconditions.subject.launch.env
    assert "BAJUTSU_CONTROL_CHANNEL" not in escalates.preconditions.subject.launch.env
    # Both notes fire in one run, each naming only its own scenarios — where the single `elif`
    # this replaced could print at most one of them.
    armed_note, channel_less_note = capsys.readouterr().err.splitlines()
    assert "stays on ios" in armed_note
    assert "escalates to web" not in armed_note
    assert "escalates to web" in channel_less_note
    assert "stays on ios" not in channel_less_note


def test_touch_markers_keeps_same_named_scenarios_independent() -> None:
    """Two scenarios sharing a `.name` must not be conflated into one channel verdict.

    Nothing enforces unique scenario names across a multi-file run. Before this, every partition
    here was keyed by `.name`, so a scenario that answered `channel_available=True` and a
    same-named one that answered `False` collapsed into a single verdict — arming the channel on
    both, including the one whose actuator structurally cannot carry it.
    """
    carries = _touch_marker_scenario("dup")
    carries.expect = [Assertion(visual=VisualMatch(baseline="home.png"))]
    escalates = _touch_marker_scenario("dup")
    escalates.expect = [Assertion(visual=VisualMatch(baseline="home.png"))]

    _apply_touch_markers([carries, escalates], True, channel_available=lambda s: s is carries)

    assert carries.preconditions.subject.launch.env["BAJUTSU_TOUCH_MARKERS"] == "1"
    assert carries.preconditions.subject.launch.env["BAJUTSU_CONTROL_CHANNEL"] == "1"
    assert "BAJUTSU_TOUCH_MARKERS" not in escalates.preconditions.subject.launch.env
    assert "BAJUTSU_CONTROL_CHANNEL" not in escalates.preconditions.subject.launch.env


def test_channel_available_says_yes_for_an_ios_run_with_network_collection_on() -> None:
    """The predicate `run` actually passes, against the real selector — not an injected stand-in.

    Every `_apply_touch_markers` test above injects its own `channel_available`, so this is the only
    place the production answer is pinned. It has to be the real `select_actuator_for_scenario`:
    a rename of the `xcuitest` actuator would otherwise leave the channel silently never armed, and
    `--touch-markers` back at the pre-BE-0365 skip with nothing on stderr saying why.
    """
    assert _channel_available_for(["ios"], True, lambda a: True)(_touch_marker_scenario())


def test_channel_available_says_no_for_a_backend_whose_collector_carries_no_channel() -> None:
    """`playwright` observes network a different way, with no app-side poll loop to answer a wait."""
    assert not _channel_available_for(["web"], True, lambda a: True)(_touch_marker_scenario())


def test_channel_available_says_no_when_network_collection_is_off() -> None:
    """The channel rides the collector, so `--no-network` leaves nothing for it to ride.

    Dropping this conjunct arms the channel on a run with no collector at all, and *every*
    screenshot-comparing scenario then fails on a wait nothing can answer. The selector must not
    even be consulted: `network` short-circuits first.
    """
    asked: list[str] = []

    def _record(actuator: str) -> bool:
        asked.append(actuator)
        return True

    predicate = _channel_available_for(["ios"], False, _record)

    assert not predicate(_touch_marker_scenario())
    assert asked == []


def test_channel_available_asks_the_requested_backends_for_each_scenario(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The selector is given `--backend`, not the run-level actuator, and is asked per scenario.

    Passing the already-resolved run-level actuator is the defect an earlier round of review caught
    here: a multi-candidate `--backend` lets one scenario escalate away from `xcuitest` while
    another stays, so a single run-level answer arms the channel on a scenario whose collector
    deliberately carries none.
    """
    asked: list[tuple[list[str], str]] = []

    def _fake_select(backends: list[str], scenario: Scenario, *_: Any) -> str:
        asked.append((backends, scenario.name))
        return "xcuitest" if scenario.name == "stays on ios" else "playwright"

    monkeypatch.setattr("bajutsu.run.cli.select_actuator_for_scenario", _fake_select)
    # `["ios", "web"]` resolves run-level to `xcuitest` under this `available`, so the run-level
    # conjunct is satisfied and what the per-scenario selector answers is what decides each one.
    predicate = _channel_available_for(["ios", "web"], True, lambda a: True)

    assert predicate(_touch_marker_scenario("stays on ios"))
    assert not predicate(_touch_marker_scenario("escalates to web"))
    assert asked == [(["ios", "web"], "stays on ios"), (["ios", "web"], "escalates to web")]


def test_channel_available_says_no_when_a_scenario_escalates_toward_an_unprovisioned_xcuitest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The run-level actuator has to be `xcuitest` too: it is what decides a collector exists.

    `runner/pool.py` pre-starts one collector per device from the *run-level* actuator only (`if
    network and not pool_env.observes_network_via_driver()`), so `--backend web,ios` leaves that
    dict empty. A scenario escalating the other way — toward `xcuitest` — then leases
    `collectors.get(udid)` → `None`. Arming it on the per-scenario answer alone hands that scenario
    a channel with no collector behind it at all, turning a run that previously just went unmarked
    into a red one, and announcing a build setting that is not the cause.
    """
    monkeypatch.setattr(
        "bajutsu.run.cli.select_actuator_for_scenario", lambda *_a, **_k: "xcuitest"
    )

    assert not _channel_available_for(["web", "ios"], True, lambda a: True)(
        _touch_marker_scenario()
    )


def test_touch_markers_announce_a_scenario_that_declined_the_channel(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A decline drops the markers, so it has to say so — the evidence alone shows only an absence.

    Without the note, an operator who passed `--touch-markers` and pinned the variable on the one
    scenario they were investigating opens the evidence, finds the touch overlay missing, and has
    nothing on stderr telling them their own pin is why.
    """
    scenario = _touch_marker_scenario("visual one")
    scenario.expect = [Assertion(visual=VisualMatch(baseline="home.png"))]
    scenario.preconditions.subject.launch.env["BAJUTSU_CONTROL_CHANNEL"] = "0"

    _apply_touch_markers([scenario], True, channel_available=_channel_always)

    err = capsys.readouterr().err
    assert "BAJUTSU_CONTROL_CHANNEL" in err
    assert "visual one" in err


def test_run_declares_the_touch_markers_flag() -> None:
    """Pin the flag's own name, against the CLI's option metadata rather than its rendered help.

    Rich wraps `--help` to the terminal it finds, so a long flag name is split across lines on a
    narrow one — an assertion on the rendered text passes locally and fails in CI for a reason that
    has nothing to do with the flag.
    """
    assert "touch_markers" in set(cli_flags.option_names("run"))


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals: Windows ends the process")
def test_run_hands_the_pipeline_a_live_cancellation_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `run` installs the SIGTERM handler and must hand *that* handler's source down to the pipeline
    # (BE-0370). Without the wiring the command would answer the signal and no scenario would ever
    # notice, so this raises a real SIGTERM from inside the stubbed pipeline and checks the source the
    # pipeline was given reports it.
    import signal

    from bajutsu.common.orchestrator import RunResult

    manifest = _manifest_at(tmp_path)
    seen: list[bool] = []

    def _pipeline(*_a: object, options: RunOptions, **_k: object) -> object:
        cancelled = options.cancelled
        seen.append(cancelled())
        signal.raise_signal(signal.SIGTERM)  # the operator clicks Cancel mid-run
        seen.append(cancelled())
        return [RunResult("demo", False, [], failure="cancelled")], manifest

    monkeypatch.setattr(
        "bajutsu.common.backend_cli.simctl.resolve_udid", lambda u, run=None: "FAKE-UDID"
    )
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(
        "bajutsu.run.dispatch.device_pool", lambda *a, **k: (object(), lambda: None)
    )
    monkeypatch.setattr("bajutsu.run.dispatch.run_and_report", _pipeline)
    cfg, scn = _fake_run(tmp_path)

    r = invoke(runner, app, _run_argv(cfg, scn, tmp_path, "--no-system-alert-handling"))

    assert seen == [False, True]
    assert r.exit_code == 1  # a cancelled run is a failed run
    assert r.output.startswith(f"FAIL  {manifest}")


# --- setMocks arms the control channel (BE-0365 unit 4) -----------------------------------------


def _swapping_scenario(name: str = "swap", *, nested: bool = False) -> Scenario:
    step: dict[str, list[object]] = {"setMocks": []}
    steps = [{"if": {"condition": {"exists": {"id": "a"}}, "then": [step]}}] if nested else [step]
    return Scenario.model_validate({"name": name, "steps": steps})


def test_set_mocks_arms_the_channel_where_it_can_be_carried() -> None:
    swapping, nested, plain = (
        _swapping_scenario(),
        _swapping_scenario("nested", nested=True),
        _touch_marker_scenario(),
    )
    _arm_mock_swaps([swapping, nested, plain], channel_available=_channel_always)
    assert swapping.preconditions.subject.launch.env["BAJUTSU_CONTROL_CHANNEL"] == "1"
    assert nested.preconditions.subject.launch.env["BAJUTSU_CONTROL_CHANNEL"] == "1"
    # A scenario that swaps nothing never starts the app-side poll timer.
    assert "BAJUTSU_CONTROL_CHANNEL" not in plain.preconditions.subject.launch.env


def test_set_mocks_where_the_channel_cannot_reach_the_app_is_refused_before_the_run(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Web, adb, fake, and `--no-network` all answer no; the run stops before any device work
    rather than failing mid-journey on a wait nothing will ever answer."""
    import typer

    with pytest.raises(typer.Exit) as exc:
        _arm_mock_swaps(
            [_swapping_scenario("swap"), _touch_marker_scenario()], channel_available=_channel_never
        )
    assert exc.value.exit_code == 2
    assert "swap" in capsys.readouterr().err


def test_set_mocks_is_refused_where_the_scenario_or_its_target_declined_the_channel(
    capsys: pytest.CaptureFixture[str],
) -> None:
    import typer

    own = _swapping_scenario("own")
    own.preconditions.subject.launch.env["BAJUTSU_CONTROL_CHANNEL"] = "0"
    with pytest.raises(typer.Exit):
        _arm_mock_swaps([own], channel_available=_channel_always)
    assert "own (BAJUTSU_CONTROL_CHANNEL is pinned to '0')" in capsys.readouterr().err

    by_target = _swapping_scenario("by-target")
    with pytest.raises(typer.Exit):
        _arm_mock_swaps(
            [by_target],
            channel_available=_channel_always,
            target_launch_env={"BAJUTSU_CONTROL_CHANNEL": "0"},
        )
    assert "BAJUTSU_CONTROL_CHANNEL" not in by_target.preconditions.subject.launch.env


_SWAP: dict[str, list[object]] = {"setMocks": []}


@pytest.mark.parametrize(
    "placement",
    [
        {"setup": [_SWAP], "steps": []},
        {"steps": [], "cleanup": [{"on": "always", "steps": [_SWAP]}]},
        {
            "steps": [],
            "interrupts": [{"condition": {"exists": {"id": "banner"}}, "steps": [_SWAP]}],
        },
        {"steps": [{"if": {"condition": {"exists": {"id": "a"}}, "else": [_SWAP]}}]},
        {"steps": [{"forEach": {"sel": {"id": "row"}, "as": "r", "steps": [_SWAP]}}]},
    ],
    ids=["setup", "cleanup", "interrupts", "if-else", "forEach"],
)
def test_set_mocks_is_found_in_every_phase_and_container(placement: dict[str, object]) -> None:
    """A swap the walk missed would launch the app without the channel key, and the step would
    then fail mid-journey on the acknowledgement timeout — the outcome the pre-run check exists
    to prevent."""
    scenario = Scenario.model_validate({"name": "swap", **placement})
    _arm_mock_swaps([scenario], channel_available=_channel_always)
    assert scenario.preconditions.subject.launch.env["BAJUTSU_CONTROL_CHANNEL"] == "1"


@pytest.mark.parametrize(
    ("steps", "expected"),
    [
        (
            [{"web": {"within": {"id": "wv"}, "steps": [_SWAP]}}],
            "setMocks nested in web:",
        ),
        ([{"app": {"bundleId": "com.other", "steps": [_SWAP]}}], "setMocks nested in app:"),
    ],
    ids=["web", "app"],
)
def test_set_mocks_off_the_primary_app_is_refused_before_the_run(
    steps: list[object], expected: str, capsys: pytest.CaptureFixture[str]
) -> None:
    import typer

    scenario = Scenario.model_validate({"name": "swap", "steps": steps})
    with pytest.raises(typer.Exit):
        _arm_mock_swaps([scenario], channel_available=_channel_always)
    assert expected in capsys.readouterr().err
    assert "BAJUTSU_CONTROL_CHANNEL" not in scenario.preconditions.subject.launch.env


def test_set_mocks_naming_a_non_primary_target_is_refused(
    capsys: pytest.CaptureFixture[str],
) -> None:
    import typer

    scenario = Scenario.model_validate(
        {
            "name": "cross",
            "targets": ["app", "site"],
            "steps": [{"target": "app", "setMocks": []}, {"target": "site", "setMocks": []}],
        }
    )
    with pytest.raises(typer.Exit):
        _arm_mock_swaps([scenario], channel_available=_channel_always)
    assert "non-primary target (site)" in capsys.readouterr().err


def test_a_scenarios_own_channel_key_overrides_a_target_level_decline() -> None:
    """The scenario's launch env merges over the target's, as the launch itself merges them."""
    scenario = _swapping_scenario()
    scenario.preconditions.subject.launch.env["BAJUTSU_CONTROL_CHANNEL"] = "1"
    _arm_mock_swaps(
        [scenario],
        channel_available=_channel_always,
        target_launch_env={"BAJUTSU_CONTROL_CHANNEL": "0"},
    )
    assert scenario.preconditions.subject.launch.env["BAJUTSU_CONTROL_CHANNEL"] == "1"


def test_a_misplaced_swap_is_not_blamed_on_the_backend(capsys: pytest.CaptureFixture[str]) -> None:
    """On a run that can carry the channel, the refusal names the placement, not the backend."""
    import typer

    scenario = Scenario.model_validate(
        {"name": "swap", "steps": [{"web": {"within": {"id": "wv"}, "steps": [_SWAP]}}]}
    )
    with pytest.raises(typer.Exit):
        _arm_mock_swaps([scenario], channel_available=_channel_always)
    err = capsys.readouterr().err
    assert "primary app" in err and "xcuitest" not in err


def test_set_mocks_in_an_interrupt_watching_a_non_primary_target_is_refused(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A recovery step that omits `target` runs on the target its entry watches (BE-0438), so the
    entry's own `target` decides where the swap would land."""
    import typer

    scenario = Scenario.model_validate(
        {
            "name": "swap",
            "targets": ["ios", "site"],
            "primaryTarget": "ios",
            "interrupts": [
                {"target": "site", "condition": {"exists": {"id": "banner"}}, "steps": [_SWAP]}
            ],
            "steps": [{"target": "ios", "tap": {"id": "go"}}],
        }
    )
    with pytest.raises(typer.Exit):
        _arm_mock_swaps([scenario], channel_available=_channel_always)
    assert "non-primary target (site)" in capsys.readouterr().err


def test_arming_a_swap_announces_markers_it_now_hides(capsys: pytest.CaptureFixture[str]) -> None:
    """The channel key completes the pair `_hides_touch_markers` reads for a scenario that pinned
    its own markers and compares a screenshot; that change is announced rather than silent."""
    shows_markers = Scenario.model_validate(
        {
            "name": "marked",
            "preconditions": {"subject": {"launch": {"env": {"BAJUTSU_TOUCH_MARKERS": "1"}}}},
            "steps": [_SWAP],
            "expect": [{"visual": {"baseline": "home.png"}}],
        }
    )
    no_visual = _swapping_scenario("plain")
    no_visual.preconditions.subject.launch.env["BAJUTSU_TOUCH_MARKERS"] = "1"
    _arm_mock_swaps([shows_markers, no_visual], channel_available=_channel_always)
    err = capsys.readouterr().err
    assert "hidden for each screenshot" in err and "marked" in err and "plain" not in err


# --- doctor on a real-device target: usbmuxd gates runnability, the host addresses inform ------- #


def test_a_real_device_check_stands_in_for_the_booted_simulator() -> None:
    # A real device needs no booted Simulator; whether usbmuxd reaches it is what decides.
    from bajutsu.common.capability import preflight
    from bajutsu.common.platform_lifecycle.environments.xcuitest import real_device_check

    xcfg = _device_target().platform_config.xcuitest  # type: ignore[union-attr]
    check = real_device_check(xcfg, "xcuitest", "UDID-1", reach=lambda u: (True, f"reaches {u}"))
    assert check == preflight.Check("real device reachable", True, "reaches UDID-1")
    checks = preflight.doctor_environment_checks(
        "xcuitest",
        booted_count=lambda: pytest.fail("a real device must not count Simulators"),
        web_engine="chromium",
        which=lambda exe: f"/usr/bin/{exe}",
        real_device=check,
    )
    assert [c.name for c in checks][-1] == "real device reachable"
    assert "Simulator booted" not in [c.name for c in checks]
    assert preflight.passed(checks)


def test_an_unreachable_real_device_fails_the_check_with_its_reason() -> None:
    from bajutsu.common.platform_lifecycle.environments.xcuitest import real_device_check

    xcfg = _device_target().platform_config.xcuitest  # type: ignore[union-attr]
    check = real_device_check(
        xcfg, "xcuitest", "UDID-1", reach=lambda u: (False, f"usbmuxd does not list device {u}")
    )
    assert check is not None
    assert not check.ok
    assert "does not list device UDID-1" in check.detail


def test_the_real_device_check_is_absent_off_a_real_device() -> None:
    from bajutsu.common.platform_lifecycle.environments.xcuitest import real_device_check

    sim = resolve(
        load_config("targets:\n  demo:\n    platform: ios\n    subject: {id: com.x}\n"), "demo"
    )
    assert real_device_check(sim.platform_config.xcuitest, "xcuitest", "booted") is None  # type: ignore[union-attr]
    xcfg = _device_target().platform_config.xcuitest  # type: ignore[union-attr]
    assert real_device_check(xcfg, "fake", "booted") is None


def test_device_reachability_asks_for_a_udid_instead_of_probing_booted() -> None:
    from bajutsu.common.platform_lifecycle.environments.xcuitest import device_reachability

    ok, detail = device_reachability("booted", socket_path="/nonexistent")
    assert not ok
    assert "--udid" in detail


def test_real_device_host_addresses_lists_or_flags_them() -> None:
    from bajutsu.cli.commands.doctor import real_device_host_addresses
    from bajutsu.common.platform_lifecycle.environments.xcuitest import HostCandidates

    assert real_device_host_addresses(
        _device_target(),
        "xcuitest",
        candidates=lambda c: HostCandidates(("192.0.2.7",), "host interfaces"),
    ) == ["collector host addresses (host interfaces): 192.0.2.7"]
    (missing,) = real_device_host_addresses(
        _device_target(), "xcuitest", candidates=lambda c: HostCandidates((), "host interfaces")
    )
    assert "BAJUTSU_HOST_ADDRESS" in missing
    (bad,) = real_device_host_addresses(_device_target("hostAddress: '1.2.3.4:5'"), "xcuitest")
    assert bad.startswith("  ✘ driver.runner.hostAddress: '1.2.3.4:5'")
    sim = resolve(
        load_config("targets:\n  demo:\n    platform: ios\n    subject: {id: com.x}\n"), "demo"
    )
    assert real_device_host_addresses(sim, "xcuitest") == []
    assert real_device_host_addresses(_device_target(), "fake") == []


def test_doctor_prints_the_real_device_host_addresses(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from bajutsu.cli.commands import doctor as doctor_cmd

    monkeypatch.setattr(doctor_cmd, "actuator_resolution_summary", lambda *a, **k: [])
    monkeypatch.setattr(doctor_cmd, "xcuitest_runner_summary", lambda *a, **k: [])
    monkeypatch.setattr(
        doctor_cmd, "real_device_host_addresses", lambda *a, **k: ["collector host addresses: x"]
    )
    doctor_cmd._print_disclosures(_device_target(), ["xcuitest"], "UDID-1", "xcuitest")
    assert "collector host addresses: x" in capsys.readouterr().out


def _unobserved_run(tmp_path: Path, *, scenario: str, target_extra: str = "") -> tuple[Path, Path]:
    cfg, scn = _fake_run(tmp_path)
    scn.write_text(scenario, encoding="utf-8")
    cfg.write_text(cfg.read_text(encoding="utf-8") + target_extra, encoding="utf-8")
    return cfg, scn


_NO_REQUEST_SENT = """
- name: nothing sent
  steps: []
  expect:
    - request: { path: /track, count: 0 }
"""


@pytest.mark.parametrize(
    ("flags", "target_extra"),
    [
        (("--no-network",), ""),
        ((), "    evidence:\n      collectNetwork: false\n"),
    ],
)
def test_run_refuses_a_network_assertion_with_collection_off(
    tmp_path: Path, flags: tuple[str, ...], target_extra: str
) -> None:
    # With no collector the exchange list is empty, so `count: 0` would pass having observed nothing.
    cfg, scn = _unobserved_run(tmp_path, scenario=_NO_REQUEST_SENT, target_extra=target_extra)
    r = invoke(runner, app, _run_argv(cfg, scn, tmp_path, *flags))
    assert r.exit_code == 2, r.output
    assert "nothing sent: expect[0] (request)" in r.output
    assert "--network" in r.output
    assert not list((tmp_path / "runs").glob("*/manifest.json"))


def test_run_refuses_a_target_hook_that_reads_the_network_with_collection_off(
    tmp_path: Path,
) -> None:
    cfg, scn = _unobserved_run(
        tmp_path,
        scenario="- name: demo\n  steps: []\n  expect:\n    - exists: { id: none, negate: true }\n",
        target_extra=(
            "    hooks:\n"
            "      cleanup:\n"
            "        - on: always\n"
            "          steps:\n"
            "            - assert: [{ request: { path: /track, count: 0 } }]\n"
        ),
    )
    r = invoke(runner, app, _run_argv(cfg, scn, tmp_path, "--no-network"))
    assert r.exit_code == 2, r.output
    assert "cleanup[0]" in r.output


def test_run_refuses_a_target_interrupt_that_reads_the_network_with_collection_off(
    tmp_path: Path,
) -> None:
    cfg, scn = _unobserved_run(
        tmp_path,
        scenario="- name: demo\n  steps: []\n  expect:\n    - exists: { id: none, negate: true }\n",
        target_extra=(
            "    hooks:\n"
            "      interrupts:\n"
            "        - condition: { request: { path: /track, count: 0 } }\n"
            "          steps: [{ tap: { id: a } }]\n"
        ),
    )
    r = invoke(runner, app, _run_argv(cfg, scn, tmp_path, "--no-network"))
    assert r.exit_code == 2, r.output
    assert "interrupts[0] condition (request)" in r.output


def test_run_accepts_a_network_assertion_with_collection_on(tmp_path: Path) -> None:
    cfg, scn = _unobserved_run(tmp_path, scenario=_NO_REQUEST_SENT)
    r = invoke(runner, app, _run_argv(cfg, scn, tmp_path))
    assert r.exit_code == 0, r.output
