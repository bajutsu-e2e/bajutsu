"""`resolve` narrows the three platform groups to unions, which must cover every registered model."""

from __future__ import annotations

from typing import get_args

from bajutsu.common.config.resolve import Driver, RunsOn, Subject
from bajutsu.common.config.schema.platform.registry import PLATFORM_SCHEMAS


def test_the_unions_hold_every_registered_platform_model() -> None:
    schemas = PLATFORM_SCHEMAS.values()
    assert set(get_args(Subject)) == {s.subject for s in schemas}
    assert set(get_args(RunsOn)) == {s.runs_on for s in schemas}
    assert set(get_args(Driver)) == {s.driver for s in schemas}
