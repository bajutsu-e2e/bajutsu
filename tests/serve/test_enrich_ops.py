"""Tests for the enrichment operations layer (BE-0014 Slice 2).

Operations-level tests with FakeDriver + FakeEnrichmentAgent — no HTTP, no Simulator, no LLM.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from _fakes.ai import FakeBackend, FakeBlock
from _shared import project

from bajutsu.common.agents.protocols import EnrichmentProposal, StepContext
from bajutsu.common.ai.base import TextPart
from bajutsu.common.config import Effective, IosConfig
from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.scenario import Assertion, Scenario
from bajutsu.serve import operations as ops
from bajutsu.serve.state import ServeState


class FakeEnrichmentAgent:
    """Returns a canned proposal; records what it saw."""

    def __init__(self, proposal: EnrichmentProposal) -> None:
        self._proposal = proposal
        self.called = False

    def propose_assertions(
        self,
        scenario: Scenario,
        step_contexts: list[StepContext],
    ) -> EnrichmentProposal:
        self.called = True
        return self._proposal


def _screen() -> list[base.Element]:
    return [
        {
            "identifier": "home.title",
            "label": "Title",
            "traits": ["staticText"],
            "value": None,
            "frame": (0.0, 0.0, 320.0, 44.0),
            "nativeZ": None,
        },
    ]


def _state_with_config(tmp_path: Path) -> ServeState:
    scn_dir, cfg, runs = project(tmp_path)
    return ServeState(runs_dir=runs, config=cfg, scenarios_dir=scn_dir, cwd=tmp_path)


def _factories(driver: FakeDriver, agent: FakeEnrichmentAgent) -> dict[str, Any]:
    return {
        "driver_factory": lambda _e, _b, _u: (driver, lambda: None),
        "agent_factory": lambda: agent,
    }


def _ios_state(tmp_path: Path) -> ServeState:
    """A ServeState whose `ios` target declares `backend: [ios]` (BE-0267)."""
    scn_dir = tmp_path / "scenarios"
    scn_dir.mkdir()
    (scn_dir / "smoke.yaml").write_text(
        "- name: alpha\n  steps:\n    - tap: { id: home.title }\n", encoding="utf-8"
    )
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        (
            "targets:\n"
            "  ios:\n"
            "    platform: ios\n"
            f"    subject: {{id: com.example.ios}}\n"
            f"    paths: {{scenarios: {scn_dir}}}\n"
            "  xcuitest_only:\n"
            "    platform: ios\n"
            f"    subject: {{id: com.example.x}}\n"
            f"    paths: {{scenarios: {scn_dir}}}\n"
        ),
        encoding="utf-8",
    )
    runs = tmp_path / "runs"
    runs.mkdir()
    return ServeState(runs_dir=runs, config=cfg, scenarios_dir=scn_dir, cwd=tmp_path)


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------


def test_start_enrich_returns_proposed_assertions(tmp_path: Path) -> None:
    state = _state_with_config(tmp_path)
    driver = FakeDriver(_screen())
    proposed = [Assertion.model_validate({"exists": {"id": "home.title"}})]
    agent = FakeEnrichmentAgent(EnrichmentProposal(expect=proposed, note="title visible"))

    payload, status = ops.start_enrich(
        state,
        {"target": "demo", "scenario": "smoke.yaml", "name": "alpha"},
        **_factories(driver, agent),
    )

    assert status == 200
    assert payload["ok"] is True
    assert len(payload["expect"]) == 1
    assert payload["expect"][0]["exists"]["sel"]["id"] == "home.title"
    assert payload["note"] == "title visible"
    assert agent.called


def test_start_enrich_rebases_app_path_against_state_cwd(tmp_path: Path) -> None:
    # Mirrors test_capture_ops.py's regression test: `resolve()` alone copies a relative `appPath`
    # verbatim from the raw YAML, so start_enrich must rebase it against `state.binding.cwd` before handing
    # the Effective to the driver factory (BE-0063/BE-0073/BE-0242).
    bundle = tmp_path / "bundle"
    scn_dir = bundle / "scenarios"
    scn_dir.mkdir(parents=True)
    (scn_dir / "smoke.yaml").write_text(
        "- name: alpha\n  steps:\n    - tap: { id: home.title }\n", encoding="utf-8"
    )
    app_dir = bundle / "app" / "MyApp.app"
    app_dir.mkdir(parents=True)
    cfg = bundle / "bajutsu.config.yaml"
    cfg.write_text(
        (
            "targets:\n"
            "  demo:\n"
            "    platform: ios\n"
            f"    subject: {{id: com.example.demo, path: app/MyApp.app}}\n"
            f"    paths: {{scenarios: {scn_dir}}}\n"
        ),
        encoding="utf-8",
    )
    runs = tmp_path / "runs"
    runs.mkdir()
    state = ServeState(runs_dir=runs, config=cfg, cwd=bundle)

    seen: list[Effective] = []

    def factory(eff: Effective, _b: list[str], _u: str) -> tuple[FakeDriver, object]:
        seen.append(eff)
        return FakeDriver(_screen()), (lambda: None)

    agent = FakeEnrichmentAgent(EnrichmentProposal())
    _payload, status = ops.start_enrich(
        state,
        {"target": "demo", "scenario": "smoke.yaml"},
        driver_factory=factory,
        agent_factory=lambda: agent,
    )
    assert status == 200
    ios = seen[0].platform_config
    assert isinstance(ios, IosConfig)
    assert ios.app_path == str(app_dir)


# ---------------------------------------------------------------------------
# Redaction of the model request
# ---------------------------------------------------------------------------


class _StoredSecrets:
    """A secret store that keeps its values out of the environment, as a database store does."""

    def values_for_job(self) -> dict[str, str]:
        return {"STORED_PW": "stored-hunter2"}


def _element(identifier: str, label: str, value: str | None) -> base.Element:
    return {
        "identifier": identifier,
        "label": label,
        "traits": ["staticText"],
        "value": value,
        "frame": (0.0, 0.0, 320.0, 44.0),
        "nativeZ": None,
    }


def test_start_enrich_masks_configured_values_in_the_model_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The real enrichment agent, with only the transport faked: every `redact` setting and declared
    # secret has to be gone from what the model receives, on screen and in the scenario text alike.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("ENV_PW", "env-hunter2")
    monkeypatch.delenv("STORED_PW", raising=False)
    backend = FakeBackend(FakeBlock("propose_assertions", {"assertions": [], "reason": "ok"}))
    monkeypatch.setattr("bajutsu.common.agents.claude_backed.create_backend", lambda **_kw: backend)
    scn_dir = tmp_path / "scenarios"
    scn_dir.mkdir()
    (scn_dir / "smoke.yaml").write_text(
        "- name: alpha\n"
        "  from: log in with env-hunter2\n"
        "  steps:\n"
        "    - type: { text: stored-hunter2, into: { id: home.field } }\n",
        encoding="utf-8",
    )
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        "targets:\n"
        "  demo:\n"
        "    platform: ios\n"
        "    subject: {id: com.example.demo}\n"
        f"    paths: {{scenarios: {scn_dir}}}\n"
        "    evidence:\n"
        "      secrets: [ENV_PW, STORED_PW]\n"
        "      redact: {labels: [Card Number], fields: [session]}\n",
        encoding="utf-8",
    )
    runs = tmp_path / "runs"
    runs.mkdir()
    state = ServeState(runs_dir=runs, config=cfg, scenarios_dir=scn_dir, cwd=tmp_path)
    state.secrets = _StoredSecrets()  # type: ignore[assignment]
    screen = [
        _element("home.field", "Field", "env-hunter2 / stored-hunter2"),
        _element("home.card", "Card Number", "4111-card"),
        _element("home.url", "Link", "https://example.com/?session=abc123"),
    ]

    _payload, status = ops.start_enrich(
        state,
        {"target": "demo", "scenario": "smoke.yaml"},
        driver_factory=lambda _e, _b, _u: (FakeDriver(screen), lambda: None),
    )

    assert status == 200
    [request] = backend.requests
    sent = "\n".join(
        part.text for m in request.messages for part in m.content if isinstance(part, TextPart)
    )
    assert "home.card" in sent  # the screen did reach the model, so the absences below mean masking
    for secret in ("env-hunter2", "stored-hunter2", "4111-card", "abc123"):
        assert secret not in sent


def test_start_enrich_restores_a_pattern_match_in_the_proposal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `redact.patterns` (BE-0539): the model sees a numbered placeholder, so what it proposes against
    # that placeholder has to name the real value again before the author reads it.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    backend = FakeBackend(
        FakeBlock(
            "propose_assertions",
            {
                "assertions": [
                    {"id": "home.acct", "check": "valueEquals", "text": "[masked:acct#1]"}
                ],
                "reason": "the account number is shown",
            },
        )
    )
    monkeypatch.setattr("bajutsu.common.agents.claude_backed.create_backend", lambda **_kw: backend)
    scn_dir = tmp_path / "scenarios"
    scn_dir.mkdir()
    (scn_dir / "smoke.yaml").write_text(
        "- name: alpha\n  steps:\n    - tap: { id: home.acct }\n", encoding="utf-8"
    )
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        "targets:\n"
        "  demo:\n"
        "    platform: ios\n"
        "    subject: {id: com.example.demo}\n"
        f"    paths: {{scenarios: {scn_dir}}}\n"
        "    evidence:\n"
        "      redact:\n"
        "        patterns: [{name: acct, regex: 'AC-[0-9]+'}]\n",
        encoding="utf-8",
    )
    runs = tmp_path / "runs"
    runs.mkdir()
    state = ServeState(runs_dir=runs, config=cfg, scenarios_dir=scn_dir, cwd=tmp_path)
    screen = [_element("home.acct", "Account", "AC-12345")]

    payload, status = ops.start_enrich(
        state,
        {"target": "demo", "scenario": "smoke.yaml"},
        driver_factory=lambda _e, _b, _u: (FakeDriver(screen), lambda: None),
    )

    assert status == 200
    [request] = backend.requests
    sent = "\n".join(
        part.text for m in request.messages for part in m.content if isinstance(part, TextPart)
    )
    assert "[masked:acct#1]" in sent and "AC-12345" not in sent
    assert payload["expect"][0]["value"]["equals"] == "AC-12345"


# ---------------------------------------------------------------------------
# Actuator selection (BE-0267) — mirrors tests/serve/test_capture_ops.py
# ---------------------------------------------------------------------------


def _recording_factory(seen: list[str]) -> object:
    """A recording factory resolving the backends list the way the default factory does."""
    from bajutsu.common import backends

    def factory(_eff: object, backends_list: list[str], _udid: str) -> tuple[FakeDriver, object]:
        seen.append(backends.select_actuator_cost_first(backends_list, available=lambda a: True))
        return FakeDriver(_screen()), (lambda: None)

    return factory


def test_start_enrich_ios_target_resolves_to_xcuitest(tmp_path: Path) -> None:
    # A `[ios]` target selects XCUITest — the sole iOS actuator (BE-0290).
    # enrich resolves the backends list it hands the factory the same way capture does.
    seen: list[str] = []
    state = _ios_state(tmp_path)
    agent = FakeEnrichmentAgent(EnrichmentProposal())
    _payload, status = ops.start_enrich(
        state,
        {"target": "ios", "scenario": "smoke.yaml"},
        driver_factory=_recording_factory(seen),
        agent_factory=lambda: agent,
    )
    assert status == 200
    assert seen == ["xcuitest"]


def test_start_enrich_single_actuator_target_unchanged(tmp_path: Path) -> None:
    # A target names one platform (BE-0452), so the factory receives that platform as its backend.
    seen: list[list[str]] = []

    def factory(_eff: object, backends_list: list[str], _udid: str) -> tuple[FakeDriver, object]:
        seen.append(backends_list)
        return FakeDriver(_screen()), (lambda: None)

    state = _ios_state(tmp_path)
    agent = FakeEnrichmentAgent(EnrichmentProposal())
    _payload, status = ops.start_enrich(
        state,
        {"target": "xcuitest_only", "scenario": "smoke.yaml"},
        driver_factory=factory,
        agent_factory=lambda: agent,
    )
    assert status == 200
    assert seen == [["ios"]]


def test_start_enrich_explicit_body_backend_wins(tmp_path: Path) -> None:
    # An explicit `backend` in the request body is passed through as a single-element list,
    # overriding the target's own `[ios]` config — the `[backend] if backend else ...` TRUE
    # branch (BE-0267) that target-driven tests never reach.
    seen: list[list[str]] = []

    def factory(_eff: object, backends_list: list[str], _udid: str) -> tuple[FakeDriver, object]:
        seen.append(backends_list)
        return FakeDriver(_screen()), (lambda: None)

    state = _ios_state(tmp_path)
    agent = FakeEnrichmentAgent(EnrichmentProposal())
    _payload, status = ops.start_enrich(
        state,
        {"target": "ios", "scenario": "smoke.yaml", "backend": "xcuitest"},
        driver_factory=factory,
        agent_factory=lambda: agent,
    )
    assert status == 200
    assert seen == [["xcuitest"]]


def test_start_enrich_explicit_alias_backend_resolves(tmp_path: Path) -> None:
    # An explicit alias like `backend: "ios"` still goes through the selector, not a raw passthrough:
    # the override branch hands the factory `["ios"]`, which resolves to XCUITest (BE-0267, BE-0290).
    seen: list[str] = []
    state = _ios_state(tmp_path)
    agent = FakeEnrichmentAgent(EnrichmentProposal())
    _payload, status = ops.start_enrich(
        state,
        {"target": "xcuitest_only", "scenario": "smoke.yaml", "backend": "ios"},
        driver_factory=_recording_factory(seen),
        agent_factory=lambda: agent,
    )
    assert status == 200
    assert seen == ["xcuitest"]


# ---------------------------------------------------------------------------
# Validation errors
# ---------------------------------------------------------------------------


def test_start_enrich_refuses_under_provider_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # BE-0394: enrichment sends the element tree to a model, so the kill switch has to stop it before
    # the job is dispatched. No `agent_factory` here — the real credential seam is what is under test,
    # and the key is present, so only the config setting can produce the refusal.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    scn_dir = tmp_path / "scenarios"
    scn_dir.mkdir()
    (scn_dir / "smoke.yaml").write_text(
        "- name: alpha\n  steps:\n    - tap: { id: home.title }\n", encoding="utf-8"
    )
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        (
            "defaults:\n"
            f"  ai: {{provider: none}}\n"
            "targets:\n"
            "  demo:\n"
            "    platform: ios\n"
            f"    subject: {{id: com.example.demo}}\n"
            f"    paths: {{scenarios: {scn_dir}}}\n"
        ),
        encoding="utf-8",
    )
    runs = tmp_path / "runs"
    runs.mkdir()
    state = ServeState(runs_dir=runs, config=cfg, scenarios_dir=scn_dir, cwd=tmp_path)

    payload, status = ops.start_enrich(
        state,
        {"target": "demo", "scenario": "smoke.yaml", "name": "alpha"},
        driver_factory=lambda _e, _b, _u: pytest.fail(
            "a driver was built despite ai.provider: none"
        ),
    )
    assert status == 400 and "ai.provider: none" in payload["error"]


def test_start_enrich_requires_config(tmp_path: Path) -> None:
    state = ServeState(runs_dir=tmp_path / "runs", config=None)
    payload, status = ops.start_enrich(state, {"target": "demo", "scenario": "smoke.yaml"})
    assert status == 400
    assert "config" in payload["error"]


def test_start_enrich_requires_target(tmp_path: Path) -> None:
    state = _state_with_config(tmp_path)
    payload, status = ops.start_enrich(state, {"scenario": "smoke.yaml"})
    assert status == 400
    assert "target" in payload["error"]


def test_start_enrich_requires_scenario(tmp_path: Path) -> None:
    state = _state_with_config(tmp_path)
    payload, status = ops.start_enrich(state, {"target": "demo"})
    assert status == 400
    assert "scenario" in payload["error"]


def test_start_enrich_unknown_target(tmp_path: Path) -> None:
    state = _state_with_config(tmp_path)
    driver = FakeDriver(_screen())
    agent = FakeEnrichmentAgent(EnrichmentProposal())

    payload, status = ops.start_enrich(
        state,
        {"target": "nonexistent", "scenario": "smoke.yaml"},
        **_factories(driver, agent),
    )
    assert status == 400
    assert "unknown target" in payload["error"]


def test_start_enrich_scenario_not_found(tmp_path: Path) -> None:
    state = _state_with_config(tmp_path)
    driver = FakeDriver(_screen())
    agent = FakeEnrichmentAgent(EnrichmentProposal())

    payload, status = ops.start_enrich(
        state,
        {"target": "demo", "scenario": "nonexistent.yaml"},
        **_factories(driver, agent),
    )
    assert status == 404
    assert "not found" in payload["error"]


def test_start_enrich_refuses_a_fixture_upload_before_taking_a_device(tmp_path: Path) -> None:
    # The replay runs steps the loader never resolved and still answers `ok` past a failed step, so
    # an upload is refused up front, naming the step (BE-0535).
    state = _state_with_config(tmp_path)
    (tmp_path / "scenarios" / "upload.yaml").write_text(
        "- name: up\n  steps:\n"
        "    - http: { method: POST, url: 'https://api.example.test/x', bodyFile: a.bin }\n",
        encoding="utf-8",
    )
    taken: list[bool] = []
    agent = FakeEnrichmentAgent(EnrichmentProposal(expect=[], note=""))

    def factory(_e: object, _b: object, _u: object) -> tuple[FakeDriver, Any]:
        taken.append(True)
        return FakeDriver(_screen()), lambda: None

    payload, status = ops.start_enrich(
        state,
        {"target": "demo", "scenario": "upload.yaml"},
        driver_factory=factory,
        agent_factory=lambda: agent,
    )
    assert status == 400
    assert "fixture upload" in payload["error"] and "'a.bin'" in payload["error"]
    assert not taken and not agent.called


def test_start_enrich_ignores_an_upload_the_replay_never_runs(tmp_path: Path) -> None:
    # `enrich` replays `steps` alone, so a fixture sent from `setup` does not make it unavailable.
    state = _state_with_config(tmp_path)
    (tmp_path / "scenarios" / "seeded.yaml").write_text(
        "- name: seeded\n  setup:\n"
        "    - http: { method: POST, url: 'https://api.example.test/x', bodyFile: a.bin }\n"
        "  steps:\n    - tap: { id: home.title }\n",
        encoding="utf-8",
    )
    agent = FakeEnrichmentAgent(EnrichmentProposal(expect=[], note="ok"))
    payload, status = ops.start_enrich(
        state,
        {"target": "demo", "scenario": "seeded.yaml"},
        **_factories(FakeDriver(_screen()), agent),
    )
    assert status == 200 and agent.called, payload


def test_start_enrich_reports_an_unloadable_scenario_as_a_bad_request(tmp_path: Path) -> None:
    state = _state_with_config(tmp_path)
    (tmp_path / "scenarios" / "empty.yaml").write_text("- name: s\n  steps: []\n", encoding="utf-8")
    payload, status = ops.start_enrich(state, {"target": "demo", "scenario": "empty.yaml"})
    assert status == 400
    assert "no steps and no expect" in payload["error"]
