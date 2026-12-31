"""A hook phase a cancel stopped leads its scenario's failure with the cancel spelling (BE-0370)."""

from __future__ import annotations

import pytest

from bajutsu.common.runner.hook_commands import HookFailure, HookPhaseResult, HookRecord
from bajutsu.common.runner.pipeline import _hook_failure


def _phase(*cancelled: bool) -> HookPhaseResult:
    return HookPhaseResult(
        failures=[HookFailure("beforeScenario", f"e{i}", "stopped") for i in range(len(cancelled))],
        records=[
            HookRecord("beforeScenario", f"e{i}", "app", None, failure="stopped", cancelled=flag)
            for i, flag in enumerate(cancelled)
        ],
    )


@pytest.mark.parametrize(
    ("flags", "led"), [((True,), True), ((True, False), False), ((False,), False)]
)
def test_only_a_phase_the_cancel_alone_stopped_reads_as_cancelled(
    flags: tuple[bool, ...], led: bool
) -> None:
    assert _hook_failure(_phase(*flags)).startswith("cancelled: ") is led
