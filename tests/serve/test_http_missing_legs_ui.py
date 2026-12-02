"""Structural tests for the missing-leg UI of a config-only bind (BE-0552 unit 4).

The server's gate and report are covered by `test_config_only_bind.py`; here we pin that the shipped
markup and modules wire the report into the Compose panel and the run controls.
"""

from __future__ import annotations

from pathlib import Path

from _shared import _get, _serve, project

from bajutsu import serve as srv


def _fetch(tmp_path: Path, *routes: str) -> list[str]:
    scn_dir, cfg, runs = project(tmp_path)
    server, port = _serve(
        srv.ServeState(scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path)
    )
    try:
        return [_get(port, route)[1].decode("utf-8") for route in routes]
    finally:
        server.shutdown()
        server.server_close()


def test_compose_panel_has_a_missing_note_beside_the_scenarios_and_binary_zones(
    tmp_path: Path,
) -> None:
    html, panels = _fetch(tmp_path, "/", "/serve.panels.mjs")
    for kind in ("scenarios", "binary"):
        assert f'data-testid="compose.{kind}.missing"' in html
        assert "'#cmp-'+kind+'-missing'" in panels
    assert "renderComposeMissing(d.missing)" in panels


def test_run_controls_read_the_blocked_kinds_from_targets(tmp_path: Path) -> None:
    (core,) = _fetch(tmp_path, "/serve.core.mjs")
    for control in ("'#go'", "'#rec-go'", "'#rec-run'", "'#crawl-go'"):
        assert control in core
    for kind in ("'run-set'", "'run'", "'record'", "'crawl'"):
        assert kind in core
    assert "t.blocked" in core and "data-open-compose" in core
    # A finished job re-enables its button, so setBusy must keep a blocked one off.
    assert "btn.disabled=on||!!btn.dataset.legBlocked" in core


def test_a_recorded_or_saved_scenario_re_reads_the_gate(tmp_path: Path) -> None:
    # Record and Save write into the tree, which can fill a leg the last /api/targets read reported
    # missing; a stale block would keep Run off and point at Compose & load for a filled leg.
    core, panels = _fetch(tmp_path, "/serve.core.mjs", "/serve.panels.mjs")
    assert "async function refreshLegGate()" in core and "refreshLegGate," in core
    # A failed read must keep the last known blocks rather than assign an empty list.
    assert "getJSON('/api/targets',null);if(Array.isArray(next))targets=next" in core
    assert "await refreshLegGate();await loadGenerated" in panels
    assert "loadScenarios();refreshLegGate()" in panels
