"""One run as a point on the trend line — pass-rate-over-time and volume both read this."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RunPoint:
    """One run as a point on the trend line — pass-rate-over-time and volume both read this."""

    run_id: str
    day: str  # YYYY-MM-DD parsed from run_id, "" when the id carries no timestamp
    ok: bool  # the run's top-level verdict
    passed: int  # scenarios that passed in this run
    total: int  # scenarios this run judged; an aborted run's unfinished ones are left out
    duration_s: float  # summed from the judged scenarios' durations
    backend: str  # the actuator that drove the run ("xcuitest" / "fake" / …)
