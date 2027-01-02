"""Tests for the HTML report core rendering (steps, expectations, structure)."""

from __future__ import annotations

import itertools
from pathlib import Path

import pytest
from _report import _el, _failing, _passing

from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.evidence import Artifact
from bajutsu.common.evidence.network import NetworkExchange
from bajutsu.common.orchestrator import RunResult, run_scenario
from bajutsu.common.report import ScenarioPlanSource, html_report
from bajutsu.common.report.html import scenario_render_inputs, scenario_source_meta
from bajutsu.common.scenario import Scenario, expand_components


@pytest.fixture(autouse=True)
def _fresh_group_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    # Group ids come from a process-global counter, and the assertions here name the first one.
    monkeypatch.setattr("bajutsu.common.scenario.expand._group_id_counter", itertools.count())


def test_html_report_shows_why_a_substituted_element_was_actuated() -> None:
    # The token is the whole point of recording a substitution: without it in the rendered row, a
    # reader has to diff the actuated target against the step's selector to notice one happened.
    from bajutsu.common.drivers.actuation import Actuation

    result = _passing()
    result.steps[0].actuations.append(
        Actuation(
            gesture="tap",
            via="handle",
            unit="point",
            target="log.count-Increment",
            substitution="soleHittableDescendant",
        )
    )

    html = html_report("r1", [result])

    assert "soleHittableDescendant" in html


def test_html_report() -> None:
    out = html_report("run9", [_passing(), _failing()])
    assert "<!doctype html>" in out
    assert "run9" in out
    assert "s1" in out and "s2" in out
    assert "PASS" in out and "FAIL" in out


def test_html_report_renders_cross_browser_matrix() -> None:
    # A --browsers run renders the engine x scenario grid: a row green on chromium but red on webkit
    # is the machine-detected incompatibility this view exists to surface (BE-0076).
    results = [
        RunResult(scenario="login", ok=True, steps=[], backend="playwright", engine="chromium"),
        RunResult(scenario="login", ok=False, steps=[], backend="playwright", engine="webkit"),
    ]
    out = html_report("run9", results)
    assert 'class="matrix"' in out  # the grid is rendered
    assert "chromium" in out and "webkit" in out  # both engine columns
    assert "login" in out  # the scenario row


def test_html_report_aligns_definitions_per_engine() -> None:
    # A matrix run's results are the per-engine passes concatenated, but definitions carry one entry
    # per scenario. Each result's plan must cycle per engine, so every engine's panel shows the
    # scenario's description — not just the first engine's (BE-0076).
    results = [
        RunResult(scenario="login", ok=True, steps=[], backend="playwright", engine="chromium"),
        RunResult(scenario="login", ok=False, steps=[], backend="playwright", engine="webkit"),
    ]
    definition = {"name": "login", "description": "the login flow", "steps": []}
    out = html_report("run9", results, definitions=[definition])
    # The description appears once per engine result (both panels carry the plan), not just once.
    assert out.count('class="sdesc">the login flow') == 2


def test_html_report_omits_matrix_for_single_engine() -> None:
    # A non-matrix run carries no engine tag, so the grid is absent — today's report unchanged.
    assert 'class="matrix"' not in html_report("run9", [_passing(), _failing()])


def test_html_report_shows_source_filename() -> None:
    out = html_report("run9", [_failing()], source_name="smoke.yaml")
    assert 'class="sfile">smoke.yaml' in out  # the scenario file name in the summary header
    assert 'class="sfile"' not in html_report("run9", [_failing()])  # omitted when unknown


def test_html_report_shows_scenario_source_file_and_step_lines() -> None:
    # A scenario's own originating file and its steps' original line numbers, shown beside
    # the scenario and its executed step respectively — both omitted when unknown.
    definition = {"name": "s1", "steps": [{"tap": {"id": "a"}}]}
    out = html_report(
        "run9",
        [_passing()],
        definitions=[definition],
        source_files=["login.yaml"],
        step_lines=[[7]],
    )
    assert 'class="scnfile"' in out and ">login.yaml<" in out
    assert 'class="linehint"' in out and ">:7<" in out
    bare = html_report("run9", [_passing()], definitions=[definition])
    assert 'class="scnfile"' not in bare
    assert 'class="linehint"' not in bare


def test_scenario_render_inputs_prefers_a_recovered_plan_source() -> None:
    # A scenario `plan_sources` recovers a verbatim text for shows that text (comments intact,
    # since it is never re-serialized) instead of the structured re-dump; one it has nothing for
    # falls back exactly as before `plan_sources` existed.
    known = Scenario.model_validate({"name": "known", "steps": [{"tap": {"id": "a"}}]})
    unknown = Scenario.model_validate({"name": "unknown", "steps": [{"tap": {"id": "a"}}]})
    plan_sources = {
        "known": ScenarioPlanSource(
            file_name="known.yaml", text="- name: known  # kept verbatim\n", step_lines=[3]
        )
    }
    _definitions, sources = scenario_render_inputs([known, unknown], plan_sources)
    assert sources[0] == "- name: known  # kept verbatim\n"
    assert "# kept verbatim" not in sources[1]  # the unknown scenario falls back to a re-dump


def test_scenario_source_meta_returns_the_recovered_step_lines() -> None:
    scenario = Scenario.model_validate({"name": "s", "steps": [{"tap": {"id": "a"}}]})
    full = {"s": ScenarioPlanSource(file_name="s.yaml", text="- name: s\n", step_lines=[3])}
    files, lines = scenario_source_meta([scenario], full)
    assert files == ["s.yaml"]
    assert lines == [[3]]


def test_scenario_source_meta_omits_step_lines_without_a_recovered_text() -> None:
    scenario = Scenario.model_validate({"name": "s", "steps": [{"tap": {"id": "a"}}]})
    # A recovered plan with step lines but no text (should not happen in practice, but the meta
    # must still refuse to show a line number for text it never actually rendered).
    no_text = {"s": ScenarioPlanSource(file_name="s.yaml", text=None, step_lines=[3])}
    files, lines = scenario_source_meta([scenario], no_text)
    assert files == ["s.yaml"]
    assert lines == [None]
    # No recovered plan at all: both are absent.
    files, lines = scenario_source_meta([scenario], {})
    assert files == [None]
    assert lines == [None]


def test_html_report_shows_descriptions() -> None:
    definition = {"name": "s2", "description": "what this scenario checks", "steps": []}
    out = html_report(
        "run9", [_failing()], definitions=[definition], description="what this file covers"
    )
    assert 'class="fdesc">what this file covers' in out  # file-level description in the header
    assert 'class="sdesc">what this scenario checks' in out  # per-scenario description in the card
    # both omitted when absent
    assert 'class="fdesc"' not in html_report("run9", [_failing()])


def test_html_expectations_block() -> None:
    # Expects render as a table with PASS/FAIL in its own column.
    out = html_report("run9", [_passing(), _failing()])
    assert 'class="expects"' in out
    assert "class='extbl'" in out  # a table, not a list
    # target / comparison are split into their own cells.
    assert "<th>result</th><th>kind</th><th>target</th><th>comparison</th>" in out
    assert "<th>reason</th>" not in out  # reason is a conditional row, not a mostly-empty column
    assert 'class="exst ok">PASS' in out
    assert 'class="exst ng">FAIL' in out
    assert 'act-kind">exists' in out  # the assertion kind pill (outlined, distinct from an action)
    assert "class='exreasonrow'><td colspan='4'><span class=\"exreason\"" in out  # its own row


def test_expectations_tokenized_from_definition() -> None:
    # With the definition available, an evaluated expectation reuses the tokenized
    # description (id as a variable token), not the raw detail string.
    definition = {
        "name": "s1",
        "steps": [{"tap": {"id": "a"}}],
        "expect": [{"exists": {"id": "home.title"}}],
    }
    out = html_report("run9", [_passing()], definitions=[definition])
    assert 'class="expects"' in out
    # #home.title only appears in the expectation (the step taps #a), so this proves
    # the expectation itself is tokenized.
    assert '<span class="tk id">#home.title</span>' in out


def test_expectations_request_kind_rendered() -> None:
    # A `request` expectation has no selector like the UI kinds, so it must render its
    # own kind pill + method/status cells instead of the unknown-kind "?" fallback.
    definition = {
        "name": "s1",
        "steps": [{"tap": {"id": "net.status"}}],
        "expect": [{"request": {"method": "GET", "status": 200}}],
    }
    result = run_scenario(
        FakeDriver([_el("net.status", "200")]),
        Scenario.model_validate(definition),
        network=lambda: [NetworkExchange(method="GET", path="/x", status=200)],
    )
    out = html_report("run9", [result], definitions=[definition])
    assert 'act-kind">request' in out  # the kind pill, not "?"
    assert 'act-kind">?' not in out
    assert '<span class="tk kw">GET</span>' in out
    assert 'status == <span class="tk num">200</span>' in out


def test_fmt_duration_compact() -> None:
    from bajutsu.common.report.format import _fmt_duration

    assert _fmt_duration(0.0) == "0.0s"
    assert _fmt_duration(0.84) == "0.8s"
    assert _fmt_duration(12.34) == "12.3s"
    assert _fmt_duration(83) == "1m 23s"  # rolls over to minutes past 60s


def test_video_seconds_subtracts_the_anchor_and_clamps_at_zero() -> None:
    # The one place a video-relative number is produced (BE-0348): an ordinary later-than-anchor
    # instant subtracts cleanly, and an anchor-preceding instant — an exchange that began
    # fractionally before the scenario's own anchor, per the function's own docstring — clamps to
    # `0.0` rather than seeking to a negative offset (which no player could honor). A pre-BE-0348
    # manifest supplies a `0.0` anchor and gets its already-relative value back unchanged.
    from bajutsu.common.report.format import video_seconds

    anchor = 1_700_000_000.0
    assert video_seconds(anchor + 2.5, video_anchor_s=anchor) == 2.5
    assert video_seconds(anchor - 0.2, video_anchor_s=anchor) == 0.0  # clamp fires
    assert video_seconds(1.5, video_anchor_s=0.0) == 1.5  # legacy manifest, no anchor


def test_html_shows_execution_time() -> None:
    # Each scenario shows its own duration in its row, and the header shows the run total
    # (the sum across scenarios).
    a = RunResult(scenario="s1", ok=True, steps=[], duration_s=1.5)
    b = RunResult(scenario="s2", ok=True, steps=[], duration_s=2.0)
    out = html_report("run1", [a, b])
    # Per-scenario badge in each summary row.
    assert out.count('class="sdur"') == 2
    assert ">1.5s</span>" in out and ">2.0s</span>" in out
    # Header total chip = sum of the scenario durations.
    assert 'class="chip tchip"' in out
    assert ">3.5s</span>" in out


def test_merged_steps_show_rich_definition() -> None:
    # Steps and Scenario are one merged tab: each planned step renders richly, and
    # steps that never ran (the plan is longer than the outcomes) still appear.
    definition = {
        "name": "s1",
        "preconditions": {
            "run": {"erase": False},
            "subject": {"launch": {"env": {"SAMPLE_SEED": "5"}}},
        },
        "steps": [
            {"tap": {"id": "counter.increment"}},
            {"type": {"text": "Item 3", "into": {"id": "home.search"}}},
            {"wait": {"until": "settled", "timeout": 3.0}},
        ],
    }
    out = html_report("run9", [_passing()], definitions=[definition])
    assert 'data-tab="scenario"' not in out  # merged into the Steps tab
    assert 'data-tab="steps"' in out
    # Steps are a table parallel to the expectations table: result / action / detail — position
    # carries the column now (no header row; report.css's `.sttbl` grid places and labels each
    # cell purely by nth-child), so it's this exact sequence, not just presence, that matters:
    # swapping the result/action cells in `steprow` would still pass an "in out" existence check
    # while mislabeling both in the rendered grid.
    assert "class='sttbl'" in out
    assert (
        '<td role="cell"><span class="exst ok">PASS</span></td>'
        '<td role="cell"><span class="act act-tap">tap</span></td>'
        "<td role=\"cell\" class='adesc'>" in out
    )
    # Selectors and string literals are tokenized (distinct from the action badges).
    assert '<span class="tk id">#counter.increment</span>' in out
    assert (
        '<span class="tk str">“Item 3”</span> into <span class="tk id">#home.search</span>' in out
    )
    assert "until settled (≤" in out and '<span class="tk num">3s</span>' in out
    # Preconditions are a collapsible table, not chips.
    assert '<details class="pre"' in out
    assert '<td class="pk">SAMPLE_SEED</td><td>5</td>' in out
    assert "class='skip'" in out  # planned-but-not-run steps are marked


def test_drag_step_renders_action_badge_and_direction() -> None:
    # `drag` (BE-0227) is wired into the report's action registries like swipe/pinch/rotate, so its
    # row shows the `drag` action badge and a tokenized "direction on <id> · amount" detail rather
    # than a blank cell (which an unregistered action would produce).
    definition = {
        "name": "s1",
        "steps": [{"drag": {"on": {"id": "gest.divider"}, "direction": "left", "amount": 0.5}}],
    }
    out = html_report("run9", [_passing()], definitions=[definition])
    assert ">drag</span>" in out  # the action badge from _ACTION_META
    assert 'left on <span class="tk id">#gest.divider</span>' in out
    assert '<span class="tk num">0.5</span>' in out


def test_directional_swipe_renders_amount_for_parity_with_drag() -> None:
    # A directional swipe's `amount` (the same screen-fraction field as drag's) now renders too, so a
    # non-default swipe distance is distinguishable in the report rather than silently identical.
    definition = {
        "name": "s1",
        "steps": [{"swipe": {"on": {"id": "feed"}, "direction": "up", "amount": 0.5}}],
    }
    out = html_report("run9", [_passing()], definitions=[definition])
    assert 'up on <span class="tk id">#feed</span>' in out
    assert '<span class="tk num">0.5</span>' in out


def test_steps_show_from_provenance_grouped() -> None:
    # Each planned step renders the natural-language phrase it was recorded from (BE-0044);
    # a run of identical consecutive `from:` is labeled once (emergent grouping). Only
    # `definitions` is passed (no `sources`), so the raw YAML isn't embedded and the count
    # reflects the rendered labels alone.
    definition = {
        "name": "s1",
        "steps": [
            {"tap": {"id": "settings.open"}, "from": "Open settings"},
            {"tap": {"id": "settings.reindex"}, "from": "Open settings"},
            {"wait": {"until": "settled", "timeout": 3.0}, "from": "Wait for the reindex"},
        ],
    }
    out = html_report("run9", [_passing()], definitions=[definition])
    assert 'class="stepfrom"' in out  # provenance rendered in the step detail
    assert "Wait for the reindex" in out
    assert out.count("Open settings") == 1  # the shared phrase is labeled once, not per step


def test_assert_step_splits_into_cells() -> None:
    # An assert step's multiple checks become a nested table, each split into
    # kind / target / comparison cells (instead of a joined "a; b; c" string).
    definition = {
        "name": "s1",
        "steps": [
            {
                "assert": [
                    {"value": {"sel": {"id": "ctrl.button.value"}, "equals": "0"}},
                    {"enabled": {"id": "ctrl.button"}},
                    {"disabled": {"id": "ctrl.buttonDisabled"}},
                ]
            }
        ],
    }
    out = html_report("run9", [_passing()], definitions=[definition])
    assert 'class="atbl"' in out
    assert '<span class="tk id">#ctrl.button.value</span>' in out
    assert '<span class="tk str">“0”</span>' in out
    assert '<span class="tk id">#ctrl.buttonDisabled</span>' in out
    assert "; enabled" not in out  # no longer joined on one line


def test_steps_section_has_label() -> None:
    out = html_report(
        "run9", [_passing()], definitions=[{"name": "s1", "steps": [{"tap": {"id": "a"}}]}]
    )
    assert 'class="steps-sec"' in out
    assert '<span class="deflbl">steps</span>' in out


def test_scenario_rich_yaml_toggle() -> None:
    # With raw YAML provided, the merged tab offers a Rich / YAML toggle.
    definition = {"name": "s1", "steps": [{"tap": {"id": "a"}}]}
    yaml = "- name: s1\n  steps:\n    - tap: { id: a }\n"
    out = html_report("run9", [_passing()], definitions=[definition], sources=[yaml])
    assert 'data-view="rich"' in out and 'data-view="yaml"' in out
    assert 'class="view view-rich active"' in out
    assert 'class="src"' in out and "tap: { id: a }" in out
    # No YAML source -> no toggle.
    assert 'data-view="yaml"' not in html_report("run9", [_passing()], definitions=[definition])


def test_html_interactive_structure(tmp_path: Path) -> None:
    sid = "00-s1"
    (tmp_path / sid).mkdir(parents=True)
    (tmp_path / sid / "device.log").write_text(
        "line one\nERROR boom\nline three\n", encoding="utf-8"
    )
    (tmp_path / sid / "appTrace.json").write_text(
        '[{"name":"reindex","begin":"t0","end":"t1","durationMs":12.3}]', encoding="utf-8"
    )
    r = RunResult(
        scenario="s1",
        ok=True,
        steps=[],
        expect_results=[],
        artifacts=[
            Artifact(f"{sid}/scenario.mp4", "video", "simctl"),
            Artifact(f"{sid}/device.log", "deviceLog", "simctl"),
            Artifact(f"{sid}/appTrace.json", "appTrace", "simctl"),
        ],
    )
    out = html_report("run1", [r], tmp_path)
    # collapsible section, tab switching, and the failure filter
    assert '<details class="scn"' in out
    assert 'data-tab="log"' in out and 'data-tab="trace"' in out
    assert 'class="logfilter"' in out
    assert 'data-act="only-failures"' in out
    # log embedded inline (filterable without a server) and trace rendered as a table
    assert "ERROR boom" in out
    assert "reindex" in out and "12.3" in out


def test_html_dark_mode_and_log_highlight() -> None:
    out = html_report("run9", [_passing()])
    assert "@media (prefers-color-scheme: dark)" in out  # dark-mode CSS is bundled
    assert ".log mark{" in out  # highlight style for log matches
    assert (
        "<mark>" in out and "</mark>" in out
    )  # the log filter wraps matches in <mark> (BE-0560 unit 6: built by a template literal, was '<mark>' concatenation)


def _group_scenario_result(*, second_step_id: str) -> tuple[Scenario, RunResult]:
    scenario = Scenario.model_validate(
        {
            "name": "grouped",
            "steps": [
                {
                    "group": {
                        "name": "login",
                        "steps": [{"tap": {"id": "a"}}, {"tap": {"id": second_step_id}}],
                    }
                }
            ],
        }
    )

    def resolve(_ref: str) -> object:
        raise AssertionError("no components in this scenario")

    expand_components([scenario], resolve)  # type: ignore[arg-type]
    driver = FakeDriver([_el("a", "A")])
    return scenario, run_scenario(driver, scenario)


def test_html_report_folds_a_passing_group() -> None:
    scenario, result = _group_scenario_result(second_step_id="a")
    definitions, sources = scenario_render_inputs([scenario])
    out = html_report("run1", [result], definitions=definitions, sources=sources)
    assert result.ok, result.failure
    assert "class='grouphead'" in out
    assert 'class="groupname">login<' in out
    assert "2 steps" in out
    assert 'aria-expanded="false"' in out
    # Both member rows are hidden by default (a passing group starts collapsed). The fold's DOM
    # key is `{group_id}-{position}` (`_fold_groups`), not the bare `group_id` — so two fragments
    # split from one invocation never share a `data-group-id`.
    assert out.count("data-group-id='0-0'") >= 3  # heading + at least 2 member rows
    assert "data-group-id='0-0' hidden" in out


def test_html_report_expands_a_failing_group() -> None:
    scenario, result = _group_scenario_result(second_step_id="missing")
    definitions, sources = scenario_render_inputs([scenario])
    out = html_report("run1", [result], definitions=definitions, sources=sources)
    assert not result.ok
    assert 'aria-expanded="true"' in out
    # No member row is hidden once the group contains a failure.
    assert "data-group-id='0-0' hidden" not in out
