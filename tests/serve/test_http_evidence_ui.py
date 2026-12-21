"""Structural tests for the evidence library (BE-0554), which began as the Evidence tab (BE-0545).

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


def test_the_library_is_the_first_screen(tmp_path: Path) -> None:
    (index,) = _fetch_many(tmp_path, "/")
    # The global menu's first screen is Evidence, and it is the one marked active on load.
    menu = re.search(r'<nav class="topnav".*?</nav>', index, re.DOTALL)
    assert menu
    tabs = re.findall(
        r'class="toptab[^"]*" data-view="[a-z]+" data-testid="(nav\.[a-z]+)"', menu.group(0)
    )
    assert tabs[0] == "nav.evidence"
    assert 'class="toptab active" data-view="evidence"' in menu.group(0)
    assert '<main id="view-evidence" data-testid="view.evidence" data-pane="form">' in index
    assert '<main id="view-record" data-testid="view.record" data-pane="form" hidden>' in index


def test_the_replay_and_crawl_history_lists_moved_into_the_library(tmp_path: Path) -> None:
    (index,) = _fetch_many(tmp_path, "/")
    for gone in ('id="panel-history"', 'id="crawl-panel-history"', 'data-tab="crawlhistory"'):
        assert gone not in index
    view = _view(index)
    # The two lists are chosen in the sidebar; the library holds the lists and the actions.
    for testid in ("evidence.crawls", "evidence.actions"):
        assert f'data-testid="{testid}"' in view
    for testid in ("evidence.kind-runs", "evidence.kind-crawls"):
        assert f'data-testid="{testid}"' in index
        assert f'data-testid="{testid}"' not in view


def test_view_has_a_list_a_report_and_bulk_delete(tmp_path: Path) -> None:
    (index,) = _fetch_many(tmp_path, "/")
    view = _view(index)
    for testid in ("evidence.history", "evidence.report", "evidence.bulk-delete"):
        assert f'data-testid="{testid}"' in view


def test_view_carries_no_run_control(tmp_path: Path) -> None:
    (index,) = _fetch_many(tmp_path, "/")
    view = _view(index)
    assert 'class="run"' not in view
    # No target or scenario picker in the view: the one select on the page is the
    # Add-to-collection menu's collection chooser, which sits beside the tiled view.
    assert "<select" not in view
    assert index.count('id="col-add-select"') == 1


def test_module_is_served_and_lists_runs_read_only(tmp_path: Path) -> None:
    (module,) = _fetch_many(tmp_path, "/serve.evidence.mjs")
    assert "'/api/runs'+labels" in module
    # The report is read-only unless review mode is on, and review mode needs the editor role.
    assert "readOnly:!reviewOn()" in module
    assert "function reviewOn(){return lib.review&&canEdit}" in module
    assert "evidence.history-error" in module  # a failed read is told apart from no runs
    assert "evidence.history-empty" in module


def test_read_only_report_drops_triage_and_approve(tmp_path: Path) -> None:
    (panels,) = _fetch_many(tmp_path, "/serve.panels.mjs")
    assert "triage=!readOnly" in panels
    assert "ok===false&&triage" in panels
    assert "if(readOnly)sh.querySelectorAll('.vapprove').forEach(b=>b.remove());" in panels


def test_the_boot_opens_the_library_without_the_config_dialog(tmp_path: Path) -> None:
    author, core = _fetch_many(tmp_path, "/serve.author.mjs", "/serve.core.mjs")
    assert "showView('evidence');" in author
    assert "loadConfig({skipOpenFs:true})" in author
    # A view that needs a config asks for one when it is entered instead.
    assert "configBound===false&&CONFIG_VIEWS.has(name)" in core


def test_the_embedded_report_reports_the_selected_step(tmp_path: Path) -> None:
    (evidence,) = _fetch_many(tmp_path, "/serve.evidence.mjs")
    # report.js is inlined into each report, so it is read from the package rather than served.
    report = (Path(srv.__file__).parents[1] / "templates" / "report.js").read_text(encoding="utf-8")
    assert "'bajutsu:step-select'" in report and "composed: true" in report
    assert "addEventListener('bajutsu:step-select',onStepSelect)" in evidence
    assert "embed:true" in evidence


def test_following_and_making_share_urls_is_wired(tmp_path: Path) -> None:
    """The report's shadow root is out of the dogfood's reach, so the wiring is pinned here (BE-0544)."""
    evidence, panels, core, author = _fetch_many(
        tmp_path, "/serve.evidence.mjs", "/serve.panels.mjs", "/serve.core.mjs", "/serve.author.mjs"
    )
    for hook in ("details.scn[data-scenario]", "tr[data-step]", "evidence.share-notice"):
        assert hook in evidence
    # Since BE-0560 unit 2's Record/Replay pass the Copy-link button is the catalog's default
    # button render, so its testid rides as the render's data argument, not a literal attribute.
    assert "testid:'report.copy-link'" in panels
    assert "'Run not found.'" in panels
    assert "stashReturnQuery(()=>sessionStorage,location.search)" in core
    # The stored query is put back before anything reads the address.
    assert author.index("takeReturnQuery(()=>sessionStorage") < author.index(
        "parseShareQuery(location.search)"
    )


def test_the_library_tiles_its_three_panes(tmp_path: Path) -> None:
    author, index = _fetch_many(tmp_path, "/serve.author.mjs", "/")
    assert "{id:'view-evidence',def:{d:'row',k:['list','report','actions']" in author
    # The action pane redraws an inner body, so the tiler's grip on the pane itself survives.
    assert '<div class="evact-body" id="ev-actions">' in _view(index)


def test_the_crawl_list_shares_the_bulk_bar(tmp_path: Path) -> None:
    (evidence,) = _fetch_many(tmp_path, "/serve.evidence.mjs")
    # Both lists wire the one bar, each through a view gated on the list on show.
    assert evidence.count("...bulkControls(") == 2
    assert "...bulkControls('crawls')" in evidence
    assert "if(lib.kind===kind)fn(e)" in evidence
    # A crawl has no comparison, so the Crawls list hides Compare alone, never the whole bar.
    assert "$('#ev-compare').hidden=kind!=='runs'" in evidence
    assert "$('#ev-bulk').hidden" not in evidence


def test_an_open_triage_survives_a_redraw_of_the_action_pane(tmp_path: Path) -> None:
    (evidence,) = _fetch_many(tmp_path, "/serve.evidence.mjs")
    keep = evidence.index("pane.querySelector('#triagepanel:not([hidden])')")
    assert "pane.dataset.run===lib.selected?" in evidence
    assert keep < evidence.index("pane.innerHTML=h;\n  pane.dataset.run=lib.selected;")
    assert "pane.querySelector('#triagepanel')?.replaceWith(open)" in evidence


def test_triage_diagnoses_the_failing_scenarios_own_file(tmp_path: Path) -> None:
    (evidence,) = _fetch_many(tmp_path, "/serve.evidence.mjs")
    assert "scenario:triageSource(fs,m)" in evidence
    assert "querySelector('.scnfile')" in evidence
    assert "d.dataset.scenario===fs.dir" in evidence


def test_a_viewer_sees_no_control_that_changes_stored_state(tmp_path: Path) -> None:
    evidence, core = _fetch_many(tmp_path, "/serve.evidence.mjs", "/serve.core.mjs")
    # The CSS layers are inlined into the index, so they are read from the package (BE-0560
    # unit 5 split serve.css into the layers; read the set so the check keeps its reach).
    _tpl = Path(srv.__file__).parents[1] / "templates"
    css = "".join(
        (_tpl / name).read_text(encoding="utf-8")
        for name in ("serve.base.css", "serve.components.css", "serve.views.css")
    )
    assert "$('#view-evidence').classList.toggle('noedit',!canEdit)" in evidence
    for hidden in (".rowdel", "#ev-bulk-del", ".evcontinue"):
        assert f"#view-evidence.noedit {hidden}" in css
    # Since BE-0560 unit 2 the Continue button is the catalog's primary button render; the
    # .evcontinue class (which the noedit rule above hides) rides as its per-view extra class.
    assert "component('button-primary').render" in evidence
    assert "cls:'evcontinue'" in evidence and "id:'ev-act-continue'" in evidence
    # The editor's toggle shows from the config read, before the first poll.
    # Since the core split (BE-0560 unit 4) the review-access sync is a registry dispatch to the
    # Evidence section, not an import; the ordering this pins (flag set before the sync) is unchanged.
    # The dispatch goes through the throwing hook() accessor, not an optional call, so a
    # missing registration fails loudly instead of skipping the sync (PR #2761 review).
    assert core.index("canEdit=c.canEdit===true;") < core.index("hook('syncReviewAccess')();")


def test_a_cloned_step_row_selects_no_step(tmp_path: Path) -> None:
    (evidence,) = _fetch_many(tmp_path, "/serve.evidence.mjs")
    report = (Path(srv.__file__).parents[1] / "templates" / "report.js").read_text(encoding="utf-8")
    # The video overlay clones rows outside any scenario; they dispatch nothing.
    assert (
        "let scn = row.closest('details.scn'); if(!scn) return;" in report
    )  # BE-0560 unit 6: `let`, was `var`
    assert "!d.step||!d.scenario)return;" in evidence


def test_a_comparison_names_its_scenario_in_the_address(tmp_path: Path) -> None:
    (evidence,) = _fetch_many(tmp_path, "/serve.evidence.mjs")
    pick = evidence.index("const pick=name&&names.includes(name)")
    assert pick < evidence.index("setAddress({run:a,compare:b,scenario:pick||undefined})")


def test_an_older_stored_report_still_finds_its_root(tmp_path: Path) -> None:
    (panels,) = _fetch_many(tmp_path, "/serve.panels.mjs")
    shim = panels.index("window.__bajutsuReportRoot=sh;")
    assert shim < panels.index("document.body.appendChild(s);s.remove();")
    assert panels.index("document.body.appendChild(s);s.remove();") < panels.index(
        "delete window.__bajutsuReportRoot;"
    )


def test_review_follow_ups_stay_wired(tmp_path: Path) -> None:
    """A library Triage never borrows Replay's form, select all re-reads Compare, and the badge is keyboard-reachable."""
    evidence, panels, crawl = _fetch_many(
        tmp_path, "/serve.evidence.mjs", "/serve.panels.mjs", "/serve.crawl.mjs"
    )
    assert "const fromForm=tri.root===document" in panels
    # Since BE-0560 unit 3 the select-all change reaches syncCompare through the screen
    # root's delegated change listener, not a per-element binding.
    assert "e.target.closest('#ev-bulk-all')" in evidence and "syncCompare()" in evidence
    # One copy of the crash and flow link strip, shared with the Crawl tab.
    assert "crawlArtifactLinks" in evidence and "function crawlLinks" not in evidence
    # The badge's keyboard reach likewise rides the Crawl root's delegated keydown.
    assert "e.target.closest('#crawl-pastbadge')" in crawl and "e.key==='Enter'" in crawl


def test_the_collection_screens_are_wired_into_the_library(tmp_path: Path) -> None:
    index, module, author = _fetch_many(
        tmp_path, "/", "/serve.collections.mjs", "/serve.author.mjs"
    )
    view = _view(index)
    for testid in (
        "collections.list",
        "collections.search",
        "collections.view",
        "evidence.add-to-collection",
    ):
        assert f'data-testid="{testid}"' in view
    # The menu sits outside the tiled view, whose layout owns its children.
    assert 'data-testid="collections.add-menu"' in index
    assert 'data-testid="collections.add-menu"' not in view
    # The list sits above the run list, in the same left pane.
    assert view.index('id="ev-col-list"') < view.index('id="ev-list"')
    # The page-load code reads a collection address and follows it once the boot read knows the org.
    assert "parseCollectionQuery(location.search)" in author
    assert "followCollectionLink(_collection)" in author
    assert "collections.mismatch" in module and "collections.badge-" in module


def test_a_viewer_sees_no_collection_write_control(tmp_path: Path) -> None:
    index, collections, evidence = _fetch_many(
        tmp_path, "/", "/serve.collections.mjs", "/serve.evidence.mjs"
    )
    # The write controls hide under the same class the other write controls do.
    assert "#view-evidence.noedit .editor-only" in index
    assert 'class="bj-btn bj-btn-ghost editor-only" id="ev-col-new"' in index
    assert "if(canEdit){" in evidence  # the pane's Add buttons are drawn for an editor alone
    assert "if(!canEdit)return" in collections  # the Add menu refuses to open for a viewer


def test_holds_and_protections_are_wired_into_every_run_list(tmp_path: Path) -> None:
    """BE-0594: the lock badges and the role-gated controls; the server enforces the roles itself."""
    core, evidence, panels, collections = _fetch_many(
        tmp_path,
        "/serve.core.mjs",
        "/serve.evidence.mjs",
        "/serve.panels.mjs",
        "/serve.collections.mjs",
    )
    assert "canRelease=c.canRelease===true;" in core
    for badge, module in (
        ("evidence.held", evidence),
        ("trash.held", panels),
        ("collections.protected", collections),
        ("collections.held", collections),
    ):
        assert f"'{badge}'" in module
    assert "canRelease&&r.hold?btn(" in evidence  # Release is the admin's alone
    assert "canRelease&&r.hold" in panels
    assert "disabled:isHeld(r)" in panels  # no "Delete forever" on a held run
    assert "canRelease&&v.protection" in collections
    assert "Release the protection first" in collections  # Remove member and Delete turn off
