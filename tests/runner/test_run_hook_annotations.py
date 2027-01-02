"""`bajutsu run` keeps an annotation entry's ending off the verdict (BE-0546)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from run_cli import invoke
from typer.testing import CliRunner

from bajutsu.cli import app
from bajutsu.common.capability.route_tokens import report_annotations
from bajutsu.common.evidence.patterns import RUN_DOCUMENT
from bajutsu.common.evidence.redaction import Redactor
from bajutsu.common.orchestrator import RunResult
from bajutsu.common.platform_lifecycle import ReadinessResult
from bajutsu.common.report.html import html_report
from bajutsu.common.report.load import rerender_html
from bajutsu.common.scenario import Redact, RedactPattern


@pytest.fixture(autouse=True)
def _ready_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    # The fake backend never shows a screen, so the launch wait would run to its timeout.
    monkeypatch.setattr(
        "bajutsu.common.runner.launch.await_ready",
        lambda *_a, **_k: ReadinessResult(True, "skipped", 0.0),
    )


def _run(root: Path, hooks: str) -> tuple[int, dict[str, Any], Path]:
    root.mkdir()
    (root / "bajutsu.config.yaml").write_text(
        "targets:\n"
        "  site:\n"
        "    platform: web\n"
        "    subject: {url: 'http://127.0.0.1:9/'}\n"
        f"{hooks}",
        encoding="utf-8",
    )
    (root / "s.yaml").write_text(
        "scenarios:\n  - name: checkout\n    steps: []\n    expect:\n      - exists:\n          id: none\n          negate: true\n",
        "utf-8",
    )
    result = invoke(
        CliRunner(),
        app,
        [
            *("run", "--target", "site", "--scenario", str(root / "s.yaml")),
            *("--backend", "fake", "--config", str(root / "bajutsu.config.yaml")),
            *("--runs-dir", str(root / "runs")),
        ],
    )
    manifest_path = next((root / "runs").glob("*/manifest.json"))
    return result.exit_code, json.loads(manifest_path.read_text("utf-8")), manifest_path.parent


def _hooks(cmd: str) -> str:
    entry = f'{{cmd: "{cmd}", annotate: Review, timeout: 1, files: [out.txt]}}'
    return f"    hooks:\n      afterScenario: [{entry}]\n      afterRun: [{entry}]\n"


def test_the_verdict_is_the_same_whatever_an_annotation_entry_does(tmp_path: Path) -> None:
    endings = {
        "none": "",
        "passes": _hooks("sh -c 'echo found > out.txt'"),
        "fails": _hooks("sh -c 'echo found > out.txt; exit 1'"),
        "hangs": _hooks("sleep 10"),
    }
    runs = {name: _run(tmp_path / name, hooks) for name, hooks in endings.items()}

    verdicts = {
        name: (code, manifest["ok"], [s["ok"] for s in manifest["scenarios"]])
        for name, (code, manifest, _) in runs.items()
    }
    assert set(map(repr, verdicts.values())) == {repr((0, True, [True]))}, verdicts

    _, manifest, run_dir = runs["fails"]
    records = manifest["provenance"]["hooks"]
    assert [(r["list"], r["annotate"], r["exitCode"]) for r in records] == [
        ("afterScenario", "Review", 1),
        ("afterRun", "Review", 1),
    ]
    for record in records:
        (attached,) = record["files"]
        assert (run_dir / attached["stored"]).read_text("utf-8") == "found\n"
        assert (run_dir / record["log"]).is_file()
    assert all(r["timedOut"] for r in runs["hangs"][1]["provenance"]["hooks"])


def _panels(html: str) -> list[str]:
    return [p.split("</section>", 1)[0] for p in html.split('class="nalist annotations">')[1:]]


def test_the_report_shows_each_annotation_where_it_ran(tmp_path: Path) -> None:
    root = tmp_path / "p"
    code, _, run_dir = _run(root, _hooks("sh -c 'echo found > out.txt; exit 1'"))
    assert code == 0
    baked = (run_dir / "report.html").read_text("utf-8")
    run_level, in_scenario = _panels(baked)
    for panel in (run_level, in_scenario):
        assert "Annotations (not part of the verdict)" in panel
        assert "Review" in panel and "exit code 1" in panel and ">log</a>" in panel
        assert ">out.txt</a>" in panel
        assert 'class="fail"' not in panel and 'class="pass"' not in panel
    assert "annotations/afterRun/site/" in run_level
    assert "annotations/afterScenario/site/00/" in in_scenario
    # An offline re-render draws the same panels from the manifest alone.
    assert _panels(rerender_html(run_dir)) == [run_level, in_scenario]
    assert "Review" not in (run_dir / "junit.xml").read_text("utf-8")
    assert "Review" not in (run_dir / "ctrf.json").read_text("utf-8")


def test_a_row_without_its_scenario_falls_back_to_run_level_and_is_escaped() -> None:
    records = [
        {
            "list": "afterScenario",
            "annotate": "<b>name</b>",
            "entry": "check",
            "target": "site",
            "scenarioId": "09-gone",
            "failure": "refused",
            "files": [{"path": "a/<x>.html", "stored": "annotations/a#b.html"}],
        },
        {"list": "afterRun", "annotate": "Skipped", "skipped": True},
    ]
    (row,) = report_annotations(records)
    assert row["ending"] == "refused"
    html = html_report("r", [], annotations=[row])
    (panel,) = _panels(html)
    assert "<b>name</b>" not in panel and "&lt;b&gt;name" in panel
    assert 'href="annotations/a%23b.html"' in panel
    assert "&lt;x&gt;.html" in panel


def test_each_matrix_pass_shows_its_own_row() -> None:
    # Two passes repeat the scenario id; the evidence subtree tells their rows apart.
    results = [
        RunResult(scenario="s", ok=True, steps=[], sid="00-s", evidence_prefix=p)
        for p in ("run-01", "run-02")
    ]
    rows = report_annotations(
        [
            {
                "list": "afterScenario",
                "annotate": f"from {p}",
                "scenarioId": "00-s",
                "evidencePrefix": p,
            }
            for p in ("run-01", "run-02")
        ]
    )
    first, second = _panels(html_report("r", results, annotations=rows))
    assert "from run-01" in first and "from run-02" not in first
    assert "from run-02" in second


def test_a_pattern_that_rewrites_digits_still_places_each_annotation() -> None:
    # `redact.patterns` masks the report's inputs (BE-0539); the identifiers an annotation is
    # matched by must survive, or a matrix pass's rows fall out of their scenario's section.
    digits = RedactPattern(name="digits", regex=r"[0-9]{2,}")
    red = Redactor(Redact(patterns=[digits]), [])
    results = [RunResult(scenario="s", ok=True, steps=[], sid="00-s", evidence_prefix="run-01")]
    assert red.mask_tree(results, RUN_DOCUMENT)[0].evidence_prefix == "run-01"
    record = {
        "list": "afterScenario",
        "annotate": "lint 42",
        "scenarioId": "00-s",
        "evidencePrefix": "run-01",
        "files": [{"path": "o.txt", "stored": "annotations/afterScenario/web/00/x/0/o.txt"}],
    }
    assert red.mask_tree([record], RUN_DOCUMENT) == [record]
