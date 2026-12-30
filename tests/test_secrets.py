"""Tests for secret variables: config resolution, value-based redaction, and the
run-time interpolation that keeps the value out of the recorded scenario."""

from __future__ import annotations

from bajutsu.common.config import load_config, resolve
from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.evidence.redaction import PLACEHOLDER, Redactor
from bajutsu.common.orchestrator import run_scenario
from bajutsu.common.scenario import PointSelector, Redact, Scenario, Step, TypeText

# --- config ---


def test_secrets_union_defaults_and_app() -> None:
    cfg = load_config(
        "defaults:\n"
        "  evidence:\n"
        "    secrets: [globalKey]\n"
        "targets:\n"
        "  demo:\n"
        "    platform: ios\n"
        "    subject: {id: com.demo}\n"
        "    evidence:\n"
        "      secrets: [appToken]\n"
    )
    eff = resolve(cfg, "demo")
    assert eff.secrets == ["globalKey", "appToken"]


# --- value-based redaction ---


def test_redactor_masks_literal_value_in_text() -> None:
    r = Redactor(None, values=["hunter2"])
    assert r.active
    assert r.redact_text("login with hunter2 ok") == f"login with {PLACEHOLDER} ok"


def test_redactor_masks_value_in_element_tree() -> None:
    r = Redactor(Redact(), values=["s3cr3t"])
    els: list[base.Element] = [
        {
            "identifier": "f",
            "label": "token: s3cr3t",
            "value": "s3cr3t",
            "traits": [],
            "frame": (0.0, 0.0, 1.0, 1.0),
            "nativeZ": None,
        }
    ]
    out = r.redact_elements(els)
    label = out[0]["label"]
    assert label is not None and PLACEHOLDER in label
    assert out[0]["value"] == PLACEHOLDER


def test_longer_values_masked_first() -> None:
    # "abcd" and "ab" both secret: the longer must not leave a partial "cd".
    r = Redactor(None, values=["ab", "abcd"])
    assert r.redact_text("x abcd y") == f"x {PLACEHOLDER} y"


# --- run-time interpolation ---


def _secret_scenario() -> Scenario:
    return Scenario(
        name="login",
        steps=[Step(type=TypeText(text="${secrets.pw}"))],
    )


def test_interpolation_reaches_the_driver() -> None:
    drv = FakeDriver()
    run_scenario(drv, _secret_scenario(), bindings={"secrets.pw": "hunter2"})
    assert ("type", "hunter2") in drv.actions


def test_scenario_keeps_token_not_value() -> None:
    # The original scenario object (used for the manifest/report) is never mutated.
    scn = _secret_scenario()
    drv = FakeDriver()
    run_scenario(drv, scn, bindings={"secrets.pw": "hunter2"})
    assert scn.steps[0].type is not None and scn.steps[0].type.text == "${secrets.pw}"


def test_interp_step_returns_original_when_no_tokens_match() -> None:
    """When bindings exist but the step has no matching tokens,
    _interp_step returns the original step object (skipping model_validate)."""
    from bajutsu.common.orchestrator import _interp_step

    step = Step(tap=PointSelector(id="home.submit"))
    result = _interp_step(step, {"secrets.pw": "hunter2"})
    # Same object — no dump/validate cycle happened
    assert result is step


def test_interp_step_substitutes_when_tokens_match() -> None:
    """When the step contains a token present in bindings, it is substituted."""
    from bajutsu.common.orchestrator import _interp_step

    step = Step(type=TypeText(text="${secrets.pw}"))
    result = _interp_step(step, {"secrets.pw": "hunter2"})
    assert result is not step
    assert result.type is not None and result.type.text == "hunter2"


def test_an_unbound_secret_fails_the_step_without_typing_the_token() -> None:
    drv = FakeDriver()
    result = run_scenario(drv, _secret_scenario())
    assert not result.ok
    assert "no value is bound for ${secrets.pw}" in (result.failure or "")
    assert drv.actions == []
