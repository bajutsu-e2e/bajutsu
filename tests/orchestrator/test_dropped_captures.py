"""A recording a sink discards is disclosed on the result, for every target."""

from __future__ import annotations

from pathlib import Path

import pytest
from _fakes.elements import el
from _orch import FakeClock

from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.evidence import NullSink, intervals
from bajutsu.common.orchestrator import TargetRuntime, run_scenario
from bajutsu.common.scenario import Scenario


class _DroppingSink(NullSink):
    """Starts a webcam recording and reports it dropped at finalize."""

    def __init__(self, drops: list[tuple[str, str]]) -> None:
        self.drops = drops

    def start_scenario_intervals(
        self, scenario_id: str, kinds: list[str]
    ) -> list[intervals.Interval]:
        return [intervals.Interval(kind="webcam", path=Path("webcam.mp4"))]

    def take_dropped_captures(self) -> list[tuple[str, str]]:
        return self.drops


@pytest.mark.parametrize(
    ("drops", "expected"),
    [
        ([("webcam", "gone")], [("webcam", "gone"), ("deviceLog", "other")]),
        (
            [],
            [("webcam", "the webcam recording could not be finalized"), ("deviceLog", "other")],
        ),
    ],
)
def test_the_result_names_every_target_s_dropped_recording_once(
    drops: list[tuple[str, str]], expected: list[tuple[str, str]]
) -> None:
    app, web = FakeDriver([el("go", "Go", ["button"])]), FakeDriver([])
    sink, web_sink = _DroppingSink(drops), _DroppingSink([("deviceLog", "other")])
    scenario = Scenario.model_validate(
        {"name": "x", "targets": ["app", "web"], "steps": [{"target": "app", "tap": {"id": "go"}}]}
    )
    result = run_scenario(
        app,
        scenario,
        clock=FakeClock(),
        sink=sink,
        target_runtimes={
            "app": TargetRuntime(driver=app, sink=sink),
            "web": TargetRuntime(driver=web, sink=web_sink),
        },
        primary_target="app",
    )
    assert [(c.kind, c.reason) for c in result.skipped_captures] == expected
