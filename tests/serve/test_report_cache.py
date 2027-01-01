"""Tests for the reports serve keeps between views."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from bajutsu.serve.artifacts import report_cache
from bajutsu.serve.artifacts.report_cache import ReportCache


def _run(tmp_path: Path, name: str = "r1") -> Path:
    run_dir = tmp_path / name
    run_dir.mkdir()
    (run_dir / "manifest.json").write_text("{}", encoding="utf-8")
    (run_dir / "scenario.yaml").write_text("[]", encoding="utf-8")
    return run_dir


def _counting(renders: list[Path]) -> Callable[[Path], str]:
    def render(run_dir: Path) -> str:
        renders.append(run_dir)
        return f"page {len(renders)}"

    return render


def test_a_second_view_is_not_rendered_again(tmp_path: Path) -> None:
    run_dir = _run(tmp_path)
    renders: list[Path] = []
    cache, render = ReportCache(), _counting(renders)
    assert cache.get(run_dir, render) == cache.get(run_dir, render) == b"page 1"


@pytest.mark.parametrize("name", ["manifest.json", "scenario.yaml"])
def test_a_rewritten_source_renders_again(tmp_path: Path, name: str) -> None:
    run_dir = _run(tmp_path)
    renders: list[Path] = []
    cache, render = ReportCache(), _counting(renders)
    cache.get(run_dir, render)
    (run_dir / name).write_text('{"changed": 1}', encoding="utf-8")
    assert cache.get(run_dir, render) == b"page 2"


def test_a_render_that_fails_is_tried_again(tmp_path: Path) -> None:
    run_dir, cache = _run(tmp_path), ReportCache()

    def broken(_: Path) -> str:
        raise ValueError("malformed")

    with pytest.raises(ValueError, match="malformed"):
        cache.get(run_dir, broken)
    assert cache.get(run_dir, lambda _: "fixed") == b"fixed"


def test_a_run_without_its_plan_is_an_error(tmp_path: Path) -> None:
    run_dir = _run(tmp_path)
    (run_dir / "scenario.yaml").unlink()
    with pytest.raises(OSError, match=r"scenario\.yaml"):
        ReportCache().get(run_dir, lambda _: "page")


def test_the_least_recently_viewed_report_is_dropped_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(report_cache, "_MAX_REPORTS", 2)
    a, b, c = (_run(tmp_path, n) for n in "abc")
    renders: list[Path] = []
    cache, render = ReportCache(), _counting(renders)
    for run_dir in (a, b, a, c, a, b):
        cache.get(run_dir, render)
    assert renders == [a, b, c, b]
