"""The `bajutsu/….py` and `docs/….md` citation lint (`scripts/lint_source_paths.py`)."""

from __future__ import annotations

import subprocess
from pathlib import Path

from scripts import lint_source_paths as lint


def _repo(tmp_path: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
    return tmp_path


def test_a_cited_module_that_does_not_exist_is_reported(tmp_path: Path) -> None:
    repo = _repo(tmp_path, {"Kit/A.swift": "// ok\n// see `bajutsu/gone.py`.\n"})

    assert lint.missing_paths(repo, "Kit/A.swift") == [
        "Kit/A.swift:2: no such file: bajutsu/gone.py"
    ]
    assert lint.main(repo) == 1


def test_an_existing_module_and_a_url_pass(tmp_path: Path) -> None:
    repo = _repo(
        tmp_path,
        {
            "bajutsu/here.py": "",
            "a.yml": "# bajutsu/here.py and https://example.com/bajutsu/gone.py\n",
        },
    )

    assert lint.main(repo) == 0


def test_a_cited_docs_page_that_does_not_exist_is_reported(tmp_path: Path) -> None:
    repo = _repo(
        tmp_path,
        {
            "docs/here.md": "",
            "a.yml": "# docs/here.md#part, docs/api/roadmap.md\n# docs/gone.md\n",
        },
    )

    assert lint.missing_paths(repo, "a.yml") == ["a.yml:2: no such file: docs/gone.md"]


def test_tests_roadmaps_vendored_and_markdown_are_out_of_scope(tmp_path: Path) -> None:
    repo = _repo(
        tmp_path,
        {
            "tests/a.py": "# bajutsu/gone.py\n",
            "roadmaps/a.txt": "bajutsu/gone.py\n",
            "a.md": "bajutsu/gone.py\n",
            ".bagu/a.py": "# docs/gone.md\n",
        },
    )

    assert lint.tracked_sources(repo) == []


def test_the_repository_has_no_dead_citation() -> None:
    assert lint.main() == 0
