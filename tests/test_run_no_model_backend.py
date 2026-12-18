"""`run` reaches its verdict without loading or calling a model backend (prime directive 1).

The import-linter contract "Deterministic core is independent of the periphery" guards this
statically, and `tests/serve/test_import_guard.py` checks what importing the CLI loads. Neither sees
an import made by name at run time (`importlib.import_module`, `__import__`), nor one made from
`bajutsu.cli`, which the contract does not list as a source. So this test drives a real `run` to its
verdict with every model entry point armed to fail, and requires that none of them was touched.

Each case runs in a clean child interpreter: the suite's other tests import the SDK and the
adapters, and a module already in `sys.modules` never reaches an import hook.
"""

from __future__ import annotations

import contextlib
import importlib.abc
import json
import os
import subprocess
import sys
from collections.abc import Sequence
from importlib.machinery import ModuleSpec
from pathlib import Path
from types import ModuleType
from typing import Any, NoReturn

import pytest

from bajutsu.common.agents.ai_config import PROVIDER_ENV

# What only a model call needs: the vendor SDK, the provider adapters that wrap it or shell out to a
# model CLI, and the agents built on them. `bajutsu.common.ai.registry` and
# `bajutsu.common.agents.anthropic_client` are absent on purpose: `bajutsu.cli` imports them for the
# AI commands' flags, so `run` loads them, and their entry points are poisoned instead.
MODEL_MODULES = (
    "anthropic",
    "bajutsu.common.ai.anthropic",
    "bajutsu.common.ai.claude_code",
    "bajutsu.common.agents.claude",
    "bajutsu.common.agents.claude_backed",
    "bajutsu.common.agents.claude_enrich",
    "bajutsu.common.agents.claude_triage",
)

# Every name the registry resolves a provider to. Registering all of them also keeps the registry
# from importing the real adapters to fill the gaps.
PROVIDERS = ("api-key", "bedrock", "ant", "claude-code", "none")

PASSING = (
    "- name: passes\n  steps: []\n  expect:\n    - exists: { id: home.spinner, negate: true }\n"
)
FAILING = "- name: fails\n  steps: []\n  expect:\n    - exists: { id: home.spinner }\n"
CONFIG = "targets:\n  demo:\n    platform: ios\n    subject: { id: com.example.demo }\n"


def _is_model_module(name: str) -> bool:
    return any(name == m or name.startswith(f"{m}.") for m in MODEL_MODULES)


class _ImportTripwire(importlib.abc.MetaPathFinder):
    """Refuse and record every import of a model module, however it is spelled."""

    def __init__(self) -> None:
        self.attempts: list[str] = []

    def find_spec(
        self,
        fullname: str,
        path: Sequence[str] | None = None,
        target: ModuleType | None = None,
    ) -> ModuleSpec | None:
        if _is_model_module(fullname):
            # Recorded as well as refused: a caller may catch the ImportError and carry on.
            self.attempts.append(fullname)
            raise ImportError(f"run imported the model module {fullname}")
        return None


def _arm() -> tuple[_ImportTripwire, list[str]]:
    """Poison every model entry point, returning the import tripwire and the call record."""
    from bajutsu.common.agents import anthropic_client, factory
    from bajutsu.common.ai import registry

    tripwire = _ImportTripwire()
    sys.meta_path.insert(0, tripwire)
    calls: list[str] = []

    def poisoned(name: str) -> Any:
        def fail(*_args: object, **_kwargs: object) -> NoReturn:
            calls.append(name)
            raise AssertionError(f"run called the model entry point {name}")

        return fail

    for provider in PROVIDERS:
        registry.register(
            provider,
            registry.Adapter(
                factory=poisoned(f"{provider}.factory"),
                credential_gap=poisoned(f"{provider}.credential_gap"),
                announce=poisoned(f"{provider}.announce"),
            ),
        )
    # These build a client or an agent without going through the registry. `hasattr` first: a plain
    # assignment to a renamed name would create a dead attribute and guard nothing.
    for module, attr in (
        (anthropic_client, "make_client"),
        (factory, "make_agent"),
        (factory, "make_enrichment_agent"),
    ):
        short = module.__name__.rsplit(".", 1)[-1]
        assert hasattr(module, attr), f"{short}.{attr} is gone: this poison guards nothing"
        setattr(module, attr, poisoned(f"{short}.{attr}"))
    return tripwire, calls


def _child(argv: list[str]) -> dict[str, Any]:
    """Runs in the child interpreter: arm, drive `run` (or probe the arming), and report."""
    from typer.testing import CliRunner

    from bajutsu.common.platform_lifecycle import ReadinessResult
    from bajutsu.common.runner import launch
    from bajutsu.run.internal import build_app

    tripwire, calls = _arm()
    report: dict[str, Any] = {}
    if argv == ["--probe"]:
        # Proves the arming is live, so a quiet run means no attempt rather than a dead tripwire.
        from bajutsu.common.ai import registry

        for touch in (lambda: __import__("anthropic"), registry.create_backend):
            with contextlib.suppress(ImportError, AssertionError):
                touch()
    else:
        # The fake backend's empty screen never settles; skip the readiness ceiling (not under test).
        launch.await_ready = lambda *_a, **_k: ReadinessResult(True, "skipped", 0.0)
        result = CliRunner().invoke(build_app(), argv)
        report = {"exit_code": result.exit_code, "output": result.output}
    return {
        **report,
        "imports": tripwire.attempts,
        "calls": calls,
        "loaded": sorted(m for m in sys.modules if _is_model_module(m)),
    }


def _in_child(*argv: str) -> dict[str, Any]:
    # Without these the run answers to the caller's shell: the provider variable would pick the
    # probe's provider, and inside Actions the `::error` annotation prints ahead of the verdict line.
    # The same set `tests/test_run_wrapper.py` drops, for the same reasons.
    ambient = {PROVIDER_ENV, "GITHUB_ACTIONS", "BAJUTSU_EVIDENCE_STORE", "BAJUTSU_LOG_LEVEL"}
    env = {k: v for k, v in os.environ.items() if k not in ambient}
    proc = subprocess.run(
        [sys.executable, __file__, *argv],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
        env=env,
    )
    assert proc.returncode == 0, proc.stderr
    report: dict[str, Any] = json.loads(proc.stdout.splitlines()[-1])
    return report


@pytest.mark.parametrize(
    ("scenario", "exit_code", "verdict"),
    [(PASSING, 0, "PASS"), (FAILING, 1, "FAIL")],
    ids=["pass", "fail"],
)
def test_run_reaches_its_verdict_without_a_model_backend(
    tmp_path: Path, scenario: str, exit_code: int, verdict: str
) -> None:
    scn = tmp_path / "s.yaml"
    scn.write_text(scenario, encoding="utf-8")
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(CONFIG, encoding="utf-8")

    report = _in_child(
        *("--scenario", str(scn), "--target", "demo", "--backend", "fake"),
        *("--config", str(cfg), "--runs-dir", str(tmp_path / "runs")),
    )

    # The verdict follows the assertion alone: the same run, one `negate` apart, passes and fails.
    assert report["exit_code"] == exit_code, report["output"]
    assert report["output"].startswith(verdict), report["output"]
    assert report["imports"] == []
    assert report["calls"] == []
    assert report["loaded"] == []


def test_the_armed_entry_points_record_a_model_attempt() -> None:
    report = _in_child("--probe")

    assert report["imports"] == ["anthropic"]
    assert report["calls"] == ["api-key.factory"]
    assert report["loaded"] == []


if __name__ == "__main__":
    print(json.dumps(_child(sys.argv[1:])))
