"""Tests for the repository map (scripts/repo_map.py).

The map prints one line per docs page, per package and top-level module, or per heading of one
file, so a session can pick what to open instead of searching for it. Nothing is committed, so the
property worth pinning is that the map matches the tree it was derived from: these tests build a
temporary tree and check each mode's rows, the summary extraction the docs mode depends on, and
the fenced-block handling that keeps a shell comment out of the heading map.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

_MODULE_PATH = Path(__file__).resolve().parents[2] / "scripts" / "repo_map.py"
_spec = importlib.util.spec_from_file_location("repo_map", _MODULE_PATH)
assert _spec and _spec.loader
rm = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = rm
_spec.loader.exec_module(rm)


def _git_env() -> dict[str, str]:
    """The environment minus git's own variables, so a subprocess answers for `cwd`'s repo.

    Under the pre-push hook every test inherits GIT_DIR and GIT_INDEX_FILE from the real
    repository, which would otherwise make these temporary trees answer for it instead.
    """
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_summary_reads_a_leading_block_quote(tmp_path: Path) -> None:
    """Most docs pages put their one-line description in a quote right after the H1."""
    _write(
        tmp_path / "docs" / "a.md",
        "**English**\n\n# Title\n\n> The canonical answer to what this page covers.\n\n## Next\n",
    )

    (row,) = rm.iter_docs(tmp_path / "docs")

    assert row.detail == "The canonical answer to what this page covers."


def test_summary_skips_the_related_navigation_line(tmp_path: Path) -> None:
    """A page whose quote is absent must not report its cross-link line as a summary."""
    _write(
        tmp_path / "docs" / "b.md",
        "# Title\n\nRelated: [cli](cli.md) · [concepts](concepts.md)\n\nThe real first sentence.\n",
    )

    (row,) = rm.iter_docs(tmp_path / "docs")

    assert row.detail == "The real first sentence."


def test_summary_skips_a_fenced_block(tmp_path: Path) -> None:
    """A page opening with an example reports the prose after it, not the code."""
    _write(tmp_path / "docs" / "c.md", "# Title\n\n```bash\nmake check\n```\n\nWhat it does.\n")

    (row,) = rm.iter_docs(tmp_path / "docs")

    assert row.detail == "What it does."


def test_summary_is_empty_without_prose(tmp_path: Path) -> None:
    """A page with nothing but headings gets an empty summary rather than a wrong one."""
    _write(tmp_path / "docs" / "d.md", "# Title\n\n## Only headings\n")

    (row,) = rm.iter_docs(tmp_path / "docs")

    assert row.detail == ""


def test_docs_row_carries_path_lines_and_title(tmp_path: Path) -> None:
    """Each docs row names where the page is, how long it is, and what it is called."""
    _write(tmp_path / "docs" / "sub" / "e.md", "# Driver abstraction\n\nProse.\n")

    (row,) = rm.iter_docs(tmp_path / "docs")

    assert row.path.endswith("docs/sub/e.md")
    assert row.size == "3"
    assert row.name == "Driver abstraction"


def test_docs_title_falls_back_to_the_file_stem(tmp_path: Path) -> None:
    """A page with no H1 is still findable by name."""
    _write(tmp_path / "docs" / "index.md", "Some landing content.\n")

    (row,) = rm.iter_docs(tmp_path / "docs")

    assert row.name == "index"


def test_headings_report_line_and_span(tmp_path: Path) -> None:
    """A heading's span is the distance to the next heading — the range to read."""
    page = _write(tmp_path / "p.md", "# One\n\na\nb\n\n## Two\n\nc\n")

    rows = rm.iter_headings(page)

    assert [(row.path.split(":")[-1], row.size, row.detail) for row in rows] == [
        ("1", "5 lines", "One"),
        ("6", "3 lines", "Two"),
    ]


def test_headings_ignore_a_comment_inside_a_fence(tmp_path: Path) -> None:
    """A `#` inside an example is a shell comment; counting it would misreport every span."""
    page = _write(
        tmp_path / "q.md", "# Real\n\n```bash\n# not a heading\nmake check\n```\n\n## Also\n"
    )

    rows = rm.iter_headings(page)

    assert [row.detail for row in rows] == ["Real", "Also"]


def test_headings_record_the_level(tmp_path: Path) -> None:
    """The level tells a reader how deep a heading sits without opening the file."""
    page = _write(tmp_path / "r.md", "# A\n\n### C\n")

    assert [row.name for row in rm.iter_headings(page)] == ["#", "###"]


def test_code_map_aggregates_a_package_and_details_a_module(tmp_path: Path) -> None:
    """The code map answers "which area owns this", at two levels rather than 313 file rows."""
    pkg = tmp_path / "bajutsu"
    _write(pkg / "__init__.py", "")
    _write(pkg / "top.py", "class Alpha:\n    pass\n\n\ndef beta() -> None:\n    pass\n")
    _write(pkg / "drivers" / "__init__.py", "")
    _write(pkg / "drivers" / "adb.py", "x = 1\n")
    _write(pkg / "drivers" / "base.py", "y = 2\n")

    rows = {row.path.split("bajutsu/", 1)[1]: row for row in rm.iter_code(pkg)}

    assert rows["drivers/"].size == "3 files, 2 lines"  # adb, base, and __init__
    assert rows["drivers/"].detail == "adb, base"
    assert rows["top.py"].detail == "Alpha, beta"


def test_code_map_skips_a_directory_with_no_modules(tmp_path: Path) -> None:
    """A directory holding only templates is not a code area worth a row."""
    pkg = tmp_path / "bajutsu"
    _write(pkg / "__init__.py", "")
    (pkg / "templates").mkdir()

    assert [row.path for row in rm.iter_code(pkg)] == []


def test_code_map_survives_an_unparseable_module(tmp_path: Path) -> None:
    """One broken file must not hide the rest of the map."""
    pkg = tmp_path / "bajutsu"
    _write(pkg / "__init__.py", "")
    _write(pkg / "broken.py", "def (\n")

    (row,) = rm.iter_code(pkg)

    assert row.path.endswith("bajutsu/broken.py")
    assert row.detail == ""


def test_methods_map_lists_a_class_bases_and_signature(tmp_path: Path) -> None:
    """A class row names its bases; a method row drops the receiver and keeps the annotation."""
    _write(
        tmp_path / "m.py",
        "class Base:\n"
        "    pass\n\n\n"
        "class Widget(Base):\n"
        '    """A thing on screen."""\n\n'
        "    def tap(self, times: int = 1) -> None:\n"
        '        """Tap it."""\n'
        "        pass\n",
    )

    rows = rm.iter_methods(tmp_path / "m.py")

    assert [(row.size, row.name, row.detail) for row in rows if row.name.startswith("Widget")] == [
        ("class", "Widget(Base)", "A thing on screen."),
        ("def", "Widget.tap", "(times: int = 1) -> None — Tap it."),
    ]


def test_methods_map_keeps_the_receiver_for_a_bare_function(tmp_path: Path) -> None:
    """A top-level function has no receiver to drop."""
    _write(tmp_path / "n.py", "def make(x: int) -> int:\n    return x\n")

    (row,) = rm.iter_methods(tmp_path / "n.py")

    assert (row.name, row.detail) == ("make", "(x: int) -> int")


def test_methods_map_keeps_the_first_parameter_of_a_staticmethod(tmp_path: Path) -> None:
    """`@staticmethod` has no receiver, so its first parameter must stay in the signature."""
    _write(
        tmp_path / "o.py",
        "class Tool:\n    @staticmethod\n    def build(spec: str) -> None:\n        pass\n",
    )

    rows = rm.iter_methods(tmp_path / "o.py")

    assert rows[1].detail == "(spec: str) -> None"


def test_methods_map_drops_cls_from_a_classmethod(tmp_path: Path) -> None:
    """`@classmethod`'s `cls` is a receiver too, so it must be dropped like `self`."""
    _write(
        tmp_path / "p2.py",
        "class Tool:\n"
        "    @classmethod\n"
        "    def from_config(cls, path: str) -> None:\n"
        "        pass\n",
    )

    rows = rm.iter_methods(tmp_path / "p2.py")

    assert rows[1].detail == "(path: str) -> None"


def test_methods_map_walks_every_file_under_a_package(tmp_path: Path) -> None:
    """Given a directory, the map covers every ``.py`` file inside it, not just the top one."""
    pkg = tmp_path / "bajutsu" / "drivers"
    _write(pkg / "a.py", "class A:\n    def go(self) -> None:\n        pass\n")
    _write(pkg / "b.py", "class B:\n    def go(self) -> None:\n        pass\n")

    names = {row.name for row in rm.iter_methods(tmp_path / "bajutsu" / "drivers")}

    assert names == {"A", "A.go", "B", "B.go"}


def test_methods_map_survives_an_unparseable_file(tmp_path: Path) -> None:
    """One broken file must not stop the rest of a directory from mapping — and must not vanish
    from the map either, or a session reads "this file defines nothing" instead of "this file
    could not be parsed"."""
    pkg = tmp_path / "bajutsu"
    _write(pkg / "broken.py", "def (\n")
    _write(pkg / "ok.py", "def fine() -> None:\n    pass\n")

    rows = rm.iter_methods(pkg)

    assert [row.name for row in rows] == ["broken", "fine"]
    assert [row.size for row in rows if row.name == "broken"] == ["unparsed"]


def test_methods_map_finds_a_class_nested_inside_a_function(tmp_path: Path) -> None:
    """A factory function's closure class is part of the file's method surface too, and its name
    is qualified so two same-named closures from different factories stay distinguishable."""
    _write(
        tmp_path / "s.py",
        "def make_control() -> object:\n"
        "    class _Control:\n"
        "        def act(self) -> None:\n"
        "            pass\n"
        "    return _Control\n",
    )

    rows = rm.iter_methods(tmp_path / "s.py")

    assert [(row.size, row.name) for row in rows] == [
        ("def", "make_control"),
        ("class", "make_control._Control"),
        ("def", "make_control._Control.act"),
    ]


def test_methods_map_rejects_a_missing_target(tmp_path: Path) -> None:
    """A typo'd path fails with a message rather than a silent empty table."""
    with pytest.raises(OSError, match="not found"):
        rm.iter_methods(tmp_path / "nope.py")


def test_main_methods_mode_prints_the_expected_header(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--methods` renders through the same table as the other modes, with its own headers."""
    _write(tmp_path / "p.py", "def f() -> None:\n    pass\n")

    assert rm.main(["--methods", str(tmp_path / "p.py")]) == 0

    assert capsys.readouterr().out.splitlines()[0] == "| File:line | Kind | Name | Signature |"


def test_join_names_names_the_total_when_it_truncates() -> None:
    """A silently truncated list reads as complete, so the row states how many there are."""
    names = [f"name_{n:03d}" for n in range(40)]

    joined = rm._join_names(names)

    assert joined.endswith("… (40 in all)")
    assert "name_000" in joined


def test_join_names_leaves_a_short_list_whole() -> None:
    """A list that fits is printed in full, with no ellipsis to second-guess."""
    assert rm._join_names(["a", "b"]) == "a, b"


def test_filter_rows_is_case_insensitive(tmp_path: Path) -> None:
    """A keyword narrows the map without the caller matching the tree's capitalization."""
    _write(tmp_path / "docs" / "drivers.md", "# Driver abstraction\n\nProse.\n")
    _write(tmp_path / "docs" / "cli.md", "# Command line\n\nProse.\n")

    rows = rm.filter_rows(rm.iter_docs(tmp_path / "docs"), "DRIVER")

    assert [row.name for row in rows] == ["Driver abstraction"]


def test_a_gitignored_page_is_left_out(tmp_path: Path) -> None:
    """`docs/api/roadmap.md` is built by `make docs`; listing it would make the map depend on
    whether a docs build had run."""
    subprocess.run(["git", "init", "-q", "."], cwd=tmp_path, env=_git_env(), check=True)
    (tmp_path / ".gitignore").write_text("docs/generated.md\n", encoding="utf-8")
    _write(tmp_path / "docs" / "real.md", "# Real\n\nProse.\n")
    _write(tmp_path / "docs" / "generated.md", "# Built\n\nProse.\n")

    rows = rm.iter_docs(tmp_path / "docs")

    assert [row.name for row in rows] == ["Real"]


def test_a_gitignored_page_is_left_out_under_a_hook_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A git hook exports GIT_DIR into everything it runs; the map must still answer for `cwd`.

    Without this the scrub in `_tracked` is untested: every other test strips `GIT_*` from its own
    subprocess environment, and outside a hook there is nothing to strip, so dropping `env=` from
    the production call would leave the suite green.
    """
    subprocess.run(["git", "init", "-q", "."], cwd=tmp_path, env=_git_env(), check=True)
    (tmp_path / ".gitignore").write_text("docs/generated.md\n", encoding="utf-8")
    _write(tmp_path / "docs" / "real.md", "# Real\n\nProse.\n")
    _write(tmp_path / "docs" / "generated.md", "# Built\n\nProse.\n")
    monkeypatch.setenv("GIT_DIR", str(Path.cwd() / ".git"))

    assert [row.name for row in rm.iter_docs(tmp_path / "docs")] == ["Real"]


def test_a_pipe_in_page_prose_does_not_shift_the_columns(tmp_path: Path) -> None:
    """A summary quoting something like `--backend ios|android` must not break the table."""
    _write(tmp_path / "docs" / "p.md", "# Title\n\nRuns `--backend ios|android` for you.\n")

    table = rm.render_table(rm.iter_docs(tmp_path / "docs"), ("Path", "Lines", "Title", "Summary"))
    row = table.splitlines()[2]

    assert r"ios\|android" in row
    assert row.count("|") - row.count(r"\|") == 5  # the five column separators, and no more


def test_an_untracked_page_is_still_listed(tmp_path: Path) -> None:
    """A page being drafted right now is not ignored, so it must stay findable."""
    subprocess.run(["git", "init", "-q", "."], cwd=tmp_path, env=_git_env(), check=True)
    _write(tmp_path / "docs" / "draft.md", "# Draft\n\nProse.\n")

    assert [row.name for row in rm.iter_docs(tmp_path / "docs")] == ["Draft"]


def test_main_requires_a_mode(capsys: pytest.CaptureFixture[str]) -> None:
    """Asking for no map at all is a usage error, not an empty table."""
    with pytest.raises(SystemExit):
        rm.main([])


def test_main_prints_a_table_and_is_deterministic(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The same tree prints the same bytes, so the map can never drift between two runs."""
    _write(tmp_path / "docs" / "a.md", "# A\n\nProse.\n")

    assert rm.main(["--docs", "--docs-root", str(tmp_path / "docs")]) == 0
    first = capsys.readouterr().out
    assert rm.main(["--docs", "--docs-root", str(tmp_path / "docs")]) == 0

    assert capsys.readouterr().out == first
    assert first.splitlines()[0] == "| Path | Lines | Title | Summary |"


def test_main_reports_a_missing_file_without_a_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A bad --headings path fails with a message a caller can act on."""
    code = rm.main(["--headings", str(tmp_path / "nope.md")])

    assert code != 0
    assert "nope.md" in capsys.readouterr().err
