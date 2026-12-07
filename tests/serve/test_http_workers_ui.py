"""Structural tests for the Workers admin page (BE-0558 unit 3).

The markup ships from the index and the JS as the serve.workers.mjs ES module. The route and its
gate are covered in test_workers_view.py; here we pin that the entry ships hidden and is revealed
only by the boot read's capability, that the module fetches without polling, and that it escapes the
values a worker chose.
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


def _body(module: str, name: str) -> str:
    return module.split(f"function {name}")[1].split("\n}")[0]


def test_the_workers_entry_ships_hidden_with_its_panel(tmp_path: Path) -> None:
    [index] = _fetch(tmp_path, "/")
    assert 'data-testid="admin.tab-workers" hidden' in index
    assert 'data-testid="admin.panel-workers"' in index
    for testid in ("workers.refresh", "workers.fetched", "workers.host"):
        assert f'data-testid="{testid}"' in index


def test_the_entry_is_revealed_only_by_the_capability(tmp_path: Path) -> None:
    core, module, entry = _fetch(
        tmp_path, "/serve.core.mjs", "/serve.workers.mjs", "/serve.author.mjs"
    )
    assert "tab.hidden = !!unavailableReason('workers')" in module
    assert "hook('applyWorkersCapability')()" in core  # from the boot read, once it has arrived
    assert "if(chosen==='workers')hook('loadWorkers')()" in core  # fetched when the page opens
    assert "initWorkersView();" in entry


def test_the_module_never_asks_where_the_list_is_unavailable(tmp_path: Path) -> None:
    [module] = _fetch(tmp_path, "/serve.workers.mjs")
    load = _body(module, "loadWorkers")
    assert load.index("unavailableReason('workers')") < load.index("getJSON('/api/workers'")
    assert "setInterval" not in module and "setTimeout" not in module


def test_the_module_escapes_what_a_worker_chose(tmp_path: Path) -> None:
    [module] = _fetch(tmp_path, "/serve.workers.mjs")
    row = _body(module, "workerRow")
    assert "esc(w.id)" in row and "esc(id)" in row
    assert "esc(v)" in module.split("const chips")[1].split("\n")[0]
    matrix = _body(module, "capabilityMatrix")
    for value in ("esc(head)", "esc(r.label)", "esc(route)"):
        assert value in matrix
    assert "esc(w.capabilities.join" in _body(module, "workerDetail")


def test_a_row_opens_the_shared_sheet(tmp_path: Path) -> None:
    index, core, module = _fetch(tmp_path, "/", "/serve.core.mjs", "/serve.workers.mjs")
    assert 'data-sheet-panel="worker"' in index
    assert "openSheet('worker', id)" in _body(module, "openWorker")
    # The sheet's host starts on Settings, so opening it from Admin has to move it there.
    assert "screen.append($('#sheet-host'))" in _body(core, "openSheet")


def test_the_empty_state_names_the_server_s_lease_timeout(tmp_path: Path) -> None:
    [module] = _fetch(tmp_path, "/serve.workers.mjs")
    render = _body(module, "renderWorkers")
    assert "data.leaseTimeoutSeconds" in render and "workers.empty" in render


def test_a_refused_list_shows_the_server_s_reason(tmp_path: Path) -> None:
    [module] = _fetch(tmp_path, "/serve.workers.mjs")
    # An `error` key in the fallback is what makes getJSON pass the response's own message through.
    assert "getJSON('/api/workers', {error:" in _body(module, "loadWorkers")
    assert "text: data.error" in _body(module, "renderWorkers")
