"""Tests for the documentation rule check (scripts/lint_docs.py).

Each rule in docs/AGENTS.md marked as gated gets one failing fixture and the clean tree gets none,
so a rule cannot stop firing without a test noticing.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_MODULE_PATH = Path(__file__).resolve().parent.parent / "scripts" / "lint_docs.py"
_spec = importlib.util.spec_from_file_location("lint_docs", _MODULE_PATH)
assert _spec and _spec.loader
ld = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = ld
_spec.loader.exec_module(ld)

_PAGE = "# Title\n\nWhat the page covers.\n"


def _repo(tmp_path: Path, pages: dict[str, str], nav: list[str] | None = None) -> Path:
    """A repository holding *pages* under docs/, with every page in the nav unless *nav* is given."""
    for name, text in pages.items():
        path = tmp_path / "docs" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    entries = pages if nav is None else nav
    if "README.md" not in pages:
        index = "# Docs\n\nIndex.\n\n" + "".join(f"- [{n}]({n})\n" for n in pages if "/" not in n)
        (tmp_path / "docs" / "README.md").write_text(index, encoding="utf-8")
        entries = [*entries, "README.md"]
    lines = ["site_name: x", "nav:", *(f"  - T: {name}" for name in entries), "extra: {}"]
    (tmp_path / "mkdocs.yml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return tmp_path


def _messages(root: Path) -> list[str]:
    return [finding.message for finding in ld.lint(root)]


def test_a_clean_page_has_no_findings(tmp_path: Path) -> None:
    assert ld.lint(_repo(tmp_path, {"index.md": _PAGE})) == []


def test_a_roadmap_id_is_reported_even_inside_a_code_fence(tmp_path: Path) -> None:
    page = _PAGE + "\n```yaml\n# BE-0123\n```\n"
    assert any("BE-0123" in m for m in _messages(_repo(tmp_path, {"index.md": page})))


def test_history_wording_is_reported_in_prose_only(tmp_path: Path) -> None:
    page = _PAGE + "\nThe key was renamed.\n\n```text\nno longer here\n```\n"
    messages = _messages(_repo(tmp_path, {"index.md": page}))
    assert any("was renamed" in m for m in messages)
    assert not any("no longer" in m for m in messages)


def test_a_page_over_the_line_budget_is_reported(tmp_path: Path) -> None:
    page = _PAGE + "\n" + "- item\n" * ld.MAX_LINES
    assert any("split the page" in m for m in _messages(_repo(tmp_path, {"index.md": page})))


def test_a_page_needs_a_title_and_a_summary(tmp_path: Path) -> None:
    root = _repo(tmp_path, {"a.md": "Text first.\n", "b.md": "# Title\n\n## Section\n"})
    messages = _messages(root)
    assert any("must open with" in m for m in messages)
    assert any("summary paragraph" in m for m in messages)


def test_reference_and_internals_pages_need_a_references_list(tmp_path: Path) -> None:
    (tmp_path / "bajutsu").mkdir()
    with_source = _PAGE + "\n## References\n\n- [code](../../bajutsu)\n"
    root = _repo(tmp_path, {"reference/a.md": _PAGE, "internals/b.md": with_source})
    findings = [f for f in ld.lint(root) if "References" in f.message]
    assert [f.path.name for f in findings] == ["a.md"]


def test_a_backticked_repository_path_must_exist(tmp_path: Path) -> None:
    (tmp_path / "bajutsu").mkdir()
    page = _PAGE + "\nSee `bajutsu/` and `bajutsu/missing.py` and `runs/x.json`.\n"
    messages = _messages(_repo(tmp_path, {"index.md": page}))
    assert [m for m in messages if "path does not exist" in m] == [
        "path does not exist: bajutsu/missing.py"
    ]


def test_a_relative_link_must_resolve(tmp_path: Path) -> None:
    page = _PAGE + "\n[ok](other.md#part) [web](https://example.com) [bad](gone.md)\n"
    messages = _messages(_repo(tmp_path, {"index.md": page, "other.md": _PAGE}))
    assert [m for m in messages if "link target" in m] == ["link target does not exist: gone.md"]


def test_a_link_to_the_build_only_dashboard_is_allowed(tmp_path: Path) -> None:
    page = _PAGE + "\n[status](api/roadmap.md)\n"
    assert ld.lint(_repo(tmp_path, {"index.md": page})) == []


def test_a_page_missing_from_the_nav_and_a_nav_entry_without_a_page(tmp_path: Path) -> None:
    root = _repo(tmp_path, {"index.md": _PAGE, "orphan.md": _PAGE}, nav=["index.md", "gone.md"])
    messages = _messages(root)
    assert "page is not in the mkdocs.yml nav" in messages
    assert "nav entry has no page: gone.md" in messages


def test_generated_pages_skip_content_rules_but_need_the_nav(tmp_path: Path) -> None:
    root = _repo(tmp_path, {"index.md": _PAGE, "reference/generated/x.md": "BE-0001\n"})
    assert ld.lint(root) == []


def test_folder_notes_are_not_site_pages(tmp_path: Path) -> None:
    root = _repo(tmp_path, {"index.md": _PAGE}, nav=["index.md"])
    (root / "docs" / "AGENTS.md").write_text("no title, BE-0001\n", encoding="utf-8")
    assert ld.lint(root) == []


def test_root_documents_follow_the_content_rules(tmp_path: Path) -> None:
    root = _repo(tmp_path, {"index.md": _PAGE})
    (root / "README.md").write_text("Intro, formerly else. [x](docs/none.md)\n", encoding="utf-8")
    messages = _messages(root)
    assert any("formerly" in m for m in messages)
    assert "link target does not exist: docs/none.md" in messages


def test_main_prints_findings_and_exits_non_zero(tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    root = _repo(tmp_path, {"index.md": "no title\n"})
    assert ld.main(["--root", str(root)]) == 1
    assert "docs/index.md:1:" in capsys.readouterr().out
    assert ld.main(["--root", str(_repo(tmp_path / "ok", {"index.md": _PAGE}))]) == 0


def test_the_built_dashboard_page_is_not_checked(tmp_path: Path) -> None:
    root = _repo(tmp_path, {"index.md": _PAGE, "api/roadmap.md": "BE-0123 was renamed\n"})
    assert ld.lint(root) == []


def test_a_dead_link_in_other_markdown_is_reported(tmp_path: Path) -> None:
    root = _repo(tmp_path, {"index.md": _PAGE})
    note = root / "demos" / "tour" / "README.md"
    note.parent.mkdir(parents=True)
    note.write_text("[gone](../missing.py) [ok](../tour)\n", encoding="utf-8")
    skipped = root / "node_modules" / "pkg" / "README.md"
    skipped.parent.mkdir(parents=True)
    skipped.write_text("[gone](missing.md)\n", encoding="utf-8")
    messages = _messages(root)
    assert messages == ["link target does not exist: ../missing.py"]


@pytest.mark.parametrize(
    "tree",
    ["demos/app/build/dd", ".build/checkouts", ".build-control-channel/checkouts", "DerivedData/x"],
)
def test_markdown_in_a_local_build_tree_is_not_checked(tmp_path: Path, tree: str) -> None:
    root = _repo(tmp_path, {"index.md": _PAGE})
    vendored = root / tree / "pkg" / "README.md"
    vendored.parent.mkdir(parents=True)
    vendored.write_text("[gone](missing.md)\n", encoding="utf-8")
    assert ld.lint(root) == []


def test_bagu_templates_are_not_link_checked_but_rendered_files_are(tmp_path: Path) -> None:
    """A template's or an extension fragment's links resolve only where `sync` renders it, so only
    the rendered file counts; the kit's other project files are checked where they sit."""
    root = _repo(tmp_path, {"index.md": _PAGE})
    template = root / ".bagu" / "templates" / "skills" / "x" / "SKILL.md"
    template.parent.mkdir(parents=True)
    template.write_text("[up](../document-writing/SKILL.md)\n", encoding="utf-8")
    ext = root / ".bagu" / "ext" / "docs-agents" / "intro.md"
    ext.parent.mkdir(parents=True)
    ext.write_text("[rendered](../roadmaps/AGENTS.md)\n", encoding="utf-8")
    lenses = root / ".bagu" / "review" / "lenses.md"
    lenses.parent.mkdir(parents=True)
    lenses.write_text("[gone](missing.md)\n", encoding="utf-8")
    assert _messages(root) == ["link target does not exist: missing.md"]


def test_link_syntax_inside_a_code_span_is_not_a_link(tmp_path: Path) -> None:
    page = _PAGE + "\nWrite `[text](../missing.md)` to link.\n"
    assert ld.lint(_repo(tmp_path, {"index.md": page})) == []


def test_a_table_with_marks_needs_a_legend_above_it(tmp_path: Path) -> None:
    table = "| A | B |\n|---|---|\n| x | ✅ |\n| y | ❌ |\n"
    bare = _repo(tmp_path / "bare", {"index.md": _PAGE + "\n" + table})
    assert sum("without a legend" in m for m in _messages(bare)) == 2
    legend = _PAGE + "\n✅ yes, ❌ no.\n\n" + table
    assert ld.lint(_repo(tmp_path / "legend", {"index.md": legend})) == []


def test_a_folder_without_an_index_is_reported(tmp_path: Path) -> None:
    root = _repo(
        tmp_path, {"index.md": _PAGE, "sub/a.md": _PAGE}, nav=["index.md", "README.md", "sub/a.md"]
    )
    assert any("folder has no README.md index" in m for m in _messages(root))


def test_an_index_missing_a_sibling_page_is_reported(tmp_path: Path) -> None:
    root = _repo(tmp_path, {"index.md": _PAGE, "other.md": _PAGE})
    (root / "docs" / "README.md").write_text(
        "# Docs\n\nIndex.\n\n- [x](index.md)\n", encoding="utf-8"
    )
    assert any("index does not link other.md" in m for m in _messages(root))


def test_a_previous_tables_rows_are_not_a_legend(tmp_path: Path) -> None:
    page = _PAGE + "\n✅ yes.\n\n| a |\n|---|\n| ✅ |\n\n| b |\n|---|\n| ✅ |\n"
    assert any("without a legend" in m for m in _messages(_repo(tmp_path, {"index.md": page})))


def test_only_a_closing_references_section_leaves_the_line_budget(tmp_path: Path) -> None:
    refs = "\n## References\n\n- [x](index.md)\n"
    closing = _PAGE + refs + "- [y](index.md)\n" * ld.MAX_LINES
    trailing = _PAGE + refs + "\n## More\n\n" + "- item\n" * ld.MAX_LINES
    assert not any("exceeds" in m for m in _messages(_repo(tmp_path / "a", {"index.md": closing})))
    assert any("exceeds" in m for m in _messages(_repo(tmp_path / "b", {"index.md": trailing})))
