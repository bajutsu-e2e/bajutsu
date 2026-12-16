"""Tests for the roadmap metadata loader (scripts/build_roadmap_index.py).

The loader reads each BE item's own metadata into a plain in-memory model — consumed by the roadmap
dashboard generator and a handful of other roadmap tools. These tests pin the pure pieces — metadata
parsing, status-to-bucket classification, and duplicate-id detection — plus loading the real,
committed roadmap tree end to end.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

_MODULE_PATH = Path(__file__).resolve().parent.parent / "scripts" / "build_roadmap_index.py"
_spec = importlib.util.spec_from_file_location("build_roadmap_index", _MODULE_PATH)
assert _spec and _spec.loader
bri = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = bri  # let dataclass resolve annotations during exec
_spec.loader.exec_module(bri)


EN_FILE = """\
**English** · [日本語](BE-0029-visual-regression-assertions-ja.md)

# BE-0029 — Visual-regression assertions

* Proposal: [BE-0029](BE-0029-visual-regression-assertions.md)
* Status: **Implemented**
* Topic: Verification & coverage
* Origin: Both

## Introduction
"""

JA_FILE = """\
[English](BE-0029-visual-regression-assertions.md) · **日本語**

# BE-0029 — ビジュアル回帰アサーション

* 提案: [BE-0029](BE-0029-visual-regression-assertions-ja.md)
* 状態: **実装済み**
* トピック: 検証とカバレッジ
* 由来: 両社

## はじめに
"""


FENCED_EN_FILE = """\
**English** · [日本語](BE-0029-visual-regression-assertions-ja.md)

# BE-0029 — Visual-regression assertions

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0029](BE-0029-visual-regression-assertions.md) |
| Status | **Implemented** |
| Topic | Verification & coverage |
| Origin | Both |
<!-- /BE-METADATA -->

## Detailed design

A same-shaped table in the body must not be read as metadata:

| Field | Value |
|---|---|
| Status | not-metadata |
"""


def test_parse_metadata_reads_fenced_table() -> None:
    title, fields = bri.parse_metadata(FENCED_EN_FILE)
    assert title == "Visual-regression assertions"
    # The fenced data rows are read; the header row and the body table are not.
    assert fields["Status"] == "Implemented"
    assert fields["Topic"] == "Verification & coverage"
    assert fields["Origin"] == "Both"
    assert "Field" not in fields


def test_parse_metadata_reads_title_and_fields() -> None:
    title, fields = bri.parse_metadata(EN_FILE)
    assert title == "Visual-regression assertions"
    assert fields["Status"] == "Implemented"
    assert fields["Topic"] == "Verification & coverage"
    assert fields["Origin"] == "Both"


def test_parse_metadata_japanese_fields() -> None:
    title, fields = bri.parse_metadata(JA_FILE)
    assert title == "ビジュアル回帰アサーション"
    assert fields["状態"] == "実装済み"
    assert fields["由来"] == "両社"


def test_bucket_derives_classification_from_status() -> None:
    # Status is the lone lifecycle field; the bucket is derived from it, not a hand-set Track
    # (retired in BE-0078) — so folder and bucket can never disagree.
    assert bri.bucket("Implemented") == "Implemented"
    assert bri.bucket("In progress") == "In progress"
    assert bri.bucket("Approved") == "Approved"
    assert bri.bucket("Deferred") == "Deferred"
    assert bri.bucket("Rejected") == "Rejected"


def test_bucket_rejects_unknown_status() -> None:
    with pytest.raises(ValueError, match="unknown status"):
        bri.bucket("Something else")


def test_tracking_issue_url_is_a_pure_function_of_the_id() -> None:
    url = bri.tracking_issue_url("BE-0139")
    assert url.startswith("https://github.com/bajutsu-e2e/bajutsu/issues")
    assert "roadmap-tracking" in url
    assert "BE-0139" in url


def test_duplicate_ids_flags_collisions(tmp_path: Path) -> None:
    """duplicate_ids reports any BE number shared by two item directories."""
    roadmap = tmp_path / "roadmaps"
    for name in ("BE-0045-foo", "BE-0045-bar", "BE-0046-baz"):
        (roadmap / name).mkdir(parents=True)
    dupes = bri.duplicate_ids(roadmap)
    assert set(dupes) == {"BE-0045"}
    assert sorted(dupes["BE-0045"]) == ["BE-0045-bar", "BE-0045-foo"]


def test_load_items_rejects_duplicate_ids(tmp_path: Path) -> None:
    """The loader refuses a tree with a duplicate id instead of loading two items for it."""
    roadmap = tmp_path / "roadmaps"
    for name in ("BE-0045-foo", "BE-0045-bar"):
        (roadmap / name).mkdir(parents=True)
    with pytest.raises(ValueError, match="duplicate BE IDs"):
        bri.load_items(roadmap)


def test_no_duplicate_be_ids() -> None:
    """The gate: no two roadmap items share a BE id (IDs are unique and permanent)."""
    roadmap = Path(__file__).resolve().parent.parent / "roadmaps"
    assert bri.duplicate_ids(roadmap) == {}, "duplicate BE IDs found in roadmaps/"


def test_load_items_loads_the_committed_roadmap_tree() -> None:
    """The gate: every committed item parses, and its Topic is one of the known topics (BE-0074)."""
    roadmap = Path(__file__).resolve().parent.parent / "roadmaps"
    items = bri.load_items(roadmap)
    assert items, "expected at least one roadmap item"
    for item in items:
        assert item.bucket in dict(bri.BUCKETS)
        assert item.topic in bri.KNOWN_TOPICS
        assert "en" in item.by_lang and "ja" in item.by_lang
        # Every committed item's English file opens with an "## Introduction" section, so every
        # loaded item carries a non-empty summary.
        assert item.summary, f"{item.id} loaded with no summary"


ITEM = "BE-0029-visual-regression-assertions"


def _git(repo: Path, *args: str, date: str = "2026-01-01T00:00:00+00:00") -> None:
    env = {**os.environ, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
    subprocess.run(["git", *args], cwd=repo, env=env, check=True, capture_output=True)


@pytest.fixture
def roadmap_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty Git repository with a throwaway identity."""
    # The pre-push hook exports GIT_DIR and friends, which would point these calls at the outer repo.
    for var in [k for k in os.environ if k.startswith("GIT_")]:
        monkeypatch.delenv(var)
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "config", "user.email", "t@example.com")
    _git(tmp_path, "config", "user.name", "t")
    _git(tmp_path, "config", "commit.gpgsign", "false")
    return tmp_path


def _commit_item(repo: Path, name: str, date: str, **texts: str) -> None:
    """Write an item's files (keyed ``en`` / ``ja``) and commit the whole tree at ``date``."""
    item = repo / "roadmaps" / name
    item.mkdir(parents=True, exist_ok=True)
    for code, text in texts.items():
        (item / f"{name}{'-ja' if code == 'ja' else ''}.md").write_text(text, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "c", date=date)


def test_git_dates_combines_both_files_and_normalises_to_utc(roadmap_repo: Path) -> None:
    """created/updated are the oldest/newest commit across both files, every stamp in UTC (BE-0311).

    19:30+09:00 is 10:30Z, earlier than the 12:00Z stamp the same day, so comparing the raw strings
    would pick the wrong ``created``.
    """
    _commit_item(roadmap_repo, ITEM, "2026-07-10T19:30:00+09:00", en=EN_FILE)
    _commit_item(roadmap_repo, ITEM, "2026-07-10T12:00:00+00:00", ja=JA_FILE)
    _commit_item(roadmap_repo, ITEM, "2026-07-20T12:00:00+00:00", ja=JA_FILE + "fix\n")
    assert bri._git_dates(roadmap_repo / "roadmaps") == {
        ITEM: ("2026-07-10T10:30:00+00:00", "2026-07-20T12:00:00+00:00")
    }


def test_git_dates_follows_renames_back_to_the_first_commit(roadmap_repo: Path) -> None:
    """An item keeps its creation date across a move into ``roadmaps/`` and its id allocation."""
    draft = roadmap_repo / "docs" / "draft.md"
    draft.parent.mkdir()
    draft.write_text(EN_FILE, encoding="utf-8")
    _git(roadmap_repo, "add", "-A")
    _git(roadmap_repo, "commit", "-q", "-m", "c", date="2026-07-01T00:00:00+00:00")

    placeholder = "BE-XXXX-visual-regression-assertions"
    draft.unlink()
    _commit_item(roadmap_repo, placeholder, "2026-07-02T00:00:00+00:00", en=EN_FILE)
    shutil.rmtree(roadmap_repo / "roadmaps" / placeholder)
    _commit_item(roadmap_repo, ITEM, "2026-07-03T00:00:00+00:00", en=EN_FILE)
    assert bri._git_dates(roadmap_repo / "roadmaps") == {
        ITEM: ("2026-07-01T00:00:00+00:00", "2026-07-03T00:00:00+00:00")
    }


def test_file_stamps_keeps_the_history_two_files_share() -> None:
    """Two files renamed from one name both keep the commits made under it."""
    log = (
        "@2026-07-03T00:00:00+00:00\n\nR100\told.md\ta.md\n"
        "@2026-07-02T00:00:00+00:00\n\nR100\told.md\tb.md\n"
        "@2026-07-01T00:00:00+00:00\n\nA\told.md\n"
    )
    assert bri._file_stamps(log, ["a.md", "b.md"]) == {
        "a.md": ["2026-07-03T00:00:00+00:00", "2026-07-01T00:00:00+00:00"],
        "b.md": ["2026-07-02T00:00:00+00:00", "2026-07-01T00:00:00+00:00"],
    }


def test_file_stamps_keeps_the_first_add_of_a_restored_file() -> None:
    """A file deleted and added back still dates from its first add."""
    log = (
        "@2026-07-03T00:00:00+00:00\n\nA\ta.md\n"
        "@2026-07-02T00:00:00+00:00\n\nD\ta.md\n"
        "@2026-07-01T00:00:00+00:00\n\nA\ta.md\n"
    )
    assert min(bri._file_stamps(log, ["a.md"])["a.md"]) == "2026-07-01T00:00:00+00:00"


def test_git_dates_ignores_a_relative_diff_config(roadmap_repo: Path) -> None:
    """``diff.relative`` in a user's config must not leave every item dateless."""
    _git(roadmap_repo, "config", "diff.relative", "true")
    _commit_item(roadmap_repo, ITEM, "2026-07-10T00:00:00+00:00", en=EN_FILE)
    assert set(bri._git_dates(roadmap_repo / "roadmaps")) == {ITEM}


def test_git_dates_omits_an_uncommitted_item(roadmap_repo: Path) -> None:
    """An item with no commits yields no invented date, and leaves the others theirs."""
    _commit_item(roadmap_repo, ITEM, "2026-07-10T00:00:00+00:00", en=EN_FILE)
    (roadmap_repo / "roadmaps" / "BE-0030-uncommitted").mkdir()
    assert set(bri._git_dates(roadmap_repo / "roadmaps")) == {ITEM}


def test_git_dates_is_empty_when_git_fails(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A failing ``git`` renders the dashboard dateless rather than crashing it."""
    failed = subprocess.CompletedProcess(["git"], returncode=128, stdout="", stderr="fatal")
    monkeypatch.setattr(subprocess, "run", lambda *_a, **_k: failed)
    assert bri._git_dates(tmp_path) == {}


def test_git_dates_survives_missing_git(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No ``git`` on PATH is tolerated: the dashboard renders dateless rather than crashing."""

    def boom(*_a: Any, **_k: Any) -> None:
        raise FileNotFoundError

    monkeypatch.setattr(subprocess, "run", boom)
    assert bri._git_dates(tmp_path) == {}


def test_load_items_leaves_dates_out_by_default() -> None:
    """Off by default, so the tools that don't render dates skip the git log call."""
    roadmap = Path(__file__).resolve().parent.parent / "roadmaps"
    assert all(i.created is None and i.updated is None for i in bri.load_items(roadmap))


def test_load_items_dates_the_committed_roadmap_tree() -> None:
    """The date walk follows the real history back past the commits that allocate the ids."""
    roadmap = Path(__file__).resolve().parent.parent / "roadmaps"
    if bri._git_output(["rev-parse", "--is-shallow-repository"], roadmap) != "false\n":
        pytest.skip("a shallow clone has no roadmap history to walk")
    items = {item.id: item for item in bri.load_items(roadmap, with_dates=True)}
    for item in items.values():
        for stamp in (item.created, item.updated):
            if stamp is not None:
                assert datetime.fromisoformat(stamp).tzinfo is not None
    # Both were renamed from one placeholder on 2026-08-12; only a walk that follows that rename
    # reaches the add before it.
    assert items["BE-0365"].created == "2026-08-12T22:01:42+00:00"


def test_relation_ids_reads_every_id_a_field_names() -> None:
    """A relation value's ids are read by token, in first-seen order, deduped, minus the item."""
    value = (
        "[BE-0094](../BE-0094-roadmap-status-dashboard/BE-0094-roadmap-status-dashboard.md), "
        "[BE-0219](../BE-0219-roadmap-dashboard-search/BE-0219-roadmap-dashboard-search.md)"
    )
    assert bri.relation_ids(value, self_id="BE-0311") == ("BE-0094", "BE-0219")
    # An id repeated by a link's text and its href is one reference, not two.
    assert bri.relation_ids("BE-0094 [BE-0094](x.md)", self_id="BE-0311") == ("BE-0094",)
    # Self-references and an unset field yield nothing rather than a self-loop or a crash.
    assert bri.relation_ids("[BE-0311](BE-0311-x.md)", self_id="BE-0311") == ()
    assert bri.relation_ids(None, self_id="BE-0311") == ()
    # A BE-XXXX placeholder carries no number, so it names no item to link to.
    assert bri.relation_ids("BE-XXXX", self_id="BE-0311") == ()


def test_extract_summary_reads_the_first_introduction_paragraph() -> None:
    """A link's visible text survives, other markup is stripped, and wrapped lines join with spaces."""
    text = (
        "# BE-0029 — Title\n\n## Introduction\n\n"
        "Add a [thing](x.md) that **matters**, spanning\n"
        "two wrapped lines.\n\n## Motivation\n\nignored\n"
    )
    assert bri.extract_summary(text) == "Add a thing that matters, spanning two wrapped lines."


def test_extract_summary_preserves_underscores_inside_inline_code() -> None:
    """A code span's identifiers must survive verbatim, not lose their underscores to emphasis-stripping.

    Regression test: an inline code span like ``` `Driver.wait_for` ``` or ``` `__init__` ``` looks,
    once its backticks are gone, exactly like underscore-delimited emphasis around ``wait_for`` /
    ``init`` — the two are only distinguishable while the backticks are still there, so the fix must
    strip a code span's backticks without ever running the emphasis rule over its contents.
    """
    text = (
        "## Introduction\n\n"
        "Call `Driver.wait_for()` and `__init__` before `_header_names` runs.\n\n## Motivation\n"
    )
    assert (
        bri.extract_summary(text)
        == "Call Driver.wait_for() and __init__ before _header_names runs."
    )


def test_extract_summary_leaves_a_bare_snake_case_identifier_untouched() -> None:
    """A single underscore between word characters is never a valid emphasis delimiter (intraword)."""
    text = "## Introduction\n\nwait_for and set_value both changed.\n\n## Motivation\n"
    assert bri.extract_summary(text) == "wait_for and set_value both changed."


def test_extract_summary_still_strips_genuine_underscore_italics() -> None:
    """Real emphasis — delimiters flanked by non-word characters — is still stripped as before."""
    text = "## Introduction\n\nSee _the docs_ for more.\n\n## Motivation\n"
    assert bri.extract_summary(text) == "See the docs for more."


def test_extract_summary_protects_code_spans_before_link_resolution() -> None:
    """A code span is stashed *before* link stripping runs, so link-shaped text inside it survives.

    Regression test: link stripping used to run first, so literal text that happens to look like a
    markdown link — e.g. an Introduction quoting the ``Related`` field's own syntax — would already
    be resolved away by the time the code span around it was noticed, corrupting content that was
    never meant to be treated as a real link.
    """
    text = "## Introduction\n\nExample: `[BE-0014](../x.md)` is the syntax.\n\n## Motivation\n"
    assert bri.extract_summary(text) == "Example: [BE-0014](../x.md) is the syntax."
    # A real link whose visible text itself contains a code span still resolves as before.
    text2 = "## Introduction\n\nSee [`Driver.wait`](url) for details.\n\n## Motivation\n"
    assert bri.extract_summary(text2) == "See Driver.wait for details."


def test_extract_summary_truncates_a_long_paragraph_at_a_word_boundary() -> None:
    """A paragraph past ``max_len`` is cut at the last whole word, not mid-word, and marked with …"""
    text = "## Introduction\n\n" + ("word " * 100).strip() + "\n\n## Motivation\n"
    summary = bri.extract_summary(text, max_len=20)
    assert summary == "word word word word…"
    assert len(summary) <= 21


def test_extract_summary_is_empty_without_an_introduction_section() -> None:
    """A file with no ``## Introduction`` (the legacy-format fixtures above) yields no summary."""
    assert bri.extract_summary(EN_FILE) == ""
    assert bri.extract_summary("# BE-0029 — Title\n\nNo introduction heading here.\n") == ""


def _item_dir(roadmap: Path, be_id: str, slug: str, *, extra: str = "") -> None:
    """Write a minimal two-language item under ``roadmap``, with optional extra metadata rows."""
    directory = roadmap / f"{be_id}-{slug}"
    directory.mkdir(parents=True)
    for suffix, status, topic in (("", "Status", "Topic"), ("-ja", "状態", "トピック")):
        (directory / f"{be_id}-{slug}{suffix}.md").write_text(
            f"# {be_id} — Title\n\n"
            "<!-- BE-METADATA -->\n| Field | Value |\n|---|---|\n"
            f"| {status} | **Implemented** |\n| {topic} | Contributor workflow |\n"
            f"{extra if not suffix else ''}"
            "<!-- /BE-METADATA -->\n",
            encoding="utf-8",
        )


def test_load_items_drops_a_relation_to_an_item_that_does_not_exist(tmp_path: Path) -> None:
    """A relation is kept only when the tree holds the item it names, so no edge is left dangling."""
    roadmap = tmp_path / "roadmaps"
    _item_dir(
        roadmap,
        "BE-0045",
        "foo",
        extra="| Related | [BE-0046](x.md), [BE-9999](y.md) |\n| Superseded by | [BE-0046](z.md) |\n",
    )
    _item_dir(roadmap, "BE-0046", "bar")
    items = {item.id: item for item in bri.load_items(roadmap)}
    assert items["BE-0045"].related == ("BE-0046",)
    assert items["BE-0045"].superseded_by == ("BE-0046",)
    assert items["BE-0046"].related == ()


def test_load_items_reads_the_summary_from_the_english_introduction_only(tmp_path: Path) -> None:
    """summary comes off the English file's Introduction, like Status and Topic — Japanese never adds one."""
    roadmap = tmp_path / "roadmaps"
    _item_dir(roadmap, "BE-0045", "foo")
    en = roadmap / "BE-0045-foo" / "BE-0045-foo.md"
    en.write_text(
        en.read_text(encoding="utf-8") + "\n## Introduction\n\nWhat this item does.\n",
        encoding="utf-8",
    )
    ja = roadmap / "BE-0045-foo" / "BE-0045-foo-ja.md"
    ja.write_text(
        ja.read_text(encoding="utf-8") + "\n## Introduction\n\nJapanese text.\n", encoding="utf-8"
    )
    items = {item.id: item for item in bri.load_items(roadmap)}
    assert items["BE-0045"].summary == "What this item does."


def test_load_items_reads_relations_from_the_english_file_only(tmp_path: Path) -> None:
    """Relations come off the English metadata, like Status and Topic — Japanese never adds one."""
    roadmap = tmp_path / "roadmaps"
    _item_dir(roadmap, "BE-0045", "foo", extra="| Origin | [BE-0046](x.md) |\n")
    _item_dir(roadmap, "BE-0046", "bar")
    ja = roadmap / "BE-0046-bar" / "BE-0046-bar-ja.md"
    ja.write_text(
        ja.read_text(encoding="utf-8").replace(
            "<!-- /BE-METADATA -->", "| 関連 | [BE-0045](x.md) |\n<!-- /BE-METADATA -->"
        ),
        encoding="utf-8",
    )
    items = {item.id: item for item in bri.load_items(roadmap)}
    assert items["BE-0045"].origin_refs == ("BE-0046",)
    assert items["BE-0046"].related == ()


def test_committed_relations_all_resolve() -> None:
    """The gate: every relation the committed roadmap declares names an item that exists."""
    roadmap = Path(__file__).resolve().parent.parent / "roadmaps"
    items = bri.load_items(roadmap)
    known = {item.id for item in items}
    for item in items:
        for attr in ("related", "origin_refs", "superseded_by"):
            refs = getattr(item, attr)
            assert set(refs) <= known, f"{item.id}.{attr}"
            assert item.id not in refs, f"{item.id}.{attr} points at itself"
