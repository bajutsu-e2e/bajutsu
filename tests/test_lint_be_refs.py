"""Tests for the bare roadmap-id check (scripts/lint_be_refs.py)."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

_MODULE_PATH = Path(__file__).resolve().parent.parent / "scripts" / "lint_be_refs.py"
sys.path.insert(0, str(_MODULE_PATH.parent))
_spec = importlib.util.spec_from_file_location("lint_be_refs", _MODULE_PATH)
assert _spec and _spec.loader
lb = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = lb
_spec.loader.exec_module(lb)


def _repo(tmp_path: Path, files: dict[str, str]) -> Path:
    """A git repository with items BE-0001 and BE-0002 plus *files*, all tracked."""
    for slug in ("BE-0001-first", "BE-0002-second"):
        for suffix in (".md", "-ja.md"):
            path = tmp_path / "roadmaps" / slug / f"{slug}{suffix}"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"# {slug[:7]} — title\n", encoding="utf-8")
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
    return tmp_path


def test_bare_id_in_prose_is_reported(tmp_path: Path) -> None:
    repo = _repo(tmp_path, {"README.md": "Intro.\n\nSee BE-0001 here.\n"})
    found = lb.run(repo, fix=False)
    assert [(f.path.as_posix(), f.line, f.ref) for f in found] == [("README.md", 3, "BE-0001")]


def test_linked_code_fenced_and_placeholder_ids_pass(tmp_path: Path) -> None:
    text = (
        "[BE-0001](roadmaps/BE-0001-first/BE-0001-first.md)\n"
        "[the item\nspanning BE-0002 lines](roadmaps/BE-0002-second/BE-0002-second.md)\n"
        "`bajutsu --be BE-0001` and BE-XXXX and BE-NNNN and `BE-9999`\n"
        "```\nBE-0001\n```\n"
    )
    assert lb.run(_repo(tmp_path, {"README.md": text}), fix=False) == []


def test_unknown_id_in_prose_is_unfixable(tmp_path: Path) -> None:
    repo = _repo(tmp_path, {"README.md": "Cites BE-7777.\n"})
    found = lb.run(repo, fix=True)
    assert [(f.ref, f.resolvable) for f in found] == [("BE-7777", False)]
    assert (repo / "README.md").read_text(encoding="utf-8") == "Cites BE-7777.\n"


def test_fix_links_bare_ids_in_the_pages_language(tmp_path: Path) -> None:
    files = {"demos/A.md": "Uses BE-0002 and `BE-0001`.\n", "demos/A-ja.md": "BE-0002 を使う。\n"}
    repo = _repo(tmp_path, files)
    assert lb.run(repo, fix=True) == []
    assert (repo / "demos/A.md").read_text(encoding="utf-8") == (
        "Uses [BE-0002](../roadmaps/BE-0002-second/BE-0002-second.md)"
        " and [`BE-0001`](../roadmaps/BE-0001-first/BE-0001-first.md).\n"
    )
    assert "(../roadmaps/BE-0002-second/BE-0002-second-ja.md)" in (
        repo / "demos/A-ja.md"
    ).read_text(encoding="utf-8")
    assert lb.run(repo, fix=False) == []


def test_item_may_name_itself_and_docs_are_skipped(tmp_path: Path) -> None:
    files = {
        "roadmaps/BE-0001-first/NOTE.md": "This is BE-0001 itself, and BE-0002 too.\n",
        "docs/page.md": "BE-0001\n",
    }
    found = lb.run(_repo(tmp_path, files), fix=False)
    assert [(f.path.name, f.ref) for f in found] == [("NOTE.md", "BE-0002")]


def test_reference_style_links_are_left_alone(tmp_path: Path) -> None:
    text = (
        "Full [BE-0001][first], collapsed [BE-0002][], shortcut [BE-0001].\n\n"
        "[first]: roadmaps/BE-0001-first/BE-0001-first.md\n"
        "[BE-0002]: roadmaps/BE-0002-second/BE-0002-second.md\n"
        "[BE-0001]: roadmaps/BE-0001-first/BE-0001-first.md\n"
    )
    repo = _repo(tmp_path, {"README.md": text})
    assert lb.run(repo, fix=True) == []
    assert (repo / "README.md").read_text(encoding="utf-8") == text


def test_ids_touching_cjk_text_and_following_a_url_are_found(tmp_path: Path) -> None:
    text = (
        "BE-0001より前、BE-0002の件。\n"
        "（[PR](https://example.com/pull/1)）とBE-0001 と https://example.com/x)BE-0002\n"
    )
    found = lb.run(_repo(tmp_path, {"README.md": text}), fix=False)
    assert [(f.line, f.ref) for f in found] == [
        (1, "BE-0001"),
        (1, "BE-0002"),
        (2, "BE-0001"),
        (2, "BE-0002"),
    ]


def test_id_inside_a_longer_slug_or_number_is_not_an_id(tmp_path: Path) -> None:
    text = "See BE-0001-first, XBE-0001, and BE-00012.\n"
    assert lb.run(_repo(tmp_path, {"README.md": text}), fix=False) == []


def test_japanese_punctuation_ends_a_bare_url(tmp_path: Path) -> None:
    text = (
        "詳細は https://example.com/docs。BE-0001を参照。\n「https://example.com/x」BE-0002も。\n"
    )
    found = lb.run(_repo(tmp_path, {"README.md": text}), fix=False)
    assert [(f.line, f.ref) for f in found] == [(1, "BE-0001"), (2, "BE-0002")]


def test_undefined_literal_brackets_are_replaced_not_nested(tmp_path: Path) -> None:
    repo = _repo(tmp_path, {"README.md": "Android ([BE-0001]) and [`BE-0002`].\n"})
    assert lb.run(repo, fix=True) == []
    assert (repo / "README.md").read_text(encoding="utf-8") == (
        "Android ([BE-0001](roadmaps/BE-0001-first/BE-0001-first.md))"
        " and [`BE-0002`](roadmaps/BE-0002-second/BE-0002-second.md).\n"
    )


def test_bagu_generated_files_are_skipped(tmp_path: Path) -> None:
    # A kit template may show an example id; the fix belongs in .bagu/ext/, which stays covered.
    files = {
        ".bagu/lock.json": '{"version": "0.1.0", "files": {"skills/x/SKILL.md": {}}}\n',
        "skills/x/SKILL.md": "An example: BE-0001.\n",
        ".bagu/ext/x/point.md": "Cites BE-0002.\n",
    }
    found = lb.run(_repo(tmp_path, files), fix=False)
    assert [(f.path.as_posix(), f.ref) for f in found] == [(".bagu/ext/x/point.md", "BE-0002")]
