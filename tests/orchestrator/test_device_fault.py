"""A device fault mid-scenario fails that scenario and keeps every result the run has earned."""

from __future__ import annotations

from typing import Any

from _orch import FakeClock, _scenario, _tap_ids

from bajutsu.common.backend_cli import simctl
from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.orchestrator import RunResult, run_scenario

_OK: base.Element = {
    "identifier": "ok",
    "label": "OK",
    "traits": ["button"],
    "value": None,
    "frame": (0.0, 0.0, 10.0, 10.0),
    "nativeZ": None,
}


class _FaultyDriver(FakeDriver):
    """A driver whose screen can no longer be read once `ok` has been tapped `after` times."""

    def __init__(self, after: int = 1) -> None:
        super().__init__([_OK])
        self.after = after

    def query(self) -> list[base.Element]:
        if len(_tap_ids(self)) >= self.after:
            raise simctl.DeviceError("the browser is gone")
        return super().query()


def _run(driver: FakeDriver, **fields: Any) -> RunResult:
    return run_scenario(driver, _scenario({"name": "s", **fields}), clock=FakeClock())


def test_a_fault_in_a_step_fails_that_step_and_keeps_the_earlier_ones() -> None:
    result = _run(
        _FaultyDriver(),
        steps=[
            {"assert": [{"exists": {"id": "ok"}}]},
            {"tap": {"id": "ok"}},
            {"assert": [{"exists": {"id": "ok"}}]},
        ],
    )
    assert not result.ok
    assert result.steps[0].ok
    assert not result.steps[-1].ok
    assert "device fault: the browser is gone" in result.steps[-1].reason
    assert "device fault: the browser is gone" in (result.failure or "")
    assert [s.index for s in result.steps] == list(range(len(result.steps)))


def test_a_fault_in_a_nested_step_is_recorded_once_per_level() -> None:
    class _Untappable(FakeDriver):
        """A driver whose screen still reads but whose taps no longer reach the device."""

        def tap(self, sel: base.Selector, *, timeout: float | None = None) -> None:
            raise simctl.DeviceError("the browser is gone")

    result = _run(
        _Untappable([_OK]),
        steps=[{"if": {"condition": {"exists": {"id": "ok"}}, "then": [{"tap": {"id": "ok"}}]}}],
    )
    assert [(s.action, s.ok) for s in result.steps] == [("tap", False), ("if_", False)]
    assert all("device fault: the browser is gone" in s.reason for s in result.steps)


def test_a_fault_in_a_block_condition_is_recorded_on_the_block_alone() -> None:
    result = _run(
        _FaultyDriver(after=0),
        steps=[{"if": {"condition": {"exists": {"id": "ok"}}, "then": [{"tap": {"id": "ok"}}]}}],
    )
    assert [(s.action, s.ok) for s in result.steps] == [("if_", False)]


def test_a_fault_in_expect_fails_the_scenario() -> None:
    class _ExpectFault(FakeDriver):
        def query(self) -> list[base.Element]:
            raise simctl.DeviceError("the browser is gone")

    result = _run(_ExpectFault([_OK]), steps=[], expect=[{"exists": {"id": "ok"}}])
    assert result.failure == "device fault: the browser is gone"


def test_cleanup_still_runs_after_a_fault() -> None:
    result = _run(
        _FaultyDriver(after=0),
        steps=[{"assert": [{"exists": {"id": "ok"}}]}],
        cleanup=[{"on": "failure", "steps": [{"sleep": {"seconds": 0.1, "reason": "test"}}]}],
    )
    assert not result.ok
    assert [s.action for s in result.after_outcomes] == ["sleep"]
