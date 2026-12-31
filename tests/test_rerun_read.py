"""Reading an earlier run for `run --rerun-failed` and collecting its cells (BE-0531 unit 1)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from bajutsu.common.run_meta.id import valid_run_id
from bajutsu.run.rerun import RerunCell, RerunError, read_earlier_run


def _write(runs: Path, run_id: str, manifest: dict[str, Any], snapshot: str | None = None) -> Path:
    run_dir = runs / run_id
    run_dir.mkdir(parents=True)
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    if snapshot is not None:
        (run_dir / "scenario.yaml").write_text(snapshot, encoding="utf-8")
    return run_dir


def _entry(name: str, ok: bool, **extra: Any) -> dict[str, Any]:
    return {"scenario": name, "ok": ok, **extra}


def test_only_the_scenarios_that_did_not_pass_are_collected(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "r1",
        {
            "runId": "r1",
            "target": "app",
            "scenarios": [
                _entry("passes", True),
                _entry("fails", False, failure="expect failed"),
                _entry("rows [row 2: user=b]", False),
                _entry("stopped", False, failure="cancelled"),
            ],
        },
        snapshot="- name: fails\n",
    )

    earlier = read_earlier_run("r1", tmp_path)

    assert earlier.run_id == "r1"
    assert earlier.target == "app"
    assert earlier.snapshot == "- name: fails\n"
    assert earlier.cells == (
        RerunCell("fails"),
        RerunCell("rows [row 2: user=b]"),
        RerunCell("stopped"),
    )


def test_a_matrix_cell_keeps_its_engine_or_coordinates(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "engines",
        {
            "scenarios": [
                _entry("login", True, engine="chromium"),
                _entry("login", False, engine="firefox"),
            ]
        },
    )
    _write(
        tmp_path,
        "devices",
        {
            "scenarios": [
                _entry("login", False, coordinates="iPhone SE / iOS 17"),
                _entry("login", True, coordinates="iPhone SE / iOS 18"),
            ],
            "notApplicable": [
                {"scenario": "login", "target": "app", "coordinates": "iPad", "reason": "none"}
            ],
        },
    )

    engines = read_earlier_run("engines", tmp_path)
    devices = read_earlier_run("devices", tmp_path)

    assert engines.cells == (RerunCell("login", engine="firefox"),)
    assert engines.engines == ["firefox"]
    assert engines.target is None
    assert devices.cells == (
        RerunCell("login", coordinates="iPhone SE / iOS 17"),
        RerunCell("login", coordinates="iPad"),
    )


def test_a_fully_passing_run_collects_nothing(tmp_path: Path) -> None:
    _write(tmp_path, "green", {"scenarios": [_entry("a", True), _entry("b", True)]})

    assert read_earlier_run("green", tmp_path).cells == ()


def test_a_run_without_a_manifest_is_refused_naming_the_file(tmp_path: Path) -> None:
    run_dir = tmp_path / "killed"
    (run_dir / "00-a").mkdir(parents=True)
    (run_dir / "00-a" / "result.json").write_text('{"ok": false}', encoding="utf-8")

    with pytest.raises(RerunError, match=r"manifest\.json"):
        read_earlier_run("killed", tmp_path)


@pytest.mark.parametrize("ref", ["../escape", "a/b", "/abs", "", ".hidden"])
def test_a_ref_that_is_not_one_safe_path_segment_is_refused(tmp_path: Path, ref: str) -> None:
    assert not valid_run_id(ref)
    with pytest.raises(RerunError, match="run id or a store URI"):
        read_earlier_run(ref, tmp_path)


def test_a_missing_run_and_a_damaged_manifest_are_refused(tmp_path: Path) -> None:
    (tmp_path / "bad").mkdir()
    (tmp_path / "bad" / "manifest.json").write_text("{not json", encoding="utf-8")
    _write(tmp_path, "odd", {"runId": "odd"})

    with pytest.raises(RerunError, match="no run absent"):
        read_earlier_run("absent", tmp_path)
    with pytest.raises(RerunError, match="not valid JSON"):
        read_earlier_run("bad", tmp_path)
    with pytest.raises(RerunError, match="not a run manifest"):
        read_earlier_run("odd", tmp_path)


def test_a_manifest_mixing_engine_tagged_and_untagged_cells_is_refused(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "mixed",
        {"scenarios": [_entry("a", False, engine="firefox"), _entry("b", False)]},
    )

    with pytest.raises(RerunError, match="engine on some scenarios"):
        read_earlier_run("mixed", tmp_path)


class _Store:
    """An object store that serves reads and fails the test on any write."""

    def __init__(self, objects: dict[str, bytes]) -> None:
        self.objects = objects
        self.read: list[str] = []

    def get_bytes(self, key: str) -> bytes | None:
        self.read.append(key)
        return self.objects.get(key)

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"a rerun must only read the store, but called {name}")


def test_a_store_uri_is_read_without_writing() -> None:
    manifest = json.dumps({"runId": "r9", "scenarios": [_entry("fails", False)]}).encode()
    store = _Store({"runs/r9/manifest.json": manifest, "runs/r9/scenario.yaml": b"- name: fails\n"})

    earlier = read_earlier_run(
        "s3://bucket/runs/r9", Path("unused"), open_store=lambda _uri: (store, "runs/r9/")
    )

    assert earlier.run_id == "r9"
    assert earlier.cells == (RerunCell("fails"),)
    assert earlier.snapshot == "- name: fails\n"
    assert store.read == ["runs/r9/manifest.json", "runs/r9/scenario.yaml"]


def test_a_store_uri_without_a_manifest_or_a_run_id_is_refused() -> None:
    empty = _Store({})

    with pytest.raises(RerunError, match=r"no manifest\.json"):
        read_earlier_run("s3://b/runs/r9", Path("u"), open_store=lambda _uri: (empty, "runs/r9/"))
    with pytest.raises(RerunError, match="names no run"):
        read_earlier_run("s3://b", Path("u"), open_store=lambda _uri: (empty, ""))
    with pytest.raises(RerunError, match="unsupported store URI"):
        read_earlier_run("ftp://b/runs/r9", Path("u"))


# --- selection (BE-0531 unit 2) ---

from bajutsu.common.scenario import Scenario  # noqa: E402
from bajutsu.run.rerun import (  # noqa: E402
    allowed_coordinates,
    changed_definitions,
    engine_indexes,
    select,
    snapshot_hashes,
    unformed_cells,
)


def _s(name: str, stem: str = "", step: str = "ok") -> Scenario:
    s = Scenario.model_validate({"name": name, "steps": [{"tap": {"id": step}}]})
    if stem:
        s.set_source_stem(stem)
    return s


def test_select_keeps_the_scenarios_a_cell_names_and_lists_the_rest_as_not_found() -> None:
    suite = [_s("a"), _s("b"), _s("rows [row 1: u=x]"), _s("rows [row 2: u=y]")]
    cells = [RerunCell("b"), RerunCell("rows [row 2: u=z]"), RerunCell("gone")]

    selection = select(suite, cells)

    assert [s.name for s in selection.scenarios] == ["b"]
    # A row whose values changed is not found: it is never paired with whichever row took its index.
    assert selection.not_found == [RerunCell("rows [row 2: u=z]"), RerunCell("gone")]


def test_select_refuses_a_name_that_matches_two_scenarios_and_names_both() -> None:
    suite = [_s("login", "one"), _s("login", "two"), _s("other")]

    with pytest.raises(RerunError, match=r"login: one\.yaml, two\.yaml"):
        select(suite, [RerunCell("login")])


def test_engine_indexes_give_each_engine_only_its_own_failures() -> None:
    suite = [_s("login"), _s("search")]
    cells = [
        RerunCell("login", engine="firefox"),
        RerunCell("search", engine="webkit"),
        RerunCell("login", engine="webkit"),
    ]

    assert engine_indexes(suite, cells, ["firefox", "webkit"]) == {
        "firefox": [0],
        "webkit": [0, 1],
    }


def test_allowed_coordinates_and_unformed_cells() -> None:
    cells = [
        RerunCell("login", coordinates="SE / 17"),
        RerunCell("login", coordinates="SE / 18"),
        RerunCell("plain"),
    ]

    assert allowed_coordinates(cells) == {"login": {"SE / 17", "SE / 18"}}
    assert unformed_cells(cells, {("login", "SE / 17")}) == [
        RerunCell("login", coordinates="SE / 18")
    ]


def test_a_changed_scenario_is_named_and_an_unchanged_one_is_not() -> None:
    from bajutsu.common.scenario import dump_scenario_file

    earlier = snapshot_hashes(dump_scenario_file([_s("a"), _s("b")]))
    assert earlier is not None

    changed = changed_definitions([_s("a"), _s("b", step="other"), _s("new")], earlier)

    assert changed == ["b"]


def test_a_snapshot_holding_an_empty_scenario_is_still_compared() -> None:
    from bajutsu.common.scenario import dump_scenario_file

    empty = _s("old").model_copy(update={"steps": [], "expect": []})
    earlier = snapshot_hashes(dump_scenario_file([empty, _s("a")]))
    assert earlier is not None

    assert changed_definitions([_s("a", step="other")], earlier) == ["a"]


def test_a_missing_or_unreadable_snapshot_skips_the_comparison() -> None:
    assert snapshot_hashes(None) is None
    assert snapshot_hashes("::: not yaml [") is None
    assert snapshot_hashes("42") is None


def test_the_run_id_is_the_ref_read_not_the_one_a_copied_manifest_claims(tmp_path: Path) -> None:
    _write(tmp_path, "copy", {"runId": "original", "scenarios": [_entry("fails", False)]})

    assert read_earlier_run("copy", tmp_path).run_id == "copy"
