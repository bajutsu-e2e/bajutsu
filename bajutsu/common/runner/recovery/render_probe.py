"""Read the CI render probe, to name a foreground failure on a wedged host a host fault.

`collect-ios-diagnostics` probes the Simulator's render service once per job and writes
`render-probe.txt`. A render service that does not answer makes every later "the app did not reach
the foreground" a fact about the host, yet that error is an `ElementNotFound`, so `is_host_fault`
rightly leaves it to read as a contract failure. This module is the one place that joins the two
signals. It only classifies a report; whether a test passes never depends on it.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

from bajutsu.common.drivers import base
from bajutsu.common.run_meta.files import DEFAULT_RUNS_DIR

# Where the diagnostics action writes the probe unless a job moves it with its `dest` input.
DEFAULT_PROBE_PATH = Path(DEFAULT_RUNS_DIR) / "diagnostics" / "render-probe.txt"

# The last screenshot reading wins, so a probe that recovered after a device reboot (the action
# appends a `recovery screenshot:` line) is healthy again. recordVideo is deliberately not read: it
# produces no bytes on every scenario of these runners, green runs included.
_SCREENSHOT = re.compile(r"^(?:recovery )?screenshot: (.*)$", re.MULTILINE)
# A job is capped at 60 minutes; a probe older than this belongs to an earlier run that left its
# report behind on a reused checkout, and must not colour this run's failures.
_MAX_PROBE_AGE = timedelta(hours=2)
_STAMP = re.compile(r"^probed at (\S+) against", re.MULTILINE)
_FOREGROUND_MARKERS = ("did not reach the foreground", "did not reach foreground")


def render_probe_failed(probe_text: str) -> bool:
    """Whether the probe's last screenshot reading says the render service was not answering."""
    readings = _SCREENSHOT.findall(probe_text)
    if not readings:
        return False
    last = readings[-1]
    if last.startswith("STILL RUNNING"):
        return True
    exit_code = re.match(r"exit (\d+)(?: in \d+s)?,\s*(\d+) bytes", last)
    if exit_code is None:
        return False
    return exit_code.group(1) != "0" or exit_code.group(2) == "0"


def is_foreground_failure(exc: BaseException) -> bool:
    """Whether `exc` is the app failing to reach the foreground, which a dead host also causes."""
    return isinstance(exc, base.ElementNotFound) and any(
        marker in str(exc) for marker in _FOREGROUND_MARKERS
    )


def probe_is_current(probe_text: str, now: datetime) -> bool:
    """Whether the probe's own timestamp says it was taken during this job, not an earlier run."""
    match = _STAMP.search(probe_text)
    if match is None:
        return False
    try:
        taken = datetime.fromisoformat(match.group(1))
    except ValueError:
        return False
    if taken.tzinfo is None:
        taken = taken.replace(tzinfo=UTC)
    return -timedelta(minutes=5) <= now - taken <= _MAX_PROBE_AGE


def is_host_fault_on_wedged_render(
    exc: BaseException, probe_path: Path | None = None, now: datetime | None = None
) -> bool:
    """Whether a foreground failure coincides with a failed render probe on this host.

    An absent, unreadable or stale probe means "no evidence", so the failure keeps its contract reading.
    """
    if not is_foreground_failure(exc):
        return False
    try:
        text = (probe_path or DEFAULT_PROBE_PATH).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return probe_is_current(text, now or datetime.now(UTC)) and render_probe_failed(text)
