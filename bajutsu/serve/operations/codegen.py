"""Codegen serve operation (BE-0137).

Surfaces `bajutsu codegen` in the serve Web UI: turn a scenario into a native test (XCUITest,
Playwright, or UI Automator) for copy / download. A structural mapping from the scenario model to
target syntax — deterministic, no device, no AI, and it never touches a verdict."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from bajutsu.codegen import EMIT_TARGETS, CodegenError, generate_test
from bajutsu.common.config import load_config_file, resolve, unknown_target
from bajutsu.common.scenario import _scenarios_declaring_targets, load_scenarios
from bajutsu.serve.operations._common import _resolve_org_or_forbid
from bajutsu.serve.state import ServeState


def generate_codegen(
    state: ServeState, body: dict[str, Any], *, actor: str | None = None, session: str | None = None
) -> tuple[Any, int]:
    """Generate a native test from a scenario and return its source and derived filename.

    Args:
        body: ``{target, scenario, emit}`` — the config target, the scenario name inside that
            target's scenarios dir, and the emit format (``xcuitest`` / ``playwright`` /
            ``uiautomator``).

    Returns:
        ``({"code", "filename"}, 200)`` on success, or ``({"error"}, status)`` — the emit
        options offered track the target's backend, so an iOS target rejects ``playwright``
        rather than emitting a broken test (honest about limits, mirroring ``--emit``).
    """
    cfg = state.binding_for(session, state.org_of(actor)).config
    if cfg is None:
        return {"error": "open a config first"}, 400
    if not body.get("target"):
        return {"error": "target is required"}, 400
    if not body.get("scenario"):
        return {"error": "scenario is required"}, 400
    emit = str(body.get("emit") or "xcuitest")
    if emit not in EMIT_TARGETS:
        return {"error": f"unsupported emit: {emit} (one of {', '.join(EMIT_TARGETS)})"}, 400

    target = str(body["target"])
    org, forbidden = _resolve_org_or_forbid(state, target, actor, session)
    if forbidden:
        return forbidden

    config = load_config_file(cfg)
    if config.targets.get(target) is None:
        return {"error": unknown_target(config, target, list_targets=False)}, 400

    # Confine the scenario to the target's own scenarios dir: a serve client resolves through the
    # org-scoped store, never a raw host path (BE-0051 / BE-0015).
    scope = state.for_org(org).scenarios.scope(target, session=session, org=org)
    scenario_text = scope.read(str(body["scenario"])) if scope else None
    if scenario_text is None:
        return {"error": "scenario not found"}, 404

    # A stored scenario may not currently parse (Save does not run full validation), so surface a
    # clean 400 instead of letting the parse error crash the request, as lint does.
    try:
        scenarios = load_scenarios(scenario_text)
    except Exception as exc:  # noqa: BLE001  # any parse failure of a stored scenario answers a clean 400
        return {"error": f"could not parse scenario: {exc}"}, 400
    if not scenarios:
        return {"error": "no scenarios in file"}, 400
    # Every generator emits against this one `target`: a multi-target scenario's step would
    # silently lose which target it names, emitting a plausible-looking test that acts on the
    # wrong app with no error or marker (BE-0428) — the same reason `bajutsu codegen` refuses it.
    affected = _scenarios_declaring_targets(scenarios)
    if affected:
        return {
            "error": "codegen cannot emit a multi-target scenario (targets:) yet (BE-0428); "
            f"affected scenario(s): {', '.join(affected)}"
        }, 400

    eff = resolve(config, target)
    stem = Path(str(body["scenario"])).stem
    try:
        code, filename = generate_test(
            emit,
            scenarios,
            stem,
            eff,
            config_dir=cfg.parent,
            base=scope.directory() if scope else None,
        )
    except CodegenError as exc:
        return {"error": str(exc)}, 400

    return {"code": code, "filename": filename}, 200
