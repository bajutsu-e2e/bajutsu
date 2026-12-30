"""Enrichment serve operations (BE-0014, split out in BE-0127)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from bajutsu.common.config import Config, load_config_file, resolve, unknown_target
from bajutsu.common.scenario import Scenario, load_scenario_file
from bajutsu.common.scenario.fixture_refs import holds_fixture_ref
from bajutsu.serve.jobs import ai_input_redactor
from bajutsu.serve.operations._common import (
    _default_driver_factory,
    _resolve_org_or_forbid,
    _session_device,
    _session_effective,
)
from bajutsu.serve.state import ServeState

if TYPE_CHECKING:
    from bajutsu.common.agents.protocols import EnrichmentAgent


def _enrichment_agent(
    state: ServeState, org: str, config: Config, target: str, agent_factory: Any | None
) -> EnrichmentAgent | tuple[Any, int]:
    """The injected agent, else one built from the target's AI settings — or the 400 refusing it."""
    if agent_factory is not None:
        agent: EnrichmentAgent = agent_factory()
        return agent
    from bajutsu.common.agents import availability as ai_availability
    from bajutsu.common.agents.factory import make_enrichment_agent
    from bajutsu.common.ai import credential_gap

    eff = resolve(config, target)
    gap = credential_gap(eff.ai)
    if gap:
        # The phrased message, not the raw token: `ai.provider: none` (BE-0394) is a deliberate
        # setting, so "requires a credential" would send the reader to Settings to save a key
        # that can never lift it. The same mapping `claudeHint` renders.
        return (
            {"error": f"enrichment cannot run: {ai_availability.message(gap, eff.ai)}"},
            400,
        )
    return make_enrichment_agent(ai=eff.ai, redactor=ai_input_redactor(state, org, eff))


def _scenario_to_enrich(
    scenario_text: str, body: dict[str, Any]
) -> Scenario | tuple[dict[str, Any], int]:
    """The scenario the request names (else the file's first), or the error response."""
    try:
        scenarios = load_scenario_file(scenario_text).scenarios
    except ValueError as e:
        return {"error": str(e)}, 400
    if not scenarios:
        return {"error": "no scenarios in file"}, 400
    name = str(body["name"]) if body.get("name") else None
    matched = next((s for s in scenarios if s.name == name), None) if name else scenarios[0]
    if matched is None:
        return {"error": f"scenario '{name}' not found in file"}, 404
    return matched


def start_enrich(
    state: ServeState,
    body: dict[str, Any],
    *,
    actor: str | None = None,
    session: str | None = None,
    driver_factory: Any | None = None,
    agent_factory: Any | None = None,
) -> tuple[Any, int]:
    """Replay a scenario's steps and propose assertions via an enrichment agent."""
    cfg = state.binding_for(session, state.org_of(actor)).config
    if cfg is None:
        return {"error": "open a config first"}, 400
    if not body.get("target"):
        return {"error": "target is required"}, 400
    if not body.get("scenario"):
        return {"error": "scenario is required"}, 400

    target = str(body["target"])
    org, forbidden = _resolve_org_or_forbid(state, target, actor, session)
    if forbidden:
        return forbidden

    config = load_config_file(cfg)
    target_cfg = config.targets.get(target)
    if target_cfg is None:
        return {"error": unknown_target(config, target, list_targets=False)}, 400

    scope = state.for_org(org).scenarios.scope(target, session=session, org=org)
    scenario_text = scope.read(str(body["scenario"])) if scope else None
    if scenario_text is None:
        return {"error": "scenario not found"}, 404

    matched = _scenario_to_enrich(scenario_text, body)
    if isinstance(matched, tuple):
        return matched
    # The replay runs the scenario's `steps` unresolved, and its loop stops at a step error yet still
    # answers `ok`, so a replayed step that sends a fixture is refused here, before a device is
    # taken (BE-0535). `setup` and `cleanup` are never replayed, so they do not count.
    if (holder := holds_fixture_ref([matched], steps_only=True)) is not None:
        return {"error": f"enrichment cannot replay a fixture upload: {holder}"}, 400

    agent = _enrichment_agent(state, org, config, target, agent_factory)
    if isinstance(agent, tuple):
        return agent

    backends_list, udid, err = _session_device(body, target_cfg.platform)
    if err:
        return err

    factory = driver_factory or _default_driver_factory
    effective = _session_effective(state, config, target, session, state.org_of(actor))
    driver, teardown = factory(effective, backends_list, udid)

    from bajutsu.common.agents.enrich import enrich

    try:
        proposal = enrich(driver, matched, agent, with_screenshot=False)
    finally:
        # Tears down whatever backs the driver — for XCUITest the `xcodebuild` runner subprocess,
        # which a plain `close()` would leave running (BE-0290).
        teardown()

    return {
        "ok": True,
        "expect": [a.model_dump(exclude_none=True, by_alias=True) for a in proposal.expect],
        "settle": (
            proposal.settle.model_dump(exclude_none=True, by_alias=True)
            if proposal.settle
            else None
        ),
        "note": proposal.note,
    }, 200
