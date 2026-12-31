"""A backend crash's text is masked before it reaches the log or the scenario's `failure`."""

from __future__ import annotations

import logging

import pytest
from _runner import _eff

from bajutsu.common.config import Effective
from bajutsu.common.drivers import base
from bajutsu.common.runner import Lease, run_all
from bajutsu.common.scenario import Scenario

_SECRET = "s3cret-token-value"


def test_a_secret_in_a_crash_message_is_masked(caplog: pytest.LogCaptureFixture) -> None:
    def lease(eff: Effective, scenario: Scenario) -> Lease:
        raise base.BackendCrashError(f"runner rejected the request: {_SECRET}")

    scenario = Scenario.model_validate({"name": "crash", "steps": [{"tap": {"id": "ok"}}]})
    with caplog.at_level(logging.WARNING):
        (result,) = run_all(_eff(), [scenario], lease, secret_values=[_SECRET], crash_retries=1)
    assert result.failure is not None
    assert "runner rejected the request" in result.failure
    assert _SECRET not in result.failure
    assert "runner rejected the request" in caplog.text
    assert _SECRET not in caplog.text
