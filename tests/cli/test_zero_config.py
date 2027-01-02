"""The Claude-free path is zero-config, and the gate proves it (BE-0101).

"You can use Bajutsu without Claude" is a stated, tested property here, not an accident of the
architecture. Two guards, both in the fast Linux gate (no device, no real API, no key):

1. an **import-time guard** — importing the deterministic CLI path must not pull in an AI SDK, so a
   stray top-level `import anthropic` (the likeliest way zero-config silently regresses) fails here;
2. a **no-AI-setup regression** over the Claude-free command set from `capabilities` — every one
   must reach and run without a credential and without constructing a model client.

Driven off the classification, so a newly added Claude-free command is covered by construction.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
import typer
from run_cli import invoke
from typer.testing import CliRunner

from bajutsu.cli import app
from bajutsu.common.capability import capabilities

runner = CliRunner()

# AI SDKs that must never be imported just by loading the deterministic CLI path — the model client
# is constructed lazily, inside the Claude entry points only.
_FORBIDDEN_AT_IMPORT = ("anthropic",)


def test_importing_the_cli_pulls_in_no_ai_sdk() -> None:
    """A clean child interpreter: building `bajutsu.cli.app` must not load an AI SDK.

    Runs in a subprocess so an SDK another test already imported into this session can't mask a
    real top-level import. The env is stripped of AI credentials too, so nothing is read at import.
    """
    code = (
        "import os\n"
        "for v in ('ANTHROPIC_API_KEY','BAJUTSU_AI_PROVIDER','BAJUTSU_BEDROCK_MODEL'):\n"
        "    os.environ.pop(v, None)\n"
        "import sys\n"
        "from bajutsu.cli import app  # lazily built (PEP 562): registers every command\n"
        "assert app is not None\n"
        f"forbidden = set({_FORBIDDEN_AT_IMPORT!r})\n"
        "leaked = sorted(m for m in sys.modules if m.split('.')[0] in forbidden)\n"
        "sys.stdout.write(','.join(leaked))\n"
        "sys.exit(1 if leaked else 0)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=False
    )
    assert result.returncode == 0, (
        "importing the deterministic CLI path loaded an AI SDK at module top "
        f"(exit {result.returncode}).\n"
        f"leaked: {result.stdout.strip() or '(none)'}\n"
        f"stderr: {result.stderr.strip() or '(none)'}\n"
        "Keep the AI client lazy — construct it inside the Claude entry points, not at import."
    )


@pytest.fixture
def _no_ai_setup(monkeypatch: pytest.MonkeyPatch) -> None:
    """No key, no provider, no .env — and any model-client construction fails loudly."""
    monkeypatch.setattr("bajutsu.cli.load_dotenv", lambda *a, **k: None)
    for var in (
        "ANTHROPIC_API_KEY",
        "BAJUTSU_AI_PROVIDER",
        "BAJUTSU_BEDROCK_MODEL",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(
        "anthropic.Anthropic",
        lambda *a, **k: pytest.fail("a Claude-free path constructed an Anthropic client"),
    )
    monkeypatch.setattr(
        "bajutsu.common.agents.factory.make_agent",
        lambda *a, **k: pytest.fail("a Claude-free path constructed an authoring agent"),
    )


@pytest.mark.usefixtures("_no_ai_setup")
@pytest.mark.parametrize("command", capabilities.claude_free())
def test_claude_free_command_help_needs_no_ai_setup(command: str) -> None:
    """Every Claude-free command is reachable with zero AI setup (registered + importable clean)."""
    result = runner.invoke(app, [command, "--help"])
    assert result.exit_code == 0
    assert "no AI credential" not in result.output


def _fake_config(tmp_path: Path) -> tuple[Path, Path]:
    scn = tmp_path / "s.yaml"
    scn.write_text("- name: demo\n  steps:\n    - tap: { id: home.title }\n", encoding="utf-8")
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


@pytest.mark.usefixtures("_no_ai_setup")
def test_run_alert_guard_needs_no_credential_at_all(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`run`'s alert guard (on by default) is deterministic throughout since BE-0402, so it neither
    fails closed on a missing credential nor prints a note about one — it never looks. The fixture
    fails if the SDK or an agent is built, which no longer depends on the environment.

    This is a Claude-free claim, not a device-free one: the CLI's device wiring (simulator-udid
    resolution + the device-pool lease) shells to `xcrun simctl`, absent on the Linux gate, so it is
    stubbed out — the deterministic execution itself is covered device-free by the runner suite. A
    sentinel `Exit` from the (stubbed) execution seam proves the run reached execution *after* doing
    all its setup Claude-free.
    """
    monkeypatch.setattr(
        "bajutsu.common.backend_cli.simctl.resolve_udid", lambda _udid, run=None: "FAKE-UDID"
    )
    monkeypatch.setattr(
        "bajutsu.run.dispatch.device_pool", lambda *a, **k: (object(), lambda: None)
    )

    def _reached_execution(*_a: object, **_k: object) -> object:
        raise typer.Exit(7)

    monkeypatch.setattr("bajutsu.run.dispatch.run_and_report", _reached_execution)

    cfg, scn = _fake_config(tmp_path)
    result = invoke(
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
    assert result.exit_code == 7  # reached execution, i.e. never bailed on a missing credential
    # And nothing was said about a credential. Named substrings rather than an empty stream, so an
    # unrelated notice `run` may print later does not break a test about the AI boundary.
    for said in ("no AI credential", "ANTHROPIC_API_KEY", "alert guard", "Bedrock"):
        assert said not in result.output
