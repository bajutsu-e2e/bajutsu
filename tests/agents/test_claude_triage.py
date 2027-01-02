"""Tests for ClaudeTriageAgent with an injected fake AI backend (no real provider, BE-0104)."""

from __future__ import annotations

from typing import Any

import pytest
from _fakes.ai import FakeBackend, FakeBlock

from bajutsu.common.ai.base import AnyTool, ImagePart, TextPart
from bajutsu.common.drivers import base
from bajutsu.common.evidence.redaction import Redactor
from bajutsu.common.scenario import Redact
from bajutsu.triage.claude import (
    ClaudeCrossRunTriageAgent,
    ClaudeTriageAgent,
    _cross_run_user_content,
    _render,
    _render_cross_run,
)
from bajutsu.triage.heuristic import CrossRunTriageContext, FailedStep, RunEvidence, TriageContext


def _el(identifier: str, label: str) -> base.Element:
    return {
        "identifier": identifier,
        "label": label,
        "traits": ["button"],
        "value": None,
        "frame": (0.0, 0.0, 10.0, 10.0),
        "nativeZ": None,
    }


def _ctx(**over: Any) -> TriageContext:
    base_ctx: dict[str, Any] = {
        "scenario": "s",
        "failure": "step0 tap: no match",
        "failed_step": FailedStep(0, "tap", "no match: home.titel"),
        "failed_expectations": [],
        "elements": [_el("home.title", "Home")],
        "scenario_yaml": "- name: s\n  steps:\n    - tap: { id: home.titel }\n",
        "target_id": "home.titel",
        "evidence": ["deviceLog"],
    }
    base_ctx.update(over)
    return TriageContext(**base_ctx)


def _text_of(backend: FakeBackend) -> str:
    return next(p.text for p in backend.requests[0].messages[0].content if isinstance(p, TextPart))


def _diagnose(
    category: str = "selector", summary: str = "id renamed", suggestions: list[str] | None = None
) -> FakeBlock:
    return FakeBlock(
        "diagnose",
        {
            "category": category,
            "summary": summary,
            "suggestions": suggestions if suggestions is not None else ["did you mean home.title?"],
        },
    )


def test_diagnose_maps_to_triage() -> None:
    agent = ClaudeTriageAgent(backend=FakeBackend(_diagnose()))
    result = agent.triage(_ctx())
    assert result.category == "selector"
    assert result.summary == "id renamed"
    assert result.suggestions == ["did you mean home.title?"]


def test_secret_in_context_is_masked_before_send() -> None:
    # BE-0047: the failure text, the element tree, and the scenario YAML are redacted before they
    # reach the model — a literal secret in any of them must be [REDACTED] in the sent payload.
    backend = FakeBackend(_diagnose())
    redactor = Redactor(Redact(), values=["sk-secret-token"])
    ctx = _ctx(
        failure="auth failed with token sk-secret-token",
        # `action` comes from the manifest and can embed typed text — it must be redacted too.
        failed_step=FailedStep(0, "type into=auth.password text=sk-secret-token", "no match"),
        elements=[
            {
                "identifier": "tok",
                "label": "Authorization: sk-secret-token",
                "traits": ["staticText"],
                "value": "sk-secret-token",
                "frame": (0.0, 0.0, 1.0, 1.0),
                "nativeZ": None,
            }
        ],
        scenario_yaml="- name: s\n  steps:\n    - type: { into: { id: f }, text: sk-secret-token }\n",
    )
    ClaudeTriageAgent(backend=backend, redactor=redactor).triage(ctx)
    text = _text_of(backend)
    assert "sk-secret-token" not in text
    assert "[REDACTED]" in text


def test_unknown_category_is_clamped() -> None:
    agent = ClaudeTriageAgent(backend=FakeBackend(_diagnose(category="bogus")))
    assert agent.triage(_ctx()).category == "unknown"


def test_no_tool_call_falls_back_to_unknown() -> None:
    agent = ClaudeTriageAgent(backend=FakeBackend())  # response with no tool_use blocks
    result = agent.triage(_ctx())
    assert result.category == "unknown"
    assert result.suggestions == []


def test_request_uses_forced_tool_choice() -> None:
    backend = FakeBackend(_diagnose())
    ClaudeTriageAgent(backend=backend, model="claude-opus-4-8").triage(_ctx())
    request = backend.requests[0]
    assert request.model == "claude-opus-4-8"
    assert isinstance(request.tool_choice, AnyTool)
    assert [t.name for t in request.tools] == ["diagnose"]
    assert request.tools[0].input_schema["properties"]["category"]["enum"] == [
        "selector",
        "timing",
        "assertion",
        "unknown",
    ]


def test_render_carries_the_failure_context() -> None:
    text = _render(_ctx())
    assert "Scenario: s" in text
    assert "Failed step: [0] tap — no match: home.titel" in text
    assert "Target id of the failed step: home.titel" in text
    assert "id='home.title'" in text  # the real screen (unified repr quoting, BE-0246)
    assert "Scenario definition (YAML):" in text
    assert "Evidence captured: deviceLog" in text
    assert text.rstrip().endswith("Call the `diagnose` tool exactly once.")


def test_render_handles_empty_elements_and_expectations() -> None:
    text = _render(
        _ctx(
            elements=[],
            failed_step=None,
            target_id=None,
            failed_expectations=["value equals='2': id='counter'"],
        )
    )
    assert "(no element tree captured)" in text
    assert "Failed expectations:" in text
    assert "  - value equals='2': id='counter'" in text


def test_render_app_root_only_tree_is_not_a_failed_capture() -> None:
    # A captured tree that filters to nothing (only the app root, e.g. a blank/loading screen) is a
    # different root cause than a failed capture; the "no capture" signal must fire only on []
    # (BE-0246): keying it off the filtered result would conflate the two for the triage assistant.
    app_root: base.Element = {
        "identifier": "",
        "label": "",
        "traits": ["application"],
        "value": None,
        "frame": (0.0, 0.0, 100.0, 100.0),
        "nativeZ": None,
    }
    text = _render(_ctx(elements=[app_root]))
    assert "(no element tree captured)" not in text
    # ...and a present-but-all-filtered tree gets an explicit line, not a blank section.
    assert "(no addressable elements; only the app root or empty elements were captured)" in text


def test_screenshot_sent_as_image_part() -> None:
    backend = FakeBackend(_diagnose())
    png = b"\x89PNG\r\n\x1a\n fake-bytes"
    ClaudeTriageAgent(backend=backend).triage(_ctx(screenshot=png))
    content = backend.requests[0].messages[0].content
    image = next(c for c in content if isinstance(c, ImagePart))
    assert image.data == png
    text = next(c.text for c in content if isinstance(c, TextPart))
    assert "attached above" in text


def test_no_screenshot_is_text_only() -> None:
    backend = FakeBackend(_diagnose())
    ClaudeTriageAgent(backend=backend).triage(_ctx(screenshot=None))
    content = backend.requests[0].messages[0].content
    assert [type(c) for c in content] == [TextPart]
    assert isinstance(content[0], TextPart) and "attached above" not in content[0].text


def _diagnose_with_fix(fix: dict[str, Any]) -> FakeBlock:
    return FakeBlock(
        "diagnose",
        {
            "category": "selector",
            "summary": "renamed",
            "suggestions": ["did you mean nav.settings?"],
            "fix": fix,
        },
    )


def test_fix_is_parsed_into_triage() -> None:
    block = _diagnose_with_fix(
        {"kind": "renameId", "find": "nav.setting", "replace": "nav.settings"}
    )
    result = ClaudeTriageAgent(backend=FakeBackend(block)).triage(_ctx())
    assert result.fix is not None and result.fix.kind == "renameId"
    assert (result.fix.find, result.fix.replace) == ("nav.setting", "nav.settings")
    assert result.fix.summary == "rename id `nav.setting` -> `nav.settings`"


def test_fragment_fix_kinds_are_parsed() -> None:
    add = _diagnose_with_fix(
        {"kind": "addIndex", "find": "{ id: row.cell }", "replace": "{ id: row.cell, index: 0 }"}
    )
    res = ClaudeTriageAgent(backend=FakeBackend(add)).triage(_ctx())
    assert res.fix is not None and res.fix.kind == "addIndex"
    assert (
        res.fix.summary
        == "disambiguate selector `{ id: row.cell }` -> `{ id: row.cell, index: 0 }`"
    )

    bump = _diagnose_with_fix(
        {"kind": "raiseTimeout", "find": "timeout: 5", "replace": "timeout: 15"}
    )
    res2 = ClaudeTriageAgent(backend=FakeBackend(bump)).triage(_ctx())
    assert res2.fix is not None and res2.fix.kind == "raiseTimeout"


def test_no_fix_when_omitted() -> None:
    assert ClaudeTriageAgent(backend=FakeBackend(_diagnose())).triage(_ctx()).fix is None


@pytest.mark.parametrize(
    "bad",
    [
        pytest.param({"kind": "renameId", "find": "a", "replace": "a"}, id="no-op"),  # a no-op
        pytest.param(
            {"kind": "moveStep", "find": "a", "replace": "b"}, id="unsupported-kind"
        ),  # unsupported kind
        pytest.param(
            {"kind": "renameId", "find": "", "replace": "b"}, id="empty-find"
        ),  # empty find
        pytest.param({"kind": "addIndex", "replace": "b"}, id="missing-find"),  # missing find
        # a fragment kind whose text is not that kind's edit (BE-0023)
        pytest.param(
            {
                "kind": "raiseTimeout",
                "find": "expect:\n  - exists: {id: ok}",
                "replace": "expect: []",
            },
            id="raiseTimeout-not-a-timeout-edit",
        ),
        pytest.param(
            {"kind": "raiseTimeout", "find": "timeout: 5", "replace": "timeout: 1"},
            id="raiseTimeout-lowers",
        ),
        pytest.param(
            {"kind": "addIndex", "find": "{ id: row.cell }", "replace": "{ label: Row }"},
            id="addIndex-not-an-index-edit",
        ),
        pytest.param(
            {"kind": "renameId", "find": "a", "replace": "b }\n    - tap: { id: x"},
            id="renameId-injects-a-step",
        ),
    ],
)
def test_invalid_fix_is_rejected(bad: dict[str, Any]) -> None:
    result = ClaudeTriageAgent(backend=FakeBackend(_diagnose_with_fix(bad))).triage(_ctx())
    assert result.fix is None, bad


def test_tool_schema_exposes_optional_fix() -> None:
    backend = FakeBackend(_diagnose())
    ClaudeTriageAgent(backend=backend).triage(_ctx())
    schema = backend.requests[0].tools[0].input_schema
    assert schema["properties"]["fix"]["properties"]["kind"]["enum"] == [
        "renameId",
        "addIndex",
        "raiseTimeout",
    ]
    assert "fix" not in schema["required"]  # advisory-by-default; fix is opt-in for the model


# --- cross-run flaky triage (BE-0220 Half 2) ---


def _ev(ok: bool, **over: Any) -> RunEvidence:
    base_ev: dict[str, Any] = {
        "run_id": "r",
        "ok": ok,
        "failure": "" if ok else "step0 tap: no match",
        "failed_step": None if ok else FailedStep(0, "tap", "no match: home.titel"),
        "failed_expectations": [],
        "elements": [_el("home.title", "Home")],
        "screenshot": None,
    }
    base_ev.update(over)
    return RunEvidence(**base_ev)


def _cross_ctx(**over: Any) -> CrossRunTriageContext:
    base_ctx: dict[str, Any] = {
        "scenario": "s",
        "scenario_hash": "abc",
        "scenario_yaml": "- name: s\n  steps:\n    - tap: { id: home.titel }\n",
        "target_id": "home.titel",
        "passing": [_ev(True, run_id="p1")],
        "failing": [_ev(False, run_id="f1")],
    }
    base_ctx.update(over)
    return CrossRunTriageContext(**base_ctx)


def _diagnose_cr(
    category: str = "timing",
    summary: str = "races a spinner",
    suggestions: list[str] | None = None,
    fix: dict[str, Any] | None = None,
) -> FakeBlock:
    payload: dict[str, Any] = {
        "category": category,
        "summary": summary,
        "suggestions": suggestions if suggestions is not None else ["add an explicit wait"],
    }
    if fix is not None:
        payload["fix"] = fix
    return FakeBlock("diagnose", payload)


def test_cross_run_diagnose_maps_to_triage() -> None:
    agent = ClaudeCrossRunTriageAgent(backend=FakeBackend(_diagnose_cr()))
    result = agent.triage_flaky(_cross_ctx())
    assert result.category == "timing"
    assert result.summary == "races a spinner"
    assert result.suggestions == ["add an explicit wait"]


def test_cross_run_new_category_is_allowed() -> None:
    agent = ClaudeCrossRunTriageAgent(
        backend=FakeBackend(_diagnose_cr(category="network-variance"))
    )
    assert agent.triage_flaky(_cross_ctx()).category == "network-variance"


def test_cross_run_unknown_category_is_clamped() -> None:
    # "selector" is the single-run category name; cross-run uses "selector-ambiguity"
    agent = ClaudeCrossRunTriageAgent(backend=FakeBackend(_diagnose_cr(category="selector")))
    assert agent.triage_flaky(_cross_ctx()).category == "unknown"


def test_cross_run_tool_schema_and_forced_choice() -> None:
    backend = FakeBackend(_diagnose_cr())
    ClaudeCrossRunTriageAgent(backend=backend, model="claude-opus-4-8").triage_flaky(_cross_ctx())
    request = backend.requests[0]
    assert request.model == "claude-opus-4-8"
    assert isinstance(request.tool_choice, AnyTool)
    assert [t.name for t in request.tools] == ["diagnose"]
    assert request.tools[0].input_schema["properties"]["category"]["enum"] == [
        "selector-ambiguity",
        "timing",
        "network-variance",
        "state-leak",
        "unknown",
    ]


def test_cross_run_render_contrasts_passing_and_failing() -> None:
    text = _render_cross_run(_cross_ctx())
    assert "Scenario: s" in text
    assert "Failing run" in text and "Passing run" in text
    assert "no match: home.titel" in text  # the failure detail
    assert "Scenario definition (YAML):" in text
    assert text.rstrip().endswith("Call the `diagnose` tool exactly once.")


def test_cross_run_app_root_only_tree_is_distinct_from_failed_capture() -> None:
    # Same distinction as the single-run `_render`: for each contrasted run, a captured tree that
    # filters to nothing (only the app root) must not read as a failed capture, and it gets an
    # explicit "no addressable elements" line rather than leaving the evidence section blank.
    app_root: base.Element = {
        "identifier": "",
        "label": "",
        "traits": ["application"],
        "value": None,
        "frame": (0.0, 0.0, 100.0, 100.0),
        "nativeZ": None,
    }
    text = _render_cross_run(
        _cross_ctx(
            passing=[_ev(True, run_id="p1", elements=[app_root])],
            failing=[_ev(False, run_id="f1", elements=[app_root])],
        )
    )
    assert "(no element tree captured)" not in text
    assert text.count("(no addressable elements)") == 2


def test_cross_run_screenshot_note_matches_what_is_attached() -> None:
    # Only the first screenshot per group is attached (payload is bounded), so the "attached
    # above" note must appear once per group — never for a run whose image was not sent, which
    # would hand the model a false premise about the evidence.
    png = b"\x89PNG\r\n\x1a\nfake"
    ctx = _cross_ctx(
        failing=[
            _ev(False, run_id="f1", screenshot=png),
            _ev(False, run_id="f2", screenshot=png),
        ],
        passing=[_ev(True, run_id="p1", screenshot=png)],
    )
    text = _render_cross_run(ctx)
    assert text.count("A screenshot of this run's screen is attached above.") == 2
    images = [p for p in _cross_run_user_content(ctx) if isinstance(p, ImagePart)]
    assert len(images) == 2  # one representative per group, matching the two notes


def test_cross_run_fix_is_parsed() -> None:
    fix = {"kind": "raiseTimeout", "find": "timeout: 5", "replace": "timeout: 15"}
    res = ClaudeCrossRunTriageAgent(backend=FakeBackend(_diagnose_cr(fix=fix))).triage_flaky(
        _cross_ctx()
    )
    assert res.fix is not None and res.fix.kind == "raiseTimeout"
    assert (res.fix.find, res.fix.replace) == ("timeout: 5", "timeout: 15")


def test_cross_run_secret_is_masked_before_send() -> None:
    backend = FakeBackend(_diagnose_cr())
    redactor = Redactor(Redact(), values=["sk-secret-token"])
    ctx = _cross_ctx(
        failing=[
            _ev(
                False,
                failure="auth failed with token sk-secret-token",
                elements=[
                    {
                        "identifier": "tok",
                        "label": "Authorization: sk-secret-token",
                        "traits": ["staticText"],
                        "value": "sk-secret-token",
                        "frame": (0.0, 0.0, 1.0, 1.0),
                        "nativeZ": None,
                    }
                ],
            )
        ],
        scenario_yaml="- name: s\n  steps:\n    - type: { into: { id: f }, text: sk-secret-token }\n",
    )
    ClaudeCrossRunTriageAgent(backend=backend, redactor=redactor).triage_flaky(ctx)
    text = next(p.text for p in backend.requests[0].messages[0].content if isinstance(p, TextPart))
    assert "sk-secret-token" not in text
    assert "[REDACTED]" in text
