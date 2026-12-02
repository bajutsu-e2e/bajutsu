"""Structural tests for the Evidence tab (BE-0545).

Modelled on the Orgs page's UI tests: the markup ships from the index and the JS ships as ES modules,
so these pin the surface and the invariants the browser dogfood cannot reach. The report renders into
a shadow root the element query does not pierce, so the removal of the approve button is pinned here.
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


def _view(index: str) -> str:
    found = re.search(r'<main id="view-evidence".*?</main>', index, re.DOTALL)
    assert found, "the Evidence view is missing from the index"
    return found.group(0)


def test_tab_sits_next_to_replay(tmp_path: Path) -> None:
    (index,) = _fetch_many(tmp_path, "/")
    tabs = re.findall(r'data-testid="(nav\.[a-z]+)">', index)
    assert tabs.index("nav.evidence") == tabs.index("nav.replay") + 1


def test_view_has_a_list_a_report_and_bulk_delete(tmp_path: Path) -> None:
    (index,) = _fetch_many(tmp_path, "/")
    view = _view(index)
    for testid in ("evidence.history", "evidence.report", "evidence.bulk-delete"):
        assert f'data-testid="{testid}"' in view


def test_view_carries_no_run_control(tmp_path: Path) -> None:
    (index,) = _fetch_many(tmp_path, "/")
    view = _view(index)
    assert 'class="run"' not in view
    assert "<select" not in view  # no target or scenario picker


def test_module_is_served_and_lists_runs_read_only(tmp_path: Path) -> None:
    (module,) = _fetch_many(tmp_path, "/serve.evidence.mjs")
    assert "'/api/runs'+labelParam('?')" in module
    assert "readOnly:true" in module
    assert "evidence.history-error" in module  # a failed read is told apart from no runs
    assert "evidence.history-empty" in module


def test_read_only_report_drops_triage_and_approve(tmp_path: Path) -> None:
    (panels,) = _fetch_many(tmp_path, "/serve.panels.mjs")
    assert "ok===false&&!readOnly" in panels
    assert "if(readOnly)sh.querySelectorAll('.vapprove').forEach(b=>b.remove());" in panels


def test_deep_link_opens_the_tab_without_the_config_dialog(tmp_path: Path) -> None:
    author, core = _fetch_many(tmp_path, "/serve.author.mjs", "/serve.core.mjs")
    assert "get('tab')==='evidence'" in author
    assert "loadConfig({skipOpenFs:_startsOnEvidence})" in author
    assert "else if(!skipOpenFs){openFs()}" in core


def test_following_and_making_share_urls_is_wired(tmp_path: Path) -> None:
    """The report's shadow root is out of the dogfood's reach, so the wiring is pinned here (BE-0544)."""
    evidence, panels, core, author = _fetch_many(
        tmp_path, "/serve.evidence.mjs", "/serve.panels.mjs", "/serve.core.mjs", "/serve.author.mjs"
    )
    for hook in ("details.scn[data-scenario]", "tr[data-step]", "evidence.share-notice"):
        assert hook in evidence
    assert 'data-testid="report.copy-link"' in panels
    assert "'Run not found.'" in panels
    assert "stashReturnQuery(()=>sessionStorage,location.search)" in core
    # The stored query is put back before anything reads the address.
    assert author.index("takeReturnQuery(()=>sessionStorage") < author.index(
        "parseShareQuery(location.search)"
    )
