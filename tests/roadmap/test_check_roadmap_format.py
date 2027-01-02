"""Tests for the placeholder-aware roadmap format checker (BE-0149).

The check itself was factored out of ``tests/test_roadmap_format.py`` into
``scripts/check_roadmap_format.py`` so the merge-time allocator can self-validate before pushing to
``main`` without the test toolchain. These tests build throwaway roadmap trees to pin the property
BE-0149 adds: a ``BE-XXXX`` placeholder is checked exactly like a numbered item — the same headings,
the same ``Track`` ban and required ``Progress`` section — closing the gap that let a malformed
placeholder reach ``main`` (as BE-0137/BE-0138 did).
"""

from __future__ import annotations

from pathlib import Path

from _fakes.roadmap import valid_roadmap_item_en as _valid_en
from _fakes.roadmap import valid_roadmap_item_ja as _valid_ja

from scripts.check_roadmap_format import format_problems, unresolved_be_xxxx_references


def _write_item(
    roadmap: Path, id_token: str, slug: str, *, en: str | None = None, ja: str | None = None
) -> Path:
    d = roadmap / f"{id_token}-{slug}"
    d.mkdir(parents=True)
    (d / f"{id_token}-{slug}.md").write_text(en or _valid_en(id_token, slug), encoding="utf-8")
    (d / f"{id_token}-{slug}-ja.md").write_text(ja or _valid_ja(id_token, slug), encoding="utf-8")
    return d


def test_a_valid_placeholder_passes(tmp_path: Path) -> None:
    _write_item(tmp_path, "BE-XXXX", "a-thing")
    assert format_problems(tmp_path) == []


def test_a_valid_numbered_item_passes(tmp_path: Path) -> None:
    _write_item(tmp_path, "BE-0042", "a-thing")
    assert format_problems(tmp_path) == []


def test_placeholder_missing_progress_section_is_caught(tmp_path: Path) -> None:
    en = _valid_en("BE-XXXX", "a-thing").replace("## Progress\n\nTBD\n\n", "")
    _write_item(tmp_path, "BE-XXXX", "a-thing", en=en)
    problems = format_problems(tmp_path)
    assert any("H2 headings must be exactly" in p for p in problems), problems


def test_placeholder_with_retired_track_field_is_caught(tmp_path: Path) -> None:
    en = _valid_en("BE-XXXX", "a-thing").replace(
        "| Status | **Approved** |\n", "| Status | **Approved** |\n| Track | Something |\n"
    )
    _write_item(tmp_path, "BE-XXXX", "a-thing", en=en)
    problems = format_problems(tmp_path)
    assert any("unknown metadata field(s): Track" in p for p in problems), problems


def test_placeholder_with_numbered_title_is_caught(tmp_path: Path) -> None:
    # A placeholder's title must self-reference BE-XXXX, not carry a stray real id.
    en = _valid_en("BE-XXXX", "a-thing").replace(
        "# BE-XXXX — A test item", "# BE-0042 — A test item"
    )
    _write_item(tmp_path, "BE-XXXX", "a-thing", en=en)
    problems = format_problems(tmp_path)
    assert any("missing a '# BE-XXXX — <title>' H1" in p for p in problems), problems


def test_empty_tree_reports_no_items(tmp_path: Path) -> None:
    assert format_problems(tmp_path) == ["no roadmap items found"]


def test_dangling_be_xxxx_reference_in_numbered_item_is_caught(tmp_path: Path) -> None:
    en = _valid_en("BE-0042", "a-thing").replace(
        "## References\n\nTBD\n",
        "## References\n\nSee [BE-XXXX](../BE-XXXX-other/BE-XXXX-other.md)\n",
    )
    _write_item(tmp_path, "BE-0042", "a-thing", en=en)
    problems = unresolved_be_xxxx_references(tmp_path)
    assert any("BE-XXXX-other" in p for p in problems), problems


def test_placeholder_self_reference_is_exempt(tmp_path: Path) -> None:
    # A placeholder's own files self-reference BE-XXXX (header link, Proposal metadata) — legitimate
    # until CI numbers it, so they must not trip the unresolved-reference check.
    _write_item(tmp_path, "BE-XXXX", "a-thing")
    assert unresolved_be_xxxx_references(tmp_path) == []


def _rejected(en: str, ja: str) -> tuple[str, str]:
    return (
        en.replace("**Approved**", "**Rejected**"),
        ja.replace("**承認済み**", "**却下**"),
    )


def test_rejected_item_without_a_reason_banner_is_caught(tmp_path: Path) -> None:
    en, ja = _rejected(_valid_en("BE-0042", "a-thing"), _valid_ja("BE-0042", "a-thing"))
    _write_item(tmp_path, "BE-0042", "a-thing", en=en, ja=ja)
    problems = format_problems(tmp_path)
    assert any(p.startswith("BE-0042: a rejected item must open") for p in problems)
    assert any(p.startswith("BE-0042-ja: a rejected item must open") for p in problems)


def test_rejected_banner_with_no_reason_line_is_caught(tmp_path: Path) -> None:
    en, ja = _rejected(_valid_en("BE-0042", "a-thing"), _valid_ja("BE-0042", "a-thing"))
    en = en.replace("## Introduction\n\nTBD", "## Introduction\n\n> **Rejected.**\n\nTBD")
    ja = ja.replace("## はじめに\n\nTBD", "## はじめに\n\n> **却下。**\n\nTBD")
    _write_item(tmp_path, "BE-0042", "a-thing", en=en, ja=ja)
    assert len([p for p in format_problems(tmp_path) if "rejected item" in p]) == 2


def test_rejected_banner_with_an_empty_continuation_is_caught(tmp_path: Path) -> None:
    en, ja = _rejected(_valid_en("BE-0042", "a-thing"), _valid_ja("BE-0042", "a-thing"))
    en = en.replace("## Introduction\n\nTBD", "## Introduction\n\n> **Rejected.**\n>\n\nTBD")
    ja = ja.replace("## はじめに\n\nTBD", "## はじめに\n\n> **却下。**\n>\n\nTBD")
    _write_item(tmp_path, "BE-0042", "a-thing", en=en, ja=ja)
    assert len([p for p in format_problems(tmp_path) if "rejected item" in p]) == 2


def test_rejected_banner_after_a_fenced_heading_is_found(tmp_path: Path) -> None:
    en, ja = _rejected(_valid_en("BE-0042", "a-thing"), _valid_ja("BE-0042", "a-thing"))
    banner = "> **Rejected — superseded.**\n> Another item covers it."
    en = en.replace(
        "## Introduction\n\nTBD",
        f"## Introduction\n\n{banner}\n\n```\n## Introduction\n```",
    )
    ja = ja.replace(
        "## はじめに\n\nTBD", "## はじめに\n\n> **却下。置き換えです。**\n> 別の項目です。"
    )
    _write_item(tmp_path, "BE-0042", "a-thing", en=en, ja=ja)
    assert format_problems(tmp_path) == []


def test_rejected_item_with_a_reason_banner_passes(tmp_path: Path) -> None:
    en, ja = _rejected(_valid_en("BE-0042", "a-thing"), _valid_ja("BE-0042", "a-thing"))
    en = en.replace(
        "## Introduction\n\nTBD",
        "## Introduction\n\n> **Rejected — superseded.**\n> Another item covers it.\n\nTBD",
    )
    ja = ja.replace(
        "## はじめに\n\nTBD",
        "## はじめに\n\n> **却下。置き換えられました。**\n> 別の項目が扱います。\n\nTBD",
    )
    _write_item(tmp_path, "BE-0042", "a-thing", en=en, ja=ja)
    assert format_problems(tmp_path) == []


def test_a_percent_encoded_tracking_link_passes(tmp_path: Path) -> None:
    # `proposals.py new` writes the search query percent-encoded; it names the same search.
    plus = "is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+%22BE-XXXX%22"
    encoded = "is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-XXXX%22"
    en = _valid_en("BE-XXXX", "a-thing").replace('+"BE-XXXX")', "+%22BE-XXXX%22)")
    en = en.replace(plus, encoded)
    _write_item(tmp_path, "BE-XXXX", "a-thing", en=en)
    assert encoded in (tmp_path / "BE-XXXX-a-thing" / "BE-XXXX-a-thing.md").read_text()
    assert format_problems(tmp_path) == []
