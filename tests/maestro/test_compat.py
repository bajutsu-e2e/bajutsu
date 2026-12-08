"""The compatibility score over the command-form corpus, and its ratchet (BE-0567)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bajutsu.maestro import Options, translate_flow
from scripts import maestro_compat as compat

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _repo_root(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ROOT)


def test_the_real_corpus_holds_the_ratchet(capsys: pytest.CaptureFixture[str]) -> None:
    assert compat.main([]) == 0
    out = capsys.readouterr().out
    assert "all forms:" in out and "eligible forms:" in out
    assert "assertWithAI: model judgment" in out


def test_a_drop_below_the_floor_and_a_translating_ineligible_form_are_problems() -> None:
    results = [compat.Result("a", None, True), compat.Result("b", "script", True)]
    found = compat.problems(results, floor=3)
    assert len(found) == 2


def test_a_newly_documented_form_lowers_the_score_without_failing() -> None:
    results = [compat.Result("a", None, True), compat.Result("new", None, False)]
    assert compat.summarize(results)["all_forms_percent"] == 50.0
    assert compat.problems(results, floor=1) == []


def test_write_records_the_floor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    floors = tmp_path / "floors.json"
    monkeypatch.setattr(compat, "FLOORS", floors)
    assert compat.main(["--write"]) == 0
    assert json.loads(floors.read_text())["translating"] > 0


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("- {form: a, flow: back}\n- {form: a, flow: back}\n", "unique"),
        ("- {form: a, flow: back, ineligible: vibes}\n", "unknown ineligible"),
    ],
)
def test_a_malformed_corpus_is_refused(tmp_path: Path, body: str, message: str) -> None:
    corpus = tmp_path / "forms.yaml"
    corpus.write_text(body, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        compat.score(corpus)


def test_the_web_demo_flows_translate() -> None:
    options = Options("web", base_url="http://127.0.0.1:8787/index.html")
    flows = sorted((ROOT / "demos/web/maestro").glob("*.yaml"))
    assert flows
    for flow in flows:
        assert translate_flow(flow, options).scenario_file is not None, flow
