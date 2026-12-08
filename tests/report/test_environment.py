"""Tests for the HTML report environment tab, device, alerts, and backend."""

from __future__ import annotations

from _report import _failing, _passing, _scenarios

from bajutsu.common.drivers.actuation import Actuation
from bajutsu.common.orchestrator import (
    AlertEvent,
    IgnoredSetting,
    InjectedContext,
    RunResult,
    SkippedCapture,
    StepOutcome,
    SystemAlertTap,
    TargetDeviceInfo,
)
from bajutsu.common.report import html_report, manifest_dict


def test_html_environment_tab_shows_target() -> None:
    # Each scenario gets an Environment tab (beside Result) naming the target it ran on:
    # device model, OS runtime, actuator, and udid. A single-target run shows no target-name
    # sub-heading — one group is the whole story, so naming it would say nothing new.
    r = _passing()
    r.device, r.device_name, r.device_runtime = "SIM-ABC123", "iPhone 15", "iOS 17.2"
    out = html_report("run1", [r])
    assert 'data-tab="env"' in out and 'data-panel="env"' in out
    assert ">Environment</button>" in out  # the tab label
    assert '<span class="deflbl">target</span>' in out
    assert '<span class="tgtlbl">' not in out
    assert '<td class="pk">device</td><td>iPhone 15</td>' in out
    assert '<td class="pk">OS</td><td>iOS 17.2</td>' in out
    assert '<td class="pk">actuator</td><td>fake</td>' in out
    assert '<td class="pk">udid</td><td>SIM-ABC123</td>' in out
    # Result stays the active first tab; Environment is a sibling, not the default.
    assert out.index('data-tab="steps"') < out.index('data-tab="env"')


def test_html_preconditions_render_in_result_tab() -> None:
    # Preconditions render in the Result tab (the steps panel), ahead of the Environment tab.
    definition = {
        "name": "s1",
        "steps": [{"tap": {"id": "a"}}],
        "preconditions": {
            "device": {"ios": {"locale": "ja_JP"}},
            "subject": {"launch": {"env": {"SAMPLE_SEED": "5"}}},
        },
    }
    out = html_report("run9", [_passing()], definitions=[definition])
    assert '<details class="pre"' in out
    assert '<td class="pk">locale</td><td>ja_JP</td>' in out
    assert '<td class="pk">SAMPLE_SEED</td><td>5</td>' in out
    # In the Result panel, which precedes the Environment panel.
    assert out.index('<details class="pre"') < out.index('data-panel="env"')


def test_html_shows_dismissed_system_alert() -> None:
    # A step that only passed after the guard cleared a system prompt shows the dismissal
    # as a sub-row, so a retried step is not silently rendered as "just passing".
    r = RunResult(
        scenario="s1",
        ok=True,
        steps=[
            StepOutcome(
                index=0, action="tap", ok=True, started_at=0.0, alerts=[AlertEvent(label="Not Now")]
            )
        ],
        expect_results=[],
        artifacts=[],
    )
    out = html_report("run1", [r], definitions=[{"name": "s1", "steps": [{"tap": {"id": "a"}}]}])
    assert "class='alertrow'" in out
    assert 'act-alert">system alert' in out
    assert '<span class="tk str">“Not Now”</span>' in out
    # A step with no dismissal renders no alert row.
    assert "class='alertrow'" not in html_report("run1", [_passing()])


def test_html_tells_a_swiped_notification_banner_apart_from_a_dismissed_alert() -> None:
    # A banner carries no button, so its label is the notification's own text. Rendered under the
    # alert wording it would read as a system alert dismissed by pressing that text — which is why
    # the event carries a kind at all (BE-0416).
    r = RunResult(
        scenario="s1",
        ok=True,
        steps=[
            StepOutcome(
                index=0,
                action="tap",
                ok=True,
                started_at=0.0,
                alerts=[
                    AlertEvent(label="Ready for Apple Intelligence", kind="notificationBanner")
                ],
            )
        ],
        expect_results=[],
        artifacts=[],
    )
    out = html_report("run1", [r], definitions=[{"name": "s1", "steps": [{"tap": {"id": "a"}}]}])
    assert 'act-alert">notification banner</span> swiped away' in out
    assert 'act-alert">system alert' not in out
    assert '<span class="tk str">“Ready for Apple Intelligence”</span>' in out


def test_html_shows_expect_phase_dismissed_alert() -> None:
    # A prompt cleared right before the scenario-level expect re-checked is noted under
    # the expectations table (it belongs to no single step).
    r = _passing()  # carries an evaluated expectation
    r.expect_alerts = [AlertEvent(label="Allow")]
    out = html_report("run1", [r])
    assert 'class="alertnote"' in out
    assert 'act-alert">system alert' in out
    assert "dismissed before re-checking" in out
    assert '<span class="tk str">“Allow”</span>' in out
    # No expect-phase dismissal -> no note.
    assert 'class="alertnote"' not in html_report("run1", [_passing()])


def test_html_tells_a_swiped_banner_apart_from_a_dismissed_alert_in_the_expect_phase_note() -> None:
    # The step-row and expect-phase notes share one macro (`alertline`); this pins the second call
    # site independently, so the two cannot silently diverge on a later edit.
    r = _passing()
    r.expect_alerts = [AlertEvent(label="Ready for Apple Intelligence", kind="notificationBanner")]
    out = html_report("run1", [r])
    assert 'act-alert">notification banner</span> swiped away before re-checking' in out
    assert 'act-alert">system alert' not in out
    assert '<span class="tk str">“Ready for Apple Intelligence”</span>' in out


def test_html_shows_the_value_a_generate_step_produced() -> None:
    # BE-0377: the run's record shows which value this run used, so a later failure is traceable to
    # the value rather than needing a fixed seed to reproduce.
    r = RunResult(
        scenario="s1",
        ok=True,
        steps=[
            StepOutcome(index=0, action="generate", ok=True, started_at=0.0, generated="k7fq2xzp")
        ],
        expect_results=[],
        artifacts=[],
    )
    definition = {
        "name": "s1",
        "steps": [{"generate": {"random": {"string": {"length": 8}}, "into": {"var": "username"}}}],
    }
    out = html_report("run1", [r], definitions=[definition])
    assert "class='genrow'" in out
    assert '<span class="tk str">“k7fq2xzp”</span>' in out
    # Every other action produces no value, so no row.
    assert "class='genrow'" not in html_report("run1", [_passing()])
    # A planned-but-not-run step's row carries no `generated` key at all, and Jinja's Undefined
    # passes an `is not none` guard — so the row must be gated on truthiness, not on None.
    skipped = RunResult(
        scenario="s2",
        ok=False,
        steps=[StepOutcome(index=0, action="tap", ok=False, reason="not found", started_at=0.0)],
        expect_results=[],
        artifacts=[],
    )
    two_planned = {"name": "s2", "steps": [{"tap": {"id": "a"}}, {"tap": {"id": "b"}}]}
    assert "class='genrow'" not in html_report("run2", [skipped], definitions=[two_planned])


def test_html_shows_the_button_a_handle_system_alert_step_tapped() -> None:
    # BE-0445: a run under a language the label table does not cover shows what its position rule
    # landed on, and why.
    tap = SystemAlertTap(label="Erlauben", rule="position: button 2 of 2")
    r = RunResult(
        scenario="s1",
        ok=True,
        steps=[
            StepOutcome(
                index=0, action="handle_system_alert", ok=True, started_at=0.0, system_alert=tap
            )
        ],
        expect_results=[],
        artifacts=[],
    )
    definition = {
        "name": "s1",
        "steps": [
            {"handleSystemAlert": {"prompt": "notifications", "choice": "grant", "timeout": 5}}
        ],
    }
    out = html_report("run1", [r], definitions=[definition])
    assert '<span class="tk str">“Erlauben”</span> by position: button 2 of 2' in out
    assert "by position" not in html_report("run1", [_passing()])


def test_html_shows_what_the_step_actuated() -> None:
    # The report's answer to "where did this tap land": the coordinate the driver sent, the element it
    # resolved, and the channel that carried it, as a sub-row under the step.
    r = RunResult(
        scenario="s1",
        ok=True,
        steps=[
            StepOutcome(
                index=0,
                action="tap",
                ok=True,
                started_at=0.0,
                actuations=[
                    Actuation(
                        gesture="tap",
                        via="coordinate",
                        unit="pixel",
                        points=((100.0, 150.0),),
                        frame=(0.0, 100.0, 200.0, 100.0),
                        target="stable.submit",
                    )
                ],
            )
        ],
        expect_results=[],
        artifacts=[],
    )
    out = html_report("run1", [r], definitions=[{"name": "s1", "steps": [{"tap": {"id": "a"}}]}])
    assert "class='actrow'" in out
    assert "(100, 150)" in out
    assert 'class="actn-v">via coordinate' in out
    assert '<span class="tk id">stable.submit</span>' in out


def test_html_shows_a_handle_actuation_by_its_frame() -> None:
    # A record with no host coordinate still says *where*: the frame the far side resolved from.
    r = RunResult(
        scenario="s1",
        ok=True,
        steps=[
            StepOutcome(
                index=0,
                action="tap",
                ok=True,
                started_at=0.0,
                actuations=[
                    Actuation(
                        gesture="tap",
                        via="handle",
                        unit="point",
                        frame=(4.0, 8.0, 20.0, 12.0),
                        target="ok",
                    )
                ],
            )
        ],
        expect_results=[],
        artifacts=[],
    )
    out = html_report("run1", [r], definitions=[{"name": "s1", "steps": [{"tap": {"id": "a"}}]}])
    assert "[4, 8 20×12]" in out
    assert 'class="actn-v">via handle' in out


def test_html_shows_an_expect_phase_actuation_under_the_expectations() -> None:
    # The guard's dismissing tap during the scenario-level re-check belongs to no step, so it is noted
    # under the expectations table beside its alert — recorded and shown, never dropped.
    r = _passing()
    r.expect_actuations = [
        Actuation(gesture="systemAlert", via="handle", unit="point", target="alert.ok")
    ]
    out = html_report("run1", [r])
    assert 'class="actnote"' in out
    assert '<span class="tk id">alert.ok</span>' in out
    assert 'class="actnote"' not in html_report("run1", [_passing()])


def test_device_shown_in_manifest_and_report() -> None:
    # A parallel run records the device per scenario; the report shows a per-scenario badge
    # and a header "N devices" chip when the work was split across simulators.
    a, b = _passing(), _passing()
    a.device, b.device = "SIM-AAAA", "SIM-BBBB"
    m = manifest_dict("run1", [a, b])
    assert [s["device"] for s in _scenarios(m)] == ["SIM-AAAA", "SIM-BBBB"]
    out = html_report("run1", [a, b])
    assert 'class="dev"' in out and "ran on simulator SIM-AAAA" in out  # per-scenario badge
    assert "2 devices" in out  # header summary chip when split across devices
    # A single-device run omits the header devices chip.
    one = _passing()
    one.device = "SIM-AAAA"
    assert "devices</span>" not in html_report("run1", [one])


def test_html_environment_shows_skipped_captures() -> None:
    r = _passing()
    r.skipped_captures = [
        SkippedCapture(kind="network", reason="no same-platform backend provides network")
    ]
    out = html_report("run1", [r])
    assert "skipped evidence" in out
    assert "network" in out
    assert "no same-platform backend provides network" in out


def test_html_environment_omits_skipped_section_when_empty() -> None:
    r = _passing()
    assert not r.skipped_captures
    out = html_report("run1", [r])
    assert "skipped evidence" not in out


def test_html_environment_no_sim_with_skips_omits_muted_message() -> None:
    # When sim details are absent but skipped captures exist, the panel must NOT
    # show "no environment details captured" — that would contradict the skip rows.
    r = _passing()
    r.device = ""
    r.device_name = ""
    r.device_runtime = ""
    r.backend = ""
    r.skipped_captures = [
        SkippedCapture(kind="network", reason="no same-platform backend provides network")
    ]
    out = html_report("run1", [r])
    assert "no environment details captured" not in out
    assert "skipped evidence" in out


def test_html_environment_lists_ignored_settings() -> None:
    # BE-0467: a setting the target ran without sits beside the environment, with its reason.
    r = _passing()
    r.ignored_settings = [IgnoredSetting(target="device", key="erase", reason="keeps app data")]
    out = html_report("run1", [r])
    assert "ignored settings" in out
    assert "keeps app data" in out
    assert "ignored settings" not in html_report("run1", [_passing()])


def test_html_environment_no_sim_with_ignored_settings_omits_muted_message() -> None:
    r = _passing()
    r.device = r.device_name = r.device_runtime = r.backend = ""
    r.ignored_settings = [IgnoredSetting(target="site", key="launchEnv", reason="x")]
    assert "no environment details captured" not in html_report("run1", [r])


def test_html_environment_lists_injected_sign_in_state() -> None:
    # BE-0529: cookie names and whether a storage-state file seeded the context, never a value.
    r = _passing()
    r.device = r.device_name = r.device_runtime = r.backend = ""
    r.injected_contexts = [InjectedContext(target="site", cookies=["session"], storage_state=True)]
    out = html_report("run1", [r])
    assert "injected sign-in state" in out
    assert "cookies: session" in out
    assert "storage-state file" in out
    assert "no environment details captured" not in out
    assert "injected sign-in state" not in html_report("run1", [_passing()])


def test_html_shows_device_notes_beside_the_red_step() -> None:
    # BE-0520: the note sits on the failed step's own companion row, not in a block of its own.
    r = RunResult(
        scenario="a",
        ok=False,
        steps=[StepOutcome(index=0, action="tap", ok=False, reason="no match")],
        device_notes=["the video never started"],
    )
    out = html_report("run1", [r])
    assert out.count("the video never started") == 1
    assert out.index("no match") < out.index("the video never started")
    assert 'class="alertnote devicenote"' not in out


def test_html_shows_device_notes_when_no_step_row_failed() -> None:
    # An `expect` failure, or a result that gave up before any step ran, has no row to hang it on.
    r = RunResult(scenario="a", ok=False, steps=[], device_notes=["the video never started"])
    out = html_report("run1", [r])
    assert 'class="alertnote devicenote"' in out
    assert out.count("the video never started") == 1


def test_html_prefers_the_first_red_row_across_phases() -> None:
    r = RunResult(
        scenario="a",
        ok=False,
        before_outcomes=[StepOutcome(index=0, action="tap", ok=False, reason="setup broke")],
        steps=[StepOutcome(index=0, action="tap", ok=False, reason="step broke")],
        device_notes=["the video never started"],
    )
    out = html_report("run1", [r])
    assert out.count("the video never started") == 1
    assert out.index("setup broke") < out.index("the video never started") < out.index("step broke")


def test_html_shows_device_notes_above_passing_rows_when_only_expect_failed() -> None:
    r = _failing()
    r.device_notes = ["the video never started"]
    out = html_report("run1", [r])
    assert 'class="alertnote devicenote"' in out
    assert out.count("the video never started") == 1


def test_html_shows_backend() -> None:
    # The actuator is shown both as a header chip and a per-scenario badge.
    out = html_report("run9", [_passing()])
    assert "driver: fake" in out
    assert '<span class="drv"' in out  # per-scenario row badge
    # The header chip uses a dedicated class (not the `.drv` row badge) so it sets
    # its own white text (not blue-on-blue) and centers in the flex row.
    assert '<span class="chip dchip"' in out
    assert ".chip.dchip{background:#2c5fb3;color:#fff" in out
    assert "align-items:center" in out and "display:inline-flex;align-items:center" in out


def test_html_environment_tab_lists_every_declared_targets_device() -> None:
    # BE-0428: a multi-target scenario has no single device to name, so the panel lists one group
    # per declared target — its own name as a sub-heading, its own unprefixed rows underneath —
    # instead of the singular fields, which are empty on such a run.
    r = _passing()
    r.backend, r.device, r.device_name, r.device_runtime = "", "", "", ""
    r.target_devices = {
        "app": TargetDeviceInfo(
            backend="xcuitest", device="SIM-1", device_name="iPhone 15", device_runtime="iOS 17.2"
        ),
        "web": TargetDeviceInfo(backend="playwright", device="web-0"),
    }
    out = html_report("run1", [r])
    assert '<span class="tgtlbl">app</span>' in out
    assert '<span class="tgtlbl">web</span>' in out
    assert '<td class="pk">device</td><td>iPhone 15</td>' in out
    assert '<td class="pk">OS</td><td>iOS 17.2</td>' in out
    assert '<td class="pk">udid</td><td>SIM-1</td>' in out
    assert '<td class="pk">actuator</td><td>playwright</td>' in out
    assert '<td class="pk">udid</td><td>web-0</td>' in out
    # The app group's own table closes before web's sub-heading opens the next one — proof the two
    # targets render as separate tables, not one flat list a reader could misread as one device.
    env_panel = out[out.index('data-panel="env"') :]
    assert env_panel.index("SIM-1") < env_panel.index('<span class="tgtlbl">web</span>')
    assert env_panel.index('<span class="tgtlbl">web</span>') < env_panel.index("web-0")


def test_html_scenario_chips_name_every_declared_targets_backend_and_device() -> None:
    # The per-scenario summary chips read the per-target rows when the singular fields are empty,
    # so a multi-target scenario's header is not blank where a single-target one shows its backend.
    r = _passing()
    r.backend, r.device = "", ""
    r.target_devices = {
        "app": TargetDeviceInfo(backend="xcuitest", device="SIM-1"),
        "web": TargetDeviceInfo(backend="playwright", device="web-0"),
    }
    out = html_report("run1", [r])
    assert "xcuitest, playwright" in out


def test_html_steps_table_labels_each_step_with_its_target() -> None:
    # The Steps view names the target beside each action badge, so a reader of a cross-platform
    # scenario can tell the app-side rows from the web-side ones.
    r = RunResult(
        scenario="cross-target",
        ok=True,
        steps=[
            StepOutcome(index=0, action="tap", target="app", ok=True),
            StepOutcome(index=1, action="assert", target="web", ok=True),
        ],
        backend="",
    )
    out = html_report("run1", [r])
    assert 'class="tgt"' in out
    assert ">app</span>" in out
    assert ">web</span>" in out


def test_html_steps_table_shows_no_target_chip_for_a_single_target_run() -> None:
    # Nothing changes for a scenario declaring no targets: no chip at all, rather than an empty one.
    assert 'class="tgt"' not in html_report("run1", [_passing()])


def test_html_scenario_chips_skip_a_target_whose_device_never_resolved() -> None:
    # A backend that names no device (the fake driver, a web lane before it opens) contributes
    # nothing to the chips, rather than a stray separator with an empty side.
    r = _passing()
    r.backend, r.device = "", ""
    r.target_devices = {
        "app": TargetDeviceInfo(backend="xcuitest", device="SIM-1"),
        "web": TargetDeviceInfo(backend="", device=""),
    }
    out = html_report("run1", [r])
    assert "SIM-1"[-6:] in out
    assert "xcuitest, " not in out  # no trailing separator for the target that named nothing


def test_html_shows_a_step_warning_and_omits_the_row_without_one() -> None:
    # BE-0474: a `totp` window wait's wall-clock jump note sits on its step's row, beside the passing
    # verdict it never changed.
    note = "totp: wall clock jumped +62s during window wait; 3s left"
    r = RunResult(
        scenario="s1",
        ok=True,
        steps=[StepOutcome(index=0, action="totp", ok=True, started_at=0.0, warnings=(note,))],
        expect_results=[],
        artifacts=[],
    )
    definition = {"name": "s1", "steps": [{"totp": {"secret": "S", "into": {"var": "c"}}}]}
    out = html_report("run1", [r], definitions=[definition])
    assert ">warning</span> " + note in out
    assert ">warning</span>" not in html_report("run2", [_passing()])
