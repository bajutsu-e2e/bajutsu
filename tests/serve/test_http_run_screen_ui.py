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
from test_layout import render_screen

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


def test_the_global_menu_ships_six_screens_and_settings_and_admin_at_its_end(
    tmp_path: Path,
) -> None:
    (index,) = _fetch_many(tmp_path, "/")
    menu = re.search(r'<nav class="topnav".*?</nav>', index, re.DOTALL)
    assert menu
    tabs = re.findall(r'class="toptab[^"]*" data-(?:view|screen)="([a-z]+)"', menu.group(0))
    assert tabs == ["evidence", "run", "authoring", "insights", "trash", "settings", "admin"]
    # The bar has two rows: the menu follows the first row, and Settings and Admin end the menu.
    assert index.index('class="topline"') < index.index('class="topnav"')
    for testid in ("nav.settings", "nav.admin"):
        assert index.count(f'data-testid="{testid}"') == 1
        assert f'data-testid="{testid}"' in menu.group(0)
    # What moved behind Settings no longer sits in the header.
    assert 'data-view="orgs"' not in index
    # No Back bar: a screen is left by choosing another tab.
    assert "nav.screenbar" not in index and "nav.back" not in index


def test_the_run_modes_are_sub_tabs_and_insights_is_a_list(tmp_path: Path) -> None:
    (index,) = _fetch_many(tmp_path, "/")
    run = re.search(r'<div class="subtabs" data-group="run".*?</div>', index, re.DOTALL)
    # Insights' list comes from the layout file, rendered in the browser (BE-XXXX).
    insights = re.search(r'<nav class="bj-md-list".*?</nav>', render_screen("insights"), re.DOTALL)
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


def _screen(index: str, name: str) -> str:
    """A list-and-detail screen as the browser builds it from the layout file (BE-XXXX).

    Blocks that have not moved onto the layout yet stay in the page as slots; their markup is in
    ``index``, so a test of one reads it there.
    """
    assert f'data-layout-screen="{name}"' in index, f"the {name} screen is missing from the index"
    return render_screen(name)


def test_settings_holds_its_entries(tmp_path: Path) -> None:
    (index,) = _fetch_many(tmp_path, "/")
    assert 'id="settingsmodal"' not in index  # a screen now, not a dialog
    settings = _screen(index, "settings")
    assert re.findall(r'data-section="([a-z-]+)"', settings) == [
        "config",
        "ai",
        "secrets",
        "debug",
    ]
    # The config sources sit inline on the Config panel: no button opens a dialog for them.
    for testid in ("nav.view-config", "config.git-spec", "upload.drop"):
        assert f'data-testid="{testid}"' in index  # a slot still: the block lives in the page
    assert "nav.open-config" not in index


def test_admin_holds_server_and_design(tmp_path: Path) -> None:
    (index,) = _fetch_many(tmp_path, "/")
    admin = _screen(index, "admin")
    assert re.findall(r'data-section="([a-z-]+)"', admin) == ["server", "design", "orgs"]
    for testid in ("admin.serverinfo-rows", "admin.panel-design"):
        assert f'data-testid="{testid}"' in admin + index
    # The theme system is gone: no picker, no editor, no drop-in theme manifest.
    for gone in ("nav.theme-picker", "nav.open-theme", "theme.modal", "__bajutsuThemes"):
        assert gone not in index


def test_the_frame_is_a_top_bar_and_a_sidebar(tmp_path: Path) -> None:
    (index,) = _fetch_many(tmp_path, "/")
    topbar = re.search(r'<header class="topbar">.*?</header>', index, re.DOTALL)
    sidebar = re.search(r'<nav class="sidebar".*?</nav>', index, re.DOTALL)
    assert topbar and sidebar
    for testid in (
        "nav.tabs",
        "nav.evidence",
        "nav.run",
        "nav.authoring",
        "nav.insights",
        "nav.trash",
        "nav.config-name",
        "nav.settings",
        "nav.admin",
        "nav.appearance",
        "nav.appearance-system",
        "nav.appearance-light",
        "nav.appearance-dark",
    ):
        assert f'data-testid="{testid}"' in topbar.group(0), testid
    # The sidebar is contextual: Evidence's two lists, then Run's three modes.
    assert re.findall(r'data-testid="((?:nav|evidence)\.[a-z-]+)"', sidebar.group(0)) == [
        "nav.sidebar",
        "nav.evidence-kinds",
        "evidence.kind-runs",
        "evidence.kind-crawls",
        "nav.run-modes",
        "nav.replay",
        "nav.record",
        "nav.crawl",
    ]
    # The pre-paint script resolves the appearance before the first paint.
    head = index[: index.index("<body>")]
    assert "bajutsu-appearance" in head and "prefers-color-scheme: light" in head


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
