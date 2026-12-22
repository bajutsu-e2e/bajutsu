"""Tests for .github/actions/post-evidence/static_report.py, the script-free HTML run page."""

from __future__ import annotations

import base64
import importlib.util
import json
import runpy
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

_ACTION = Path(__file__).resolve().parent.parent / ".github/actions/post-evidence"


def _load(name: str) -> ModuleType:
    # The script imports its siblings by name, as it does when the action runs it.
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, _ACTION / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


pe = _load("post_evidence")
_load("pr_artifact")
static_report = _load("static_report")


def _scenario(name: str, ok: bool, step_ok: bool, shot: str, failure: str = "") -> dict[str, Any]:
    step = {
        "index": 0,
        "action": "tap",
        "ok": step_ok,
        "reason": "" if step_ok else "<no element>",
        "duration_s": 0.5,
        "actuations": [{"target": "home.button"}],
        "artifacts": [{"kind": "screenshot", "name": shot}],
    }
    return {"scenario": name, "ok": ok, "failure": failure, "steps": [step]}


def _run(tmp_path: Path, scenarios: list[dict[str, Any]]) -> Any:
    for index, scenario in enumerate(scenarios):
        shot = tmp_path / scenario["steps"][0]["artifacts"][0]["name"]
        shot.write_bytes(f"png-{index}".encode())
    manifest = {"schemaVersion": 1, "scenarios": scenarios}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return pe.load_runs(tmp_path)


def test_failed_scenarios_come_first_and_open(tmp_path: Path) -> None:
    page = static_report.render(
        _run(
            tmp_path,
            [
                _scenario("passes", True, True, "a.png"),
                _scenario("breaks", False, False, "b.png"),
            ],
        )
    )
    assert page.index("breaks") < page.index("passes")
    assert '<details class="ng" open>' in page
    assert "&lt;no element&gt;" in page
    assert "Screen at the failed step" in page
    assert "<script" not in page


def test_screenshot_is_inlined(tmp_path: Path) -> None:
    page = static_report.render(_run(tmp_path, [_scenario("passes", True, True, "a.png")]))
    assert base64.b64encode(b"png-0").decode() in page


def test_failed_expect_shows_the_last_screen(tmp_path: Path) -> None:
    scenario = _scenario("expects", False, True, "a.png", failure="expect: wrong")
    page = static_report.render(_run(tmp_path, [scenario]))
    assert "expect: wrong" in page
    assert "Last screen" in page


def test_screenshot_over_budget_is_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(static_report, "MAX_PAGE_BYTES", 0)
    page = static_report.render(_run(tmp_path, [_scenario("passes", True, True, "a.png")]))
    assert "Screenshot omitted: a.png" in page
    assert "data:image" not in page


def test_script_entry_writes_the_page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _run(tmp_path, [_scenario("passes", True, True, "a.png")])
    output = tmp_path / "page.html"
    monkeypatch.setattr(sys, "argv", ["static_report.py", str(tmp_path), str(output)])
    runpy.run_path(str(_ACTION / "static_report.py"), run_name="__main__")
    assert "passes" in output.read_text(encoding="utf-8")


def test_unfinished_run_says_incomplete(tmp_path: Path) -> None:
    result = tmp_path / "s0" / "result.json"
    result.parent.mkdir()
    result.write_text(json.dumps({"scenario": {"scenario": "half", "ok": True}}), encoding="utf-8")
    page = static_report.render(pe.load_runs(tmp_path))
    assert "incomplete" in page
    assert "has no manifest.json" in page


def test_unreadable_schema_is_named(tmp_path: Path) -> None:
    manifest = {"schemaVersion": 0, "scenarios": [{"scenario": "old", "ok": True}]}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    page = static_report.render(pe.load_runs(tmp_path))
    assert "incomplete" in page
    assert "unsupported manifest schema" in page


def test_no_results_says_incomplete(tmp_path: Path) -> None:
    page = static_report.render(pe.load_runs(tmp_path))
    assert "incomplete" in page
    assert "No results found" in page
