"""The Maestro translator: faithful mappings, all-or-nothing refusal, and idempotency (BE-0567)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from bajutsu.common import _yaml
from bajutsu.common.scenario.load import load_scenario_file
from bajutsu.common.scenario.serialize import dump_scenario_file
from bajutsu.maestro import Disposition, FlowError, Options, Translation, translate_flow

IOS = Options("ios", app_id="com.example.app")
ANDROID = Options("android", app_id="com.example.app")
WEB = Options("web", base_url="https://example.com/")


def _translate(
    tmp_path: Path, body: str, options: Options = IOS, header: str = "appId: com.example.app\n"
) -> Translation:
    flow = tmp_path / "main.yaml"
    flow.write_text(f"{header}---\n{body}", encoding="utf-8")
    return translate_flow(flow, options)


def _scenario(translation: Translation) -> dict[str, Any]:
    assert translation.scenario_file is not None, [f.render() for f in translation.findings]
    scenario: dict[str, Any] = _yaml.safe_load(translation.dump())
    first: dict[str, Any] = (scenario["scenarios"] if isinstance(scenario, dict) else scenario)[0]
    return first


def _steps(tmp_path: Path, body: str, options: Options = IOS) -> list[dict[str, Any]]:
    header = (
        "url: https://example.com/\n" if options.platform == "web" else "appId: com.example.app\n"
    )
    steps: list[dict[str, Any]] = _scenario(_translate(tmp_path, body, options, header))["steps"]
    return steps


def _reasons(translation: Translation) -> str:
    assert translation.scenario_file is None
    return "\n".join(f.render() for f in translation.unsupported)


def test_tap_waits_for_the_element_before_acting(tmp_path: Path) -> None:
    assert _steps(tmp_path, "- tapOn: {id: login.submit}\n") == [
        {"wait": {"for": {"id": "login.submit"}, "timeout": 7.0}},
        {"tap": {"id": "login.submit"}},
    ]


def test_literal_text_is_a_label_and_a_pattern_is_anchored(tmp_path: Path) -> None:
    steps = _steps(tmp_path, "- tapOn: Sign in\n- tapOn: 'Save.*'\n")
    assert steps[1] == {"tap": {"label": "Sign in"}}
    assert steps[3] == {"tap": {"labelMatches": "^(?:Save.*)$"}}


@pytest.mark.parametrize("pattern", [r"a\Qb", r"[a-z&&[^b]]", r"\p{L}+", "(?<n>x)", "(unclosed"])
def test_a_pattern_python_reads_differently_is_refused(tmp_path: Path, pattern: str) -> None:
    translation = _translate(tmp_path, f"- tapOn: {pattern!r}\n")
    assert "regular expression" in _reasons(translation)


def test_assert_not_visible_waits_until_gone_then_asserts_absence(tmp_path: Path) -> None:
    assert _steps(tmp_path, "- assertNotVisible: Error\n") == [
        {"wait": {"until": {"gone": {"label": "Error"}}, "timeout": 7.0}},
        {"assert": [{"exists": {"sel": {"label": "Error"}, "negate": True}}]},
    ]


def test_the_timeout_option_sets_every_auto_wait(tmp_path: Path) -> None:
    steps = _steps(tmp_path, "- tapOn: Go\n", Options("ios", app_id="com.example.app", timeout=3))
    assert steps[0]["wait"]["timeout"] == 3


def test_nothing_is_translated_when_any_command_is_unsupported(tmp_path: Path) -> None:
    translation = _translate(
        tmp_path,
        "- tapOn: Go\n- evalScript: ${1}\n- assertWithAI: {assertion: ok}\n- retry: {commands: []}\n",
    )
    reasons = _reasons(translation)
    assert "main.yaml:4: [unsupported] evalScript" in reasons
    assert "main.yaml:5: [unsupported] assertWithAI" in reasons
    assert "main.yaml:6: [unsupported] retry" in reasons
    with pytest.raises(ValueError, match="no translation"):
        translation.dump()


@pytest.mark.parametrize(
    ("command", "reason"),
    [
        ("tapOn: {text: Go, optional: true}", "implicit tolerance"),
        ("tapOn: {id: go, retryTapIfNoChange: true}", "implicit tolerance"),
        ("inputText: ${1 + 1}", "JavaScript"),
        ("inputText: ${MISSING}", "not defined"),
        ("tapOn: {text: Go, below: Top}", "below"),
        ("tapOn: {css: a}", "web only"),
        ("openLink: not-a-url", "openUrl"),
        ("repeat: {while: {visible: Next}, commands: [back]}", "BE-0566"),
        ("repeat: {while: {true: x}, commands: [back]}", "script"),
        ("runFlow: {when: {true: x}, commands: [back]}", "script"),
        ("runFlow: missing.yaml", "cannot read"),
        ("launchApp: {appId: com.other}", "target's app id"),
        ("scroll", "screen-wide swipe"),
        ("somethingNew", "no Bajutsu equivalent"),
        ("eraseText: 500", "1 to 100"),
        ("setLocation: {latitude: north, longitude: 0}", "malformed"),
        ("setOrientation: SIDEWAYS", "setOrientation takes one of"),
    ],
)
def test_each_refusal_names_its_reason(tmp_path: Path, command: str, reason: str) -> None:
    assert reason in _reasons(_translate(tmp_path, f"- {command}\n"))


def test_a_mismatched_app_id_is_refused(tmp_path: Path) -> None:
    translation = _translate(tmp_path, "- back\n", header="appId: com.other\n")
    assert "target's app id" in _reasons(translation)


def test_a_file_that_is_not_a_flow_raises(tmp_path: Path) -> None:
    flow = tmp_path / "bad.yaml"
    flow.write_text("a: [", encoding="utf-8")
    with pytest.raises(FlowError):
        translate_flow(flow, IOS)


def test_a_strictness_divergence_does_not_stop_the_run(tmp_path: Path) -> None:
    translation = _translate(tmp_path, "- tapOn: Go\n")
    assert translation.scenario_file is not None
    assert [f.disposition for f in translation.findings] == [Disposition.STRICTER]


def test_launch_app_sets_how_much_state_is_kept(tmp_path: Path) -> None:
    kept = _scenario(_translate(tmp_path, "- launchApp\n- back\n"))
    assert kept["preconditions"] == {"subject": {"reinstall": "overwrite"}}
    cleared = _scenario(_translate(tmp_path, "- clearState\n- launchApp\n- back\n"))
    assert cleared["preconditions"] == {"subject": {"reinstall": "clean"}}


def test_a_later_launch_restarts_the_app(tmp_path: Path) -> None:
    steps = _steps(tmp_path, "- back\n- stopApp\n- launchApp\n- launchApp: {stopApp: false}\n")
    assert steps == [{"back": {}}, {"relaunch": {}}, {"foreground": {}}]


def test_leading_permissions_become_the_scenario_permissions(tmp_path: Path) -> None:
    scenario = _scenario(
        _translate(
            tmp_path, "- launchApp: {permissions: {camera: allow, location: deny}}\n- back\n"
        )
    )
    assert scenario["permissions"] == {"camera": "grant", "location": "revoke"}


def test_repeat_unrolls_and_long_erasure_splits(tmp_path: Path) -> None:
    steps = _steps(tmp_path, "- repeat: {times: 2, commands: [back]}\n- eraseText: 70\n")
    assert [s.get("back") for s in steps[:2]] == [{}, {}]
    assert [s["press"]["count"] for s in steps[2:]] == [50, 20]


def test_included_flows_become_components_with_their_env(tmp_path: Path) -> None:
    sub = tmp_path / "nested" / "sub.yaml"
    sub.parent.mkdir()
    sub.write_text("appId: com.example.app\n---\n- tapOn: ${NAME}\n", encoding="utf-8")
    translation = _translate(
        tmp_path,
        "- runFlow: {file: nested/sub.yaml, env: {NAME: One}}\n"
        "- runFlow: {file: nested/sub.yaml, env: {NAME: Two}}\n"
        "- runFlow: {file: nested/sub.yaml, env: {NAME: One}}\n",
    )
    assert translation.scenario_file is not None
    assert list(translation.scenario_file.components) == ["sub", "sub-2"]
    uses = [step.use.component for step in translation.scenario_file.scenarios[0].steps if step.use]
    assert uses == ["sub", "sub-2", "sub"]
    reloaded = load_scenario_file(translation.dump())
    assert dump_scenario_file(reloaded.scenarios, components=reloaded.components) == (
        translation.dump()
    )


def test_a_flow_including_itself_is_refused(tmp_path: Path) -> None:
    assert "includes itself" in _reasons(_translate(tmp_path, "- runFlow: main.yaml\n"))


def test_a_when_condition_becomes_an_if_after_the_screen_settles(tmp_path: Path) -> None:
    steps = _steps(tmp_path, "- runFlow: {when: {visible: Skip}, commands: [back]}\n")
    assert steps[0]["wait"]["until"] == "settled"
    assert steps[1]["if"]["then"] == [{"back": {}}]


def test_a_when_for_another_platform_is_skipped(tmp_path: Path) -> None:
    steps = _steps(tmp_path, "- back\n- runFlow: {when: {platform: Android}, commands: [back]}\n")
    assert steps == [{"back": {}}]


def test_hooks_prepend_and_clean_up(tmp_path: Path) -> None:
    header = "appId: com.example.app\nonFlowStart:\n  - back\nonFlowComplete:\n  - back\n"
    scenario = _scenario(_translate(tmp_path, "- back\n", header=header))
    assert scenario["steps"] == [{"back": {}}, {"back": {}}]
    assert scenario["cleanup"] == [{"on": "always", "steps": [{"back": {}}]}]


def test_web_flows_resolve_their_url_against_the_target(tmp_path: Path) -> None:
    translation = _translate(
        tmp_path, "- launchApp\n", WEB, header="url: https://example.com/start\n"
    )
    assert _scenario(translation)["steps"] == [{"navigate": "https://example.com/start"}]
    elsewhere = _translate(tmp_path, "- back\n", WEB, header="url: https://other.example/\n")
    assert "not on the target's origin" in _reasons(elsewhere)


@pytest.mark.parametrize(
    ("command", "options", "expected"),
    [
        ("tapOn: {point: '25%,50%'}", IOS, {"tapPoint": {"x": 0.25, "y": 0.5}}),
        ("pressKey: Enter", IOS, {"press": {"key": "Enter"}}),
        ("pressKey: home", ANDROID, {"background": {}}),
        ("openLink: myapp://x", IOS, {"openUrl": "myapp://x"}),
        ("openLink: https://example.com/a", WEB, {"navigate": "https://example.com/a"}),
        (
            "setLocation: {latitude: 1, longitude: 2}",
            IOS,
            {"setLocation": {"lat": 1.0, "lon": 2.0}},
        ),
        ("swipe: {start: '1,2', end: '3,4'}", IOS, {"swipe": {"from": [1, 2], "to": [3, 4]}}),
        ("waitForAnimationToEnd", IOS, {"wait": {"until": "settled", "timeout": 15.0}}),
        ("setOrientation: PORTRAIT", IOS, {"setOrientation": "portrait"}),
        ("setOrientation: UPSIDE_DOWN", IOS, {"setOrientation": "portraitUpsideDown"}),
        ("setOrientation: LANDSCAPE_LEFT", IOS, {"setOrientation": "landscapeLeft"}),
        ("setOrientation: LANDSCAPE_RIGHT", IOS, {"setOrientation": "landscapeRight"}),
    ],
)
def test_single_step_mappings(
    tmp_path: Path, command: str, options: Options, expected: dict[str, Any]
) -> None:
    assert _steps(tmp_path, f"- {command}\n", options) == [expected]


_FULL = """- launchApp
- tapOn: {text: 'Add.*', repeat: 2}
- inputRandomEmail
- longPressOn: {id: row, childOf: {id: list}}
- runFlow: {when: {notVisible: Done}, commands: [{doubleTapOn: Go}]}
- takeScreenshot: end
"""


def test_translating_twice_yields_identical_bytes(tmp_path: Path) -> None:
    assert _translate(tmp_path, _FULL).dump() == _translate(tmp_path, _FULL).dump()


def test_loading_a_dump_and_dumping_it_again_yields_the_same_bytes(tmp_path: Path) -> None:
    dumped = _translate(tmp_path, _FULL).dump()
    reloaded = load_scenario_file(dumped)
    assert dump_scenario_file(reloaded.scenarios, components=reloaded.components) == dumped


def test_a_dumped_file_keeps_its_description_beside_its_components(tmp_path: Path) -> None:
    translation = _translate(tmp_path, "- back\n")
    assert translation.scenario_file is not None
    scenarios = translation.scenario_file.scenarios
    described = dump_scenario_file(scenarios, description="why")
    assert load_scenario_file(described).description == "why"
    assert load_scenario_file(dump_scenario_file(scenarios)).description is None


def test_a_launch_inside_a_loop_restarts_on_every_pass(tmp_path: Path) -> None:
    steps = _steps(tmp_path, "- repeat: {times: 2, commands: [launchApp, back]}\n")
    assert steps == [{"relaunch": {}}, {"back": {}}] * 2


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ("- repeat: {times: 2, commands: [clearState]}\n", "after the first action"),
        ("- back\n- stopApp: com.other\n- launchApp\n", "target's app id"),
        ("- assertVisible: {text: Go, enabled: maybe}\n", "true or false"),
        ("- tapOn: {text: Go, index: true}\n", "non-negative integer"),
        ("- assertNotVisible: {text: }\n", "needs a value"),
        ("- tapOn: {text: Go, repeat: .inf}\n", "malformed"),
        ("- extendedWaitUntil: {visible: Go, timeout: .nan}\n", "positive number"),
        ("- waitForAnimationToEnd: {timeout: -100}\n", "positive number"),
    ],
)
def test_a_value_that_would_change_the_verdict_is_refused(
    tmp_path: Path, body: str, reason: str
) -> None:
    assert reason in _reasons(_translate(tmp_path, body))


def test_a_stop_then_launch_always_restarts(tmp_path: Path) -> None:
    steps = _steps(tmp_path, "- back\n- stopApp\n- launchApp: {stopApp: false}\n")
    assert steps == [{"back": {}}, {"relaunch": {}}]


def test_a_leading_stop_then_launch_may_still_clear_state(tmp_path: Path) -> None:
    translation = _translate(tmp_path, "- stopApp\n- launchApp: {clearState: true}\n- back\n")
    assert _scenario(translation)["preconditions"] == {"subject": {"reinstall": "clean"}}


def test_a_quoted_boolean_keeps_its_meaning(tmp_path: Path) -> None:
    steps = _steps(tmp_path, '- assertVisible: {text: Go, enabled: "true"}\n')
    assert steps[1] == {"assert": [{"enabled": {"label": "Go"}}]}


def test_a_scalar_tag_stays_one_tag(tmp_path: Path) -> None:
    translation = _translate(tmp_path, "- back\n", header="appId: com.example.app\ntags: smoke\n")
    assert _scenario(translation)["tags"] == ["smoke"]


def test_a_unicode_character_class_is_reported_as_narrowed(tmp_path: Path) -> None:
    translation = _translate(tmp_path, "- assertVisible: 'Item \\d+'\n")
    assert any("non-ASCII" in f.reason for f in translation.findings)


@pytest.mark.parametrize(
    "body",
    [
        "- setPermissions: {permissions: {camera: allow}}\n- launchApp\n- back\n",
        "- launchApp\n- setPermissions: {permissions: {camera: allow}}\n- back\n",
    ],
)
def test_set_permissions_are_not_reported_as_dropped(tmp_path: Path, body: str) -> None:
    translation = _translate(tmp_path, body)
    assert _scenario(translation)["permissions"] == {"camera": "grant"}
    assert not [f for f in translation.findings if "permissions" in f.reason]


@pytest.mark.parametrize(
    "command",
    [
        "inputRandomNumber: {length: 0}",
        "setLocation: {latitude: 200, longitude: 0}",
        "scrollUntilVisible: {element: Terms, direction: sideways}",
    ],
)
def test_a_value_the_scenario_rejects_is_reported_at_its_line(tmp_path: Path, command: str) -> None:
    (finding,) = _translate(tmp_path, f"- back\n- {command}\n").unsupported
    assert finding.line == 4
    assert "\n" not in finding.reason
