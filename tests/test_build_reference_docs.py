"""Tests for the reference generator (scripts/build_reference_docs.py).

The rendering helpers are pinned on small schemas, and the real build is checked for the properties
the hand-written pages rely on: every model has a section, links resolve, and `--check` detects
drift.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

_MODULE_PATH = Path(__file__).resolve().parent.parent / "scripts" / "build_reference_docs.py"
_spec = importlib.util.spec_from_file_location("build_reference_docs", _MODULE_PATH)
assert _spec and _spec.loader
brd = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = brd
_spec.loader.exec_module(brd)


def test_summary_keeps_the_first_sentence_and_drops_roadmap_citations() -> None:
    assert brd.summary("Tap an element (BE-0123). More detail.\n\nSecond paragraph.") == (
        "Tap an element."
    )
    assert brd.summary("a | b") == "a \\| b"
    assert brd.summary(None) == ""


def test_render_type_covers_the_schema_shapes() -> None:
    pages = {"Tap": "steps"}
    assert brd.render_type({"$ref": "#/$defs/Tap"}, pages, "steps") == "[Tap](#tap)"
    assert brd.render_type({"$ref": "#/$defs/Tap"}, pages, "other") == "[Tap](steps.md#tap)"
    optional = {"anyOf": [{"type": "string"}, {"type": "null"}]}
    assert brd.render_type(optional, pages, "steps") == "string"
    assert brd.render_type({"enum": ["up", "down"]}, pages, "steps") == '`"up"` or `"down"`'
    assert brd.render_type({"const": 1}, pages, "steps") == "`1`"
    listed = {"type": "array", "items": {"type": "number"}}
    assert brd.render_type(listed, pages, "steps") == "list of number"
    pair = {"type": "array", "prefixItems": [{"type": "number"}, {"type": "number"}]}
    assert brd.render_type(pair, pages, "steps") == "[number, number]"
    mapping = {"type": "object", "additionalProperties": {"type": "string"}}
    assert brd.render_type(mapping, pages, "steps") == "map of string to string"
    assert brd.render_type({"type": "object"}, pages, "steps") == "map"
    assert brd.render_type({"type": ["string", "null"]}, pages, "steps") == "string"
    assert brd.render_type({}, pages, "steps") == "any"


def test_render_model_lists_keys_with_required_and_default() -> None:
    schema = {
        "description": "A step.",
        "required": ["on"],
        "properties": {
            "on": {"type": "string"},
            "times": {"type": "integer", "default": 2},
            "note": {"type": "string", "default": None},
        },
    }
    lines = brd.render_model("Tap", schema, {}, "steps")
    assert lines[:3] == ["## Tap", "", "A step."]
    assert "| `on` | string | ✅ |  |  |" in lines
    assert "| `times` | integer |  | `2` |  |" in lines
    assert "| `note` | string |  |  |  |" in lines


def test_a_model_without_keys_states_its_type() -> None:
    assert "Type: string" in brd.render_model("Name", {"type": "string"}, {}, "steps")


def test_assign_pages_gives_each_model_to_the_first_root_that_reaches_it() -> None:
    defs = {
        "A": {"properties": {"b": {"$ref": "#/$defs/B"}}},
        "B": {"properties": {"c": {"items": {"$ref": "#/$defs/C"}}}},
        "C": {},
        "D": {"properties": {"c": {"$ref": "#/$defs/C"}, "a": {"$ref": "#/$defs/A"}}},
    }
    assert brd.assign_pages(defs, {"B": "first", "D": "second"}) == {
        "B": "first",
        "C": "first",
        "D": "second",
        "A": "second",
    }


def test_the_build_documents_every_model_and_its_links_resolve() -> None:
    files = brd.build()
    assert set(files) == {
        "README.md",
        "scenario.md",
        "scenario-steps.md",
        "scenario-assertions.md",
        "config.md",
        "cli.md",
        "capabilities.md",
    }
    headings = {
        name: set(re.findall(r"^## (.+)$", text, re.MULTILINE)) for name, text in files.items()
    }
    assert {"Step", "Swipe"} <= headings["scenario-steps.md"]
    assert "Assertion" in headings["scenario-assertions.md"]
    assert "Scenario" in headings["scenario.md"]
    assert "Config" in headings["config.md"]
    assert "bajutsu run" in headings["cli.md"]
    for name, text in files.items():
        assert "BE-" not in text, name
        for target, fragment in re.findall(r"\]\(([\w.-]*)#([\w-]+)\)", text):
            owner = target or name
            anchors = {brd.anchor(heading) for heading in headings[owner]}
            assert fragment in anchors, f"{name}: broken link {target}#{fragment}"


def test_check_mode_detects_drift_and_stray_files(tmp_path: Path) -> None:
    out = tmp_path / brd.OUT_DIR
    assert brd.main(["--root", str(tmp_path)]) == 0
    assert brd.main(["--check", "--root", str(tmp_path)]) == 0
    (out / "cli.md").write_text("edited by hand\n", encoding="utf-8")
    (out / "stray.md").write_text("x\n", encoding="utf-8")
    assert brd.stale(out, brd.build()) == ["cli.md", "stray.md"]
    assert brd.main(["--check", "--root", str(tmp_path)]) == 1
    assert brd.main(["--root", str(tmp_path)]) == 0
    assert not (out / "stray.md").exists()
