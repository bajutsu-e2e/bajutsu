"""Structural tests for the merged Run, Insights, and Settings screens (BE-0555).

The behavior behind each control is covered where it lives: the override gate in
test_artifact_overrides.py, the role tiers in test_rbac.py, and the stored-binary list in
test_http_upload_artifacts.py. Here we pin that the shell ships five tabs and one Settings entry,
that each screen reaches the views it groups, and that the Run form's controls and wiring exist.
"""

from __future__ import annotations

import re
from pathlib import Path

from _shared import _get, _serve, project

from bajutsu import serve as srv


def _fetch_many(tmp_path: Path, *routes: str) -> list[str]:
    scn_dir, cfg, runs = project(tmp_path)
    server, port = _serve(
        srv.ServeState(scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path)
    )
    try:
        return [_get(port, route)[1].decode("utf-8") for route in routes]
    finally:
        server.shutdown()
        server.server_close()


def test_the_header_ships_five_tabs_and_one_settings_entry(tmp_path: Path) -> None:
    (index,) = _fetch_many(tmp_path, "/")
    tabs = re.findall(r'class="toptab[^"]*" data-view="([a-z]+)"', index)
    assert tabs == ["evidence", "run", "author", "insights", "trash"]
    assert index.count('data-testid="nav.settings"') == 1
    # What moved behind Settings no longer sits in the header.
    assert 'data-view="orgs"' not in index


def test_the_run_modes_and_insights_sections_are_sub_tabs(tmp_path: Path) -> None:
    (index,) = _fetch_many(tmp_path, "/")
    run = re.search(r'<div class="subtabs" data-group="run".*?</div>', index, re.DOTALL)
    insights = re.search(r'<div class="subtabs" data-group="insights".*?</div>', index, re.DOTALL)
    assert run and insights
    assert re.findall(r'data-view="([a-z]+)"', run.group(0)) == ["replay", "record", "crawl"]
    assert re.findall(r'data-view="([a-z]+)"', insights.group(0)) == [
        "stats",
        "flaky",
        "coverage",
        "metrics",
        "usage",
    ]
    # Comparison appears only once a config declares two targets.
    assert 'data-testid="nav.metrics" hidden' in insights.group(0)


def test_settings_holds_the_six_entries(tmp_path: Path) -> None:
    (index,) = _fetch_many(tmp_path, "/")
    tabs = re.findall(r'data-settab="([a-z]+)"', index.split('id="settingsmodal"')[1])
    assert tabs[:6] == ["config", "ai", "secrets", "server", "orgs", "theme"]
    for testid in (
        "nav.open-config",
        "nav.view-config",
        "nav.theme-picker",
        "nav.open-theme",
        "orgs.host",
    ):
        assert f'data-testid="{testid}"' in index.split('id="settingsmodal"')[1]


def test_the_run_form_takes_a_scenario_and_an_optional_binary(tmp_path: Path) -> None:
    index, panels = _fetch_many(tmp_path, "/", "/serve.panels.mjs")
    for testid in (
        "replay.scenario-drop",
        "replay.binary-drop",
        "replay.binary-stored",
        "replay.open-evidence",
    ):
        assert f'data-testid="{testid}"' in index
    # The binary is hidden for a web target, where none applies.
    assert 'class="nativeonly" id="run-binary"' in index
    # A chosen binary rides the job-scoped override, and the picker reads the editor-tier list.
    assert "binaryArtifact" in panels and "'/api/artifacts/binaries'" in panels
    assert "runBinaryOverride()" in panels
    # The choice is forgotten once a run starts.
    assert "clearRunBinary()" in panels
