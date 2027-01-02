"""Tests for the orchestrator run loop and one-shot actions (FakeDriver + FakeClock)."""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path
from typing import cast

import pytest
from _fakes.elements import el
from _fakes.guard import guard_rule
from _orch import FakeClock, _scenario

from bajutsu.common.assertions import EvalContext
from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.evidence import Artifact, FileSink, NullSink, step_view
from bajutsu.common.evidence.intervals import Interval
from bajutsu.common.evidence.network import (
    AppCommandReport,
    NetworkExchange,
    ScreenTransition,
)
from bajutsu.common.orchestrator import AlertGuardConfig, RunResult, run_scenario
from bajutsu.common.orchestrator.waits import WaitTrace
from bajutsu.common.report.format import video_seconds
from bajutsu.common.scenario import Interrupt, Mock, Relaunch, Scenario


class _QueryLoggingDriver(FakeDriver):
    """A `FakeDriver` that also logs `query()` into `actions`, so a test can order it against
    `screenshot()` (already logged) and the step's own action (BE-0341)."""

    def query(self) -> list[base.Element]:
        self.actions.append(("query", None))
        return super().query()


def test_happy_path_tap_and_expect() -> None:
    driver = FakeDriver([el("home.title", "ホーム"), el("settings.open", "設定", ["button"])])
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "open settings",
                "steps": [{"tap": {"id": "settings.open"}}],
                "expect": [{"exists": {"id": "home.title"}}],
            }
        ),
        clock=FakeClock(),
    )
    assert result.ok
    assert driver.actions == [("tap", {"id": "settings.open"})]


def test_progress_reports_each_step() -> None:
    """`progress` receives one line per step, labeled by the step name or action + target id."""
    driver = FakeDriver([el("counter.inc", "+", ["button"]), el("counter.val", "0")])
    lines: list[str] = []
    run_scenario(
        driver,
        _scenario(
            {
                "name": "count up",
                "steps": [
                    {"tap": {"id": "counter.inc"}},  # no name → "tap counter.inc"
                    {"name": "check it", "assert": [{"exists": {"id": "counter.val"}}]},
                ],
            }
        ),
        clock=FakeClock(),
        scenario_id="00-count-up",
        progress=lines.append,
    )
    assert lines == [
        "00-count-up · step 1: tap counter.inc",
        "00-count-up · step 2: check it",  # the step's own name wins over the action label
    ]


def test_run_scenario_records_duration() -> None:
    # The result carries the scenario's wall-clock (measured off the injected clock) so the
    # report can show per-scenario and total execution time.
    here = el("here", "H")
    driver = FakeDriver([])  # 'here' shows only after the first poll-sleep advances the clock

    def appear(_t: float) -> None:
        driver.screen = [here]

    scn = _scenario({"name": "d", "steps": [{"wait": {"for": {"id": "here"}, "timeout": 1}}]})
    result = run_scenario(driver, scn, clock=FakeClock(appear))
    assert result.ok
    assert result.duration_s == 0.05  # exactly one 0.05s poll elapsed


def test_relaunch_invokes_injected_callback() -> None:
    # A relaunch step calls the injected relauncher with its env/args overrides.
    seen: list[Relaunch] = []
    scn = _scenario(
        {"name": "r", "steps": [{"relaunch": {"env": {"SEED": "9"}, "args": ["--fresh"]}}]}
    )
    res = run_scenario(FakeDriver([el("home.title", "H")]), scn, relaunch=seen.append)
    assert res.ok, res.failure
    assert len(seen) == 1 and seen[0].env == {"SEED": "9"} and seen[0].args == ["--fresh"]


def test_relaunch_without_callback_fails_cleanly() -> None:
    # No relauncher injected (e.g. fake driver) -> a clear failure, not a crash.
    scn = _scenario({"name": "r", "steps": [{"relaunch": {}}]})
    res = run_scenario(FakeDriver([el("home.title", "H")]), scn)
    assert not res.ok and "relaunch" in (res.failure or "")


def test_react_transition_then_expect() -> None:
    home = [el("settings.open", "設定", ["button"])]
    settings = [el("settings.reindex", "再生成", ["button"]), el("settings.title", "設定")]

    def react(d: FakeDriver, kind: str, arg: object) -> None:
        if kind == "tap" and arg == {"id": "settings.open"}:
            d.screen = settings

    driver = FakeDriver(home, react=react)
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "drill into settings",
                "steps": [{"tap": {"id": "settings.open"}}, {"tap": {"id": "settings.reindex"}}],
                "expect": [{"exists": {"id": "settings.title"}}],
            }
        ),
        clock=FakeClock(),
    )
    assert result.ok


def test_tap_not_found_fails_and_stops() -> None:
    driver = FakeDriver([el("a", "A", ["button"])])
    result = run_scenario(
        driver,
        _scenario({"name": "x", "steps": [{"tap": {"id": "missing"}}, {"tap": {"id": "a"}}]}),
        clock=FakeClock(),
    )
    assert not result.ok
    assert result.failure is not None and "step 0" in result.failure
    assert len(result.steps) == 1  # stops after the failing step


def test_tap_ambiguous_fails() -> None:
    driver = FakeDriver([el("row.1", "A", ["cell"]), el("row.2", "B", ["cell"])])
    result = run_scenario(
        driver,
        _scenario({"name": "x", "steps": [{"tap": {"idMatches": "row.*"}}]}),
        clock=FakeClock(),
    )
    assert not result.ok
    assert "elements matched" in result.steps[0].reason  # ambiguous


def test_tap_ambiguous_reason_states_the_match_count() -> None:
    # The failure reason names *how many* elements matched, not just "ambiguous" — an author needs
    # the count to know a selector is too broad. Three matches → "3 elements matched", and the run
    # stops on it (a single action never taps "whatever matched first" — prime directive 2).
    driver = FakeDriver(
        [el("row.1", "A", ["cell"]), el("row.2", "B", ["cell"]), el("row.3", "C", ["cell"])]
    )
    result = run_scenario(
        driver,
        _scenario(
            {"name": "x", "steps": [{"tap": {"idMatches": "row.*"}}, {"tap": {"id": "row.1"}}]}
        ),
        clock=FakeClock(),
    )
    assert not result.ok
    reason = result.steps[0].reason
    assert (
        reason is not None and "3 elements matched" in reason
    )  # the exact match count, not a generic message
    assert len(result.steps) == 1  # stopped on the ambiguous step; the second tap never ran
    assert driver.actions == []  # nothing was tapped


def test_assert_step_intermediate() -> None:
    driver = FakeDriver([el("counter", "c", ["staticText"], value="3")])
    ok = run_scenario(
        driver,
        _scenario(
            {
                "name": "x",
                "steps": [{"assert": [{"value": {"sel": {"id": "counter"}, "equals": "3"}}]}],
            }
        ),
        clock=FakeClock(),
    )
    assert ok.ok
    bad = run_scenario(
        driver,
        _scenario(
            {
                "name": "x",
                "steps": [{"assert": [{"value": {"sel": {"id": "counter"}, "equals": "4"}}]}],
            }
        ),
        clock=FakeClock(),
    )
    assert not bad.ok
    assert bad.steps[0].assertion_results[0].ok is False


def test_type_and_swipe_actions() -> None:
    driver = FakeDriver([el("search.field", "検索", ["textField"]), el("list", "", ["table"])])
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "x",
                "steps": [
                    {"type": {"text": "hello", "into": {"id": "search.field"}}},
                    {"swipe": {"on": {"id": "list"}, "direction": "up"}},
                    {"swipe": {"from": [1, 2], "to": [3, 4]}},
                ],
            }
        ),
        clock=FakeClock(),
    )
    assert result.ok
    # The directional form is a scroll (BE-0227), the coordinate form a raw drag.
    assert [a[0] for a in driver.actions] == ["tap", "type", "scroll", "swipe"]


def test_step_level_assert_runs_a_real_visual_comparison(tmp_path: Path) -> None:
    """A step-level `assert` now runs the `visual` kind against a fresh, single-shot capture,
    instead of dropping the context the way BE-0250 Unit 2 made it drop. `responseSchema` is
    forwarded at that same branch now too — see
    `test_step_level_response_schema_matches_scenario_expect` below.
    """
    from bajutsu.common.assertions import EvalContext, VisualContext
    from bajutsu.common.evidence.redaction import Redactor
    from bajutsu.common.evidence.sink import RunArtifactWriter

    # A context whose baseline does not exist on disk: were the context still dropped, the failure
    # would read "no visual context provided"; forwarded, the comparison itself runs and fails on
    # the missing baseline instead, which is what this test locks in as the new behavior.
    vc = VisualContext(
        screenshot_path=tmp_path / "00-s" / "shot.png",
        baselines_dir=tmp_path / "baselines",
        writer=RunArtifactWriter(tmp_path, Redactor(None)),
        prefix="00-s",
    )
    driver = FakeDriver([el("home.title", "ホーム")])
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "step visual",
                "steps": [{"assert": [{"visual": {"baseline": "home.png"}}]}],
            }
        ),
        clock=FakeClock(),
        ctx=EvalContext(visual=vc),
    )
    assert not result.ok
    assert result.failure is not None and "baseline not found" in result.failure
    # The capture lands under this step's own evidence prefix, not the scenario-level path `vc`
    # itself names — `expect`'s own `visual-actual.png` and a step's must never collide.
    shots = [arg for k, arg in driver.actions if k == "screenshot"]
    assert len(shots) == 1
    assert isinstance(shots[0], str)
    assert str(tmp_path / "00-s" / "shot.png") not in shots[0]
    assert "visual-actual.png" in shots[0]


def test_step_level_assert_visual_scopes_capture_by_execution_index(tmp_path: Path) -> None:
    """Two executions of the same *named* step must not overwrite each other's capture.

    `_run_step_body` receives `step_id` from its caller and cannot assume it differs between
    executions, so the capture path scopes by `step_index` itself. Exercised by calling it directly
    with one fixed `step_id`, once per simulated execution.
    """
    from bajutsu.common.evidence.network import _no_transitions
    from bajutsu.common.orchestrator.loop._functions import _run_step_body
    from bajutsu.common.orchestrator.loop._loop_config import _LoopConfig
    from bajutsu.common.orchestrator.loop._step_io import _StepIO
    from bajutsu.common.orchestrator.types import _no_network
    from bajutsu.common.scenario import Step

    driver = FakeDriver([el("home.title", "ホーム")])
    step = Step.model_validate(
        {"name": "check row", "assert": [{"visual": {"baseline": "row.png"}}]}
    )
    ctx = _visual_ctx(tmp_path)
    cfg = _LoopConfig(
        driver=driver,
        scenario=Scenario.model_validate({"name": "s", "steps": []}),
        clock=FakeClock(),
        sink=NullSink(),
        alert_guard=None,
        wants_screen_changed=False,
        wall_offset_s=0.0,
        sid="sid",
        network=_no_network,
        relaunch=None,
        control=None,
        progress=None,
        mailbox=None,
        ctx=None,
        webview_bridge=None,
        transitions=_no_transitions,
        interrupts=None,
        locale=None,
        capture=None,
    )
    for index in (0, 1):
        _run_step_body(
            driver,
            step,
            "assert_",
            cfg,
            _StepIO(ctx=ctx, step_id="sid/check row", step_index=index),
        )
    shots = [arg for k, arg in driver.actions if k == "screenshot"]
    assert len(shots) == 2
    assert shots[0] != shots[1]


def test_step_level_assert_visual_scopes_capture_end_to_end_through_a_passing_for_each(
    tmp_path: Path,
) -> None:
    """Each execution of one named step captures under its own path, through the real call sites.

    A `forEach` over two rows, each passing its own `visual` check against a shared baseline. Here
    the runner gives each iteration its own `step_id` and `step_index`, unlike the test above, which
    holds `step_id` fixed to pin the scoping by `step_index`.
    """
    from PIL import Image

    class _ScreenshottingDriver(FakeDriver):
        def screenshot(self, path: str) -> None:
            Image.new("RGBA", (4, 4), (10, 20, 30, 255)).save(path)
            super().screenshot(path)

    baselines = tmp_path / "baselines"
    baselines.mkdir()
    Image.new("RGBA", (4, 4), (10, 20, 30, 255)).save(baselines / "row.png")

    driver = _ScreenshottingDriver([el("row.1", "", ["cell"]), el("row.2", "", ["cell"])])
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "step visual loop e2e",
                "steps": [
                    {
                        "forEach": {
                            "sel": {"traits": ["cell"]},
                            "as": "row",
                            "steps": [
                                {
                                    "name": "check row",
                                    "assert": [{"visual": {"baseline": "row.png"}}],
                                }
                            ],
                        }
                    }
                ],
            }
        ),
        clock=FakeClock(),
        ctx=_visual_ctx(tmp_path),
    )
    assert result.ok, result.failure
    shots = [arg for k, arg in driver.actions if k == "screenshot"]
    assert len(shots) == 2
    assert shots[0] != shots[1]
    for s in shots:
        assert isinstance(s, str)
        assert "visual-actual.png" in s


def test_step_level_assert_visual_hides_the_touch_markers_and_restores_them(
    tmp_path: Path,
) -> None:
    """The step-level capture goes through the same suspend/shutter/restore triple `expect` gets."""
    driver = FakeDriver([el("home.title", "ホーム")])
    run_scenario(
        driver,
        _scenario(
            {
                "name": "step visual markers",
                "preconditions": {
                    "subject": {
                        "launch": {
                            "env": {"BAJUTSU_TOUCH_MARKERS": "1", "BAJUTSU_CONTROL_CHANNEL": "1"}
                        }
                    }
                },
                "steps": [{"assert": [{"visual": {"baseline": "home.png"}}]}],
            }
        ),
        clock=FakeClock(),
        ctx=_visual_ctx(tmp_path),
        channel=_RecordingChannel(driver),
    )
    ordered = [k for k, _ in driver.actions if k in {"command", "screenshot"}]
    assert ordered == ["command", "screenshot", "command"]
    assert [arg for k, arg in driver.actions if k == "command"] == [False, True]


def test_step_level_assert_visual_clears_a_notification_banner_before_capturing(
    tmp_path: Path,
) -> None:
    """A banner sitting on screen when the step's own capture fires must not reach that screenshot.

    Unlike the unconditional per-step sweep that protects `after.png` (BE-0416 Unit 8), this clear
    runs *inside* the step body, before the poll that evaluates the `visual` entry — earlier than
    the per-step sweep ever runs.
    """
    driver = FakeDriver([el("home.title", "ホーム")])
    driver.notification_banner = (8.0, 58.7, 386.0, 78.7)
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "step visual banner",
                "steps": [{"assert": [{"visual": {"baseline": "home.png"}}]}],
            }
        ),
        clock=FakeClock(),
        ctx=_visual_ctx(tmp_path),
    )
    # The fake driver's banner never clears, so both this step-level clear and the unconditional
    # per-step sweep (which protects `after.png`) each swipe once — but both land on this step's own
    # `StepOutcome`, not on `expect_actuations`, which is where the drop-in `expect`-phase wrapper
    # would have sent the first one instead.
    assert [a.gesture for a in result.steps[0].actuations] == ["swipe", "swipe"]
    assert result.expect_actuations == []
    ordered = [k for k, _ in driver.actions if k in {"swipe", "screenshot"}]
    assert ordered[:2] == ["swipe", "screenshot"]


class _RecordingChannel:
    """A control channel that logs its commands into the driver's own action log (BE-0365).

    Sharing the driver's log is the point: the ordering this pins is "markers off, *then* shutter,
    then markers on", which two separate logs could not express.
    """

    def __init__(self, driver: FakeDriver, *, applies: bool = True, reason: str = "") -> None:
        self._driver = driver
        self._applies = applies
        self._reason = reason
        self._issued = 0

    def enqueue_command(self, capability: object, *, enabled: bool) -> str:
        self._issued += 1
        self._driver.actions.append(("command", enabled))
        return f"c{self._issued}"

    def enqueue_stub_table(self, mocks: object) -> str:
        self._issued += 1
        self._driver.actions.append(("stub_table", mocks))
        return f"c{self._issued}"

    def report_for(self, command_id: str) -> AppCommandReport:
        return AppCommandReport(id=command_id, applied=self._applies, reason=self._reason)

    # The rest of `Collector`, unexercised here (the ordering assertions read the driver's action
    # log, not these) — present only so this fake structurally satisfies `Collector | None`.
    def snapshot(self) -> list[NetworkExchange]:
        return []

    def snapshot_timed(self) -> list[tuple[NetworkExchange, float]]:
        return []

    def transitions_snapshot_timed(self) -> list[tuple[ScreenTransition, float]]:
        return []

    def clear(self) -> None:
        pass

    def stop(self) -> None:
        pass


def _visual_scenario(launch_env: dict[str, str]) -> Scenario:
    return _scenario(
        {
            "name": "visual one",
            "preconditions": {"subject": {"launch": {"env": launch_env}}},
            "steps": [],
            "expect": [{"visual": {"baseline": "home.png"}}],
        }
    )


def _visual_ctx(tmp_path: Path) -> EvalContext:
    from bajutsu.common.assertions import VisualContext
    from bajutsu.common.evidence.redaction import Redactor
    from bajutsu.common.evidence.sink import RunArtifactWriter

    return EvalContext(
        visual=VisualContext(
            screenshot_path=tmp_path / "00-s" / "shot.png",
            baselines_dir=tmp_path / "baselines",
            writer=RunArtifactWriter(tmp_path, Redactor(None)),
            prefix="00-s",
        )
    )


def test_a_visual_capture_hides_the_touch_markers_and_restores_them(tmp_path: Path) -> None:
    """The shutter fires between an acknowledged off and an acknowledged on (BE-0365 unit 3).

    This is the whole point of the channel: until it existed, a scenario comparing a screenshot had
    to run with the markers off from launch, costing the investigator the touch evidence for exactly
    the scenario they were looking at.
    """
    driver = FakeDriver([el("home.title", "ホーム")])
    (tmp_path / "00-s").mkdir(parents=True)
    run_scenario(
        driver,
        _visual_scenario({"BAJUTSU_TOUCH_MARKERS": "1", "BAJUTSU_CONTROL_CHANNEL": "1"}),
        clock=FakeClock(),
        ctx=_visual_ctx(tmp_path),
        channel=_RecordingChannel(driver),
    )
    ordered = [k for k, _ in driver.actions if k in {"command", "screenshot"}]
    assert ordered == ["command", "screenshot", "command"]
    assert [arg for k, arg in driver.actions if k == "command"] == [False, True]


def test_a_target_level_pin_hides_the_markers_even_when_the_scenario_pins_nothing_itself(
    tmp_path: Path,
) -> None:
    """A target's own `launchEnv` counts too, merged the same way the launch itself merges it.

    A target can pin `BAJUTSU_TOUCH_MARKERS`/`BAJUTSU_CONTROL_CHANNEL` for every scenario
    (`targets.<name>.launchEnv`) rather than relying on `run --touch-markers` to write them per
    scenario. Before `target_launch_env` existed, this predicate read the scenario's own
    `preconditions.launch_env` alone, so a scenario that set neither key itself looked exactly like
    one that opted out — the app drew markers the run loop never hid, and a `visual` comparison
    failed against the marker circle and trail instead of a real app defect.
    """
    driver = FakeDriver([el("home.title", "ホーム")])
    (tmp_path / "00-s").mkdir(parents=True)
    run_scenario(
        driver,
        _visual_scenario({}),  # the scenario itself pins neither key
        clock=FakeClock(),
        ctx=_visual_ctx(tmp_path),
        channel=_RecordingChannel(driver),
        target_launch_env={"BAJUTSU_TOUCH_MARKERS": "1", "BAJUTSU_CONTROL_CHANNEL": "1"},
    )
    ordered = [k for k, _ in driver.actions if k in {"command", "screenshot"}]
    assert ordered == ["command", "screenshot", "command"]
    assert [arg for k, arg in driver.actions if k == "command"] == [False, True]


def test_a_visual_capture_issues_no_command_when_the_scenario_did_not_arm_the_channel(
    tmp_path: Path,
) -> None:
    """Markers alone are not the trigger: an adopter's own launch env must not start commanding.

    The channel runs a timer inside the app under test, so bajutsu drives it only for the runs that
    asked for it — which `run --touch-markers` signals by setting both keys.
    """
    driver = FakeDriver([el("home.title", "ホーム")])
    (tmp_path / "00-s").mkdir(parents=True)
    run_scenario(
        driver,
        _visual_scenario({"BAJUTSU_TOUCH_MARKERS": "1"}),
        clock=FakeClock(),
        ctx=_visual_ctx(tmp_path),
        channel=_RecordingChannel(driver),
    )
    assert [k for k, _ in driver.actions if k == "command"] == []


def test_a_collector_with_no_channel_fails_the_scenario_rather_than_capturing_anyway(
    tmp_path: Path,
) -> None:
    """The command is not skipped: capturing anyway would compare an image carrying the markers."""
    driver = FakeDriver([el("home.title", "ホーム")])
    (tmp_path / "00-s").mkdir(parents=True)
    result = run_scenario(
        driver,
        _visual_scenario({"BAJUTSU_TOUCH_MARKERS": "1", "BAJUTSU_CONTROL_CHANNEL": "1"}),
        clock=FakeClock(),
        ctx=_visual_ctx(tmp_path),
        channel=None,
    )
    assert not result.ok
    assert result.failure is not None and "control channel" in result.failure
    assert [k for k, _ in driver.actions if k == "screenshot"] == []


def test_a_refused_command_fails_the_scenario_naming_the_apps_own_reason(tmp_path: Path) -> None:
    """A refusal reaches the scenario's own verdict, carrying the app's own reason end to end."""
    driver = FakeDriver([el("home.title", "ホーム")])
    (tmp_path / "00-s").mkdir(parents=True)
    result = run_scenario(
        driver,
        _visual_scenario({"BAJUTSU_TOUCH_MARKERS": "1", "BAJUTSU_CONTROL_CHANNEL": "1"}),
        clock=FakeClock(),
        ctx=_visual_ctx(tmp_path),
        channel=_RecordingChannel(
            driver, applies=False, reason="touch_visualization is compiled out"
        ),
    )
    assert not result.ok
    assert result.failure is not None and "touch_visualization is compiled out" in result.failure
    assert [k for k, _ in driver.actions if k == "screenshot"] == []


def test_a_visual_capture_hides_the_markers_on_the_post_alert_dismiss_retry_too(
    tmp_path: Path,
) -> None:
    """The `expect` phase captures twice when a blocking alert clears mid-check, and both need it.

    A prompt over the screen fails the first `exists` check, so the guard dismisses it and the
    retry runs its own capture (`loop.py`'s second `_capture_visual_actual` call site) — that
    capture must hide the markers exactly as the first one does, or a scenario that recovers from
    a prompt would compare an image the first capture's suspension never touched.
    """
    from _fakes.guard import AlertingDriver

    driver = AlertingDriver(on_dismiss=lambda d: setattr(d, "screen", [el("home.title", "ホーム")]))
    (tmp_path / "00-s").mkdir(parents=True)
    channel = _RecordingChannel(driver)
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "visual after alert",
                "preconditions": {
                    "subject": {
                        "launch": {
                            "env": {"BAJUTSU_TOUCH_MARKERS": "1", "BAJUTSU_CONTROL_CHANNEL": "1"}
                        }
                    }
                },
                "steps": [],
                "expect": [{"exists": {"id": "home.title"}}],
            }
        ),
        clock=FakeClock(),
        ctx=_visual_ctx(tmp_path),
        channel=channel,
        alert_guard=AlertGuardConfig(rules=[guard_rule()]),
    )
    assert result.ok, result.failure
    # Two captures: the first attempt (blocked by the prompt) and the post-dismiss retry, each its
    # own off/shutter/on triple.
    ordered = [k for k, _ in driver.actions if k in {"command", "screenshot"}]
    assert ordered == ["command", "screenshot", "command"] * 2
    assert [arg for k, arg in driver.actions if k == "command"] == [False, True, False, True]


_SCHEMA_ASSERT: dict[str, object] = {
    "responseSchema": {"schema": "items.json", "request": {"path": "/api/items"}}
}


def _schema_run(tmp_path: Path, body: str, *, in_expect: bool) -> RunResult:
    """Run one `responseSchema` assertion either as a step-level assert or as scenario `expect`."""
    from bajutsu.common.assertions import EvalContext, SchemaContext
    from bajutsu.common.evidence.network import NetworkExchange

    schemas = tmp_path / "schemas"
    schemas.mkdir(parents=True)
    (schemas / "items.json").write_text(
        json.dumps(
            {"type": "object", "required": ["id"], "properties": {"id": {"type": "integer"}}}
        ),
        encoding="utf-8",
    )
    exchange = NetworkExchange(method="GET", path="/api/items", status=200, responseBody=body)
    raw: dict[str, object] = {"name": "schema", "steps": []}
    if in_expect:
        raw["expect"] = [_SCHEMA_ASSERT]
    else:
        raw["steps"] = [{"assert": [_SCHEMA_ASSERT]}]
    return run_scenario(
        FakeDriver([el("home.title", "ホーム")]),
        _scenario(raw),
        clock=FakeClock(),
        network=lambda: [exchange],
        ctx=EvalContext(schema=SchemaContext(schemas_dir=schemas)),
    )


@pytest.mark.parametrize(("body", "ok"), [('{"id":1}', True), ('{"id":"x"}', False)])
def test_step_level_response_schema_matches_scenario_expect(
    tmp_path: Path, body: str, ok: bool
) -> None:
    """A step-level `responseSchema` gets the same verdict as in scenario `expect`."""
    step = _schema_run(tmp_path / "step", body, in_expect=False)
    expect = _schema_run(tmp_path / "expect", body, in_expect=True)
    assert step.ok is expect.ok is ok
    if not ok:
        assert step.failure is not None and "no schema context" not in step.failure


# --- pre-step report evidence capture (BE-0341) --------------------------------------------------


def test_pre_step_capture_precedes_a_mutating_action(tmp_path: Path) -> None:
    """The report's screenshot for a `tap` step is taken before the tap runs, not after."""
    driver = FakeDriver([el("go", "Go", ["button"]), el("next", "Next", ["button"])])
    run_scenario(
        driver,
        _scenario({"name": "x", "steps": [{"tap": {"id": "go"}}, {"tap": {"id": "next"}}]}),
        clock=FakeClock(),
        sink=FileSink(tmp_path / "run1"),
    )
    first_screenshot = next(i for i, (kind, _) in enumerate(driver.actions) if kind == "screenshot")
    first_tap = next(i for i, (kind, _) in enumerate(driver.actions) if kind == "tap")
    assert first_screenshot < first_tap


def test_pre_step_capture_precedes_a_non_mutating_step(tmp_path: Path) -> None:
    """The report's screenshot for an `assert`/`wait` step is taken before it reads the tree to
    evaluate itself — not just before a mutating action. The pre-step baseline call (screenshot
    only, BE-0407 Units 3-4) runs before `_run_step_body`, so the first screenshot logged precedes
    the first tree query logged either way — the assertion's/wait's own read.
    """
    driver = _QueryLoggingDriver([el("home.title", "ホーム")])
    run_scenario(
        driver,
        _scenario(
            {
                "name": "x",
                "steps": [
                    {"assert": [{"exists": {"id": "home.title"}}]},
                    {"wait": {"for": {"id": "home.title"}, "timeout": 1}},
                ],
            }
        ),
        clock=FakeClock(),
        sink=FileSink(tmp_path / "run1"),
    )
    first_screenshot = next(i for i, (kind, _) in enumerate(driver.actions) if kind == "screenshot")
    first_query = next(i for i, (kind, _) in enumerate(driver.actions) if kind == "query")
    assert first_screenshot < first_query


def test_every_step_records_both_screenshots(tmp_path: Path) -> None:
    """Every step records `before.png` and `after.png`, not just the scenario's last one — this
    scenario asks for no capture at all, so both come from the always-on baselines: the pre-step one
    (BE-0341) and the `screenshot.after` the post-step call always leads with. A step showing only
    the screen it was about to act on would leave the result it produced unrecorded."""
    driver = FakeDriver([el("a", "A", ["button"]), el("b", "B", ["button"])])
    run_dir = tmp_path / "run1"
    result = run_scenario(
        driver,
        _scenario({"name": "x", "steps": [{"tap": {"id": "a"}}, {"tap": {"id": "b"}}]}),
        clock=FakeClock(),
        sink=FileSink(run_dir),
    )
    assert result.ok
    for step in result.steps:
        names = {a.name for a in step.artifacts}
        assert {a.kind for a in step.artifacts} == {"screenshot", "elements"}
        assert any(name.endswith("before.png") for name in names)
        assert any(name.endswith("after.png") for name in names)
    # Each name is rooted at that step's own dir, so the two steps' shots never collide.
    assert {a.name for a in result.steps[0].artifacts} == {
        "x/step0/before.png",
        "x/step0/elements.json",
        "x/step0/after.png",
    }
    # One `after.png` per step: the shutter fires once, right after the step's action.
    assert all(
        len([a for a in step.artifacts if a.name.endswith("after.png")]) == 1
        for step in result.steps
    )


class _ScreenshottingDriver(FakeDriver):
    """A driver whose `screenshot` actually writes bytes, unlike `FakeDriver` (which only records
    the call) — needed to exercise BE-0407 Unit 1's byte-for-byte reuse end to end."""

    def __init__(self, screen: list[base.Element]) -> None:
        super().__init__(screen)
        self.screenshot_calls = 0

    def screenshot(self, path: str) -> None:
        super().screenshot(path)
        self.screenshot_calls += 1
        Path(path).write_bytes(f"shot{self.screenshot_calls}".encode())


def test_a_steps_before_png_reuses_the_previous_steps_after_png_bytes(tmp_path: Path) -> None:
    """Nothing acts between one step's `after.png` and the next step's `before.png`, so the second
    is a byte-for-byte copy of the first rather than a fresh capture (BE-0407 Unit 1): three real
    screenshots for two steps, not the four a fresh `before.png` each time would cost."""
    driver = _ScreenshottingDriver([el("a", "A", ["button"]), el("b", "B", ["button"])])
    run_dir = tmp_path / "run1"
    result = run_scenario(
        driver,
        _scenario({"name": "x", "steps": [{"tap": {"id": "a"}}, {"tap": {"id": "b"}}]}),
        clock=FakeClock(),
        sink=FileSink(run_dir),
    )
    assert result.ok
    # step0's before + step0/step1's after; step1's before is reused, not shot.
    assert driver.screenshot_calls == 3
    step0_after = run_dir / "x" / "step0" / "after.png"
    step1_before = run_dir / "x" / "step1" / "before.png"
    assert step1_before.read_bytes() == step0_after.read_bytes()


def test_screenshot_reuse_crosses_a_web_blocks_boundary(tmp_path: Path) -> None:
    """The screenshot reuse marker (BE-0407 Unit 1) does *not* reset around a `web` block, unlike
    the tree's `prev_after` (BE-0234): the shutter always targets the native driver, so it is the
    same screen throughout, web block or not. A native step, the web block's own nested step, and
    the native step after it all chain as byte-identical copies — one screenshot per step's
    `after.png`, and none of the three `before.png`s shot fresh."""
    native_screen = [
        el("a", "A", ["button"], frame=(0.0, 0.0, 400.0, 50.0)),
        el("app.webview", frame=(0.0, 50.0, 400.0, 700.0)),
        el("b", "B", ["button"], frame=(0.0, 750.0, 400.0, 50.0)),
    ]
    driver = _ScreenshottingDriver(native_screen)
    bridge = _FakeBridge([el("confirm", "Confirm", ["button"])])
    run_dir = tmp_path / "run1"
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "x",
                "steps": [
                    {"tap": {"id": "a"}},
                    {
                        "web": {
                            "within": {"id": "app.webview"},
                            "steps": [{"tap": {"id": "confirm"}}],
                        }
                    },
                    {"tap": {"id": "b"}},
                ],
            }
        ),
        clock=FakeClock(),
        sink=FileSink(run_dir),
        webview_bridge=bridge,
    )
    assert result.ok, result.failure
    # One shot per step's `after.png` (3), plus the very first `before.png` (no prior step to
    # reuse from) — 4 total, not the 6 a fresh `before.png` every step would cost.
    assert driver.screenshot_calls == 4
    web_leaf = next(s for s in result.steps if s.action == "tap" and s.index != 0)
    tap_b = next(s for s in result.steps if s.action == "tap" and s.index > web_leaf.index)
    step0_after = run_dir / "x" / "step0" / "after.png"
    web_before = run_dir / next(a.name for a in web_leaf.artifacts if a.name.endswith("before.png"))
    web_after = run_dir / next(a.name for a in web_leaf.artifacts if a.name.endswith("after.png"))
    step_b_before = run_dir / next(a.name for a in tap_b.artifacts if a.name.endswith("before.png"))
    assert web_before.read_bytes() == step0_after.read_bytes()
    assert step_b_before.read_bytes() == web_after.read_bytes()


def test_screenshot_reuse_is_disabled_for_a_handle_system_alert_step(tmp_path: Path) -> None:
    """A `handleSystemAlert` step always gets a fresh `before.png` (review follow-up): it exists to
    watch for exactly the kind of surprise arrival the reuse premise cannot rule out, so pairing it
    with a byte-copy of the previous step's screen would be the mismatch the exclusion prevents."""
    driver = _ScreenshottingDriver([el("go", "Go", ["button"])])
    driver.system_alert_buttons = [el(None, "Allow", ["button"])]
    run_dir = tmp_path / "run1"
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "x",
                "steps": [
                    {"tap": {"id": "go"}},
                    {"handleSystemAlert": {"sel": {"label": "Allow"}, "timeout": 5}},
                ],
            }
        ),
        clock=FakeClock(),
        sink=FileSink(run_dir),
    )
    assert result.ok, result.failure
    # Every step's `before.png` is a fresh shot: 4 calls for 2 steps, not the 3 reuse would cost.
    assert driver.screenshot_calls == 4
    alert_step = next(s for s in result.steps if s.action == "handle_system_alert")
    step0_after = run_dir / "x" / "step0" / "after.png"
    alert_before = run_dir / next(
        a.name for a in alert_step.artifacts if a.name.endswith("before.png")
    )
    assert alert_before.read_bytes() != step0_after.read_bytes()


def test_screenshot_reuse_is_disabled_when_the_scenario_declares_interrupts(
    tmp_path: Path,
) -> None:
    """Every step in a scenario declaring `interrupts` gets a fresh `before.png` (review
    follow-up), not only the step an interrupt actually fires on: an interstitial the condition
    does not match yet can still have appeared, and the scenario is already paying extra per-step
    cost for exactly this risk."""
    driver = _ScreenshottingDriver([el("a", "A", ["button"]), el("b", "B", ["button"])])
    run_dir = tmp_path / "run1"
    result = run_scenario(
        driver,
        _scenario({"name": "x", "steps": [{"tap": {"id": "a"}}, {"tap": {"id": "b"}}]}),
        clock=FakeClock(),
        sink=FileSink(run_dir),
        interrupts=[
            Interrupt.model_validate(
                {"condition": {"exists": {"id": "never.matches"}}, "steps": [{"tap": {"id": "a"}}]}
            )
        ],
    )
    assert result.ok, result.failure
    # 4 fresh shots for 2 steps, not the 3 reuse would cost.
    assert driver.screenshot_calls == 4


def test_screenshot_reuse_is_disabled_under_an_alert_guard(tmp_path: Path) -> None:
    """A configured `alert_guard` (target-config level, independent of a scenario's own
    `interrupts`) gets the same fresh-`before.png` treatment (review follow-up): a system alert it
    exists to catch can arrive between any two steps, the same asynchronous risk `interrupts`
    covers at the scenario level."""
    driver = _ScreenshottingDriver([el("a", "A", ["button"]), el("b", "B", ["button"])])
    run_dir = tmp_path / "run1"
    result = run_scenario(
        driver,
        _scenario({"name": "x", "steps": [{"tap": {"id": "a"}}, {"tap": {"id": "b"}}]}),
        clock=FakeClock(),
        sink=FileSink(run_dir),
        alert_guard=AlertGuardConfig(rules=[guard_rule()]),
    )
    assert result.ok, result.failure
    assert driver.screenshot_calls == 4


def test_final_capture_does_not_duplicate_a_rule_fired_after_png(tmp_path: Path) -> None:
    """When a `capturePolicy` rule already fires `screenshot.after` post-step on the scenario's
    last (and only) leaf step — e.g. a `result: failure` safety net on a failing final step — the
    always-on shutter must not shoot it a second time (review follow-up): both name the one file,
    so a duplicate would overwrite the pixel and leave two manifest entries for it."""
    driver = FakeDriver([el("a", "A", ["button"])])
    run_dir = tmp_path / "run1"
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "x",
                "capturePolicy": [{"on": {"result": "failure"}, "capture": ["screenshot.after"]}],
                "steps": [{"tap": {"id": "missing"}}],
            }
        ),
        clock=FakeClock(),
        sink=FileSink(run_dir),
    )
    assert not result.ok
    after_artifacts = [
        a
        for a in result.steps[0].artifacts
        if a.kind == "screenshot" and a.name.endswith("after.png")
    ]
    assert len(after_artifacts) == 1


@pytest.mark.usefixtures("no_position_rules")
def test_a_step_that_fails_before_it_acts_keeps_a_matched_pre_action_pair(
    tmp_path: Path,
) -> None:
    """A step that fails resolving `handleSystemAlert`'s label against an uncovered locale returns
    before it ever reaches the post-step capture, the only place a leaf step ordinarily gets a tree
    (BE-0407 Units 3-4 dropped it from the pre-step baseline). This is the one path that writes its
    own tree explicitly, right where it returns, so the step still records evidence — `before.png`
    and a matching `elements.json` — and records no `after.png`, since nothing acted and no later
    capture fills one in. That keeps the one path without a post-action screenshot internally
    consistent: the viewers show `before.png`, matching the tree they draw element frames from
    (review follow-up)."""
    driver = FakeDriver([el("a", "A", ["button"])])
    run_dir = tmp_path / "run1"
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "x",
                "steps": [
                    {
                        "handleSystemAlert": {
                            "prompt": "notifications",
                            "choice": "grant",
                            "timeout": 5,
                        }
                    }
                ],
            }
        ),
        clock=FakeClock(),
        sink=FileSink(run_dir),
        locale="de_DE",
    )
    assert not result.ok
    assert result.failure is not None and "language 'de'" in result.failure
    step0_names = {a.name for a in result.steps[0].artifacts}
    assert any(name.endswith("before.png") for name in step0_names)
    assert any(name.endswith("elements.json") for name in step0_names)
    assert not any(name.endswith("after.png") for name in step0_names)


@pytest.mark.usefixtures("no_position_rules")
def test_a_step_that_fails_before_it_acts_skips_the_tree_when_the_fallback_query_fails(
    tmp_path: Path,
) -> None:
    """The same uncovered-locale failure, but on the scenario's first step and with a driver that
    cannot be queried at all: the fallback query in the exception handler (BE-0407 Units 3-4) must
    not let that exception escape and crash the step — it logs and moves on, leaving `before.png`
    as the step's only evidence rather than a broken run."""

    class _UnqueryableDriver(FakeDriver):
        def query(self) -> list[base.Element]:
            raise ConnectionError("device unreachable")

    driver = _UnqueryableDriver([el("a", "A", ["button"])])
    run_dir = tmp_path / "run1"
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "x",
                "steps": [
                    {
                        "handleSystemAlert": {
                            "prompt": "notifications",
                            "choice": "grant",
                            "timeout": 5,
                        }
                    }
                ],
            }
        ),
        clock=FakeClock(),
        sink=FileSink(run_dir),
        locale="de_DE",
    )
    assert not result.ok
    assert result.failure is not None and "language 'de'" in result.failure
    step0_names = {a.name for a in result.steps[0].artifacts}
    assert any(name.endswith("before.png") for name in step0_names)
    assert not any(name.endswith("elements.json") for name in step0_names)
    assert not any(name.endswith("after.png") for name in step0_names)


@pytest.mark.usefixtures("no_position_rules")
def test_a_step_that_fails_before_it_acts_never_writes_a_stale_cached_tree(
    tmp_path: Path,
) -> None:
    """A *later* step's failed fresh query must not fall back to a stale `prev_after` left by the
    step before it: the screenshot gate already shot this step's `before.png` fresh (it is always
    a `handleSystemAlert` step reaching here), so pairing it with step0's older tree would be the
    exact mismatch the always-fresh policy exists to avoid (review follow-up)."""

    class _QueryFailsOnceQueried(FakeDriver):
        def __init__(self, screen: list[base.Element]) -> None:
            super().__init__(screen)
            self.queried = False

        def query(self) -> list[base.Element]:
            if self.queried:
                raise ConnectionError("device unreachable")
            self.queried = True
            return super().query()

    driver = _QueryFailsOnceQueried([el("a", "A", ["button"])])
    run_dir = tmp_path / "run1"
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "x",
                "steps": [
                    {"tap": {"id": "a"}},
                    {
                        "handleSystemAlert": {
                            "prompt": "notifications",
                            "choice": "grant",
                            "timeout": 5,
                        }
                    },
                ],
            }
        ),
        clock=FakeClock(),
        sink=FileSink(run_dir),
        locale="de_DE",
    )
    assert not result.ok
    assert result.failure is not None and "language 'de'" in result.failure
    assert len(result.steps) == 2
    step1_names = {a.name for a in result.steps[1].artifacts}
    assert any(name.endswith("before.png") for name in step1_names)
    assert not any(name.endswith("elements.json") for name in step1_names)


@pytest.mark.usefixtures("no_position_rules")
def test_a_step_that_fails_before_it_acts_queries_fresh_even_with_a_cached_tree(
    tmp_path: Path,
) -> None:
    """This exception fires only for a `handleSystemAlert` step, which the screenshot-reuse gate
    (BE-0407 Unit 1) always shoots fresh for — so the tree the exception handler writes must be
    just as fresh, never a carried-over `prev_after`, or a viewer could pair the fresh screenshot
    with an older tree that predates an interstitial the screenshot already shows. A query happens
    here even though the previous step already left a perfectly good `prev_after` behind."""

    class _CountingDriver(FakeDriver):
        def __init__(self, screen: list[base.Element]) -> None:
            super().__init__(screen)
            self.queries = 0

        def query(self) -> list[base.Element]:
            self.queries += 1
            return super().query()

    driver = _CountingDriver([el("a", "A", ["button"])])
    run_dir = tmp_path / "run1"
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "x",
                "steps": [
                    {"tap": {"id": "a"}},
                    {
                        "handleSystemAlert": {
                            "prompt": "notifications",
                            "choice": "grant",
                            "timeout": 5,
                        }
                    },
                ],
            }
        ),
        clock=FakeClock(),
        sink=FileSink(run_dir),
        locale="de_DE",
    )
    assert not result.ok
    assert result.failure is not None and "language 'de'" in result.failure
    assert len(result.steps) == 2
    step1_names = {a.name for a in result.steps[1].artifacts}
    assert any(name.endswith("before.png") for name in step1_names)
    assert any(name.endswith("elements.json") for name in step1_names)
    # step0's post-step write (1) + step1's exception-handler query (1), not zero — a stale
    # `prev_after` from step0 must not be reused here.
    assert driver.queries == 2


def test_a_step_nested_in_an_if_gets_the_evidence_pair_its_container_does_not(
    tmp_path: Path,
) -> None:
    """Evidence is attributed to the *leaf* step that acts, never to the `if` container around it:
    the nested `tap` records the `before.png` / `after.png` pair, the `if`'s own outcome stays
    artifact-less (BE-0341). The pair comes from the two always-on captures the leaf itself runs,
    so this holds wherever the leaf sits in the scenario."""
    driver = FakeDriver([el("a", "A", ["button"]), el("b", "B", ["button"])])
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "x",
                "steps": [
                    {"tap": {"id": "a"}},
                    {
                        "if": {
                            "condition": {"exists": {"id": "b"}},
                            "then": [{"tap": {"id": "b"}}],
                        }
                    },
                ],
            }
        ),
        clock=FakeClock(),
        sink=FileSink(tmp_path / "run1"),
    )
    assert result.ok
    # The `if` container's own outcome carries no capture artifacts; the nested `tap` it ran does.
    if_outcome = next(s for s in result.steps if s.action == "if_")
    leaf_outcome = next(s for s in result.steps if s.action == "tap" and s.index != 0)
    assert if_outcome.artifacts == []
    leaf_names = {a.name for a in leaf_outcome.artifacts}
    assert any(name.endswith("before.png") for name in leaf_names)
    assert any(name.endswith("after.png") for name in leaf_names)


def test_for_each_iterations_each_get_their_own_evidence_pair(tmp_path: Path) -> None:
    """A `forEach` iteration is a leaf step like any other, so each one records its own
    `before.png` / `after.png` pair. The `forEach` container is not: it acts on nothing itself, so
    its own outcome stays artifact-less, since evidence follows the step that acts (BE-0341)."""
    driver = FakeDriver(
        [
            el("a", "A", ["button"]),
            el("item.1", "Item 1", ["cell"]),
            el("item.2", "Item 2", ["cell"]),
        ]
    )
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "x",
                "steps": [
                    {"tap": {"id": "a"}},
                    {
                        "forEach": {
                            "sel": {"idMatches": "item.*"},
                            "as": "current",
                            "steps": [{"tap": {"id": "${vars.current}"}}],
                        }
                    },
                ],
            }
        ),
        clock=FakeClock(),
        sink=FileSink(tmp_path / "run1"),
    )
    assert result.ok, result.failure
    for_each_outcome = next(s for s in result.steps if s.action == "for_each")
    assert for_each_outcome.artifacts == []
    iteration_taps = [s for s in result.steps if s.action == "tap" and s.index != 0]
    assert len(iteration_taps) == 2  # both items matched
    for tap in iteration_taps:
        names = {a.name for a in tap.artifacts}
        assert any(name.endswith("before.png") for name in names)
        assert any(name.endswith("after.png") for name in names)
    # One shot for the last iteration, like every other step: nothing adds a second afterwards.
    assert len([a for a in iteration_taps[-1].artifacts if a.name.endswith("after.png")]) == 1


def test_a_trailing_no_match_for_each_leaves_the_last_acting_step_its_evidence_pair(
    tmp_path: Path,
) -> None:
    """A trailing `forEach` that matches nothing never calls `_handle_action`, so it records no
    evidence of its own and takes none from the step before it: that step keeps the complete
    `before.png` / `after.png` pair its own captures wrote (BE-0341)."""
    driver = FakeDriver([el("a", "A", ["button"])])  # no `item.*` elements to match
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "x",
                "steps": [
                    {"tap": {"id": "a"}},
                    {
                        "forEach": {
                            "sel": {"idMatches": "item.*"},
                            "as": "current",
                            "steps": [{"tap": {"id": "${vars.current}"}}],
                        }
                    },
                ],
            }
        ),
        clock=FakeClock(),
        sink=FileSink(tmp_path / "run1"),
    )
    assert result.ok, result.failure
    tap_outcome = next(s for s in result.steps if s.action == "tap")
    names = {a.name for a in tap_outcome.artifacts}
    assert any(name.endswith("before.png") for name in names)
    assert any(name.endswith("after.png") for name in names)


class _FakeBridge:
    """Minimal `DomSource` for a `web` block: canned DOM elements, no-op writes."""

    def __init__(self, dom_elements: list[base.Element]) -> None:
        self._elements = dom_elements

    def session(self, webview_id: str, frame: base.Frame) -> AbstractContextManager[None]:
        return nullcontext()

    def query_dom(self, webview_id: str) -> list[base.Element]:
        return self._elements

    def tap_element(self, webview_id: str, point: base.Point) -> None:
        pass

    def type_text(self, webview_id: str, text: str) -> None:
        pass

    def scroll_to(self, webview_id: str, element_id: str) -> None:
        pass


def test_pre_step_capture_takes_no_tree_for_a_blocks_first_nested_step_without_screen_changed(
    tmp_path: Path,
) -> None:
    """A `web` block's first nested step pays no pre-step query at all when nothing would consume
    it (BE-0407 Units 3-4): with no `screenChanged` policy, `before` stays `None` regardless of
    `prev_after`, so seeding it here would be pure waste. The step still ends with exactly one
    `elements` entry — the post-step capture's — holding the DOM tree, never the native screen the
    sink call's screenshot targets."""
    native_screen = [el("app.webview", frame=(0.0, 0.0, 400.0, 800.0))]
    dom_elements: list[base.Element] = [
        el("confirm", "Confirm", ["button"], frame=(10.0, 10.0, 100.0, 20.0))
    ]
    bridge = _FakeBridge(dom_elements)
    driver = FakeDriver(native_screen)
    run_dir = tmp_path / "run1"
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "x",
                "steps": [
                    {
                        "web": {
                            "within": {"id": "app.webview"},
                            "steps": [{"tap": {"id": "confirm"}}],
                        }
                    }
                ],
            }
        ),
        clock=FakeClock(),
        sink=FileSink(run_dir),
        webview_bridge=bridge,
    )
    assert result.ok, result.failure
    leaf_outcome = next(s for s in result.steps if s.action == "tap")
    els_artifact = next(a for a in leaf_outcome.artifacts if a.kind == "elements")
    written = json.loads((run_dir / els_artifact.name).read_text(encoding="utf-8"))
    assert any(e["identifier"] == "confirm" for e in written)  # the DOM tree, not the native one
    assert sum(1 for a in leaf_outcome.artifacts if a.kind == "elements") == 1
    names = {a.name for a in leaf_outcome.artifacts}
    assert any(name.endswith("before.png") for name in names)
    assert any(name.endswith("after.png") for name in names)


def test_pre_step_screen_changed_seed_recovers_when_the_first_web_query_fails(
    tmp_path: Path,
) -> None:
    """With a `screenChanged` policy, a `web` block's first nested step still tries to seed
    `prev_after` from the web driver — and a failed attempt must not crash the step (BE-0341 review
    follow-up): `before`'s own computation reads fresh again on its own, so a transient bridge
    hiccup here costs a retry, not a failure. The bridge recovers in time for that retry, modeling a
    transient failure rather than a permanently dead bridge."""

    class _FlakyBridge(_FakeBridge):
        def __init__(self, dom_elements: list[base.Element]) -> None:
            super().__init__(dom_elements)
            self.calls = 0

        def query_dom(self, webview_id: str) -> list[base.Element]:
            self.calls += 1
            if self.calls == 1:
                raise ConnectionError("bridge unreachable")
            return super().query_dom(webview_id)

    native_screen = [el("app.webview", frame=(0.0, 0.0, 400.0, 800.0))]
    driver = FakeDriver(native_screen)
    run_dir = tmp_path / "run1"
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "x",
                "capturePolicy": [
                    {"on": {"event": "screenChanged"}, "capture": ["screenshot.before"]}
                ],
                "steps": [
                    {
                        "web": {
                            "within": {"id": "app.webview"},
                            "steps": [{"type": {"text": "hi"}}],
                        }
                    }
                ],
            }
        ),
        clock=FakeClock(),
        sink=FileSink(run_dir),
        webview_bridge=_FlakyBridge([]),
    )
    assert result.ok, result.failure
    leaf_outcome = next(s for s in result.steps if s.action == "type")
    names = {a.name for a in leaf_outcome.artifacts}
    assert any(name.endswith("before.png") for name in names)
    assert sum(1 for a in leaf_outcome.artifacts if a.kind == "elements") == 1


def test_a_web_block_step_resolves_to_an_unpaired_screenshot_and_tree(tmp_path: Path) -> None:
    """End to end: a `web` block's screenshot comes from the native driver (a `WebContextDriver`
    cannot take one) while its tree comes from the WebView, whose frames are in the WebView's own
    coordinate space. Each artifact records the driver it came from, so `step_view` refuses to pair
    them and no viewer draws WebView frames onto a native image."""
    native_screen = [el("app.webview", frame=(0.0, 0.0, 400.0, 800.0))]
    driver = FakeDriver(native_screen)
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "x",
                "steps": [
                    {
                        "web": {
                            "within": {"id": "app.webview"},
                            "steps": [{"type": {"text": "hi"}}],
                        }
                    }
                ],
            }
        ),
        clock=FakeClock(),
        sink=FileSink(tmp_path / "run1"),
        webview_bridge=_FakeBridge([el("field", "Field", ["textField"])]),
    )
    assert result.ok, result.failure
    leaf = next(s for s in result.steps if s.action == "type")
    depicts = {(a.kind, a.depicts) for a in leaf.artifacts if a.kind in ("screenshot", "elements")}
    # No `screenChanged` policy, so the pre-step baseline takes no tree at all here (BE-0407 Units
    # 3-4): only the post-step `elements` entry exists, still from the WebView.
    assert depicts == {
        ("screenshot", "fake:before"),
        ("screenshot", "fake:after"),
        ("elements", "webview:after"),
    }
    view = step_view((a.kind, a.name, a.depicts) for a in leaf.artifacts)
    assert view.screenshot is not None and view.elements is not None and not view.paired


def test_a_native_step_resolves_to_a_paired_screenshot_and_tree(tmp_path: Path) -> None:
    """The ordinary path, pinned beside the `web` block above: one driver reads both halves, so the
    post-action image and the post-action tree pair and a viewer keeps its element frames."""
    driver = FakeDriver([el("a", "A", ["button"])])
    result = run_scenario(
        driver,
        _scenario({"name": "x", "steps": [{"tap": {"id": "a"}}]}),
        clock=FakeClock(),
        sink=FileSink(tmp_path / "run1"),
    )
    assert result.ok, result.failure
    view = step_view((a.kind, a.name, a.depicts) for a in result.steps[0].artifacts)
    assert view.paired
    assert view.screenshot is not None and view.screenshot.endswith("after.png")


def test_pre_step_query_marks_prev_after_fresh_for_the_interrupt_guard(tmp_path: Path) -> None:
    """The pre-step baseline's own `active_driver.query()` for a `web` block's first nested step
    (BE-0341) must count as a *fresh* read for the interrupt guard's `before_is_fresh` bookkeeping,
    not just for `prev_after` — otherwise, with a `screenChanged` policy configured, the guard sees
    `before_is_fresh=False` for a tree it did not actually need to re-read and pays a redundant
    second `query_dom()` (review follow-up)."""

    class _CountingBridge(_FakeBridge):
        def __init__(self, dom_elements: list[base.Element]) -> None:
            super().__init__(dom_elements)
            self.calls = 0

        def query_dom(self, webview_id: str) -> list[base.Element]:
            self.calls += 1
            return super().query_dom(webview_id)

    native_screen = [el("app.webview", frame=(0.0, 0.0, 400.0, 800.0))]
    dom_elements: list[base.Element] = [el("field", "Field", ["textField"])]
    bridge = _CountingBridge(dom_elements)
    driver = FakeDriver(native_screen)
    run_dir = tmp_path / "run1"
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "x",
                "capturePolicy": [
                    {"on": {"event": "screenChanged"}, "capture": ["screenshot.before"]}
                ],
                "steps": [
                    {
                        "web": {
                            "within": {"id": "app.webview"},
                            "steps": [{"type": {"text": "hi"}}],
                        }
                    }
                ],
            }
        ),
        clock=FakeClock(),
        sink=FileSink(run_dir),
        webview_bridge=bridge,
        interrupts=[
            Interrupt.model_validate(
                {"condition": {"exists": {"id": "never.matches"}}, "steps": [{"tap": {"id": "x"}}]}
            )
        ],
    )
    assert result.ok, result.failure
    # Two queries: the pre-step baseline's own, and the pre-existing, unrelated post-step read
    # every web-block step already pays (BE-0234 Unit 2, out of scope here). Without this fix, the
    # interrupt guard's `before_is_fresh` check sees the pre-step tree as stale and pays a third,
    # redundant `query_dom()`.
    assert bridge.calls == 2


def test_every_step_writes_the_tree_that_matches_its_displayed_screenshot(
    tmp_path: Path,
) -> None:
    """Content check, not just call ordering: every step's elements.json holds the *post-action*
    tree, the moment `after.png` shows and the moment both viewers draw element frames for. The
    pre-step baseline writes the pre-action tree first (BE-0341), but the file has one fixed
    filename and the post-step capture always re-captures `elements`, so the surviving content is
    the post-action read — for the scenario's last step too, which is captured like any other.
    """

    def react(d: FakeDriver, kind: str, arg: object) -> None:
        if kind != "tap":
            return
        if arg == {"id": "a"}:
            d.screen = [el("a", "A", ["button"]), el("b", "B", ["button"]), el("mid", "Mid")]
        elif arg == {"id": "b"}:
            d.screen = [el("a", "A", ["button"]), el("b", "B", ["button"]), el("final", "Final")]

    driver = FakeDriver([el("a", "A", ["button"]), el("b", "B", ["button"])], react=react)
    run_dir = tmp_path / "run1"
    result = run_scenario(
        driver,
        _scenario({"name": "x", "steps": [{"tap": {"id": "a"}}, {"tap": {"id": "b"}}]}),
        clock=FakeClock(),
        sink=FileSink(run_dir),
    )
    assert result.ok, result.failure

    def _tree_ids(step_index: int) -> set[str | None]:
        art = next(a for a in result.steps[step_index].artifacts if a.kind == "elements")
        data = json.loads((run_dir / art.name).read_text(encoding="utf-8"))
        return {e["identifier"] for e in data}

    # step0's tap revealed "mid": its elements.json describes that screen, the one `after.png`
    # shows — not the original screen the pre-step baseline wrote first.
    assert _tree_ids(0) == {"a", "b", "mid"}
    # The same holds for the last step, whose own tap produced "final".
    assert _tree_ids(1) == {"a", "b", "final"}
    names = {a.name for a in result.steps[1].artifacts}
    assert any(name.endswith("after.png") for name in names)


def test_extract_still_reads_the_settled_post_action_value(tmp_path: Path) -> None:
    """`extract` is unaffected by the pre-step baseline: it still copies out the settled
    post-action value, never the pre-step snapshot (BE-0341 leaves BE-0299 untouched)."""

    def react(d: FakeDriver, kind: str, arg: object) -> None:
        if kind == "tap":
            d.screen = [el("counter", "counter", value="1"), el("go", "Go", ["button"])]

    driver = FakeDriver(
        [el("counter", "counter", value="0"), el("go", "Go", ["button"])], react=react
    )
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "x",
                "steps": [
                    {
                        "tap": {"id": "go"},
                        "extract": {"n": {"sel": {"id": "counter"}, "prop": "value"}},
                    },
                    {"assert": [{"value": {"sel": {"id": "counter"}, "equals": "${vars.n}"}}]},
                ],
            }
        ),
        clock=FakeClock(),
        sink=FileSink(tmp_path / "run1"),
    )
    assert result.ok, result.failure


# --- video/step timestamp sync: started_at corrected by the video interval's true_start ----------


class _VideoSink:
    """A NullSink twin that hands back one video interval with a fixed `true_start`.

    `measured_start` is settled by the real `Interval.stop()`, which needs a finished file
    on disk; here it is set on the interval the moment `finish_scenario_intervals` is called, which
    is the same ordering `run_scenario` depends on — the anchor is resolved *after* the finalize.
    """

    def add_secret_values(self, values: object) -> None:  # EvidenceSink shape
        return None  # these doubles write no artifact, so there is nothing to mask

    def __init__(self, true_start: float | None, measured_start: float | None = None) -> None:
        self._true_start = true_start
        self._measured_start = measured_start

    def capture(
        self,
        driver: base.Driver,
        step_id: str,
        kinds: list[str],
        *,
        elements: list[base.Element] | None = None,
        elements_source: str | None = None,
        reuse_before_screenshot: Artifact | None = None,
    ) -> list[Artifact]:
        return []

    def write_step_document(self, *args: object, **kwargs: object) -> Artifact | None:
        return None

    def wait_diagnostic(
        self, step_id: str, *, trace: WaitTrace, elements: list[base.Element]
    ) -> Artifact | None:
        return None

    def start_scenario_intervals(self, scenario_id: str, kinds: list[str]) -> list[Interval]:
        return [Interval(kind="video", path=Path("scenario.mp4"), true_start=self._true_start)]

    def finish_scenario_intervals(
        self, scenario_id: str, started: list[Interval]
    ) -> list[Artifact]:
        for interval in started:
            interval.measured_start = self._measured_start
        return []


# The fixed wall clock every test below injects. A `FakeClock` puts scenario_start at 0.0, so a
# recorded timestamp reads as this epoch plus the elapsed monotonic time — which is exactly the
# anchor-pair conversion under test (BE-0348).
_WALL = 1_700_000_000.0


def _run_with_video(
    true_start: float | None,
    wall_clock: Callable[[], float] = lambda: _WALL,
    measured_start: float | None = None,
) -> RunResult:
    driver = FakeDriver([el("go", "Go", ["button"])])
    return run_scenario(
        driver,
        _scenario({"name": "x", "steps": [{"tap": {"id": "go"}}]}),
        clock=FakeClock(),
        sink=_VideoSink(true_start, measured_start),
        wall_clock=wall_clock,
    )


def test_started_at_is_absolute_and_carries_no_video_correction() -> None:
    # A step records the wall-clock instant it began, never a video-relative offset (BE-0348) — so
    # the confirmed true_start moves the *anchor*, not the step's own timestamp. Both the confirmed
    # and the unconfirmed case therefore stamp the same started_at; only video_anchor_s differs.
    unconfirmed = _run_with_video(None)
    assert unconfirmed.steps[0].started_at == _WALL
    assert unconfirmed.video_anchor_s == _WALL

    # The Android/web case: true_start precedes scenario_start by 2.5s, so the anchor moves 2.5s
    # earlier — canceling the extra pre-launch footage the video already carries.
    confirmed = _run_with_video(true_start=-2.5)
    assert confirmed.steps[0].started_at == _WALL
    assert confirmed.video_anchor_s == _WALL - 2.5


@pytest.mark.parametrize(
    ("true_start", "expected"),
    [
        pytest.param(None, 0.0, id="uncorrected"),
        pytest.param(-2.5, 2.5, id="corrected"),
    ],
)
def test_the_report_derives_the_same_video_relative_seconds_the_run_used_to_bake_in(
    true_start: float | None, expected: float
) -> None:
    # The behavior a report reader sees must be unchanged by the move to absolute storage: the
    # video-relative seek offset is now computed at render time from the two persisted values, and it
    # is the same number the run loop used to compute in-flight (0.0 uncorrected, 2.5 corrected).
    result = _run_with_video(true_start)
    assert (
        video_seconds(result.steps[0].started_at, video_anchor_s=result.video_anchor_s) == expected
    )


def test_the_wall_clock_is_read_once_so_every_step_shares_one_anchor() -> None:
    # The anchor pair is what makes a step's timestamp a *derived* value. A regression that stamped
    # each step from its own `time.time()` read would still produce plausible absolute numbers, so
    # prove the derivation with a wall clock that moves on every call: read once, every step's
    # timestamp is `_WALL + elapsed`; read per step, the second step would carry the later reading.
    readings = iter([_WALL, _WALL + 100.0, _WALL + 200.0])
    here = el("here", "H")
    driver = FakeDriver([])

    def appear(_t: float) -> None:
        driver.screen = [here]

    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "x",
                "steps": [
                    {"wait": {"for": {"id": "here"}, "timeout": 1}},
                    {"tap": {"id": "here"}},
                ],
            }
        ),
        clock=FakeClock(appear),
        sink=_VideoSink(None),
        wall_clock=lambda: next(readings),
    )
    # A `wait` step's poll-sleep advances the monotonic clock, so the elapsed term is load-bearing
    # too: the second step postdates the first, but by real elapsed time well under the 100s a
    # second wall-clock reading would have injected.
    first, second = (s.started_at for s in result.steps)
    assert first == _WALL
    assert _WALL < second < _WALL + 100.0
    assert result.wall_offset_s == _WALL  # scenario_start is 0.0 on a FakeClock


def test_an_untrusted_positive_offset_leaves_the_anchor_uncorrected(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # true_start after scenario_start is not expected in production (BE-0346's Motivation), so the
    # offset is not trusted at all — it is suppressed with a warning rather than applied, which would
    # otherwise pull the anchor *past* the steps it anchors and flatten their derived seconds to 0.0.
    with caplog.at_level("WARNING"):
        result = _run_with_video(true_start=10.0)
    assert result.steps[0].started_at == _WALL
    assert result.video_anchor_s == _WALL
    assert any("is after scenario_start" in r.message for r in caplog.records)


def test_the_recordings_own_origin_wins_over_the_start_confirmation_proxy() -> None:
    # `true_start` marks when a *side signal* fired — a first flushed byte, a device-side
    # pid, a browser page that exists — and each sits its own distance from the frame the recording
    # actually opens on. Once the recording is finalized it states that distance itself, so the
    # measured origin replaces the proxy rather than averaging with it.
    result = _run_with_video(true_start=-2.5, measured_start=-4.0)
    assert result.video_anchor_s == _WALL - 4.0


def test_a_measured_origin_after_scenario_start_is_trusted(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # The `true_start` branch treats a positive offset as an anomaly, because a proxy that fires
    # after scenario_start says the signal is wrong. A *measured* origin says something different
    # and ordinary: the recorder opened on its first frame a beat after the scenario did. Trust it —
    # the report's own `max(0.0, …)` floor is what keeps an early step on the recording.
    with caplog.at_level("WARNING"):
        result = _run_with_video(true_start=None, measured_start=0.75)
    assert result.video_anchor_s == _WALL + 0.75
    assert not any("is after scenario_start" in r.message for r in caplog.records)


def test_an_unmeasurable_recording_keeps_the_proxy_anchor() -> None:
    # The degradation contract: a duration that could not be read (a dropped pull, a truncated
    # finalize, a container this build cannot parse) leaves every run exactly where BE-0346 left it.
    result = _run_with_video(true_start=-2.5, measured_start=None)
    assert result.video_anchor_s == _WALL - 2.5


# --- setMocks: the mid-scenario stub table (BE-0365 unit 4) -------------------------------------


def _set_mocks_scenario() -> Scenario:
    return _scenario(
        {
            "name": "stub swap",
            "steps": [
                {"tap": {"id": "refresh"}},
                {"setMocks": [{"match": {"path": "/me"}, "respond": {"status": 500}}]},
                {"tap": {"id": "refresh"}},
                {"setMocks": []},
            ],
        }
    )


def test_set_mocks_sends_the_table_between_the_steps_around_it() -> None:
    """The table reaches the app after the step before it and before the step after it — the
    acknowledgement is what orders the swap, not a sleep."""
    driver = FakeDriver([el("refresh", "Refresh")])
    result = run_scenario(
        driver, _set_mocks_scenario(), clock=FakeClock(), channel=_RecordingChannel(driver)
    )
    assert result.ok, result.failure
    ordered = [(k, a) for k, a in driver.actions if k in {"tap", "stub_table"}]
    assert [k for k, _ in ordered] == ["tap", "stub_table", "tap", "stub_table"]
    first, second = (cast(list[Mock], a) for k, a in ordered if k == "stub_table")
    assert [m.match.path for m in first] == ["/me"] and first[0].respond.status == 500
    assert second == []  # an empty table is sent, not skipped


def test_a_refused_stub_table_fails_its_own_step_and_stops_the_scenario() -> None:
    driver = FakeDriver([el("refresh", "Refresh")])
    result = run_scenario(
        driver,
        _set_mocks_scenario(),
        clock=FakeClock(),
        channel=_RecordingChannel(driver, applies=False, reason="stub table compiled out"),
    )
    assert not result.ok
    assert [s.ok for s in result.steps] == [True, False]
    assert "control channel" in result.steps[1].reason
    assert "stub table compiled out" in result.steps[1].reason
    assert [k for k, _ in driver.actions].count("tap") == 1  # the step after never ran


def test_set_mocks_without_a_collector_fails_the_step_loudly() -> None:
    driver = FakeDriver([el("refresh", "Refresh")])
    result = run_scenario(driver, _set_mocks_scenario(), clock=FakeClock())
    assert not result.ok
    assert "no collector at all" in result.steps[1].reason
