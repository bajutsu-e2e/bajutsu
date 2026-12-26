"""Captures an iOS Simulator starts before the app launches (BE-0586).

The pool asks an environment for them, the environment spawns them on its warm path ahead of the
launch, and the evidence sink adopts them at scenario start.
"""

from __future__ import annotations

import contextlib
import logging
import subprocess
from dataclasses import dataclass
from pathlib import Path

from bajutsu.common.backend_cli import simctl
from bajutsu.common.evidence import intervals

_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Prestart:
    """What to start before the next launch, and where it records until the sink adopts it."""

    staging_dir: Path
    kinds: tuple[str, ...]  # of "video" and "deviceLog"
    log_predicate: str | None = None
    log_level: str = "info"


def start_captures(udid: str, request: Prestart, env_run: simctl.RunFn) -> list[intervals.Interval]:
    """Spawn *request*'s captures, and wait for the log stream to attach before returning.

    The launch that follows would otherwise outrun the stream and lose its first lines. The video
    confirms later, at adoption. A capture that cannot spawn is left to start on demand, since
    evidence never blocks a scenario.
    """
    started: list[intervals.Interval] = []
    try:
        for kind in request.kinds:
            suffix = "mp4" if kind == "video" else "log"
            path = request.staging_dir / f"prestart-{udid}.{suffix}"
            try:
                # `recordVideo` refuses a file an earlier lease on this device left behind.
                path.unlink(missing_ok=True)
                if kind == "video":
                    started.append(
                        intervals.start_video(
                            udid,
                            path,
                            confirm_started=True,
                            defer_confirmation=True,
                            env_run=env_run,
                        )
                    )
                else:
                    started.append(
                        intervals.start_device_log(
                            udid,
                            path,
                            request.log_predicate,
                            level=request.log_level,
                            defer_confirmation=True,
                        )
                    )
            except (OSError, subprocess.SubprocessError, simctl.DeviceError) as exc:
                _logger.warning("could not prestart the %s capture on %s: %s", kind, udid, exc)
        for interval in started:
            if interval.kind == "deviceLog":
                interval.confirm_start()
    except BaseException:
        abandon_captures(started)
        raise
    return started


def abandon_captures(captures: list[intervals.Interval]) -> None:
    """Stop every capture nothing adopted and delete its staging file.

    A Simulator records one video at a time, so a recorder left running blocks the next scenario.
    """
    for interval in captures:
        if interval.claimed:
            continue
        interval.claimed = True
        try:
            interval.stop()
        except Exception:  # noqa: BLE001  # a cleanup fault must not mask the error that abandoned it
            _logger.warning("could not stop a prestarted %s capture", interval.kind, exc_info=True)
        with contextlib.suppress(OSError):
            interval.path.unlink(missing_ok=True)
