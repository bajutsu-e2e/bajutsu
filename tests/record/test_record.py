"""Tests for the record loop, driven by a scripted fake agent."""

from __future__ import annotations

from typing import Literal

import pytest
from _fakes.ai import FakeBackend, FakeBlock
from _fakes.guard import ShotDriver

from bajutsu.common.agents.claude import ClaudeAgent
from bajutsu.common.agents.protocols import Observation, Proposal
from bajutsu.common.drivers import base
from bajutsu.common.drivers.elements import shows_app_ui
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.handoff import HandoffRequest, HandoffResponse, HumanHandoffUnavailable
from bajutsu.common.scenario import Assertion, Selector, Step, dump_scenarios, load_scenarios
from bajutsu.record.loop import (
    RecordingIncomplete,
    _format_elapsed,
    _is_looping,
    _placeholder_name,
    _Screen,
    _screen_state,
    _should_attach,
    _summarize_screen,
    _tokenize_secrets,
    execute,
    mask_outside_tokens,
    record,
)

# A finish needs an assertion to end a recording (see `RecordingIncomplete`). A negated check has
# no element to settle on, so it adds no wait step to the recordings these tests count.
_VERIFIED = [Assertion.model_validate({"exists": {"id": "gone", "negate": True}})]


class FakeAgent:
    def __init__(self, proposals: list[Proposal]) -> None:
        self._proposals = proposals
        self._i = 0

    def next_action(self, observation: Observation) -> Proposal:
        proposal = self._proposals[self._i]
        self._i += 1
        return proposal

    def plan(self, goal: str) -> list[str]:
        return []  # scripted: no up-front plan, which the loop reads as "none"


class LoopAgent:
    """Always proposes tapping `a` (never done) — for max_steps testing."""

    def next_action(self, observation: Observation) -> Proposal:
        return Proposal(steps=[Step.model_validate({"tap": {"id": "a"}})])

    def plan(self, goal: str) -> list[str]:
        return []


class SeenAgent(FakeAgent):
    """A scripted fake that also records the observations it was handed, so a test can inspect
    which turns carried a screenshot (BE-0192, vision-on-demand)."""

    def __init__(self, proposals: list[Proposal]) -> None:
        super().__init__(proposals)
        self.seen: list[Observation] = []

    def next_action(self, observation: Observation) -> Proposal:
        self.seen.append(observation)
        return super().next_action(observation)


class PlanningAgent(FakeAgent):
    """A fake that also decomposes the goal up front and records the observations it saw."""

    def __init__(self, proposals: list[Proposal], plan_steps: list[str]) -> None:
        super().__init__(proposals)
        self._plan_steps = plan_steps
        self.seen: list[Observation] = []

    def plan(self, goal: str) -> list[str]:
        return self._plan_steps

    def next_action(self, observation: Observation) -> Proposal:
        self.seen.append(observation)
        return super().next_action(observation)


def _el(identifier: str, label: str, traits: list[str] | None = None) -> base.Element:
    return {
        "identifier": identifier,
        "label": label,
        "traits": traits or ["button"],
        "value": None,
        "frame": (0.0, 0.0, 10.0, 10.0),
        "nativeZ": None,
    }


def test_record_produces_scenario() -> None:
    nxt = [_el("done", "Done", ["staticText"])]

    def react(d: FakeDriver, kind: str, arg: object) -> None:
        if kind == "tap":
            d.screen = nxt

    driver = FakeDriver([_el("go", "Go")], react=react)
    agent = FakeAgent(
        [
            Proposal(steps=[Step.model_validate({"tap": {"id": "go"}})]),
            Proposal(done=True, expect=[Assertion.model_validate({"exists": {"id": "done"}})]),
        ]
    )

    scenario = record(driver, "reach done", agent, name="reach")
    assert scenario.name == "reach"
    # the tap, then an auto-inserted wait for the asserted element so replay settles
    assert len(scenario.steps) == 2
    assert scenario.steps[0].tap is not None
    assert scenario.steps[0].tap.id == "go"
    assert scenario.steps[1].wait is not None and scenario.steps[1].wait.for_ is not None
    assert scenario.steps[1].wait.for_.id == "done"
    assert scenario.expect[0].exists is not None
    assert scenario.expect[0].exists.sel.id == "done"

    # the recorded scenario round-trips through YAML
    reloaded = load_scenarios(dump_scenarios([scenario]))
    assert reloaded[0].steps[0].tap is not None
    assert reloaded[0].steps[0].tap.id == "go"
    assert reloaded[0].steps[1].wait is not None


def test_record_preserves_selection_across_recording_turns() -> None:
    """A `select` in one turn then `copy` in a later turn share one SelectionState (BE-0265).

    The live AI-recording batch loop threads a single SelectionState across turns, the same
    contract the run loop holds: a `copy` acts on the selection a `select` established an earlier
    turn ago. If that shared state were dropped at this call site, each step would restart with an
    inactive selection and `copy` would raise `UnsupportedAction` out of the loop — this test is the
    fast-suite guard the enrich replay path already has (test_enrich_preserves_selection_across_steps).
    """
    field: base.Element = {
        "identifier": "form.note",
        "label": None,
        "traits": [],
        "value": "hello",
        "frame": (0.0, 0.0, 100.0, 40.0),
        "nativeZ": None,
    }
    driver = FakeDriver([field])
    # Two separate observations: `select` on the first turn, `copy` on the next — so `copy` only
    # succeeds if the selection persists across turns, not within one batch.
    agent = FakeAgent(
        [
            Proposal(steps=[Step.model_validate({"select": {"into": {"id": "form.note"}}})]),
            Proposal(steps=[Step.model_validate({"copy": {}})]),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )

    scenario = record(
        driver, "select the note then copy it", agent, name="copy-note", with_screenshot=False
    )

    # Both steps executed and were recorded (copy did not raise), and the driver actually actuated
    # tap → select_all (from `select`) then copy_selection (from `copy`).
    assert len(scenario.steps) == 2
    assert scenario.steps[0].select is not None
    assert scenario.steps[1].copy_ is not None
    assert [a[0] for a in driver.actions] == ["tap", "select_all", "copy_selection"]


def test_record_capture_video_tags_the_first_step_for_a_scenario_wide_recording() -> None:
    from bajutsu.common.orchestrator.evidence_rules import requested_intervals

    driver = FakeDriver([_el("go", "Go")])
    agent = FakeAgent(
        [
            Proposal(steps=[Step.model_validate({"tap": {"id": "go"}})]),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    scenario = record(driver, "x", agent, capture_video=True)
    assert scenario.steps[0].capture == ["video"]
    # a single step's inline capture is what makes the runner record the whole scenario
    assert "video" in requested_intervals(scenario)
    # and it survives the YAML round-trip
    assert load_scenarios(dump_scenarios([scenario]))[0].steps[0].capture == ["video"]


def test_record_without_capture_video_requests_no_interval() -> None:
    from bajutsu.common.orchestrator.evidence_rules import requested_intervals

    driver = FakeDriver([_el("go", "Go")])
    agent = FakeAgent(
        [
            Proposal(steps=[Step.model_validate({"tap": {"id": "go"}})]),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    scenario = record(driver, "x", agent)  # default: no video
    assert scenario.steps[0].capture is None
    assert requested_intervals(scenario) == []


@pytest.mark.parametrize(
    ("actuator", "device_type", "udid", "expected"),
    [
        ("xcuitest", None, "UDID", True),
        ("xcuitest", "simulator", "UDID", True),
        # simctl cannot record a physical device, so the replay would only skip the video (#2258)
        ("xcuitest", "device", "UDID", False),
        # a live WebDriver endpoint has no simctl either
        ("xcuitest", None, "http://127.0.0.1:4723", False),
        ("fake", None, "UDID", False),
    ],
)
def test_record_tags_video_only_where_the_route_can_record_it(
    actuator: str, device_type: Literal["simulator", "device"] | None, udid: str, expected: bool
) -> None:
    from bajutsu.common.config import Effective, IosConfig, XcuitestConfig
    from bajutsu.common.scenario import Redact
    from bajutsu.record.cli import _authoring_captures_video

    xcuitest = (
        XcuitestConfig(testRunner="Runner.xctestrun", deviceType=device_type)
        if device_type
        else None
    )
    eff = Effective(
        target="demo",
        platform_config=IosConfig(bundle_id="com.example.demo", xcuitest=xcuitest),
        backend=["ios"],
        locale="en_US",
        launch_env={},
        launch_args=[],
        id_namespaces=[],
        capture=[],
        redact=Redact(),
    )
    assert _authoring_captures_video(actuator, eff, udid) is expected


class RecordingHandoff:
    """A scripted handoff responder that records the requests it received (BE-0179)."""

    def __init__(self, responses: list[HandoffResponse]) -> None:
        self._responses = responses
        self._i = 0
        self.requests: list[HandoffRequest] = []

    def request(self, request: HandoffRequest) -> HandoffResponse:
        self.requests.append(request)
        response = self._responses[self._i]
        self._i += 1
        return response


def test_record_hands_off_on_needs_human_then_resumes() -> None:
    # A "needs human" turn pauses, hands off, and the loop resumes by re-observing; the next
    # proposed action is recorded as usual (BE-0179). When the human *operated the device* (acted),
    # BE-0185 records a `manual` takeover marker for that turn — asserted separately below.
    driver = FakeDriver([_el("go", "Go")])
    agent = FakeAgent(
        [
            Proposal(needs_human=True, human_prompt="solve the CAPTCHA"),
            Proposal(steps=[Step.model_validate({"tap": {"id": "go"}})]),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    handoff = RecordingHandoff([HandoffResponse(acted=True)])
    scenario = record(driver, "log in", agent, handoff=handoff)

    assert len(handoff.requests) == 1
    assert handoff.requests[0].reason == "solve the CAPTCHA"
    assert handoff.requests[0].screen  # the current screen summary travels with the request
    assert [s.tap.id for s in scenario.steps if s.tap is not None] == ["go"]


def test_record_records_a_manual_takeover_marker_on_acted() -> None:
    # BE-0185: when the human operates the device for an operation the AI cannot (a CAPTCHA), the
    # loop records a `manual` marker of the transition — not the raw gesture — with a `from:` TODO.
    # With no proposed bypass it is unreproducible: honest, and it fails loudly at run time.
    driver = FakeDriver([_el("captcha", "I'm not a robot")])
    agent = FakeAgent(
        [
            Proposal(needs_human=True, human_prompt="solve the CAPTCHA"),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    handoff = RecordingHandoff([HandoffResponse(acted=True)])
    scenario = record(driver, "sign up", agent, handoff=handoff)

    manual = [s for s in scenario.steps if s.manual is not None]
    assert len(manual) == 1
    assert manual[0].manual is not None
    assert manual[0].manual.label == "solve the CAPTCHA"
    assert manual[0].manual is not None
    assert manual[0].manual.bypass is None  # unreproducible by default
    assert manual[0].from_ is not None and "no deterministic" in manual[0].from_.lower()
    # only the observed marker is recorded — never a raw tap standing in for the human's gesture
    assert not [s for s in scenario.steps if s.tap is not None]


def test_record_marks_a_takeover_bypassable_when_the_agent_proposes_one() -> None:
    # A bypassable operation (biometrics behind a test flag): the agent proposes a bypass, so the
    # marker carries it and the TODO points at wiring a deterministic bridge (BE-0035 / BE-0052).
    driver = FakeDriver([_el("faceid", "Approve with Face ID")])
    agent = FakeAgent(
        [
            Proposal(
                needs_human=True,
                human_prompt="approve the Face ID prompt",
                human_bypass="disable biometrics behind a test flag",
            ),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    handoff = RecordingHandoff([HandoffResponse(acted=True)])
    scenario = record(driver, "unlock", agent, handoff=handoff)

    manual = [s for s in scenario.steps if s.manual is not None]
    assert len(manual) == 1
    assert manual[0].manual is not None
    assert manual[0].manual.bypass == "disable biometrics behind a test flag"
    assert (
        manual[0].from_ is not None and "disable biometrics behind a test flag" in manual[0].from_
    )


def test_record_masks_a_secret_in_the_takeover_bypass() -> None:
    # `human_bypass` is free-form agent-authored prose, so a declared secret literal appearing in it
    # must be masked before it reaches the recorded `manual.bypass` value and the narration — the
    # same no-leak guarantee the handoff reason keeps (BE-0120 / BE-0185).
    driver = FakeDriver([_el("faceid", "Approve with Face ID")])
    agent = FakeAgent(
        [
            Proposal(
                needs_human=True,
                human_prompt="approve the Face ID prompt",
                human_bypass="disable biometrics with token s3cr3t",
            ),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    handoff = RecordingHandoff([HandoffResponse(acted=True)])
    lines: list[str] = []
    scenario = record(
        driver,
        "unlock",
        agent,
        handoff=handoff,
        report=lines.append,
        secret_tokens=[("s3cr3t", "${secrets.OTP}")],
    )

    manual = [s for s in scenario.steps if s.manual is not None]
    assert len(manual) == 1
    assert manual[0].manual is not None
    assert manual[0].manual.bypass == "disable biometrics with token ${secrets.OTP}"
    # neither the recorded bypass nor any narrated line carries the literal
    assert "s3cr3t" not in (manual[0].manual.bypass or "")
    assert not any("s3cr3t" in line for line in lines)
    assert any("${secrets.OTP}" in line for line in lines)


def test_record_does_not_record_a_marker_for_a_bare_resume() -> None:
    # `HandoffResponse.kind` returns "acted" as its no-cancel/no-value default, so a bare/empty
    # response (the human resumed without operating the device) must NOT fabricate a run-failing
    # `manual` marker — only an explicit `acted=True` is a takeover. Guards against keying the branch
    # on `kind` instead of the flag.
    driver = FakeDriver([_el("go", "Go")])
    agent = FakeAgent(
        [
            Proposal(needs_human=True, human_prompt="have a look"),
            Proposal(steps=[Step.model_validate({"tap": {"id": "go"}})]),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    handoff = RecordingHandoff([HandoffResponse()])  # acted=False, no values → a bare resume
    scenario = record(driver, "browse", agent, handoff=handoff)
    assert not [s for s in scenario.steps if s.manual is not None]
    assert [s.tap.id for s in scenario.steps if s.tap is not None] == ["go"]


def test_record_does_not_record_a_marker_for_a_fieldless_value_response() -> None:
    # A value response with no named target field still records no step (unchanged from BE-0182):
    # only an `acted` response is a takeover; a bare value has nowhere to go and just re-observes.
    driver = FakeDriver([_el("go", "Go")])
    agent = FakeAgent(
        [
            Proposal(needs_human=True, human_prompt="enter the OTP"),
            Proposal(steps=[Step.model_validate({"tap": {"id": "go"}})]),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    handoff = RecordingHandoff([HandoffResponse(values=["999111"])])
    scenario = record(driver, "log in", agent, handoff=handoff)
    assert not [s for s in scenario.steps if s.manual is not None]


def test_record_does_not_fabricate_a_marker_when_a_value_rides_along_with_acted() -> None:
    # `values` and `acted` are independent POST-body fields (mutually exclusive only by UI
    # convention), so a response can carry both. With no named field the value branch cannot fire;
    # the takeover branch must NOT fire either and silently discard the supplied value — guarding
    # `acted` on an empty `values` keeps a rode-along value from being lost to a `manual` marker.
    driver = FakeDriver([_el("go", "Go")])
    agent = FakeAgent(
        [
            Proposal(needs_human=True, human_prompt="enter the OTP"),
            Proposal(steps=[Step.model_validate({"tap": {"id": "go"}})]),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    handoff = RecordingHandoff([HandoffResponse(values=["999111"], acted=True)])
    scenario = record(driver, "log in", agent, handoff=handoff)
    assert not [s for s in scenario.steps if s.manual is not None]


def test_record_offers_a_takeover_when_a_target_cannot_be_resolved() -> None:
    # BE-0185 box 1: the agent proposes an action whose target does not resolve on the live screen —
    # the motivating case ("could not resolve that target on the live screen; stopping"). Rather than
    # abandon the recording, the loop — not an LLM, and without guessing which element to act on —
    # offers a takeover when a responder is present. The human operates the device and resumes, and a
    # `manual` marker of the transition is recorded (no proposed bypass → unreproducible, so it fails
    # loudly at run time). The loop then re-observes and records the next action.
    driver = FakeDriver([_el("go", "Go")])
    agent = FakeAgent(
        [
            Proposal(steps=[Step.model_validate({"tap": {"id": "ghost"}})]),  # no such element
            Proposal(steps=[Step.model_validate({"tap": {"id": "go"}})]),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    handoff = RecordingHandoff([HandoffResponse(acted=True)])
    scenario = record(driver, "get past the gate", agent, handoff=handoff)

    assert len(handoff.requests) == 1  # the unresolved target raised the takeover
    manual = [s for s in scenario.steps if s.manual is not None]
    assert len(manual) == 1
    assert manual[0].manual is not None
    assert manual[0].manual.bypass is None  # a loop-detected takeover proposes no bypass
    assert manual[0].from_ is not None and "no deterministic" in manual[0].from_.lower()
    # the loop resumed and recorded the next action; no fabricated tap stands in for the ghost target
    assert [s.tap.id for s in scenario.steps if s.tap is not None] == ["go"]


def test_record_stops_when_an_unresolved_target_takeover_is_cancelled() -> None:
    # If the human cancels the takeover offered for an unresolved target, the recording stops cleanly
    # (as it always did on an unresolved first step) — no `manual` marker for a takeover that never
    # happened.
    driver = FakeDriver([_el("go", "Go")])
    agent = FakeAgent([Proposal(steps=[Step.model_validate({"tap": {"id": "ghost"}})])])
    handoff = RecordingHandoff([HandoffResponse(cancelled=True)])
    with pytest.raises(RecordingIncomplete, match="takeover not completed") as stopped:
        record(driver, "x", agent, handoff=handoff)
    assert len(handoff.requests) == 1
    assert stopped.value.steps == []


def test_record_still_stops_on_an_unresolved_target_without_a_handoff() -> None:
    # Non-interactive / CI behavior: with no responder an unresolved first step stops the recording
    # as incomplete — it never guesses, hangs, or fabricates a marker.
    driver = FakeDriver([_el("go", "Go")])
    agent = FakeAgent([Proposal(steps=[Step.model_validate({"tap": {"id": "ghost"}})])])
    with pytest.raises(RecordingIncomplete, match="could not resolve that target") as stopped:
        record(driver, "x", agent)  # no handoff responder
    assert stopped.value.steps == []


def test_record_loop_takeover_honors_cancel_over_a_concurrent_acted_flag() -> None:
    # A response carrying both cancelled and acted must be honored as a cancel (HandoffResponse.kind's
    # precedence: cancel > value > acted), never recorded as an executed takeover — so a future
    # responder that sets both fields can't silently bypass a cancel with a fabricated `manual` step.
    driver = FakeDriver([_el("go", "Go")])
    agent = FakeAgent([Proposal(steps=[Step.model_validate({"tap": {"id": "ghost"}})])])
    handoff = RecordingHandoff([HandoffResponse(cancelled=True, acted=True)])
    with pytest.raises(RecordingIncomplete) as stopped:
        record(driver, "x", agent, handoff=handoff)
    assert len(handoff.requests) == 1
    assert stopped.value.steps == []  # cancel wins — no fabricated manual marker


def test_record_loop_takeover_does_not_fabricate_a_marker_for_a_bare_resume() -> None:
    # A bare resume — the human dismissed the takeover pane without operating the device
    # (acted=False, no value, no cancel) — must not fabricate a `manual` marker. HandoffResponse.kind
    # defaults to "acted" whenever nothing is set, so this branch must gate on the explicit `acted`
    # flag, not on `kind` alone (mirrors the needs_human path's bare-resume guard).
    driver = FakeDriver([_el("go", "Go")])
    agent = FakeAgent([Proposal(steps=[Step.model_validate({"tap": {"id": "ghost"}})])])
    handoff = RecordingHandoff([HandoffResponse()])  # acted=False, no values, no cancel
    messages: list[str] = []
    with pytest.raises(RecordingIncomplete) as stopped:
        record(driver, "x", agent, handoff=handoff, report=messages.append)
    assert len(handoff.requests) == 1
    assert stopped.value.steps == []  # no fabricated marker for a takeover that never happened
    assert not any("could not resolve that target" in m for m in messages)


def test_record_narrates_a_cancelled_loop_takeover_distinctly_from_no_responder() -> None:
    # When a responder was present but the takeover was declined/cancelled, the narration says so —
    # distinct from the "could not resolve that target" line, which fires only when no responder was
    # available to offer a takeover at all, so the author can tell whether one was even offered.
    driver = FakeDriver([_el("go", "Go")])
    agent = FakeAgent([Proposal(steps=[Step.model_validate({"tap": {"id": "ghost"}})])])

    cancelled: list[str] = []
    with pytest.raises(RecordingIncomplete):
        record(
            driver,
            "x",
            FakeAgent([Proposal(steps=[Step.model_validate({"tap": {"id": "ghost"}})])]),
            handoff=RecordingHandoff([HandoffResponse(cancelled=True)]),
            report=cancelled.append,
        )
    assert any("takeover not completed" in m for m in cancelled)
    assert not any("could not resolve that target" in m for m in cancelled)

    no_responder: list[str] = []
    with pytest.raises(RecordingIncomplete):
        record(driver, "x", agent, report=no_responder.append)  # no handoff responder
    assert any("could not resolve that target" in m for m in no_responder)
    assert not any("takeover not completed" in m for m in no_responder)


def test_record_emits_a_distinct_message_when_a_value_is_supplied_to_a_loop_takeover() -> None:
    # BE-0185: when the human supplies a value to the loop-triggered takeover (which has no target
    # field to record it into), the recording stops with a distinct message — not the generic "could
    # not resolve" one — so the author isn't left wondering why their input had no effect.
    driver = FakeDriver([_el("go", "Go")])
    agent = FakeAgent([Proposal(steps=[Step.model_validate({"tap": {"id": "ghost"}})])])
    handoff = RecordingHandoff([HandoffResponse(values=["something"])])
    messages: list[str] = []
    with pytest.raises(RecordingIncomplete, match="no field to record it into") as stopped:
        record(driver, "x", agent, handoff=handoff, report=messages.append)
    assert len(handoff.requests) == 1
    assert stopped.value.steps == []
    assert any("no field to record it into" in m for m in messages)
    assert not any("could not resolve that target" in m for m in messages)


def test_record_resumes_after_a_value_response_without_a_target_field() -> None:
    # A value response with no named target field records no step and just re-observes: BE-0182
    # records the value only when the handoff names the field it goes into (below); a fieldless
    # value has nowhere to be typed, so the loop resumes exactly as the bare substrate did.
    driver = FakeDriver([_el("go", "Go")])
    agent = FakeAgent(
        [
            Proposal(needs_human=True, human_prompt="enter the OTP"),
            Proposal(steps=[Step.model_validate({"tap": {"id": "go"}})]),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    handoff = RecordingHandoff([HandoffResponse(values=["999111"])])
    scenario = record(driver, "log in", agent, handoff=handoff)
    assert len(handoff.requests) == 1
    assert [s.tap.id for s in scenario.steps if s.tap is not None] == ["go"]
    assert not [s for s in scenario.steps if s.type is not None]


def test_record_records_a_human_value_into_a_vars_placeholder() -> None:
    # BE-0182: a value handoff that names its target field records a `type` step whose text is a
    # ${vars.*} placeholder (never the literal), typed live into the field, with a classified TODO in
    # `from:` provenance pointing at the deterministic run-time bridge (a totp step, BE-0046).
    driver = FakeDriver([_el("otp", "One-time code", ["textField"])])
    agent = FakeAgent(
        [
            Proposal(
                needs_human=True,
                human_prompt="enter the one-time code",
                human_field=Selector(id="otp"),
                human_classify="totp",
                human_var="otp_code",
            ),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    handoff = RecordingHandoff([HandoffResponse(values=["999111"])])
    scenario = record(driver, "log in", agent, handoff=handoff)

    typed = [s for s in scenario.steps if s.type is not None]
    assert len(typed) == 1
    assert typed[0].type is not None
    assert typed[0].type.into is not None and typed[0].type.into.id == "otp"
    assert typed[0].type is not None
    assert typed[0].type.text == "${vars.otp_code}"
    assert typed[0].from_ is not None and "totp" in typed[0].from_ and "BE-0046" in typed[0].from_

    # the real value was typed into the LIVE app so the recording could proceed to the next screen
    assert ("type", "999111") in driver.actions
    # the literal never lands in the artifact
    assert "999111" not in dump_scenarios([scenario])
    # the request named the target field so the human knows where the value goes
    assert "otp" in handoff.requests[0].target


def test_record_records_a_human_value_into_a_secrets_placeholder() -> None:
    # A value the agent classifies as a static secret becomes a ${secrets.*} placeholder with a
    # "declare as a secret" TODO, rather than a ${vars.*} the run-time totp/email bridge produces.
    driver = FakeDriver([_el("token", "API token", ["textField"])])
    agent = FakeAgent(
        [
            Proposal(
                needs_human=True,
                human_prompt="paste the API token",
                human_field=Selector(id="token"),
                human_classify="secret",
                human_var="api_token",
            ),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    handoff = RecordingHandoff([HandoffResponse(values=["s3cr3t-value"])])
    scenario = record(driver, "authorize", agent, handoff=handoff)
    typed = [s for s in scenario.steps if s.type is not None]
    assert len(typed) == 1
    assert typed[0].type is not None
    assert typed[0].type.text == "${secrets.api_token}"
    assert typed[0].from_ is not None and "secret" in typed[0].from_
    assert "s3cr3t-value" not in dump_scenarios([scenario])


def test_record_human_value_is_never_narrated() -> None:
    # The supplied value is random/secret: it is typed live but must not surface in the progress
    # stream (the terminal, the serve SSE) any more than in the YAML — BE-0182 reuses BE-0120's
    # no-leak guarantee, and the recorded placeholder is what the watcher sees instead.
    driver = FakeDriver([_el("otp", "One-time code", ["textField"])])
    agent = FakeAgent(
        [
            Proposal(
                needs_human=True,
                human_prompt="enter the code",
                human_field=Selector(id="otp"),
                human_classify="totp",
                human_var="otp_code",
            ),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    handoff = RecordingHandoff([HandoffResponse(values=["424242"])])
    lines: list[str] = []
    record(driver, "log in", agent, handoff=handoff, report=lines.append)
    assert not any("424242" in line for line in lines)
    assert any("${vars.otp_code}" in line for line in lines)


def test_record_secret_human_value_is_never_narrated() -> None:
    # The no-leak narration guarantee is symmetric: a value classified as a secret is masked in the
    # progress stream just like a ${vars.*} one (BE-0182).
    driver = FakeDriver([_el("token", "API token", ["textField"])])
    agent = FakeAgent(
        [
            Proposal(
                needs_human=True,
                human_prompt="paste the token",
                human_field=Selector(id="token"),
                human_classify="secret",
                human_var="api_token",
            ),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    handoff = RecordingHandoff([HandoffResponse(values=["s3cr3t-value"])])
    lines: list[str] = []
    record(driver, "authorize", agent, handoff=handoff, report=lines.append)
    assert not any("s3cr3t-value" in line for line in lines)
    assert any("${secrets.api_token}" in line for line in lines)


def test_record_human_value_email_classification_points_at_an_email_step() -> None:
    # An 'email' classification records a ${vars.*} placeholder (the value the email step produces at
    # run time) with a TODO naming the email bridge, distinct from the totp wording (BE-0182/BE-0046).
    driver = FakeDriver([_el("otp", "Emailed code", ["textField"])])
    agent = FakeAgent(
        [
            Proposal(
                needs_human=True,
                human_prompt="enter the emailed code",
                human_field=Selector(id="otp"),
                human_classify="email",
                human_var="email_code",
            ),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    handoff = RecordingHandoff([HandoffResponse(values=["707070"])])
    scenario = record(driver, "log in", agent, handoff=handoff)
    typed = [s for s in scenario.steps if s.type is not None]
    assert typed[0].type is not None
    assert typed[0].type.text == "${vars.email_code}"
    assert typed[0].from_ is not None and "email" in typed[0].from_ and "BE-0046" in typed[0].from_


def test_record_human_value_derives_a_placeholder_name_from_the_field() -> None:
    # When the agent proposes no `name`, the placeholder is derived from the field id, sanitized to
    # an interpolation-safe token (a dotted id's `.` becomes `_`) — BE-0182.
    driver = FakeDriver([_el("login.otp", "One-time code", ["textField"])])
    agent = FakeAgent(
        [
            Proposal(
                needs_human=True,
                human_prompt="enter the code",
                human_field=Selector(id="login.otp"),
                human_classify="totp",
            ),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    handoff = RecordingHandoff([HandoffResponse(values=["111222"])])
    scenario = record(driver, "log in", agent, handoff=handoff)
    typed = [s for s in scenario.steps if s.type is not None]
    assert typed[0].type is not None
    assert typed[0].type.text == "${vars.login_otp}"


def test_record_does_not_record_a_human_value_when_the_field_no_longer_resolves() -> None:
    # If the named field has vanished (or is ambiguous) by the time the human answers, nothing was
    # typed and no step is recorded — the loop re-observes rather than record an action that never
    # ran against the app (BE-0182, prime directive 2).
    driver = FakeDriver([_el("other", "Something else", ["button"])])
    agent = FakeAgent(
        [
            Proposal(
                needs_human=True,
                human_prompt="enter the code",
                human_field=Selector(id="otp"),
                human_classify="totp",
                human_var="otp_code",
            ),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    handoff = RecordingHandoff([HandoffResponse(values=["999111"])])
    scenario = record(driver, "log in", agent, handoff=handoff)
    assert not [s for s in scenario.steps if s.type is not None]
    assert ("type", "999111") not in driver.actions


def test_record_human_value_preserves_the_scenario_name() -> None:
    # A value handoff must not clobber the caller-supplied scenario name (regression: the derived
    # placeholder name is a loop-local, not the outer `name` parameter) — BE-0182.
    driver = FakeDriver([_el("otp", "One-time code", ["textField"])])
    agent = FakeAgent(
        [
            Proposal(
                needs_human=True,
                human_prompt="enter the code",
                human_field=Selector(id="otp"),
                human_classify="totp",
                human_var="otp_code",
            ),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    handoff = RecordingHandoff([HandoffResponse(values=["999111"])])
    scenario = record(driver, "log in", agent, name="my-login", handoff=handoff)
    assert scenario.name == "my-login"


def test_record_disambiguates_repeated_human_value_placeholder_names() -> None:
    # Two idless, unnamed value handoffs in one recording both derive "human_value"; the second gets
    # a numeric suffix so the two distinct values don't alias onto one ${vars.*} token (BE-0182).
    driver = FakeDriver([_noid("Code A"), _noid("Code B")])
    agent = FakeAgent(
        [
            Proposal(
                needs_human=True,
                human_prompt="first code",
                human_field=Selector(label="Code A"),
                human_classify="totp",
            ),
            Proposal(
                needs_human=True,
                human_prompt="second code",
                human_field=Selector(label="Code B"),
                human_classify="totp",
            ),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    handoff = RecordingHandoff([HandoffResponse(values=["111"]), HandoffResponse(values=["222"])])
    scenario = record(driver, "two codes", agent, handoff=handoff)
    texts = [s.type.text for s in scenario.steps if s.type is not None]
    assert texts == ["${vars.human_value}", "${vars.human_value_2}"]


def test_record_does_not_consume_a_placeholder_name_on_a_failed_resolve() -> None:
    # A handoff whose field does not resolve records no step and must not reserve its placeholder
    # name — so the next handoff deriving the same base name gets the un-suffixed token (BE-0182).
    driver = FakeDriver([_noid("Present")])
    agent = FakeAgent(
        [
            Proposal(
                needs_human=True,
                human_prompt="first",
                human_field=Selector(label="Missing"),  # not on screen → fails to resolve
                human_classify="totp",
            ),
            Proposal(
                needs_human=True,
                human_prompt="second",
                human_field=Selector(label="Present"),
                human_classify="totp",
            ),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    handoff = RecordingHandoff([HandoffResponse(values=["111"]), HandoffResponse(values=["222"])])
    scenario = record(driver, "codes", agent, handoff=handoff)
    texts = [s.type.text for s in scenario.steps if s.type is not None]
    assert texts == [
        "${vars.human_value}"
    ]  # not human_value_2 — the failed handoff reserved nothing


def test_record_unclassified_human_value_leaves_a_neutral_todo() -> None:
    # When the agent proposes no classification, the recorded TODO must not assert a totp step it
    # never chose — it stays neutral so the author picks the right run-time source (BE-0182).
    driver = FakeDriver([_el("otp", "One-time code", ["textField"])])
    agent = FakeAgent(
        [
            Proposal(
                needs_human=True,
                human_prompt="enter the code",
                human_field=Selector(id="otp"),
                human_var="mystery",
            ),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    handoff = RecordingHandoff([HandoffResponse(values=["999111"])])
    scenario = record(driver, "log in", agent, handoff=handoff)
    typed = [s for s in scenario.steps if s.type is not None]
    assert typed[0].type is not None
    assert typed[0].type.text == "${vars.mystery}"
    assert typed[0].from_ is not None
    assert "classify" in typed[0].from_ and "a totp step" not in typed[0].from_


def test_placeholder_name_sanitizes_and_falls_back() -> None:
    # Pure helper: prefer the suggested name, else the field id, else a generic fallback; keep only
    # identifier-safe characters so the emitted ${vars/secrets.*} token round-trips (BE-0182).
    assert _placeholder_name("otp_code", None) == "otp_code"
    assert _placeholder_name("  weird name!! ", None) == "weird_name"
    assert _placeholder_name(None, Selector(id="login.otp")) == "login_otp"
    assert _placeholder_name(None, None) == "human_value"
    assert _placeholder_name("!!!", None) == "human_value"


def _noid(label: str) -> base.Element:
    """An addressable-by-label-only element (no accessibility id), for the degenerate-tree case."""
    return {
        "identifier": None,
        "label": label,
        "traits": ["button"],
        "value": None,
        "frame": (0.0, 0.0, 10.0, 10.0),
        "nativeZ": None,
    }


def _shots(driver: ShotDriver) -> int:
    """How many times the driver's screen was actually captured (lazy-capture check, BE-0192)."""
    return sum(1 for kind, _ in driver.actions if kind == "screenshot")


# --- BE-0192: vision-on-demand ---------------------------------------------------------------


def test_should_attach_triggers() -> None:
    # _should_attach takes crawl.screen_identity signatures ("id:…" / "structural:…").
    id_screen = "id:hash-a"
    # First turn (no previous) and any signature change always attach.
    assert _should_attach(id_screen, None) is True
    assert _should_attach(id_screen, "id:hash-b") is True
    # A view already seen with a rich, addressable (id) tree is text-only.
    assert _should_attach(id_screen, id_screen) is False
    # A degenerate (structural) tree attaches even when unchanged — the generous no-id trigger.
    structural = "structural:hash-c"
    assert _should_attach(structural, structural) is True


def test_record_attaches_on_first_turn_then_skips_the_same_screen() -> None:
    # First observation of a screen carries a screenshot; a same-fingerprint follow-up turn is
    # text-only, and — lazy capture — the driver is not screenshotted on that turn.
    driver = ShotDriver([_el("a", "A"), _el("b", "B")])  # two ids → stable id fingerprint
    agent = SeenAgent(
        [
            Proposal(steps=[Step.model_validate({"tap": {"id": "a"}})]),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    record(driver, "stay put", agent)
    assert agent.seen[0].screenshot is not None  # new screen → attached
    assert agent.seen[1].screenshot is None  # same screen, id-rich → text-only
    assert _shots(driver) == 1  # captured only for the turn that attached


def test_record_reattaches_when_the_screen_changes() -> None:
    # A fingerprint change re-attaches: the agent sees each newly-reached screen with an image.
    nxt = [_el("c", "C"), _el("d", "D")]

    def react(d: FakeDriver, kind: str, arg: object) -> None:
        if kind == "tap":
            d.screen = nxt

    driver = ShotDriver([_el("a", "A"), _el("b", "B")], react=react)
    agent = SeenAgent(
        [
            Proposal(steps=[Step.model_validate({"tap": {"id": "a"}})]),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    record(driver, "move on", agent)
    assert agent.seen[0].screenshot is not None
    assert agent.seen[1].screenshot is not None  # new fingerprint → re-attached


def test_record_attaches_for_a_degenerate_tree_even_on_the_same_screen() -> None:
    # A no-id (structural-fingerprint) screen attaches every turn, regardless of fingerprint — the
    # tap_point case where vision is the way in.
    driver = ShotDriver([_noid("X"), _noid("Y")])
    agent = SeenAgent(
        [
            Proposal(steps=[Step.model_validate({"tap": {"label": "X"}})]),
            Proposal(steps=[Step.model_validate({"tap": {"label": "Y"}})]),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    record(driver, "no ids here", agent)
    assert agent.seen[0].screenshot is not None
    assert agent.seen[1].screenshot is not None  # unchanged, but degenerate → still attached


def test_record_escalates_to_a_screenshot_when_the_agent_asks() -> None:
    # On a text-only turn the agent calls need_screenshot; the loop re-issues the SAME screen once
    # with the image attached, and the eventual action is recorded normally.
    driver = ShotDriver([_el("a", "A"), _el("b", "B")])
    agent = SeenAgent(
        [
            Proposal(steps=[Step.model_validate({"tap": {"id": "a"}})]),  # turn 1 (attached)
            Proposal(need_screenshot=True),  # turn 2, text-only → escalate
            Proposal(steps=[Step.model_validate({"tap": {"id": "b"}})]),  # re-issue with image
            Proposal(done=True, expect=_VERIFIED),  # turn 3
        ]
    )
    scenario = record(driver, "peek", agent)
    assert agent.seen[1].screenshot is None  # the turn where the agent asked was text-only
    assert agent.seen[2].screenshot is not None  # re-issued with the image on the same screen
    # The action decided after escalation is recorded like any other; escalation itself adds no step.
    assert [s.tap.id for s in scenario.steps if s.tap is not None] == ["a", "b"]
    assert _shots(driver) == 2  # turn 1's attach + the one escalation capture


def test_record_attaches_every_turn_when_the_screen_always_changes() -> None:
    # Regression: when every turn reaches a new screen, the image is sent every turn, exactly as
    # before vision-on-demand.
    screens = [[_el("c", "C")], [_el("e", "E")]]

    def react(d: FakeDriver, kind: str, arg: object) -> None:
        if kind == "tap" and screens:
            d.screen = screens.pop(0)

    driver = ShotDriver([_el("a", "A")], react=react)
    agent = SeenAgent(
        [
            Proposal(steps=[Step.model_validate({"tap": {"id": "a"}})]),
            Proposal(steps=[Step.model_validate({"tap": {"id": "c"}})]),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    record(driver, "always moving", agent)
    assert all(obs.screenshot is not None for obs in agent.seen)
    assert _shots(driver) == 3


def test_record_with_screenshot_disabled_never_attaches_or_escalates() -> None:
    # with_screenshot=False (a driver with no screenshot capability) keeps every turn text-only and
    # never captures — the escalation cannot fire because there is no image to hand back.
    driver = ShotDriver([_el("a", "A"), _el("b", "B")])
    agent = SeenAgent(
        [
            Proposal(steps=[Step.model_validate({"tap": {"id": "a"}})]),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    record(driver, "no vision", agent, with_screenshot=False)
    assert all(obs.screenshot is None for obs in agent.seen)
    assert all(obs.vision_available is False for obs in agent.seen)  # the guidance keys off this
    assert _shots(driver) == 0


def test_record_handles_two_handoffs_in_one_run() -> None:
    # A multi-factor flow pauses twice (OTP, then CAPTCHA); each resumes without consuming a step
    # number, and the run still finishes normally.
    driver = FakeDriver([_el("go", "Go")])
    agent = FakeAgent(
        [
            Proposal(needs_human=True, human_prompt="enter the OTP"),
            Proposal(steps=[Step.model_validate({"tap": {"id": "go"}})]),
            Proposal(needs_human=True, human_prompt="solve the CAPTCHA"),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    handoff = RecordingHandoff([HandoffResponse(values=["999111"]), HandoffResponse(acted=True)])
    scenario = record(driver, "log in", agent, handoff=handoff)
    assert [r.reason for r in handoff.requests] == ["enter the OTP", "solve the CAPTCHA"]
    assert [s.tap.id for s in scenario.steps if s.tap is not None] == ["go"]


def test_record_masks_a_secret_in_the_handoff_reason() -> None:
    # A declared secret literal in the handoff prompt is tokenized before it reaches the request
    # (and thus the stream / logs), like the normal step's intent (BE-0120).
    driver = FakeDriver([_el("go", "Go")])
    agent = FakeAgent(
        [
            Proposal(needs_human=True, human_prompt="the code is s3cr3t"),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    handoff = RecordingHandoff([HandoffResponse(acted=True)])
    record(driver, "x", agent, handoff=handoff, secret_tokens=[("s3cr3t", "${secrets.OTP}")])
    assert "s3cr3t" not in handoff.requests[0].reason
    assert "${secrets.OTP}" in handoff.requests[0].reason


def test_record_needs_human_without_a_responder_fails_cleanly() -> None:
    # No responder (CI / non-interactive): a raised handoff is a clean, labeled failure, never a
    # hang and never an AI guess (BE-0179).
    driver = FakeDriver([_el("go", "Go")])
    agent = FakeAgent([Proposal(needs_human=True, human_prompt="solve the CAPTCHA")])
    with pytest.raises(HumanHandoffUnavailable, match="CAPTCHA"):
        record(driver, "x", agent)  # no handoff given


def test_record_handoff_cancel_stops_cleanly() -> None:
    # A cancelled handoff ends the record as incomplete — no further steps, no crash.
    driver = FakeDriver([_el("go", "Go")])
    agent = FakeAgent([Proposal(needs_human=True, human_prompt="help")])
    handoff = RecordingHandoff([HandoffResponse(cancelled=True)])
    with pytest.raises(RecordingIncomplete, match="handoff cancelled") as stopped:
        record(driver, "x", agent, handoff=handoff)
    assert stopped.value.steps == []


def test_summarize_screen_lists_labels_and_counts() -> None:
    summary = _summarize_screen([_el("go", "Go"), _el("cancel", "Cancel")])
    assert "2 element(s)" in summary
    assert "Go" in summary and "Cancel" in summary


def test_record_sets_scenario_provenance_from_goal() -> None:
    # The goal is the scenario-level `from:` provenance (BE-0044), and it round-trips.
    driver = FakeDriver([_el("go", "Go")])
    agent = FakeAgent(
        [
            Proposal(steps=[Step.model_validate({"tap": {"id": "go"}})]),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    scenario = record(driver, "reach the done screen", agent, name="reach")
    assert scenario.from_ == "reach the done screen"
    assert load_scenarios(dump_scenarios([scenario]))[0].from_ == "reach the done screen"


def test_record_streams_plan_and_feeds_it_to_the_agent() -> None:
    driver = FakeDriver([_el("go", "Go")])
    agent = PlanningAgent(
        [
            Proposal(steps=[Step.model_validate({"tap": {"id": "go"}})]),
            Proposal(done=True, expect=_VERIFIED),
        ],
        plan_steps=["Tap Go", "Confirm the result"],
    )
    msgs: list[str] = []
    record(driver, "reach the result", agent, report=msgs.append)
    joined = "\n".join(msgs)
    assert "plan — reach the result" in joined  # the decomposition is explained to the watcher
    assert "1. Tap Go" in joined and "2. Confirm the result" in joined
    # and the same plan is handed to the agent every turn so it can follow the procedure
    assert agent.seen[0].plan == ["Tap Go", "Confirm the result"]


def test_record_without_a_planning_agent_still_works() -> None:
    """A fake agent with no `plan` method records exactly as before — planning is optional."""
    driver = FakeDriver([_el("go", "Go")])
    agent = FakeAgent(
        [
            Proposal(steps=[Step.model_validate({"tap": {"id": "go"}})]),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    scenario = record(driver, "x", agent)
    assert scenario.steps and scenario.steps[0].tap is not None and scenario.steps[0].tap.id == "go"


def test_record_stops_on_unresolvable_action() -> None:
    driver = FakeDriver([_el("a", "A")])
    agent = FakeAgent([Proposal(steps=[Step.model_validate({"tap": {"id": "missing"}})])])
    with pytest.raises(RecordingIncomplete) as stopped:
        record(driver, "x", agent)
    assert stopped.value.steps == []  # could not execute -> not recorded


def _stepper(count: int) -> base.Element:
    return {**_el("a", "A"), "value": str(count)}


def _counting_driver() -> FakeDriver:
    """A screen whose one control counts its taps, so each tap is visible progress."""

    def react(d: FakeDriver, kind: str, arg: object) -> None:
        if kind == "tap":
            d.screen = [_stepper(int(d.screen[0]["value"] or 0) + 1)]

    return FakeDriver([_stepper(0)], react=react)


def test_record_respects_max_steps() -> None:
    # Running out of turns is not a finish: no scenario comes back, since one with no assertion
    # would pass in `run` whatever the app does.
    with pytest.raises(RecordingIncomplete, match="did not finish within 5 turns") as stopped:
        record(_counting_driver(), "x", LoopAgent(), max_steps=5)
    assert len(stopped.value.steps) == 5


def test_record_keeps_identical_actions_that_change_the_screen() -> None:
    # Three taps on a stepper are progress, not a stuck agent: each one starts from a screen the
    # last one changed, so the loop guard lets the recording reach its finish.
    tap = Proposal(steps=[Step.model_validate({"tap": {"id": "a"}})])
    finish = Proposal(
        done=True, expect=[Assertion.model_validate({"value": {"sel": {"id": "a"}, "equals": "3"}})]
    )
    scenario = record(_counting_driver(), "reach 3", FakeAgent([tap, tap, tap, finish]))
    assert [s.tap.id for s in scenario.steps if s.tap] == ["a", "a", "a"]
    assert scenario.expect == finish.expect


def test_record_keeps_identical_batched_actions_that_change_the_screen() -> None:
    # The same holds inside one batch, where the loop reads the screen between the steps.
    taps = Proposal(steps=[Step.model_validate({"tap": {"id": "a"}})] * 3)
    scenario = record(
        _counting_driver(), "reach 3", FakeAgent([taps, Proposal(done=True, expect=_VERIFIED)])
    )
    assert [s.tap.id for s in scenario.steps if s.tap] == ["a", "a", "a"]


def test_record_stops_on_an_action_repeated_without_progress() -> None:
    # The same tap three times on a screen that never moves is a stuck agent.
    driver = FakeDriver([_el("a", "A")])
    with pytest.raises(RecordingIncomplete, match="repeating actions") as stopped:
        record(driver, "x", LoopAgent(), max_steps=30)
    assert len(stopped.value.steps) == 3


def test_record_does_not_read_moving_geometry_as_progress() -> None:
    # A spinner or a settling layout shifts a frame between taps. That is not the agent getting
    # anywhere, so the guard still stops a tap repeated against it.
    def react(d: FakeDriver, kind: str, arg: object) -> None:
        x = d.screen[0]["frame"][0] + 1.0
        d.screen = [{**_el("spinner", "S"), "frame": (x, 0.0, 10.0, 10.0)}, *d.screen[1:]]

    driver = FakeDriver([_el("spinner", "S"), _el("a", "A"), _el("b", "B")], react=react)
    with pytest.raises(RecordingIncomplete, match="repeating actions") as stopped:
        record(driver, "x", LoopAgent(), max_steps=30)
    assert len(stopped.value.steps) == 3


def test_record_refuses_a_finish_without_an_assertion() -> None:
    driver = FakeDriver([_el("a", "A")])
    agent = FakeAgent(
        [Proposal(steps=[Step.model_validate({"tap": {"id": "a"}})]), Proposal(done=True)]
    )
    with pytest.raises(RecordingIncomplete, match="finished without an assertion") as stopped:
        record(driver, "x", agent)
    assert len(stopped.value.steps) == 1


def test_record_stops_as_incomplete_when_the_agent_proposes_nothing() -> None:
    # What a reply with no tool call maps to: no action and no finish. The note says why, with a
    # declared secret masked like every other narrated string.
    driver = FakeDriver([_el("a", "A")])
    agent = FakeAgent([Proposal(note="model returned no tool call for hunter2")])
    with pytest.raises(RecordingIncomplete) as stopped:
        record(driver, "x", agent, secret_tokens=[("hunter2", "${secrets.PW}")])
    assert stopped.value.reason == (
        "the agent proposed no action (model returned no tool call for ${secrets.PW})"
    )


class ObservingAgent(FakeAgent):
    """Records the observations it was given, so a test can inspect what the loop passed in."""

    def __init__(self, proposals: list[Proposal]) -> None:
        super().__init__(proposals)
        self.seen: list[Observation] = []

    def next_action(self, observation: Observation) -> Proposal:
        self.seen.append(observation)
        return super().next_action(observation)


def test_record_without_screenshot_observes_elements_only() -> None:
    # BE-0194 §3: --no-screenshot flows through as with_screenshot=False, so the loop never captures
    # a screenshot and the agent sees an elements-only observation (the cheapest possible record).
    driver = FakeDriver([_el("go", "Go")])
    agent = ObservingAgent([Proposal(done=True, expect=_VERIFIED)])
    record(driver, "x", agent, with_screenshot=False)
    assert agent.seen and agent.seen[0].screenshot is None


def _screen(value: str = "0", shift: float = 0.0, count: int = 3) -> _Screen:
    """A screen of `count` elements holding `value`, scrolled down by `shift`."""
    return _screen_state(
        [
            {**_el(f"e{k}", "E"), "value": value, "frame": (0.0, k * 20.0 - shift, 10.0, 10.0)}
            for k in range(count)
        ]
    )


def test_is_looping_detects_repetition_and_oscillation() -> None:
    a, b, c, d = (
        ("tap a", _screen()),
        ("tap b", _screen()),
        ("tap c", _screen()),
        ("tap d", _screen()),
    )
    assert _is_looping([a, a, a])  # same action three times running
    assert _is_looping([a, b, a, b])  # A,B,A,B oscillation
    assert not _is_looping([a, b, a])  # progress-ish, not yet a cycle
    assert not _is_looping([a, b, c, d])  # all distinct


def test_is_looping_ignores_a_repeat_that_started_from_a_different_screen() -> None:
    # The second half of a signature is the screen the action ran against: the same action from a
    # screen that moved is progress (a stepper, a scroll), from the same screen it is a spin.
    assert not _is_looping(
        [("tap a", _screen("0")), ("tap a", _screen("1")), ("tap a", _screen("2"))]
    )
    assert not _is_looping(
        [
            ("tap a", _screen("0")),
            ("tap b", _screen("1")),
            ("tap a", _screen("2")),
            ("tap b", _screen("3")),
        ]
    )
    assert _is_looping(
        [
            ("tap a", _screen("0")),
            ("tap b", _screen("1")),
            ("tap a", _screen("0")),
            ("tap b", _screen("1")),
        ]
    )


def test_is_looping_catches_one_action_flipping_the_screen_between_two_states() -> None:
    # A toggle tapped over and over (a disclosure arrow, show/hide password) alternates the screen
    # without getting anywhere: the same action, screens A, B, A, B.
    shut, opened = ("tap toggle", _screen("shut")), ("tap toggle", _screen("open"))
    assert _is_looping([shut, opened, shut, opened])


def test_is_looping_never_matches_a_step_no_observation_precedes() -> None:
    # A step the human supplied carries no screen, so it cannot be one of three repeats.
    assert not _is_looping([("manual", None), ("manual", None), ("manual", None)])


def test_is_looping_reads_a_scroll_as_progress_and_a_jitter_as_none() -> None:
    # A driver that reports off-screen elements shows a scroll only as every frame moving by one
    # offset. That is progress; one element moving (a spinner) is not.
    swipes = [("swipe up", _screen(shift=k * 100.0)) for k in range(3)]
    assert not _is_looping(swipes)

    def jitter(k: int) -> _Screen:
        content, origins = _screen()
        return content, ((float(k), 0.0), *origins[1:])

    assert _is_looping([("tap a", jitter(k)) for k in range(3)])
    # Scrolling down then back up, twice over, returns to the same two screens: an oscillation.
    down, up = ("swipe up", _screen()), ("swipe down", _screen(shift=100.0))
    assert _is_looping([down, up, down, up])


def test_format_elapsed() -> None:
    assert _format_elapsed(13.44) == "13.4s"
    assert _format_elapsed(63) == "1m 03s"
    assert _format_elapsed(125) == "2m 05s"


def test_record_reports_elapsed_time_on_completion() -> None:
    driver = FakeDriver([_el("a", "A")])
    msgs: list[str] = []
    record(driver, "x", FakeAgent([Proposal(done=True, expect=_VERIFIED)]), report=msgs.append)
    assert any("record finished in" in m for m in msgs)


def test_record_shows_which_plan_step_is_running() -> None:
    driver = FakeDriver([_el("a", "A")])
    msgs: list[str] = []
    agent = PlanningAgent(
        [
            Proposal(steps=[Step.model_validate({"tap": {"id": "a"}})], note="do it", plan_step=2),
            Proposal(done=True, expect=_VERIFIED),
        ],
        plan_steps=["step one", "step two", "step three"],
    )
    record(driver, "x", agent, report=msgs.append)
    assert any("(plan 2/3)" in m for m in msgs)


def test_record_shows_intent_and_action_on_one_line() -> None:
    # The step's intent (the agent's reason) and the concrete action are streamed together, so a
    # watcher sees what each step is trying to do next to what it did.
    driver = FakeDriver([_el("a", "A")])
    msgs: list[str] = []
    agent = FakeAgent(
        [
            Proposal(steps=[Step.model_validate({"tap": {"id": "a"}})], note="open the panel"),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    record(driver, "x", agent, report=msgs.append)
    assert any("open the panel" in m and "→" in m and "tap" in m for m in msgs)


def test_record_stops_on_an_oscillation_before_max_steps() -> None:
    # An agent that cycles open/close forever is cut off by loop detection, not left to burn every
    # turn (the real-world stuck-record failure). A,B,A,B → stop after four recorded steps.
    driver = FakeDriver([_el("open", "Open"), _el("close", "Close")])
    cycle = [
        Proposal(steps=[Step.model_validate({"tap": {"id": "open"}})]),
        Proposal(steps=[Step.model_validate({"tap": {"id": "close"}})]),
    ] * 10
    with pytest.raises(RecordingIncomplete, match="repeating actions") as stopped:
        record(driver, "x", FakeAgent(cycle), max_steps=30)
    assert [s.tap.id for s in stopped.value.steps if s.tap] == ["open", "close", "open", "close"]


def _vel(label: str | None, traits: list[str]) -> base.Element:
    return {
        "identifier": None,
        "label": label,
        "traits": traits,
        "value": None,
        "frame": (0.0, 0.0, 10.0, 10.0),
        "nativeZ": None,
    }


def test_shows_app_ui_recognizes_label_only_screen() -> None:
    # An app without accessibility identifiers (a -noax variant): label-only elements are still app UI.
    app = _vel("BajutsuSample", ["application"])
    assert shows_app_ui([app, _vel("Get Started", ["button"])]) is True
    assert shows_app_ui([_el("onboarding.start", "Get Started")]) is True  # id-only also counts
    # A tree collapsed under a system alert — only the bare app window, nothing actionable.
    assert shows_app_ui([app]) is False
    assert shows_app_ui([]) is False


class _NoSleep:
    """Logical time: no real waiting, but a deadline wait still reaches its deadline.

    `record()` hands this clock straight to `_wait`, whose loop ends on `clock.now() >= deadline`,
    so a frozen `now()` would spin forever on any wait whose condition never holds — a hung runner
    instead of a red test.
    """

    def __init__(self) -> None:
        self._t = 0.0

    def now(self) -> float:
        return self._t

    def sleep(self, seconds: float) -> None:
        self._t += seconds


class _AdvancingClock:
    """A logical clock that advances on sleep, so a condition wait reaches its deadline fast."""

    def __init__(self) -> None:
        self._t = 0.0

    def now(self) -> float:
        return self._t

    def sleep(self, seconds: float) -> None:
        self._t += seconds


# ---------------------------------------------------------------------------
# Shared step executor (BE-0201): record ignores a wait failure; enrich's hook raises.
# ---------------------------------------------------------------------------


def test_execute_ignores_a_wait_failure_by_default() -> None:
    """record replays a timed-out wait as a no-op: no hook, so it records forward."""
    driver = FakeDriver([_el("a", "A")])  # target never appears
    step = Step.model_validate({"wait": {"for": {"id": "missing"}, "timeout": 0.1}})

    execute(driver, step, _AdvancingClock())  # must not raise


def test_execute_invokes_the_wait_failure_hook_with_the_reason() -> None:
    """enrich passes a hook so a wait it cannot settle stops the replay; the reason is forwarded."""
    driver = FakeDriver([_el("a", "A")])  # target never appears
    step = Step.model_validate({"wait": {"for": {"id": "missing"}, "timeout": 0.1}})

    seen: list[str] = []
    execute(driver, step, _AdvancingClock(), on_wait_failure=seen.append)

    assert seen and "timeout" in seen[0].lower()


def test_execute_does_not_call_the_hook_when_the_wait_succeeds() -> None:
    """A wait whose target is present settles without touching the failure hook."""
    driver = FakeDriver([_el("here", "Here")])
    step = Step.model_validate({"wait": {"for": {"id": "here"}, "timeout": 0.1}})

    called = {"n": 0}

    def hook(_reason: str) -> None:
        called["n"] += 1

    execute(driver, step, _AdvancingClock(), on_wait_failure=hook)

    assert called["n"] == 0


def test_alert_guard_activity_is_reported() -> None:
    """When a system prompt collapses the tree, the guard's detection and dismissal are streamed."""
    from bajutsu.common.orchestrator import AlertEvent

    app = _vel("App", ["application"])
    driver = FakeDriver([app])  # blocked: only the bare app window is visible

    def guard(d: base.Driver) -> AlertEvent:
        assert isinstance(d, FakeDriver)
        d.screen = [app, _vel("Get Started", ["button"])]  # dismissing reveals the app
        return AlertEvent(label="Not Now")

    agent = FakeAgent(
        [
            Proposal(steps=[Step.model_validate({"tap": {"label": "Get Started"}})]),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    msgs: list[str] = []
    record(
        driver,
        "x",
        agent,
        clock=_NoSleep(),
        with_screenshot=False,
        alert_guard=guard,
        report=msgs.append,
    )
    joined = "\n".join(msgs)
    assert "blocked by a system prompt" in joined
    assert "dismissed a system alert" in joined and "Not Now" in joined


def test_alert_guard_not_fired_on_a_label_only_app() -> None:
    """Regression: with the guard on and a no-id app, the screen must not look 'blocked' — else
    the guard fires (a vision call) every turn and the loop never reaches the agent."""
    calls = {"n": 0}

    def guard(_driver: base.Driver) -> None:
        calls["n"] += 1

    driver = FakeDriver([_vel("Get Started", ["button"])])
    agent = FakeAgent(
        [
            Proposal(steps=[Step.model_validate({"tap": {"label": "Get Started"}})]),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    scenario = record(driver, "start", agent, alert_guard=guard)
    assert calls["n"] == 0  # the app showed actionable UI; the guard never had to fire
    assert scenario.steps and scenario.steps[0].tap is not None


def test_settle_wait_targets_value_assertion() -> None:
    driver = FakeDriver([_el("go", "Go")])
    finish = Proposal(
        done=True,
        expect=[Assertion.model_validate({"value": {"sel": {"id": "counter"}, "equals": "2"}})],
    )
    agent = FakeAgent([Proposal(steps=[Step.model_validate({"tap": {"id": "go"}})]), finish])
    scenario = record(driver, "g", agent)
    assert scenario.steps[-1].wait is not None and scenario.steps[-1].wait.for_ is not None
    assert scenario.steps[-1].wait.for_.id == "counter"


def test_no_settle_wait_for_negated_assertion() -> None:
    driver = FakeDriver([_el("go", "Go")])
    finish = Proposal(
        done=True, expect=[Assertion.model_validate({"exists": {"id": "x", "negate": True}})]
    )
    agent = FakeAgent([Proposal(steps=[Step.model_validate({"tap": {"id": "go"}})]), finish])
    scenario = record(driver, "g", agent)
    assert all(step.wait is None for step in scenario.steps)  # nothing positive to wait for


# --- secret tokenization (BE-0120) ---


def _field(identifier: str, label: str) -> base.Element:
    return {
        "identifier": identifier,
        "label": label,
        "traits": ["textField"],
        "value": None,
        "frame": (0.0, 0.0, 10.0, 10.0),
        "nativeZ": None,
    }


def test_record_tokenizes_a_typed_secret_but_types_the_real_value() -> None:
    """A recorded secret lands as ${secrets.X} in the scenario, yet the app is driven with the
    real value so the agent still reaches the authenticated screen."""
    driver = FakeDriver([_field("password", "Password")])
    agent = FakeAgent(
        [
            Proposal(
                steps=[
                    Step.model_validate({"type": {"text": "hunter2", "into": {"id": "password"}}})
                ]
            ),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    scenario = record(driver, "log in", agent, secret_tokens=[("hunter2", "${secrets.PASSWORD}")])

    # The written scenario carries the token, not the literal — and it round-trips through YAML.
    assert scenario.steps[0].type is not None
    assert scenario.steps[0].type.text == "${secrets.PASSWORD}"
    assert scenario.steps[0].type.into is not None and scenario.steps[0].type.into.id == "password"
    reloaded = load_scenarios(dump_scenarios([scenario]))
    assert reloaded[0].steps[0].type is not None
    assert reloaded[0].steps[0].type.text == "${secrets.PASSWORD}"
    assert "hunter2" not in dump_scenarios([scenario])

    # But the device was driven with the real credential (execution uses the unmodified value).
    assert ("type", "hunter2") in driver.actions


class _PlanningAgent(FakeAgent):
    """A scripted fake whose up-front plan quotes the goal, as a model's plan does."""

    def plan(self, goal: str) -> list[str]:
        return [f"do: {goal}"]


def test_record_masks_a_secret_everywhere_the_agent_can_write_it() -> None:
    # The agent learns the secret from the goal, so the literal reaches every string it authors,
    # not only the typed text (issue #2994): the name, both `from:` levels, and an assertion.
    driver = FakeDriver([_field("password", "Password")])
    typed = Step.model_validate({"type": {"text": "hunter2", "into": {"id": "password"}}})
    agent = _PlanningAgent(
        [
            Proposal(steps=[typed.model_copy(update={"from_": "enter the password hunter2"})]),
            Proposal(
                done=True,
                note="hunter2 was accepted",
                expect=[
                    Assertion.model_validate(
                        {"value": {"sel": {"id": "password"}, "equals": "hunter2"}}
                    )
                ],
            ),
        ]
    )
    goal = "log in with password hunter2"
    lines: list[str] = []
    scenario = record(
        driver,
        goal,
        agent,
        name=goal,
        secret_tokens=[("hunter2", "${secrets.PASSWORD}")],
        report=lines.append,
    )

    assert scenario.name == "log in with password ${secrets.PASSWORD}"
    assert scenario.from_ == "log in with password ${secrets.PASSWORD}"
    assert scenario.steps[0].from_ == "enter the password ${secrets.PASSWORD}"
    # The already-tokenized typed text is not masked a second time.
    assert scenario.steps[0].type is not None
    assert scenario.steps[0].type.text == "${secrets.PASSWORD}"
    written = dump_scenarios([scenario])
    assert "hunter2" not in written
    assert load_scenarios(written)[0].expect == scenario.expect
    # The live stream quotes the goal and the plan, and carries no literal either.
    assert any("plan — log in with password ${secrets.PASSWORD}" in line for line in lines)
    assert not any("hunter2" in line for line in lines)
    # The agent itself was handed the real goal, and the app the real value.
    assert ("type", "hunter2") in driver.actions


def test_record_leaves_a_selector_that_contains_a_secret_value_alone() -> None:
    # A short secret value can occur inside an element id by coincidence. Rewriting the selector
    # would bind the replay to that secret, so only authored text is masked.
    driver = FakeDriver([_el("demo-tab", "Demo")])
    agent = FakeAgent(
        [
            Proposal(steps=[Step.model_validate({"tap": {"id": "demo-tab"}, "from": "open demo"})]),
            Proposal(
                done=True,
                # The selector's `value` compares against on-screen text, so unlike the id it is
                # an operand and takes the token.
                expect=[Assertion.model_validate({"exists": {"id": "demo-tab", "value": "demo"}})],
            ),
        ]
    )
    scenario = record(driver, "x", agent, secret_tokens=[("demo", "${secrets.USERNAME}")])

    assert scenario.steps[0].tap is not None and scenario.steps[0].tap.id == "demo-tab"
    assert scenario.steps[0].from_ == "open ${secrets.USERNAME}"
    shown = scenario.expect[0].exists
    assert shown is not None
    assert (shown.sel.id, shown.sel.value) == ("demo-tab", "${secrets.USERNAME}")


def test_mask_outside_tokens_leaves_an_existing_token_alone() -> None:
    # A secret whose value equals another token's name must not be spliced into that token when
    # already-tokenized text is masked again.
    tokens = [("PASSWORD", "${secrets.NAME}")]
    assert (
        mask_outside_tokens("type ${secrets.PASSWORD} then PASSWORD", tokens)
        == "type ${secrets.PASSWORD} then ${secrets.NAME}"
    )


def test_record_leaves_non_secret_text_unchanged() -> None:
    """Ordinary typed text (the common case) is recorded verbatim even with secrets configured."""
    driver = FakeDriver([_field("username", "Username")])
    agent = FakeAgent(
        [
            Proposal(
                steps=[Step.model_validate({"type": {"text": "alice", "into": {"id": "username"}}})]
            ),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    scenario = record(driver, "log in", agent, secret_tokens=[("hunter2", "${secrets.PASSWORD}")])
    assert scenario.steps[0].type is not None and scenario.steps[0].type.text == "alice"


def test_record_narrates_a_tokenization_without_leaking_the_literal() -> None:
    """The author is told a field was tokenized, and the raw secret never appears in the stream —
    not in the step line, nor in the agent's free-text reasoning (`note`)."""
    driver = FakeDriver([_field("password", "Password")])
    agent = FakeAgent(
        [
            Proposal(
                steps=[
                    Step.model_validate({"type": {"text": "hunter2", "into": {"id": "password"}}})
                ],
                note="typing hunter2 into the password field",  # reasoning echoes the literal
            ),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    msgs: list[str] = []
    record(
        driver,
        "log in",
        agent,
        secret_tokens=[("hunter2", "${secrets.PASSWORD}")],
        report=msgs.append,
    )
    joined = "\n".join(msgs)
    assert "${secrets.PASSWORD}" in joined  # the substitution is surfaced
    assert "hunter2" not in joined  # not in the step line, nor in the echoed note


def test_record_without_secrets_records_the_literal_as_before() -> None:
    """No secret bindings => today's behavior: the typed text is recorded exactly as entered."""
    driver = FakeDriver([_field("password", "Password")])
    agent = FakeAgent(
        [
            Proposal(
                steps=[
                    Step.model_validate({"type": {"text": "hunter2", "into": {"id": "password"}}})
                ]
            ),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    scenario = record(driver, "log in", agent)  # secret_tokens defaults to None
    assert scenario.steps[0].type is not None and scenario.steps[0].type.text == "hunter2"


def test_tokenize_secrets_replaces_longest_value_first() -> None:
    """A secret that is a substring of another is replaced first, so no partial literal remains."""
    step = Step.model_validate({"type": {"text": "abcdef", "into": {"id": "f"}}})
    # "abc" alone would leave "def"; ordering longest-first substitutes the full match cleanly.
    tokens = [("abcdef", "${secrets.FULL}"), ("abc", "${secrets.PART}")]
    tokenized, substituted = _tokenize_secrets(step, tokens)
    assert tokenized.type is not None and tokenized.type.text == "${secrets.FULL}"
    assert substituted == ["${secrets.FULL}"]


def test_tokenize_secrets_is_a_no_op_for_non_type_steps() -> None:
    step = Step.model_validate({"tap": {"id": "go"}})
    tokenized, substituted = _tokenize_secrets(step, [("hunter2", "${secrets.PASSWORD}")])
    assert tokenized is step and substituted == []


def test_tokenize_secrets_does_not_corrupt_an_already_inserted_token() -> None:
    # A later value ("secrets") appears inside the token inserted for the first value; a naive
    # sequential replace would splice it into a malformed nested token. Two-pass masking must not.
    step = Step.model_validate({"type": {"text": "verylongsecret", "into": {"id": "f"}}})
    tokens = [("verylongsecret", "${secrets.X}"), ("secrets", "${secrets.Y}")]
    tokenized, substituted = _tokenize_secrets(step, tokens)
    assert tokenized.type is not None and tokenized.type.text == "${secrets.X}"
    assert substituted == ["${secrets.X}"]


# --- multi-action batch turns (BE-0178) ---


def test_record_executes_a_full_intra_screen_batch_in_order() -> None:
    # Several actions determinable from one screen run in one turn; the screen identity is stable
    # (no transition), so the whole batch executes and is recorded in order — one model turn.
    driver = FakeDriver([_el("a", "A"), _el("b", "B"), _el("c", "C")])
    agent = FakeAgent(
        [
            Proposal(
                steps=[
                    Step.model_validate({"tap": {"id": "a"}}),
                    Step.model_validate({"tap": {"id": "b"}}),
                    Step.model_validate({"tap": {"id": "c"}}),
                ]
            ),
            Proposal(done=True, expect=_VERIFIED),  # a second turn re-observes and finishes
        ]
    )
    scenario = record(driver, "batch", agent)
    assert [s.tap.id for s in scenario.steps if s.tap] == ["a", "b", "c"]
    # the artifact stays a flat, individually-resolved step list — unchanged shape, round-trips
    reloaded = load_scenarios(dump_scenarios([scenario]))
    assert [s.tap.id for s in reloaded[0].steps if s.tap] == ["a", "b", "c"]


def test_record_aborts_batch_on_screen_change_recording_only_the_prefix() -> None:
    # The screen moves out from under the plan after the first step; the rest of the batch is
    # abandoned (never executed, never recorded) and the loop re-observes (Decision 2, "仕切り直し").
    after = [_el("done", "Done", ["staticText"])]

    def react(d: FakeDriver, kind: str, arg: object) -> None:
        if kind == "tap" and isinstance(arg, dict) and arg.get("id") == "a":
            d.screen = after

    driver = FakeDriver([_el("a", "A"), _el("b", "B"), _el("c", "C")], react=react)
    agent = FakeAgent(
        [
            Proposal(
                steps=[
                    Step.model_validate({"tap": {"id": "a"}}),
                    Step.model_validate({"tap": {"id": "b"}}),
                    Step.model_validate({"tap": {"id": "c"}}),
                ]
            ),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    scenario = record(driver, "batch", agent)
    assert [s.tap.id for s in scenario.steps if s.tap] == ["a"]  # only the executed prefix
    assert len([a for a in driver.actions if a[0] == "tap"]) == 1  # b and c never executed


def test_record_aborts_batch_on_midbatch_resolve_failure_recording_prefix() -> None:
    # A batched step that no longer resolves — after at least one executed — aborts the rest and
    # re-observes; only the executed prefix is recorded (unlike a length-1 unresolvable, which stops).
    driver = FakeDriver([_el("a", "A"), _el("c", "C")])
    agent = FakeAgent(
        [
            Proposal(
                steps=[
                    Step.model_validate({"tap": {"id": "a"}}),
                    Step.model_validate({"tap": {"id": "missing"}}),
                    Step.model_validate({"tap": {"id": "c"}}),
                ]
            ),
            Proposal(done=True, expect=_VERIFIED),
        ]
    )
    scenario = record(driver, "batch", agent)
    assert [s.tap.id for s in scenario.steps if s.tap] == ["a"]


def test_record_runs_actions_then_finishes_in_one_turn() -> None:
    # A turn may end with finish after actions (Decision 3): the action runs, then the loop finishes
    # with finish's assertions — action and conclusion in a single model turn.
    nxt = [_el("done", "Done", ["staticText"])]

    def react(d: FakeDriver, kind: str, arg: object) -> None:
        if kind == "tap":
            d.screen = nxt

    driver = FakeDriver([_el("go", "Go")], react=react)
    agent = FakeAgent(
        [
            Proposal(
                steps=[Step.model_validate({"tap": {"id": "go"}})],
                done=True,
                expect=[Assertion.model_validate({"exists": {"id": "done"}})],
            )
        ]
    )
    scenario = record(driver, "reach done", agent)
    assert scenario.steps[0].tap is not None and scenario.steps[0].tap.id == "go"
    assert scenario.steps[1].wait is not None and scenario.steps[1].wait.for_ is not None
    assert scenario.steps[1].wait.for_.id == "done"
    assert scenario.expect[0].exists is not None and scenario.expect[0].exists.sel.id == "done"


def test_record_announces_the_next_plan_step_before_observing() -> None:
    # Before each observe, the loop names the plan step it is about to work toward, so a watcher
    # isn't left staring at a silent model round-trip (the concrete action is decided live).
    driver = FakeDriver([_el("a", "A")])
    msgs: list[str] = []
    agent = PlanningAgent(
        [
            Proposal(steps=[Step.model_validate({"tap": {"id": "a"}})], note="do it", plan_step=1),
            Proposal(done=True, expect=_VERIFIED),
        ],
        plan_steps=["tap the button", "confirm the result"],
    )
    record(driver, "x", agent, report=msgs.append)
    joined = "\n".join(msgs)
    assert "next — plan 1/2: tap the button" in joined  # the first turn's up-front intent
    # once the agent attributes its action to plan step 1, the next turn's hint points past it
    assert "next — plan 2/2: confirm the result" in joined


def test_record_without_a_plan_emits_no_next_hint() -> None:
    # A fake agent with no `plan` method → no plan → no "next" hint (nothing to look ahead to).
    driver = FakeDriver([_el("a", "A")])
    msgs: list[str] = []
    record(
        driver,
        "x",
        FakeAgent(
            [
                Proposal(steps=[Step.model_validate({"tap": {"id": "a"}})]),
                Proposal(done=True, expect=_VERIFIED),
            ]
        ),
        report=msgs.append,
    )
    assert not any("next — plan" in m for m in msgs)


def test_record_batch_announces_and_advances_plan_cursor_past_executed_steps() -> None:
    # (B) a multi-action turn is announced as a batch; (A) the "next" hint then points past every
    # plan step the batch covered — the model labels a whole batch with one plan_step, so advancing
    # only past that one would leave the hint naming work the batch already did.
    driver = FakeDriver(
        [_field("email", "Email"), _field("password", "Password"), _el("submit", "Submit")]
    )
    msgs: list[str] = []
    agent = PlanningAgent(
        [
            Proposal(
                steps=[
                    Step.model_validate({"type": {"into": {"id": "email"}, "text": "a@b.co"}}),
                    Step.model_validate({"type": {"into": {"id": "password"}, "text": "pw"}}),
                    Step.model_validate({"tap": {"id": "submit"}}),
                ],
                plan_step=2,
            ),
            Proposal(done=True, expect=_VERIFIED),
        ],
        plan_steps=["welcome", "fill email", "fill password", "submit", "confirm"],
    )
    record(driver, "x", agent, report=msgs.append)
    joined = "\n".join(msgs)
    assert "📦 batch — 3 actions from one observation" in joined  # (B) the batch is announced
    assert "next — plan 5/5: confirm" in joined  # (A) advanced past the 3 batched steps (2→4)
    assert "next — plan 3/" not in joined  # and not left naming a step the batch already did


class _ScriptedTurns:
    """Plays one scripted outcome per call: a proposal to return, or an error to raise."""

    def __init__(self, turns: list[Proposal | Exception]) -> None:
        self._turns = turns
        self.calls = 0

    def next_action(self, observation: Observation) -> Proposal:
        turn = self._turns[self.calls]
        self.calls += 1
        if isinstance(turn, Exception):
            raise turn
        return turn

    def plan(self, goal: str) -> list[str]:
        return []


def test_record_asks_once_more_when_a_turn_raises() -> None:
    # One bad turn (a transport error, a tool call that builds no step) does not end the recording.
    driver = FakeDriver([_el("a", "A")])
    tap = Step.model_validate({"tap": {"id": "a"}})
    agent = _ScriptedTurns(
        [
            RuntimeError("claude -p timed out after 120s"),
            Proposal(steps=[tap], done=True, expect=_VERIFIED),
        ]
    )
    messages: list[str] = []
    scenario = record(driver, "x", agent, report=messages.append)
    assert agent.calls == 2
    assert scenario.steps == [tap]
    assert any("asking once more" in m for m in messages)


def test_record_stops_as_incomplete_when_a_turn_raises_twice() -> None:
    # The second failure ends the recording the way every other unfinished stop does: the steps
    # that ran travel on the exception and no traceback escapes. A validation error quotes the
    # arguments it rejected, so a declared secret in it is masked.
    driver = FakeDriver([_el("a", "A")])
    agent = _ScriptedTurns(
        [
            Proposal(steps=[Step.model_validate({"tap": {"id": "a"}})]),
            ValueError("first"),
            ValueError("bad\n  text 'hunter2'"),
        ]
    )
    messages: list[str] = []
    with pytest.raises(RecordingIncomplete) as stopped:
        record(
            driver,
            "x",
            agent,
            report=messages.append,
            secret_tokens=[("hunter2", "${secrets.PW}")],
        )
    assert agent.calls == 3  # the first turn, then the failed turn asked twice
    assert len(stopped.value.steps) == 1
    assert stopped.value.reason == (
        "the agent's reply could not be used (ValueError: bad text '${secrets.PW}')"
    )
    assert not any("hunter2" in m for m in messages)


def test_record_survives_tool_arguments_that_build_no_step() -> None:
    # Through the real agent: a `tap` with no id, label, value, or traits raises while the reply is
    # mapped to a step. Both attempts get the same reply, so the recording stops as incomplete.
    backend = FakeBackend(FakeBlock("tap", {"reason": "open it"}))
    with pytest.raises(RecordingIncomplete, match="target needs an id") as stopped:
        record(FakeDriver([_el("a", "A")]), "x", ClaudeAgent(backend=backend))
    assert len(backend.requests) == 3  # the up-front plan, then the turn asked twice
    assert stopped.value.steps == []


def test_record_masks_a_secret_the_length_cut_would_split() -> None:
    # The stop reason is cut to a bounded length. Cutting first would leave the head of a secret
    # that straddles the limit, which no mask recognizes any more.
    error = ValueError("x" * 184 + " 'hunter2'")  # the secret starts at 198 of 200
    agent = _ScriptedTurns([error, error])
    messages: list[str] = []
    with pytest.raises(RecordingIncomplete) as stopped:
        record(
            FakeDriver([_el("a", "A")]),
            "x",
            agent,
            report=messages.append,
            secret_tokens=[("hunter2", "${secrets.PW}")],
        )
    assert "hu" not in stopped.value.reason
    assert not any("hu" in m for m in messages)
