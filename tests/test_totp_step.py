"""Tests for the `totp` step: model parsing + producing a code into vars.* (BE-0046)."""

from __future__ import annotations

import pytest

from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.orchestrator.actions._registry import ActionContext
from bajutsu.common.orchestrator.actions.handlers.totp import _do_totp
from bajutsu.common.orchestrator.substitution import _interp_step
from bajutsu.common.scenario import Step
from bajutsu.common.totp import totp

_SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"


def test_totp_step_parses() -> None:
    step = Step.model_validate({"totp": {"secret": _SECRET, "into": {"var": "code"}}})
    assert step.totp is not None
    assert step.totp.into is not None
    assert step.totp.secret == _SECRET and step.totp.into.var == "code"


def test_totp_step_is_an_exclusive_action() -> None:
    # totp is an action, so it can't share a step with another action.
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Step.model_validate({"totp": {"secret": _SECRET, "into": {"var": "c"}}, "tap": {"id": "a"}})


def test_totp_step_writes_a_six_digit_code_into_vars() -> None:
    step = Step.model_validate({"totp": {"secret": _SECRET, "into": {"var": "code"}}})
    bindings: dict[str, str] = {}
    _do_totp(ActionContext(FakeDriver([]), step, bindings=bindings, relaunch=None, control=None))
    assert bindings["vars.code"].isdigit() and len(bindings["vars.code"]) == 6


def test_totp_code_matches_the_pure_function(monkeypatch: pytest.MonkeyPatch) -> None:
    # Pin the clock so the step's code equals the gate-tested pure function at that instant.
    monkeypatch.setattr(
        "bajutsu.common.orchestrator.actions.handlers.totp.time.time", lambda: 1111111109
    )
    step = Step.model_validate({"totp": {"secret": _SECRET, "into": {"var": "code"}}})
    bindings: dict[str, str] = {}
    _do_totp(ActionContext(FakeDriver([]), step, bindings=bindings, relaunch=None, control=None))
    assert bindings["vars.code"] == totp(_SECRET, now=1111111109)


def test_totp_secret_is_interpolated_before_the_handler() -> None:
    # `${secrets.*}` is substituted (generically, by _interp_step) before the handler runs, so the
    # raw seed never sits in the executed step's recorded form — only the resolved copy runs.
    step = Step.model_validate({"totp": {"secret": "${secrets.SEED}", "into": {"var": "code"}}})
    resolved = _interp_step(step, {"secrets.SEED": _SECRET})
    assert resolved.totp is not None and resolved.totp.secret == _SECRET


def test_totp_without_bindings_is_a_noop() -> None:
    # No var scope (e.g. a bare condition eval): nothing to write, and it must not crash.
    step = Step.model_validate({"totp": {"secret": _SECRET, "into": {"var": "code"}}})
    _do_totp(ActionContext(FakeDriver([]), step, relaunch=None, control=None, bindings=None))


def test_totp_step_invalid_secret_fails_the_step_cleanly() -> None:
    # An invalid base32 secret must fail the step (a SelectorError the run loop catches), not
    # bubble a decode error that aborts the whole run — and the message must not echo the secret.
    import pytest

    from bajutsu.common.drivers import base

    secret = "not!valid!base32"
    step = Step.model_validate({"totp": {"secret": secret, "into": {"var": "code"}}})
    bindings: dict[str, str] = {}
    with pytest.raises(base.SelectorError) as exc:
        _do_totp(
            ActionContext(FakeDriver([]), step, bindings=bindings, relaunch=None, control=None)
        )
    assert secret not in str(exc.value)
    assert "base32" in str(exc.value)


@pytest.mark.parametrize("value", [1, 10, 30])
def test_totp_min_remaining_accepts_the_window_range(value: int) -> None:
    step = Step.model_validate(
        {"totp": {"secret": _SECRET, "into": {"var": "code"}, "minRemaining": value}}
    )
    assert step.totp is not None and step.totp.min_remaining == value


def test_totp_min_remaining_defaults_to_no_wait() -> None:
    step = Step.model_validate({"totp": {"secret": _SECRET, "into": {"var": "code"}}})
    assert step.totp is not None and step.totp.min_remaining is None


@pytest.mark.parametrize("value", [0, -1, 31])
def test_totp_min_remaining_outside_the_window_is_refused(value: int) -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="between 1 and 30"):
        Step.model_validate(
            {"totp": {"secret": _SECRET, "into": {"var": "code"}, "minRemaining": value}}
        )


@pytest.mark.parametrize("value", [True, "10", 10.0])
def test_totp_min_remaining_is_strict(value: object) -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Step.model_validate(
            {"totp": {"secret": _SECRET, "into": {"var": "code"}, "minRemaining": value}}
        )
