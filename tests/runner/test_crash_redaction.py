"""A backend crash's text is masked before it reaches the log or the scenario's `failure`."""

from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path

import pytest
from _runner import _eff

from bajutsu.common.config import Effective, HookCommand, HookPhases
from bajutsu.common.devices.errors import DeviceError, DeviceTimeout
from bajutsu.common.drivers import base
from bajutsu.common.runner import Lease, run_all
from bajutsu.common.runner.hook_commands import HookRunner, raw_root
from bajutsu.common.runner.hook_session import HookSession, phases_of
from bajutsu.common.runner.options import RunOptions
from bajutsu.common.runner.pipeline import _ScenarioRunner
from bajutsu.common.scenario import Scenario

_SECRET = "s3cret-token-value"


def test_a_secret_in_a_crash_message_is_masked(caplog: pytest.LogCaptureFixture) -> None:
    def lease(eff: Effective, scenario: Scenario) -> Lease:
        raise base.BackendCrashError(f"runner rejected the request: {_SECRET}")

    scenario = Scenario.model_validate({"name": "crash", "steps": [{"tap": {"id": "ok"}}]})
    with caplog.at_level(logging.WARNING):
        (result,) = run_all(
            _eff(),
            [scenario],
            lease,
            options=RunOptions(
                secret_values=[_SECRET],
                crash_retries=1,
            ),
        )
    assert result.failure is not None
    assert "runner rejected the request" in result.failure
    assert _SECRET not in result.failure
    assert "runner rejected the request" in caplog.text
    assert _SECRET not in caplog.text


def test_a_forced_erase_timeout_masks_both_faults(caplog: pytest.LogCaptureFixture) -> None:
    faults: list[Exception] = [
        base.BackendCrashError(f"crashed with {_SECRET}"),
        DeviceTimeout(f"erase timed out with {_SECRET}"),
    ]

    def lease(eff: Effective, scenario: Scenario, **_kwargs: object) -> Lease:
        raise faults.pop(0)

    scenario = Scenario.model_validate({"name": "crash", "steps": [{"tap": {"id": "ok"}}]})
    with caplog.at_level(logging.WARNING):
        (result,) = run_all(
            _eff(),
            [scenario],
            lease,
            options=RunOptions(
                secret_values=[_SECRET],
                crash_retries=1,
            ),
        )
    assert result.failure is not None
    assert "crashed with" in result.failure and "erase timed out" in result.failure
    assert _SECRET not in result.failure
    assert _SECRET not in caplog.text


def test_a_masked_hook_value_is_masked_in_the_crash_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    script = tmp_path / "seed.sh"
    script.write_text('#!/bin/sh\necho "pw=sekret99" > $BAJUTSU_OUTPUT\n', encoding="utf-8")
    script.chmod(0o755)
    phases = HookPhases(before_scenario=[HookCommand(name="seed", mask=True, cmd=str(script))])
    eff = replace(_eff(), hooks=phases, base_dir=tmp_path)
    session = HookSession(
        runner=HookRunner(raw_dir=raw_root(tmp_path / "runs", "r1"), base_dir=tmp_path),
        phases=phases_of({"demo": eff}),
        run_id="r1",
    )

    def lease(e: Effective, s: Scenario) -> Lease:
        raise base.BackendCrashError("rejected sekret99")

    scenario = Scenario.model_validate({"name": "demo", "steps": [{"tap": {"id": "ok"}}]})
    with caplog.at_level(logging.WARNING):
        (result,) = run_all(
            eff,
            [scenario],
            lease,
            options=RunOptions(
                hooks=session,
                crash_retries=1,
            ),
        )
    assert "rejected" in (result.failure or "")
    assert "sekret99" not in (result.failure or "") + caplog.text


def test_a_secret_in_a_teardown_fault_is_masked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    script = tmp_path / "a.sh"
    script.write_text("#!/bin/sh\ntrue\n", encoding="utf-8")
    script.chmod(0o755)
    phases = HookPhases(after_scenario=[HookCommand(cmd=str(script))])
    eff = replace(_eff(), hooks=phases, base_dir=tmp_path)
    session = HookSession(
        runner=HookRunner(raw_dir=raw_root(tmp_path / "runs", "r1"), base_dir=tmp_path),
        phases=phases_of({"demo": eff}),
        run_id="r1",
    )

    def copy_log(*_: object) -> str:
        raise OSError(f"cannot write {_SECRET}")

    monkeypatch.setattr(session.runner, "copy_log", copy_log)

    def lease(e: Effective, s: Scenario) -> Lease:
        raise base.BackendCrashError("the backend is gone")

    scenario = Scenario.model_validate({"name": "demo", "steps": [{"tap": {"id": "ok"}}]})
    with caplog.at_level(logging.WARNING):
        (result,) = run_all(
            eff,
            [scenario],
            lease,
            options=RunOptions(
                hooks=session,
                secret_values=[_SECRET],
                crash_retries=1,
            ),
        )
    assert "afterScenario raised: cannot write" in (result.failure or "")
    assert _SECRET not in (result.failure or "") + caplog.text


def test_a_secret_in_a_teardown_warning_is_masked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    script = tmp_path / "a.sh"
    script.write_text("#!/bin/sh\ntrue\n", encoding="utf-8")
    script.chmod(0o755)
    phases = HookPhases(after_scenario=[HookCommand(cmd=str(script))])
    eff = replace(_eff(), hooks=phases, base_dir=tmp_path)
    session = HookSession(
        runner=HookRunner(raw_dir=raw_root(tmp_path / "runs", "r1"), base_dir=tmp_path),
        phases=phases_of({"demo": eff}),
        run_id="r1",
    )

    def copy_log(*_: object) -> str:
        raise OSError(f"cannot write {_SECRET}")

    monkeypatch.setattr(session.runner, "copy_log", copy_log)

    def lease(e: Effective, s: Scenario) -> Lease:
        raise DeviceError("the device is gone")

    scenario = Scenario.model_validate({"name": "demo", "steps": [{"tap": {"id": "ok"}}]})
    with caplog.at_level(logging.WARNING), pytest.raises(DeviceError):
        run_all(
            eff,
            [scenario],
            lease,
            options=RunOptions(
                hooks=session,
                secret_values=[_SECRET],
            ),
        )
    assert "afterScenario also raised: cannot write" in caplog.text
    assert _SECRET not in caplog.text


def test_a_masked_hook_value_is_masked_in_a_teardown_fault_before_any_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed = tmp_path / "seed.sh"
    seed.write_text('#!/bin/sh\necho "pw=sekret99" > $BAJUTSU_OUTPUT\n', encoding="utf-8")
    fail = tmp_path / "fail.sh"
    fail.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    for script in (seed, fail):
        script.chmod(0o755)
    phases = HookPhases(
        before_scenario=[
            HookCommand(name="seed", mask=True, cmd=str(seed)),
            HookCommand(cmd=str(fail)),
        ]
    )
    eff = replace(_eff(), hooks=phases, base_dir=tmp_path)
    session = HookSession(
        runner=HookRunner(raw_dir=raw_root(tmp_path / "runs", "r1"), base_dir=tmp_path),
        phases=phases_of({"demo": eff}),
        run_id="r1",
    )

    def teardown(*_: object) -> None:
        raise OSError("cannot delete the user with sekret99")

    monkeypatch.setattr(_ScenarioRunner, "_after_scenario", teardown)

    def lease(e: Effective, s: Scenario) -> Lease:
        raise AssertionError("a failed beforeScenario leases nothing")

    scenario = Scenario.model_validate({"name": "demo", "steps": [{"tap": {"id": "ok"}}]})
    (result,) = run_all(
        eff,
        [scenario],
        lease,
        options=RunOptions(
            hooks=session,
        ),
    )
    assert "cannot delete the user" in (result.failure or "")
    assert "sekret99" not in (result.failure or "")
