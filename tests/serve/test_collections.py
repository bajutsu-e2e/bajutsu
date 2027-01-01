"""BE-0574: evidence collections — storage, API, resolved view, consistency, trash warning, zip.

The resolved view and the consistency check are driven as pure functions over in-memory runs; the
routes go through both transports (the stdlib handler over loopback, FastAPI's TestClient).
"""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from _shared import _serve
from fastapi.testclient import TestClient

from bajutsu import serve as srv
from bajutsu.common.scenario import Scenario, dump_scenario_file
from bajutsu.serve.collections import LocalCollectionStore, new_document, parse_member
from bajutsu.serve.collections.resolve import resolve
from bajutsu.serve.server.app import make_app

Call = Callable[..., tuple[int, Any]]


def _scn(name: str, step: str = "ok") -> Scenario:
    return Scenario.model_validate({"name": name, "steps": [{"tap": {"id": step}}]})


def _write_run(
    runs: Path,
    run_id: str,
    outcomes: dict[str, bool],
    *,
    rerun_of: str | None = None,
    app_hash: str | None = "h1",
    step: str = "ok",
) -> None:
    d = runs / run_id
    d.mkdir(parents=True)
    manifest: dict[str, Any] = {
        "runId": run_id,
        "ok": all(outcomes.values()),
        "scenarios": [
            {
                "scenario": n,
                "ok": ok,
                "sid": f"{i:02d}-{n}",
                "steps": [{"index": 0, "action": "tap", "ok": ok, "reason": "" if ok else "boom"}],
                "failure": None if ok else "boom",
            }
            for i, (n, ok) in enumerate(outcomes.items())
        ],
    }
    if rerun_of:
        manifest["rerunOf"] = rerun_of
    if app_hash:
        manifest["provenance"] = {"targets": {"app": {"app": {"hash": app_hash, "hashKind": "x"}}}}
    (d / "manifest.json").write_text(json.dumps(manifest))
    (d / "scenario.yaml").write_text(dump_scenario_file([_scn(n, step) for n in outcomes]))
    (d / "report.html").write_text("<html>")
    for i, n in enumerate(outcomes):
        (d / f"{i:02d}-{n}").mkdir()
        (d / f"{i:02d}-{n}" / "result.json").write_text("{}")


def _reader(runs: Path) -> Callable[[str, str], bytes | None]:
    def read(run: str, rel: str) -> bytes | None:
        p = runs / run / rel
        return p.read_bytes() if p.is_file() else None

    return read


def _doc(*members: dict[str, Any]) -> dict[str, Any]:
    doc = new_document("c", "C", "")
    doc["members"] = [m for x in members if not isinstance(m := parse_member(x), str)]
    return doc


def test_a_rerun_chain_shows_the_latest_outcome_and_keeps_history(tmp_path: Path) -> None:
    _write_run(tmp_path, "r1", {"a": True, "b": False})
    _write_run(tmp_path, "r2", {"b": True}, rerun_of="r1")
    _write_run(tmp_path, "other", {"a": True})

    view = resolve(_doc({"run": "r1"}, {"run": "r2"}, {"run": "other"}), _reader(tmp_path))

    chains = {c["id"]: c for c in view["chains"]}
    assert set(chains) == {"other", "r1"}
    assert chains["r1"]["runs"] == ["r1", "r2"]
    cells = {c["scenario"]: c for c in chains["r1"]["cells"]}
    assert (cells["a"]["outcome"], cells["a"]["run"]) == ("passed", "r1")
    assert (cells["b"]["outcome"], cells["b"]["run"]) == ("passed", "r2")
    assert cells["b"]["history"] == [{"run": "r1", "outcome": "failed", "dir": "01-b"}]
    assert (chains["r1"]["passing"], chains["r1"]["total"]) == (2, 2)


def test_a_rerun_of_a_rerun_joins_the_same_chain(tmp_path: Path) -> None:
    _write_run(tmp_path, "r1", {"a": False})
    _write_run(tmp_path, "r2", {"a": False}, rerun_of="r1")
    _write_run(tmp_path, "r3", {"a": True}, rerun_of="r2")

    view = resolve(_doc({"run": "r3"}, {"run": "r1"}, {"run": "r2"}), _reader(tmp_path))

    assert [c["runs"] for c in view["chains"]] == [["r1", "r2", "r3"]]
    assert view["chains"][0]["cells"][0]["outcome"] == "passed"


def test_a_failing_cell_names_its_failing_step(tmp_path: Path) -> None:
    _write_run(tmp_path, "r1", {"a": False})

    cell = resolve(_doc({"run": "r1"}), _reader(tmp_path))["chains"][0]["cells"][0]

    assert cell["failingStep"] == {"phase": "main", "index": 0, "action": "tap", "reason": "boom"}


def test_a_cancelled_cell_reads_cancelled_not_failed(tmp_path: Path) -> None:
    _write_run(tmp_path, "r1", {"a": False})
    path = tmp_path / "r1" / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["scenarios"][0]["failure"] = "cancelled"
    path.write_text(json.dumps(manifest))

    chain = resolve(_doc({"run": "r1"}), _reader(tmp_path))["chains"][0]

    assert (chain["cells"][0]["outcome"], chain["cells"][0]["failingStep"]) == ("cancelled", None)
    assert (chain["passing"], chain["total"]) == (0, 1)


def test_a_scenario_member_keeps_only_that_scenario(tmp_path: Path) -> None:
    _write_run(tmp_path, "r1", {"a": True, "b": False})

    view = resolve(_doc({"run": "r1", "scenario": "b"}), _reader(tmp_path))

    assert [c["scenario"] for c in view["chains"][0]["cells"]] == ["b"]


def test_a_member_whose_run_is_gone_is_missing(tmp_path: Path) -> None:
    _write_run(tmp_path, "r1", {"a": True})

    view = resolve(_doc({"run": "r1"}, {"run": "gone"}), _reader(tmp_path))

    assert [(m["run"], m["missing"]) for m in view["members"]] == [("r1", False), ("gone", True)]


@pytest.mark.parametrize(
    ("hashes", "state"),
    [
        (("h1", "h1"), "consistent"),
        (("h1", "h2"), "mismatch"),
        (("h1", None), "unchecked"),
        (("h1", "h2", None), "mismatch"),
    ],
)
def test_consistency_compares_the_recorded_app_hashes(
    tmp_path: Path, hashes: tuple[str | None, ...], state: str
) -> None:
    for i, h in enumerate(hashes):
        _write_run(tmp_path, f"r{i}", {"a": True}, app_hash=h)

    view = resolve(_doc(*({"run": f"r{i}"} for i in range(len(hashes)))), _reader(tmp_path))

    assert view["consistency"]["state"] == state
    if state == "mismatch":
        assert view["consistency"]["apps"][0]["target"] == "app"


def test_a_changed_scenario_definition_in_one_chain_is_a_mismatch(tmp_path: Path) -> None:
    _write_run(tmp_path, "r1", {"a": False}, step="one")
    _write_run(tmp_path, "r2", {"a": True}, rerun_of="r1", step="two")

    view = resolve(_doc({"run": "r1"}, {"run": "r2"}), _reader(tmp_path))

    assert view["consistency"]["state"] == "mismatch"
    assert view["consistency"]["scenarios"][0]["scenario"] == "a"


def test_the_local_store_round_trips_and_refuses_a_path_slug(tmp_path: Path) -> None:
    store = LocalCollectionStore(tmp_path / "collections")
    store.save(new_document("rel-1", "Release", "note"))

    assert [d["slug"] for d in store.list()] == ["rel-1"]
    assert store.get("../x") is None
    assert store.get("rel-1\n") is None
    with pytest.raises(ValueError, match="invalid collection slug"):
        store.save({"slug": "rel-1\n"})
    first, second = store.delete("rel-1"), store.delete("rel-1")
    assert first == (True, None) and second == (False, None)
    with pytest.raises(ValueError, match="invalid collection slug"):
        store.save({"slug": "../x"})


def test_member_parsing_rejects_a_step_without_a_scenario() -> None:
    assert isinstance(parse_member({"run": "r1", "step": "main-1"}), str)
    assert isinstance(parse_member({"run": "../x"}), str)
    assert isinstance(parse_member({"run": "r1", "scenario": "a", "step": "x"}), str)
    assert isinstance(parse_member({"run": "r1", "scenario": "a", "step": "main-1\n"}), str)


def _state(tmp_path: Path) -> srv.ServeState:
    return srv.ServeState(runs_dir=tmp_path / "runs", root=tmp_path, cwd=tmp_path)


@pytest.fixture(params=["stdlib", "fastapi"])
def backend(request: pytest.FixtureRequest, tmp_path: Path) -> Any:
    state = _state(tmp_path)
    (tmp_path / "runs").mkdir()
    if request.param == "fastapi":
        client = TestClient(make_app(state))

        def fastapi_call(
            method: str, path: str, body: dict[str, Any] | None = None
        ) -> tuple[int, Any]:
            r = client.request(method, path, json=body)
            ctype = r.headers.get("content-type", "")
            return r.status_code, r.json() if "json" in ctype else r.content

        yield state, fastapi_call
        return
    server, port = _serve(state)

    def stdlib_call(method: str, path: str, body: dict[str, Any] | None = None) -> tuple[int, Any]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}{path}",
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req) as r:
                raw = r.read()
                return r.status, json.loads(raw) if "json" in r.headers["Content-Type"] else raw
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    try:
        yield state, stdlib_call
    finally:
        server.shutdown()


def test_the_collection_routes_round_trip(backend: tuple[srv.ServeState, Call]) -> None:
    state, call = backend
    _write_run(state.runs_dir, "r1", {"a": False})
    _write_run(state.runs_dir, "r2", {"a": True}, rerun_of="r1")

    assert call("POST", "/api/collections", {"slug": "rel", "title": "Release"})[0] == 200
    assert call("POST", "/api/collections", {"slug": "rel"})[0] == 409
    assert call("POST", "/api/collections", {"slug": "Bad Slug"})[0] == 400
    assert call("POST", "/api/collections", {"slug": "rel\n"})[0] == 400

    status, added = call(
        "POST",
        "/api/collections/rel/members",
        {"members": [{"run": "r1"}], "includeReruns": True},
    )
    assert (status, added["added"]) == (200, 2)

    status, listing = call("GET", "/api/collections")
    assert status == 200
    assert listing["collections"][0]["members"] == 2
    assert listing["collections"][0]["runs"] == ["r1", "r2"]

    status, view = call("GET", "/api/collections/rel")
    assert status == 200
    assert view["chains"][0]["cells"][0]["outcome"] == "passed"

    ids = [m["id"] for m in view["members"]]
    assert call("PATCH", "/api/collections/rel", {"note": "n", "order": ids[::-1]})[0] == 200
    _, view = call("GET", "/api/collections/rel")
    assert (view["note"], [m["id"] for m in view["members"]]) == ("n", ids[::-1])
    assert call("PATCH", "/api/collections/rel", {"order": ids[:1]})[0] == 400

    assert call("DELETE", f"/api/collections/rel/members/{ids[0]}")[0] == 200
    assert call("DELETE", "/api/collections/rel/members/nope")[0] == 404
    assert call("DELETE", "/api/collections/rel")[0] == 200
    assert call("GET", "/api/collections/rel")[0] == 404
    assert (state.runs_dir / "r1").is_dir()  # deleting a collection keeps the runs


def test_the_zip_holds_each_member_and_still_exports_a_mismatch(
    backend: tuple[srv.ServeState, Call],
) -> None:
    state, call = backend
    _write_run(state.runs_dir, "r1", {"a": True, "b": True}, app_hash="h1")
    _write_run(state.runs_dir, "r2", {"a": True, "b": True}, app_hash="h2")
    call("POST", "/api/collections", {"slug": "rel"})
    call(
        "POST",
        "/api/collections/rel/members",
        {"members": [{"run": "r1"}, {"run": "r2", "scenario": "b"}, {"run": "gone"}]},
    )

    status, data = call("GET", "/api/collections/rel.zip")

    assert status == 200
    zf = zipfile.ZipFile(io.BytesIO(data))
    names = set(zf.namelist())
    assert {"rel/collection.json", "rel/index.html", "rel/r1/report.html"} <= names
    assert "rel/r1/00-a/result.json" in names
    assert "rel/r2/manifest.json" in names
    assert "rel/r2/01-b/result.json" in names
    assert "rel/r2/00-a/result.json" not in names  # a scenario member keeps only its scenario
    meta = json.loads(zf.read("rel/collection.json"))
    assert meta["consistency"]["state"] == "mismatch"
    assert [m["missing"] for m in meta["members"]] == [False, False, True]
    assert call("GET", "/api/collections/none.zip")[0] == 404


def test_trashing_a_run_names_the_collections_and_marks_the_member_missing(
    backend: tuple[srv.ServeState, Call],
) -> None:
    state, call = backend
    _write_run(state.runs_dir, "r1", {"a": True})
    call("POST", "/api/collections", {"slug": "rel", "members": [{"run": "r1"}]})

    status, payload = call("DELETE", "/api/runs/r1")

    assert (status, payload["collections"]) == (200, ["rel"])
    _, view = call("GET", "/api/collections/rel")
    assert view["members"][0]["missing"] is True
    assert call("POST", "/api/runs/r1/restore", {})[0] == 200
    _, view = call("GET", "/api/collections/rel")
    assert view["members"][0]["missing"] is False


def test_a_step_member_whose_step_the_run_never_recorded_is_missing(tmp_path: Path) -> None:
    _write_run(tmp_path, "r1", {"a": True})

    view = resolve(
        _doc(
            {"run": "r1", "scenario": "a", "step": "main-0"},
            {"run": "r1", "scenario": "a", "step": "main-9"},
        ),
        _reader(tmp_path),
    )

    assert [m["missing"] for m in view["members"]] == [False, True]


def test_a_scenario_pinned_on_a_run_and_its_rerun_keeps_both_evidence_folders(
    backend: tuple[srv.ServeState, Call],
) -> None:
    state, call = backend
    _write_run(state.runs_dir, "r1", {"a": False})
    _write_run(state.runs_dir, "r2", {"a": True}, rerun_of="r1")
    call("POST", "/api/collections", {"slug": "rel"})
    call(
        "POST",
        "/api/collections/rel/members",
        {"members": [{"run": "r1", "scenario": "a"}, {"run": "r2", "scenario": "a"}]},
    )

    _, data = call("GET", "/api/collections/rel.zip")

    names = set(zipfile.ZipFile(io.BytesIO(data)).namelist())
    assert {"rel/r1/00-a/result.json", "rel/r2/00-a/result.json", "rel/r1/report.html"} <= names


def test_a_malformed_order_is_a_400_and_a_hand_edited_file_never_blocks_a_delete(
    backend: tuple[srv.ServeState, Call],
) -> None:
    state, call = backend
    _write_run(state.runs_dir, "r1", {"a": True})
    call("POST", "/api/collections", {"slug": "rel", "members": [{"run": "r1"}]})
    assert call("PATCH", "/api/collections/rel", {"order": [{"x": 1}]})[0] == 400
    (state.runs_dir.parent / "collections" / "bad.json").write_text('{"members": 3}')
    (state.runs_dir.parent / "collections" / "binary.json").write_bytes(b"\xff\xfe{")

    status, payload = call("DELETE", "/api/runs/r1")

    assert (status, payload["collections"]) == (200, ["rel"])


def test_a_damaged_collection_file_never_hides_the_other_collections(
    backend: tuple[srv.ServeState, Call],
) -> None:
    state, call = backend
    _write_run(state.runs_dir, "r1", {"a": True})
    call("POST", "/api/collections", {"slug": "rel", "members": [{"run": "r1"}]})
    store = state.runs_dir.parent / "collections"
    (store / "bad.json").write_text('{"members": 3}')
    (store / "nokey.json").write_text('{"members": [{"kind": "run"}, 7]}')
    (store / "badstep.json").write_text(
        '{"slug": "badstep", "members": [{"kind": "step", "run": "r1", "scenario": "a", "step": "zzz"}]}'
    )

    status, payload = call("GET", "/api/collections")

    assert status == 200
    assert {c["slug"] for c in payload["collections"]} >= {"rel"}


def test_a_not_applicable_cell_is_not_counted_in_the_chain_total(tmp_path: Path) -> None:
    _write_run(tmp_path, "r1", {"a": True})
    manifest = json.loads((tmp_path / "r1" / "manifest.json").read_text())
    manifest["notApplicable"] = [{"scenario": "b", "coordinates": ""}]
    (tmp_path / "r1" / "manifest.json").write_text(json.dumps(manifest))
    doc = {**new_document("rel", "", ""), "members": [{"kind": "run", "run": "r1"}]}

    chain = resolve(doc, lambda run, rel: (tmp_path / run / rel).read_bytes())["chains"][0]

    assert (chain["passing"], chain["total"], chain["notApplicable"]) == (1, 1, 1)


def test_a_damaged_run_directory_reads_as_missing_or_skipped_not_as_an_error(
    tmp_path: Path,
) -> None:
    _write_run(tmp_path, "good", {"a": True})
    for run, raw in (("notjson", b"\xff{"), ("notobject", b"[1]")):
        (tmp_path / run).mkdir()
        (tmp_path / run / "manifest.json").write_bytes(raw)
    (tmp_path / "good" / "scenario.yaml").write_bytes(b"\xff\xfe")

    view = resolve(
        _doc({"run": "good"}, {"run": "notjson"}, {"run": "notobject"}), _reader(tmp_path)
    )

    assert [m["missing"] for m in view["members"]] == [False, True, True]
    assert view["consistency"]["state"] == "consistent"


def test_a_failure_in_setup_or_cleanup_names_its_phase_and_a_not_applicable_cell_is_listed(
    tmp_path: Path,
) -> None:
    run = tmp_path / "r1"
    run.mkdir()
    (run / "manifest.json").write_text(
        json.dumps(
            {
                "scenarios": [
                    {
                        "scenario": "s",
                        "ok": False,
                        "before_outcomes": [{"index": 0, "action": "launch", "ok": False}],
                    },
                    {
                        "scenario": "c",
                        "ok": False,
                        "after_outcomes": [{"index": 1, "action": "tap", "ok": False}],
                    },
                    "junk",
                ],
                "notApplicable": [{"scenario": "n", "coordinates": "SE / 17"}, "junk"],
            }
        )
    )

    cells = {
        c["scenario"]: c
        for c in resolve(_doc({"run": "r1"}), _reader(tmp_path))["chains"][0]["cells"]
    }

    assert cells["s"]["failingStep"]["phase"] == "setup"
    assert cells["c"]["failingStep"]["phase"] == "cleanup"
    assert cells["n"]["outcome"] == "notApplicable"


def test_a_step_recorded_by_any_matrix_cell_of_the_scenario_is_present(tmp_path: Path) -> None:
    run = tmp_path / "r1"
    run.mkdir()
    short = {"scenario": "a", "ok": False, "engine": "x", "steps": [{"index": 0}]}
    long = {"scenario": "a", "ok": True, "engine": "y", "steps": [{"index": i} for i in range(6)]}
    (run / "manifest.json").write_text(json.dumps({"scenarios": [short, long]}))

    view = resolve(_doc({"run": "r1", "scenario": "a", "step": "main-4"}), _reader(tmp_path))

    assert view["members"][0]["missing"] is False


def _patch_raw(port: int, path: str, data: bytes) -> tuple[int, Any]:
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=data,
        method="PATCH",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_the_stdlib_server_rejects_a_bad_patch_body_and_survives_a_failing_operation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bajutsu.serve import operations as ops

    state = srv.ServeState(
        scenarios_dir=tmp_path / "s",
        config=tmp_path / "c.yaml",
        runs_dir=tmp_path / "r",
        cwd=tmp_path,
    )
    server, port = _serve(state)
    try:
        assert _patch_raw(port, "/api/collections/rel", b"{not json")[0] == 400

        def boom(*_a: object, **_k: object) -> object:
            raise RuntimeError("boom")

        monkeypatch.setattr(ops, "update_collection", boom)
        assert _patch_raw(port, "/api/collections/rel", b"{}")[0] == 500
    finally:
        server.shutdown()


def test_a_bulk_delete_without_a_collection_store_still_deletes(tmp_path: Path) -> None:
    from bajutsu.serve.operations import bulk_delete_runs

    runs = tmp_path / "runs"
    _write_run(runs, "r1", {"a": True})
    state = srv.ServeState(
        scenarios_dir=tmp_path / "s", config=tmp_path / "c.yaml", runs_dir=runs, cwd=tmp_path
    )

    payload, status = bulk_delete_runs(state, {"ids": ["r1", "../x"]})

    assert (status, payload["collections"], payload["notFound"]) == (200, [], ["../x"])
