"""Tests for the element trees a report embeds: shared, compressed, and masked."""

from __future__ import annotations

import base64
import gzip
import json
from pathlib import Path

from _report import _el, _trees

from bajutsu.common.drivers import base
from bajutsu.common.evidence import Artifact
from bajutsu.common.evidence.redaction import Redactor
from bajutsu.common.evidence.sink import RunArtifactWriter
from bajutsu.common.orchestrator import RunResult, StepOutcome
from bajutsu.common.report import html_report
from bajutsu.common.report.html import write_html_and_junit
from bajutsu.common.report.tree_store import TreeStore

# Assembled here so the secret scan does not read the source as a real key.
_SHAPED = "AKIA" + "ABCDEFGHIJKLMNOP"


def _run(tmp_path: Path, trees: list[list[base.Element]]) -> RunResult:
    """A run whose step `i` recorded `trees[i]`, written under `tmp_path`."""
    steps = []
    for i, elements in enumerate(trees):
        name = f"00-s1/step{i}/elements.json"
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(json.dumps(elements), encoding="utf-8")
        steps.append(
            StepOutcome(
                index=i,
                action="tap",
                ok=True,
                started_at=0.0,
                artifacts=[Artifact(name, "elements", "driver")],
            )
        )
    return RunResult(scenario="s1", ok=True, steps=steps, expect_results=[], artifacts=[])


def test_steps_that_saw_the_same_screen_share_one_tree(tmp_path: Path) -> None:
    home = [_el("home.title", "Home"), _el("a", "A")]
    out = html_report("run1", [_run(tmp_path, [home, home, [home[0]]])], tmp_path)
    assert out.count('data-tree="0"') == 2 and out.count('data-tree="1"') == 1
    trees = _trees(out)
    assert len(trees["rows"]) == 2
    assert [tree[2] for tree in trees["trees"]] == [[0, 1], [0]]


def test_a_report_with_no_tree_carries_no_block() -> None:
    assert TreeStore().blob() == ""
    assert 'class="treeblob"' not in html_report("run1", [])


def test_a_long_run_stays_small(tmp_path: Path) -> None:
    screen = [_el(f"list.row{i}", f"Row number {i}", ["button"]) for i in range(150)]
    # Every step differs from its neighbor by one row, so no two trees are identical.
    trees = [[*screen, _el("counter", str(step))] for step in range(300)]
    out = html_report("run1", [_run(tmp_path, trees)], tmp_path)
    assert len(out.encode()) < 2_000_000
    assert len(_trees(out)["trees"]) == 300


def test_two_renders_of_one_run_are_identical(tmp_path: Path) -> None:
    run = _run(tmp_path, [[_el("a", "A")]])
    assert html_report("run1", [run], tmp_path) == html_report("run1", [run], tmp_path)


def test_element_text_the_final_pass_cannot_see_is_masked_before_compression(
    tmp_path: Path,
) -> None:
    # The tree on disk here was written outside the sink, as an imported run's may have been, so
    # only the report's own masking stands between the value and the embedded block.
    run = _run(tmp_path, [[_el("field", "hunter2-secret"), _el("key", _SHAPED)]])
    writer = RunArtifactWriter(tmp_path, Redactor(None, ["hunter2-secret"]))
    write_html_and_junit(tmp_path, "run1", [run], writer=writer)
    page = (tmp_path / "report.html").read_text(encoding="utf-8")
    blob = page.split('<div class="treeblob" hidden>')[1].split("<")[0]
    body = gzip.decompress(base64.b64decode(blob)).decode()
    assert "hunter2-secret" not in body and _SHAPED not in body
    assert "REDACTED" in body
