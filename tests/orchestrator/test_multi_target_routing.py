"""Tests for routing a scenario's steps across several live targets (BE-0428).

The step loop drives one `_StepRunner` per declared target over one shared `StepLoopState`, so
every target sees the same step numbering, the same outcome list, and — the point of the feature —
the same `${vars.*}` dict. Each target has its own `FakeDriver` here, so "this step ran against the
right target" is checkable directly: a driver only records the actions actually dispatched to it.

Nothing an LLM decides enters any of this. Routing reads `step.target`, a declared field the
load-time validator already checked (prime directive 1).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from _fakes.elements import el
from _fakes.guard import AlertingDriver, guard_rule
from _orch import FakeClock, _scenario

from bajutsu.common.assertions import EvalContext, VisualContext
from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.evidence import Artifact, NullSink
from bajutsu.common.evidence.intervals import Interval
from bajutsu.common.evidence.redaction import Redactor
from bajutsu.common.evidence.sink import RunArtifactWriter
from bajutsu.common.orchestrator import AlertGuardConfig, RunResult, TargetRuntime, run_scenario
from bajutsu.common.orchestrator.loop._step_runner import _StepRunner
from bajutsu.common.scenario import Interrupt, Scenario

_APP_SCREEN = [el("app.button", label="tap me"), el("app.value", value="7")]
_WEB_SCREEN = [el("web.button", label="click me"), el("web.value", value="7")]


def _runtimes(**drivers: FakeDriver) -> dict[str, TargetRuntime]:
    """One runtime per named target, each over its own driver and a sink that writes nothing."""
    return {name: TargetRuntime(driver=driver, sink=NullSink()) for name, driver in drivers.items()}


def _run(scenario: Scenario, **drivers: FakeDriver) -> RunResult:
    """Run *scenario* with one target per keyword argument; the first is the primary."""
    primary = next(iter(drivers))
    return run_scenario(
        drivers[primary],
        scenario,
        FakeClock(),
        target_runtimes=_runtimes(**drivers),
        primary_target=primary,
    )


def _taps(driver: FakeDriver) -> list[object]:
    """The selectors this driver was actually asked to tap."""
    return [arg for kind, arg in driver.actions if kind == "tap"]


def test_each_step_is_dispatched_to_its_own_targets_driver() -> None:
    # The headline case: two targets interleaved, not two contiguous blocks. Each driver must see
    # exactly its own steps, in order — a driver that saw the other's would mean routing fell back
    # to the primary.
    app, web = FakeDriver(screen=list(_APP_SCREEN)), FakeDriver(screen=list(_WEB_SCREEN))
    r = _run(
        _scenario(
            {
                "name": "interleaved",
                "targets": ["app", "web"],
                "steps": [
                    {"target": "app", "tap": {"id": "app.button"}},
                    {"target": "web", "tap": {"id": "web.button"}},
                    {"target": "app", "tap": {"id": "app.value"}},
                    {"target": "web", "tap": {"id": "web.value"}},
                ],
            }
        ),
        app=app,
        web=web,
    )
    assert r.ok, r.failure
    assert _taps(app) == [{"id": "app.button"}, {"id": "app.value"}]
    assert _taps(web) == [{"id": "web.button"}, {"id": "web.value"}]


def test_every_step_carries_the_target_it_ran_against() -> None:
    # The report's half of the same fact: `StepOutcome.target` names the declared target, so a
    # reader can tell which platform produced each row without re-reading the scenario file.
    app, web = FakeDriver(screen=list(_APP_SCREEN)), FakeDriver(screen=list(_WEB_SCREEN))
    r = _run(
        _scenario(
            {
                "name": "labelled",
                "targets": ["app", "web"],
                "steps": [
                    {"target": "app", "tap": {"id": "app.button"}},
                    {"target": "web", "tap": {"id": "web.button"}},
                ],
            }
        ),
        app=app,
        web=web,
    )
    assert [o.target for o in r.steps] == ["app", "web"]


def test_one_declared_target_still_labels_its_steps() -> None:
    # A scenario declaring exactly one target lets its steps omit the name, but they still ran
    # against a named target — leaving the report blank there would make it look like a run that
    # declared none.
    app = FakeDriver(screen=list(_APP_SCREEN))
    r = _run(
        _scenario({"name": "single", "targets": ["app"], "steps": [{"tap": {"id": "app.button"}}]}),
        app=app,
    )
    assert [o.target for o in r.steps] == ["app"]


def test_a_scenario_declaring_no_targets_leaves_the_label_empty() -> None:
    # The "empty means not applicable" convention: nothing changes for a scenario that declares no
    # targets, so an existing report keeps reading exactly what it did before.
    app = FakeDriver(screen=list(_APP_SCREEN))
    r = run_scenario(
        app, _scenario({"name": "legacy", "steps": [{"tap": {"id": "app.button"}}]}), FakeClock()
    )
    assert [o.target for o in r.steps] == [""]


def test_steps_share_one_numbering_across_targets() -> None:
    # One `StepLoopState` spans every target, so evidence `step_id`s stay unique across the
    # scenario. Per-target counters would give two targets' first steps the same id, and the second
    # would overwrite the first's screenshots.
    app, web = FakeDriver(screen=list(_APP_SCREEN)), FakeDriver(screen=list(_WEB_SCREEN))
    r = _run(
        _scenario(
            {
                "name": "numbered",
                "targets": ["app", "web"],
                "steps": [
                    {"target": "app", "tap": {"id": "app.button"}},
                    {"target": "web", "tap": {"id": "web.button"}},
                    {"target": "app", "tap": {"id": "app.value"}},
                ],
            }
        ),
        app=app,
        web=web,
    )
    assert [o.index for o in r.steps] == [0, 1, 2]


class _StepIdSink(NullSink):
    """Records every `step_id` `.capture()` is asked to write evidence under."""

    def __init__(self) -> None:
        self.step_ids: list[str] = []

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
        self.step_ids.append(step_id)
        return []


def test_every_targets_steps_nest_under_its_own_folder_once_two_targets_are_declared() -> None:
    # Two or more declared targets means two or more devices' worth of screenshots would otherwise
    # sit in the same flat `<sid>/<stepId>/` folders with nothing but `manifest.json`'s own
    # `StepOutcome.target` to tell them apart. Once a second target is declared, every step's own
    # evidence nests under its own routed target's folder instead — the primary included.
    sink = _StepIdSink()
    app, web = FakeDriver(screen=list(_APP_SCREEN)), FakeDriver(screen=list(_WEB_SCREEN))
    r = run_scenario(
        app,
        _scenario(
            {
                "name": "nested",
                "targets": ["app", "web"],
                "steps": [
                    {"target": "app", "tap": {"id": "app.button"}},
                    {"target": "web", "tap": {"id": "web.button"}},
                ],
            }
        ),
        FakeClock(),
        scenario_id="00-nested",
        sink=sink,
        target_runtimes={
            "app": TargetRuntime(driver=app, sink=sink),
            "web": TargetRuntime(driver=web, sink=sink),
        },
        primary_target="app",
    )
    assert r.ok, r.failure
    assert any(sid.startswith("00-nested/app/") for sid in sink.step_ids)
    assert any(sid.startswith("00-nested/web/") for sid in sink.step_ids)
    # Neither target's steps land directly under the scenario dir once a second target exists.
    assert not any(sid.startswith("00-nested/step") for sid in sink.step_ids)


def test_one_declared_target_keeps_its_steps_flat() -> None:
    # A scenario naming exactly one target has nothing to disambiguate from, so its steps keep
    # today's flat `<sid>/<stepId>/` layout rather than gaining a same-named folder for no reason.
    sink = _StepIdSink()
    app = FakeDriver(screen=list(_APP_SCREEN))
    r = run_scenario(
        app,
        _scenario({"name": "single", "targets": ["app"], "steps": [{"tap": {"id": "app.button"}}]}),
        FakeClock(),
        scenario_id="00-single",
        sink=sink,
        target_runtimes={"app": TargetRuntime(driver=app, sink=sink)},
        primary_target="app",
    )
    assert r.ok, r.failure
    assert set(sink.step_ids) == {"00-single/step0"}


def test_a_value_one_target_extracts_reaches_an_assertion_on_another() -> None:
    # The motivation's own second claim: `live_bindings` is one dict per `run_scenario` call, shared
    # by every target's runner, so a value the app-side step captured names the record the web-side
    # assertion checks. Without this, a cross-platform test could only assert that *some* value
    # changed, never that it was the right one.
    app, web = FakeDriver(screen=list(_APP_SCREEN)), FakeDriver(screen=list(_WEB_SCREEN))
    r = _run(
        _scenario(
            {
                "name": "shared-vars",
                "targets": ["app", "web"],
                "steps": [
                    {
                        "target": "app",
                        "tap": {"id": "app.button"},
                        "extract": {"picked": {"sel": {"id": "app.value"}}},
                    },
                    {"target": "web", "tap": {"id": "web.value"}},
                ],
                "expect": [
                    {
                        "target": "web",
                        "value": {"sel": {"id": "web.value"}, "equals": "${vars.picked}"},
                    }
                ],
            }
        ),
        app=app,
        web=web,
    )
    assert r.ok, r.failure
    assert [a.ok for a in r.expect_results] == [True]


def test_expect_is_polled_against_each_entrys_own_target() -> None:
    # `expect` groups by target and polls each one's own driver, so an assertion naming the web
    # target is never checked against the app target's tree — which is what makes "act here, verify
    # there" a single verdict rather than two runs a reviewer reconciles by hand.
    app = FakeDriver(screen=[el("shared.value", value="app-side")])
    web = FakeDriver(screen=[el("shared.value", value="web-side")])
    r = _run(
        _scenario(
            {
                "name": "per-target-expect",
                "targets": ["app", "web"],
                "steps": [{"target": "app", "tap": {"id": "shared.value"}}],
                "expect": [
                    {
                        "target": "app",
                        "value": {"sel": {"id": "shared.value"}, "equals": "app-side"},
                    },
                    {
                        "target": "web",
                        "value": {"sel": {"id": "shared.value"}, "equals": "web-side"},
                    },
                ],
            }
        ),
        app=app,
        web=web,
    )
    assert r.ok, r.failure
    assert [a.target for a in r.expect_results] == ["app", "web"]


def test_expect_results_come_back_in_declared_order() -> None:
    # Grouping by target regroups the polls, never the results: a reader sees the block as written.
    app = FakeDriver(screen=[el("shared.value", value="app-side")])
    web = FakeDriver(screen=[el("shared.value", value="web-side")])
    r = _run(
        _scenario(
            {
                "name": "order",
                "targets": ["app", "web"],
                "steps": [{"target": "app", "tap": {"id": "shared.value"}}],
                "expect": [
                    {
                        "target": "web",
                        "value": {"sel": {"id": "shared.value"}, "equals": "web-side"},
                    },
                    {
                        "target": "app",
                        "value": {"sel": {"id": "shared.value"}, "equals": "app-side"},
                    },
                    {"target": "web", "exists": {"sel": {"id": "shared.value"}}},
                ],
            }
        ),
        app=app,
        web=web,
    )
    assert [a.target for a in r.expect_results] == ["web", "app", "web"]


def test_a_failing_step_on_the_second_target_fails_the_scenario() -> None:
    # One verdict for the whole scenario, which is the point: a web-side miss fails the run the
    # same way an app-side one does, rather than passing because the app half was fine.
    app, web = FakeDriver(screen=list(_APP_SCREEN)), FakeDriver(screen=list(_WEB_SCREEN))
    r = _run(
        _scenario(
            {
                "name": "second-fails",
                "targets": ["app", "web"],
                "steps": [
                    {"target": "app", "tap": {"id": "app.button"}},
                    {"target": "web", "tap": {"id": "web.missing"}},
                ],
            }
        ),
        app=app,
        web=web,
    )
    assert not r.ok
    assert r.failure is not None
    assert "web.missing" in r.failure


def test_a_step_inside_a_web_block_stays_on_its_blocks_own_target() -> None:
    # A step nested inside a `web:` block carries no `target` of its own — its active driver is the
    # block's `WebContextDriver`, and falling back to the primary target's driver would silently run
    # it against the app surface underneath the WebView.
    app = FakeDriver(screen=list(_APP_SCREEN))
    web = FakeDriver(screen=[el("web.host", label="host")])
    r = _run(
        _scenario(
            {
                "name": "nested-web",
                "targets": ["app", "web"],
                "steps": [
                    {"target": "app", "tap": {"id": "app.button"}},
                    {
                        "target": "web",
                        "web": {
                            "within": {"id": "web.host"},
                            "steps": [{"tap": {"id": "dom.go"}}],
                        },
                    },
                ],
            }
        ),
        app=app,
        web=web,
    )
    # The block's own nested step never reaches the app target, whatever it did inside the bridge.
    assert _taps(app) == [{"id": "app.button"}]
    assert all(o.target in {"app", "web"} for o in r.steps)


class _FakeControl:
    """A `DeviceControl` double that reports one fixed clipboard value."""

    posture_strategy_name: str | None = None
    posture_settle_timeout: float | None = None

    def __init__(self, clipboard: str) -> None:
        self._clipboard = clipboard

    def get_clipboard(self) -> str:
        return self._clipboard

    def set_location(self, lat: float, lon: float) -> None:  # pragma: no cover — unused here
        raise NotImplementedError

    def posture_pending(self, angle: float) -> str | None:  # pragma: no cover — unused here
        return None

    def follow_display(self) -> None:  # pragma: no cover — unused here
        pass

    def set_posture(self, angle: float) -> None:  # pragma: no cover — unused here
        raise NotImplementedError

    def get_posture(self) -> float:  # pragma: no cover — unused here
        raise NotImplementedError

    def set_orientation(self, orientation: str) -> None:  # pragma: no cover — unused here
        raise NotImplementedError

    def get_orientation(self) -> base.OrientationReading:  # pragma: no cover — unused here
        raise NotImplementedError

    def push(self, payload: dict[str, object]) -> None:  # pragma: no cover — unused here
        raise NotImplementedError

    def clear_keychain(self) -> None:  # pragma: no cover — unused here
        raise NotImplementedError

    def clear_clipboard(self) -> None:  # pragma: no cover — unused here
        raise NotImplementedError

    def set_clipboard(self, text: str) -> None:  # pragma: no cover — unused here
        raise NotImplementedError

    def home(self) -> None:  # pragma: no cover — unused here
        raise NotImplementedError

    def foreground(self) -> None:  # pragma: no cover — unused here
        raise NotImplementedError

    def override_status_bar(self, **kwargs: str | int) -> None:  # pragma: no cover — unused here
        raise NotImplementedError

    def clear_status_bar(self) -> None:  # pragma: no cover — unused here
        raise NotImplementedError


def test_a_clipboard_expect_entry_reads_its_own_targets_control() -> None:
    # A `clipboard` assertion in `expect` naming a non-primary target must read that target's own
    # pasteboard, not the primary's — the two devices' clipboards are independent (BE-0428).
    app, web = FakeDriver(screen=list(_APP_SCREEN)), FakeDriver(screen=list(_WEB_SCREEN))
    app_control, web_control = _FakeControl("app-clip"), _FakeControl("web-clip")
    r = run_scenario(
        app,
        _scenario(
            {
                "name": "clipboard-per-target",
                "targets": ["app", "web"],
                "steps": [{"target": "app", "tap": {"id": "app.button"}}],
                "expect": [
                    {"target": "app", "clipboard": {"equals": "app-clip"}},
                    {"target": "web", "clipboard": {"equals": "web-clip"}},
                ],
            }
        ),
        FakeClock(),
        control=app_control,
        target_runtimes={
            "app": TargetRuntime(driver=app, sink=NullSink(), control=app_control),
            "web": TargetRuntime(driver=web, sink=NullSink(), control=web_control),
        },
        primary_target="app",
    )
    assert r.ok, r.failure
    assert [a.ok for a in r.expect_results] == [True, True]


def _alert_button(label: str) -> base.Element:
    return {
        "identifier": None,
        "label": label,
        "traits": ["button"],
        "value": None,
        "frame": (0.0, 0.0, 10.0, 10.0),
        "nativeZ": None,
    }


def test_alert_guard_retry_polls_every_expect_entry_against_its_own_target(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The alert stands for one arriving after the step; the scenario-entry read would clear it first.
    monkeypatch.setattr(_StepRunner, "_clear_entry_alert", lambda *_a, **_k: None)

    # BE-0428 regression: the retry `_evaluate_expect` run after a guard dismissal must forward
    # `target_runtimes`/`primary_target` exactly like the first evaluation. Before the fix, the
    # retry call site dropped both, so every entry — the `web` one included — was silently
    # re-polled against the primary's driver instead of its own.
    #
    # The guard itself only ever inspects the *primary* target's driver (it is a property of the
    # scenario, not of any one target), so `app` carries a real system-alert button for it to
    # dismiss; `web` starts with the wrong value so the first `expect` evaluation fails and the
    # guard fires at all, and the dismissal's own `react` hook flips it to the right one — standing
    # in for whatever the alert was covering on that platform's own client.
    def on_dismiss(_d: AlertingDriver) -> None:
        web.screen[0] = el("shared.value", value="web-side")

    app = AlertingDriver(
        [el("shared.value", value="app-side")], label="Allow", on_dismiss=on_dismiss
    )
    web = FakeDriver(screen=[el("shared.value", value="not-yet-set")])

    r = run_scenario(
        app,
        _scenario(
            {
                "name": "retry-routes-per-target",
                "targets": ["app", "web"],
                "steps": [{"target": "app", "tap": {"id": "shared.value"}}],
                "expect": [
                    {
                        "target": "app",
                        "value": {"sel": {"id": "shared.value"}, "equals": "app-side"},
                    },
                    {
                        "target": "web",
                        "value": {"sel": {"id": "shared.value"}, "equals": "web-side"},
                    },
                ],
            }
        ),
        FakeClock(),
        alert_guard=AlertGuardConfig(rules=[guard_rule("Allow")]),
        target_runtimes={
            "app": TargetRuntime(driver=app, sink=NullSink()),
            "web": TargetRuntime(driver=web, sink=NullSink()),
        },
        primary_target="app",
    )
    # If the retry fell back to the primary (`app`)'s driver for the `web` entry, that entry would
    # keep reading "app-side" off the app driver and never pass.
    assert r.ok, r.failure
    assert [a.target for a in r.expect_results] == ["app", "web"]


def _visual_ctx(tmp_path: Path, prefix: str) -> EvalContext:
    """A real `VisualContext` under *tmp_path*, scoped to *prefix* — the same per-target prefix
    `_eval_context_for` (pipeline.py) reserves for a non-primary target's own capture."""
    shot_dir = tmp_path / prefix
    shot_dir.mkdir(parents=True, exist_ok=True)
    return EvalContext(
        visual=VisualContext(
            screenshot_path=shot_dir / "visual-actual.png",
            baselines_dir=tmp_path / "baselines",
            writer=RunArtifactWriter(tmp_path, Redactor(None)),
            prefix=prefix,
        )
    )


def test_a_visual_expect_entry_captures_its_own_targets_screen(tmp_path: Path) -> None:
    # BE-0428 regression: `_capture_visual_actual` used to run once, against the primary's driver
    # and context, before `_evaluate_expect` was even called — so a `visual` entry naming a second
    # target read a screenshot that was never taken (`ctx.visual.screenshot_path` was reserved by
    # `_eval_context_for` but nothing wrote it), raising `FileNotFoundError` out of the assertion
    # rather than a clean pass/fail. The fix moves the capture inside `_evaluate_expect`, once per
    # referenced target, using that target's own driver and context.
    app, web = FakeDriver(screen=list(_APP_SCREEN)), FakeDriver(screen=list(_WEB_SCREEN))
    r = run_scenario(
        app,
        _scenario(
            {
                "name": "visual-per-target",
                "targets": ["app", "web"],
                "steps": [{"target": "app", "tap": {"id": "app.button"}}],
                "expect": [
                    {"target": "app", "visual": {"baseline": "app.png"}},
                    {"target": "web", "visual": {"baseline": "web.png"}},
                ],
            }
        ),
        FakeClock(),
        ctx=_visual_ctx(tmp_path, "00-s"),
        target_runtimes={
            "app": TargetRuntime(driver=app, sink=NullSink(), ctx=_visual_ctx(tmp_path, "00-s")),
            "web": TargetRuntime(
                driver=web, sink=NullSink(), ctx=_visual_ctx(tmp_path, "00-s/web")
            ),
        },
        primary_target="app",
    )
    # Neither baseline exists yet, so both `visual` entries fail on the missing-baseline path —
    # not on a crash — which is what proves each target's own screenshot was actually captured.
    assert not r.ok
    assert r.failure is not None
    assert "crash" not in r.failure.lower()
    assert ("screenshot", str(tmp_path / "00-s" / "visual-actual.png")) in app.actions
    assert ("screenshot", str(tmp_path / "00-s" / "web" / "visual-actual.png")) in web.actions


def test_a_step_naming_an_unbuilt_target_fails_loudly_rather_than_silently_misrouting() -> None:
    # `step.target` is a declared field the load-time validator already checked against
    # `scenario.targets`, so a name absent from the live `by_target` map is a wiring defect — the
    # caller never built a runtime for a target the scenario declares — not an authoring mistake.
    # Falling through to the current driver would silently run the step against the wrong device
    # (prime directive 2: an ambiguous routing decision must fail, not guess).
    app = FakeDriver(screen=list(_APP_SCREEN))
    web = FakeDriver(screen=list(_WEB_SCREEN))
    scenario = _scenario(
        {
            "name": "orphaned-target",
            "targets": ["app", "web"],
            "steps": [
                {"target": "app", "tap": {"id": "app.button"}},
                {"target": "web", "tap": {"id": "web.button"}},
            ],
        }
    )
    # Only "app" gets a live runtime, standing in for a caller that forgot to build one for "web"
    # even though the scenario declares it.
    result = run_scenario(
        app,
        scenario,
        FakeClock(),
        target_runtimes={"app": TargetRuntime(driver=app, sink=NullSink())},
        primary_target="app",
    )
    assert "no live runtime" in (result.failure or "")
    assert _taps(web) == []  # never reached — the failure is loud, not a silent misroute


class _ReuseTrackingSink(NullSink):
    """Records what `reuse_before_screenshot` each step's `before` capture was given, and hands
    back a distinct `after.png` artifact per step so a later step has something real to (wrongly)
    reuse if the bug under test were still present."""

    def __init__(self) -> None:
        self.reuse_by_step: dict[str, Artifact | None] = {}
        self.after_by_step: dict[str, Artifact] = {}
        self._next_id = 0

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
        if "screenshot.before" in kinds:
            self.reuse_by_step[step_id] = reuse_before_screenshot
        if "screenshot.after" in kinds:
            self._next_id += 1
            artifact = Artifact(
                name=f"after-{self._next_id}.png", kind="screenshot", provider=driver.name
            )
            self.after_by_step[step_id] = artifact
            return [artifact]
        return []


def test_returning_to_the_primary_after_a_detour_does_not_reuse_the_others_screenshot() -> None:
    # BE-0428 review: `_route`'s reset compared runner identity (`other is not self`), which never
    # fires on a switch *back* to the primary — the top-level loop always calls `_route` on the
    # primary's own runner, so `other is self` there regardless of which target the *previous* step
    # ran against. An `app, web, app` sequence then let the third step's `before` reuse the second
    # step's `after.png`, a different device's pixels, as if nothing had actuated in between. The fix
    # compares the previous step's own target name (`state.last_target`) instead, which does fire on
    # the return to "app".
    sink = _ReuseTrackingSink()
    app, web = FakeDriver(screen=list(_APP_SCREEN)), FakeDriver(screen=list(_WEB_SCREEN))
    r = run_scenario(
        app,
        _scenario(
            {
                "name": "detour",
                "targets": ["app", "web"],
                "steps": [
                    {"target": "app", "tap": {"id": "app.button"}},
                    {"target": "web", "tap": {"id": "web.button"}},
                    {"target": "app", "tap": {"id": "app.value"}},
                    {"target": "app", "tap": {"id": "app.button"}},
                ],
            }
        ),
        FakeClock(),
        sink=sink,
        target_runtimes={
            "app": TargetRuntime(driver=app, sink=sink),
            "web": TargetRuntime(driver=web, sink=sink),
        },
        primary_target="app",
    )
    assert r.ok, r.failure
    reused = list(sink.reuse_by_step.values())
    assert len(reused) == 4
    assert reused[0] is None  # scenario's first step ever: nothing to reuse yet
    assert reused[1] is None  # first step on "web": a different device, never app's own after.png
    assert reused[2] is None  # back on "app": must not reuse "web"'s after.png either
    # The other direction, same test: two consecutive steps on the *same* target must still reuse —
    # nothing actuated a different device in between, so a matching `last_target` must NOT reset.
    step_ids = list(sink.reuse_by_step)
    assert reused[3] is not None
    assert reused[3] == sink.after_by_step[step_ids[2]]


# --- every declared target's own scenario-wide video (BE-0428) ------------------------------------


class _VideoTargetSink:
    """A NullSink twin that finalizes one video artifact per call it is given a "video" interval
    for — the fake this file's video tests need, since `NullSink` always answers empty and so never
    proves a target's own sink got its own interval lifecycle at all."""

    def add_secret_values(self, values: object) -> None:  # EvidenceSink shape
        return None  # these doubles write no artifact, so there is nothing to mask

    def __init__(self, true_start: float | None = None) -> None:
        self._true_start = true_start
        self.finished_ids: list[str] = []

    def capture(self, *args: object, **kwargs: object) -> list[Artifact]:
        return []

    def write_step_document(self, *args: object, **kwargs: object) -> Artifact | None:
        return None

    def wait_diagnostic(self, *args: object, **kwargs: object) -> Artifact | None:
        return None

    def start_scenario_intervals(self, scenario_id: str, kinds: list[str]) -> list[Interval]:
        if "video" not in kinds:
            return []
        return [
            Interval(
                kind="video", path=Path(f"{scenario_id}/scenario.mp4"), true_start=self._true_start
            )
        ]

    def finish_scenario_intervals(
        self, scenario_id: str, started: list[Interval]
    ) -> list[Artifact]:
        self.finished_ids.append(scenario_id)
        out = []
        for iv in started:
            iv.measured_start = self._true_start
            out.append(Artifact(name=f"{scenario_id}/scenario.mp4", kind=iv.kind, provider="fake"))
        return out


def test_every_other_declared_targets_own_video_is_finalized_and_tagged() -> None:
    # BE-0428: `run_scenario` used to start/finish scenario-wide intervals (video, deviceLog,
    # appTrace) only on the primary's own sink — a second target's own lease recorded nothing into
    # the report at all, however its own config asked for video. Each other declared target's own
    # sink now gets the same start/finish lifecycle, its artifact tagged with its own name — and
    # namespaced under it (`{sid}/web/…`) so it cannot collide with the primary's `scenario.mp4`.
    # The primary's own recording nests under its own name too, the same way, once a second target
    # is declared — rather than staying bare at `{sid}/scenario.mp4`.
    app, web = FakeDriver(screen=list(_APP_SCREEN)), FakeDriver(screen=list(_WEB_SCREEN))
    app_sink, web_sink = _VideoTargetSink(), _VideoTargetSink()
    r = run_scenario(
        app,
        _scenario(
            {
                "name": "cross",
                "targets": ["app", "web"],
                "steps": [
                    {"target": "app", "tap": {"id": "app.button"}},
                    {"target": "web", "tap": {"id": "web.button"}},
                ],
            }
        ),
        FakeClock(),
        sink=app_sink,
        capture=["video"],
        target_runtimes={
            "app": TargetRuntime(driver=app, sink=app_sink, capture=["video"]),
            "web": TargetRuntime(driver=web, sink=web_sink, capture=["video"]),
        },
        primary_target="app",
    )
    assert r.ok, r.failure
    videos = [a for a in r.artifacts if a.kind == "video"]
    assert len(videos) == 2
    primary_video = next(a for a in videos if a.target == "")
    web_video = next(a for a in videos if a.target == "web")
    assert "/web/" in web_video.name
    assert "/app/" in primary_video.name
    # The primary's own anchor is unaffected (unprefixed field); the extra target gets its own.
    assert "web" in r.target_video_anchors
    assert web_sink.finished_ids  # the web sink's own finish was actually called, not skipped


def test_a_caller_that_omits_primary_target_never_nests_under_a_bare_slash() -> None:
    # Review finding: `extra_runtimes` filters `target_runtimes` by `name != primary_target`, so a
    # caller passing `target_runtimes` without `primary_target` (it defaults to `""`) makes every
    # name count as "extra" (a pre-existing quirk of that filter, unrelated to this fix). Before
    # this fix, the primary's own scenario-wide recording nested under a bare trailing slash
    # (`<sid>//scenario.mp4`) in that same case — this only asserts that malformed name is gone,
    # not the (separately pre-existing) double-counting itself.
    app = FakeDriver(screen=list(_APP_SCREEN))
    sink = _VideoTargetSink()
    r = run_scenario(
        app,
        _scenario({"name": "x", "steps": [{"tap": {"id": "app.button"}}]}),
        FakeClock(),
        scenario_id="00-x",
        sink=sink,
        capture=["video"],
        target_runtimes={"app": TargetRuntime(driver=app, sink=sink, capture=["video"])},
        # primary_target intentionally omitted (defaults to "").
    )
    assert r.ok, r.failure
    videos = [a for a in r.artifacts if a.kind == "video"]
    assert videos  # sanity: the scenario did record something
    assert all("//" not in a.name for a in videos)
    assert any(a.name == "00-x/scenario.mp4" for a in videos)


def test_a_target_that_declares_no_video_capture_gets_no_artifact_or_anchor() -> None:
    # A target whose own resolved `capture` never asks for video (its config, unlike the primary's,
    # sets no `video` baseline) records nothing and stays absent from `target_video_anchors` — the
    # same "empty means not applicable" convention `target_devices` already uses, rather than a
    # spurious anchor pointing at a recording that was never made.
    app, web = FakeDriver(screen=list(_APP_SCREEN)), FakeDriver(screen=list(_WEB_SCREEN))
    app_sink, web_sink = _VideoTargetSink(), _VideoTargetSink()
    r = run_scenario(
        app,
        _scenario(
            {
                "name": "cross",
                "targets": ["app", "web"],
                "steps": [
                    {"target": "app", "tap": {"id": "app.button"}},
                    {"target": "web", "tap": {"id": "web.button"}},
                ],
            }
        ),
        FakeClock(),
        sink=app_sink,
        capture=["video"],
        target_runtimes={
            "app": TargetRuntime(driver=app, sink=app_sink, capture=["video"]),
            "web": TargetRuntime(driver=web, sink=web_sink, capture=[]),
        },
        primary_target="app",
    )
    assert r.ok, r.failure
    videos = [a for a in r.artifacts if a.kind == "video"]
    assert len(videos) == 1
    assert videos[0].target == ""
    assert "web" not in r.target_video_anchors
    # The web sink's own interval lifecycle still ran (BE-0428's finalize loop is unconditional) —
    # it simply had nothing to start, since its own capture named no interval kind.
    assert web_sink.finished_ids


# --- primaryTarget (BE-0436): an omitted `target` runs on the primary -------------------------


def test_a_step_omitting_target_runs_on_the_primary() -> None:
    app, web = FakeDriver(screen=list(_APP_SCREEN)), FakeDriver(screen=list(_WEB_SCREEN))
    r = _run(
        _scenario(
            {
                "name": "primary default",
                "targets": ["app", "web"],
                "primaryTarget": "app",
                "steps": [
                    {"tap": {"id": "app.button"}},
                    {"target": "web", "tap": {"id": "web.button"}},
                    {"tap": {"id": "app.value"}},
                ],
            }
        ),
        app=app,
        web=web,
    )
    assert r.ok, r.failure
    assert _taps(app) == [{"id": "app.button"}, {"id": "app.value"}]
    assert _taps(web) == [{"id": "web.button"}]
    assert [o.target for o in r.steps] == ["app", "web", "app"]


def test_a_nested_step_omitting_target_runs_on_the_primary_not_its_wrapper() -> None:
    # The `if` itself routes to "web", but its nested step omitted `target`: the resolution is
    # flat, so the nested step still runs on the primary rather than inheriting "web".
    app, web = FakeDriver(screen=list(_APP_SCREEN)), FakeDriver(screen=list(_WEB_SCREEN))
    r = _run(
        _scenario(
            {
                "name": "flat nested",
                "targets": ["app", "web"],
                "primaryTarget": "app",
                "steps": [
                    {
                        "target": "web",
                        "if": {
                            "condition": {"exists": {"id": "web.button"}},
                            "then": [{"tap": {"id": "app.button"}}],
                        },
                    },
                ],
            }
        ),
        app=app,
        web=web,
    )
    assert r.ok, r.failure
    assert _taps(app) == [{"id": "app.button"}]
    assert _taps(web) == []


def test_returning_to_the_primary_by_omission_resets_prev_after_like_an_explicit_target() -> None:
    # The same `app, web, app` detour as the BE-0428 regression above, but the two "app" steps
    # omit `target`: `_route` must read the resolved primary, or the return would never register
    # as a switch and the third step's `before` would reuse "web"'s `after.png`.
    sink = _ReuseTrackingSink()
    app, web = FakeDriver(screen=list(_APP_SCREEN)), FakeDriver(screen=list(_WEB_SCREEN))
    r = run_scenario(
        app,
        _scenario(
            {
                "name": "detour by omission",
                "targets": ["app", "web"],
                "primaryTarget": "app",
                "steps": [
                    {"tap": {"id": "app.button"}},
                    {"target": "web", "tap": {"id": "web.button"}},
                    {"tap": {"id": "app.value"}},
                    {"tap": {"id": "app.button"}},
                ],
            }
        ),
        FakeClock(),
        sink=sink,
        target_runtimes={
            "app": TargetRuntime(driver=app, sink=sink),
            "web": TargetRuntime(driver=web, sink=sink),
        },
        primary_target="app",
    )
    assert r.ok, r.failure
    reused = list(sink.reuse_by_step.values())
    assert reused[:3] == [None, None, None]
    step_ids = list(sink.reuse_by_step)
    assert reused[3] == sink.after_by_step[step_ids[2]]


def _primary_expect(element_id: str) -> RunResult:
    app, web = FakeDriver(screen=list(_APP_SCREEN)), FakeDriver(screen=list(_WEB_SCREEN))
    return _run(
        _scenario(
            {
                "name": "expect by omission",
                "targets": ["app", "web"],
                "primaryTarget": "app",
                "steps": [{"tap": {"id": "app.button"}}],
                "expect": [{"exists": {"id": element_id}}],
            }
        ),
        app=app,
        web=web,
    )


def test_an_expect_entry_omitting_target_is_polled_against_the_primary() -> None:
    # Only the app screen carries `app.value`, so a pass proves the entry reached the primary.
    r = _primary_expect("app.value")
    assert r.ok, r.failure
    assert [a.ok for a in r.expect_results] == [True]


def test_an_expect_entry_omitting_target_never_polls_a_secondary() -> None:
    r = _primary_expect("web.value")
    assert not r.ok
    assert [a.ok for a in r.expect_results] == [False]


class _KindsSink(NullSink):
    """Records the capture kinds each step asked for, keyed by step id."""

    def __init__(self) -> None:
        self.kinds_by_step: dict[str, list[str]] = {}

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
        self.kinds_by_step.setdefault(step_id, []).extend(kinds)
        return []


def test_a_recovery_step_omitting_target_after_a_detour_reads_its_own_before() -> None:
    # BE-0438 review: a recovery step naming another target can precede one that omits `target` and
    # so stays on the entry's own runner. `_route` reset the carried-over tree only for a step that
    # names a target, so the web step below took the app's post-step tree as its `before` and the
    # `screenChanged` rule fired on a tap that changed nothing on the web screen.
    def react(d: FakeDriver, kind: str, arg: object) -> None:
        if kind == "tap" and arg == {"id": "ov.close"}:
            d.screen = list(_WEB_SCREEN)

    sink = _KindsSink()
    app = FakeDriver(screen=list(_APP_SCREEN))
    web = FakeDriver(screen=[el("ov.close", label="X"), *_WEB_SCREEN], react=react)
    entry = Interrupt.model_validate(
        {
            "condition": {"exists": {"id": "ov.close"}},
            "steps": [
                {"target": "app", "tap": {"id": "app.button"}},
                {"tap": {"id": "web.value"}},  # changes nothing on the web screen
                {"tap": {"id": "ov.close"}},
            ],
        }
    )
    r = run_scenario(
        app,
        _scenario(
            {
                "name": "rd",
                "targets": ["app", "web"],
                "steps": [{"target": "web", "tap": {"id": "web.button"}}],
                "capturePolicy": [{"on": {"event": "screenChanged"}, "capture": ["actionLog"]}],
            }
        ),
        FakeClock(),
        sink=sink,
        target_runtimes={
            "app": TargetRuntime(driver=app, sink=sink),
            "web": TargetRuntime(driver=web, sink=sink, interrupts=[entry]),
        },
        primary_target="app",
    )
    assert r.ok, r.failure
    assert _taps(app) == [{"id": "app.button"}]
    assert _taps(web) == [{"id": "web.value"}, {"id": "ov.close"}, {"id": "web.button"}]
    assert "actionLog" not in sink.kinds_by_step["rd/web/step2"]  # the no-op web tap
    assert "actionLog" in sink.kinds_by_step["rd/web/step3"]  # the overlay's own clearing tap


class _DriverAfterSink(_ReuseTrackingSink):
    """`_ReuseTrackingSink` plus which driver produced each step's own `after.png`."""

    def __init__(self) -> None:
        super().__init__()
        self.driver_by_step: dict[str, base.Driver] = {}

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
        if "screenshot.after" in kinds:
            self.driver_by_step[step_id] = driver
        return super().capture(
            driver,
            step_id,
            kinds,
            elements=elements,
            elements_source=elements_source,
            reuse_before_screenshot=reuse_before_screenshot,
        )


def test_a_recovery_naming_another_target_does_not_leak_into_the_next_step() -> None:
    # BE-0438 review, round 2: an entry watching the primary (app) whose own recovery names another
    # target (web) leaves `last_target` pointing at "web" once the recovery returns — the
    # interrupted step resumes on `self` (app) without going back through `_route`, so nothing
    # restored it. The next top-level step naming "web" then matched that stale value, skipped its
    # own reset, and reused app's own `after.png` as web's `before`.
    sink = _DriverAfterSink()
    app = FakeDriver(screen=[el("ov.close", label="X"), *_APP_SCREEN])
    web = FakeDriver(screen=list(_WEB_SCREEN))
    entry = Interrupt.model_validate(
        {
            "condition": {"exists": {"id": "ov.close"}},  # no target: watches app
            "steps": [{"target": "web", "tap": {"id": "web.value"}}],
        }
    )
    r = run_scenario(
        app,
        _scenario(
            {
                "name": "unwind",
                "targets": ["app", "web"],
                "steps": [
                    {"target": "app", "tap": {"id": "app.button"}},
                    {"target": "web", "tap": {"id": "web.button"}},
                ],
            }
        ),
        FakeClock(),
        sink=sink,
        # The primary's own `interrupts` come from this top-level argument, never from
        # `target_runtimes[primary_target].interrupts` — `_run_steps` builds the primary's
        # `_LoopConfig` from `run_scenario`'s own params and only reuses the `TargetRuntime`
        # mapping for every *other* declared target (`pipeline.py` keeps the two in sync by
        # construction; a hand-built low-level test like this one must do so itself).
        interrupts=[entry],
        target_runtimes={
            "app": TargetRuntime(driver=app, sink=sink),
            "web": TargetRuntime(driver=web, sink=sink),
        },
        primary_target="app",
    )
    assert r.ok, r.failure
    # The guard's bounded retries (`_INTERRUPT_MAX_FIRES` = 3) claim step ids "step1"-"step3" of
    # their own, numbered ahead of the main step0's own capture — sharing the one counter every
    # runner draws from — so the main steps land on "step0" and "step4".
    step0_id, step1_id = "unwind/app/step0", "unwind/web/step4"
    assert sink.driver_by_step[step0_id] is app
    assert sink.driver_by_step[step1_id] is web
    # web's own step must never reuse app's own after.png as a carried-over "before".
    assert sink.reuse_by_step[step1_id] is not sink.after_by_step[step0_id]
