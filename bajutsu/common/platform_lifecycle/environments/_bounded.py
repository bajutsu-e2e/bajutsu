"""Run a host build command under a deadline that also kills what it spawned (BE-fix #3031).

`subprocess.run(timeout=...)` kills only the direct child, so a hung `xcodebuild` under `make` would
outlive the diagnostic. Running the command in its own session lets the whole process group be
killed together.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
from pathlib import Path


def run_bounded(
    argv: list[str],
    *,
    timeout: float,
    cwd: Path | None = None,
    capture: bool = False,
) -> str:
    """Run *argv* to completion and return its stdout (empty unless *capture*).

    Raises:
        subprocess.TimeoutExpired: The deadline passed; the whole process group is already killed.
        subprocess.CalledProcessError: The command exited non-zero (stderr kept when *capture*).
        OSError: The command could not be started.
    """
    pipe = subprocess.PIPE if capture else None
    proc = subprocess.Popen(
        argv, cwd=cwd, stdout=pipe, stderr=pipe, text=True, start_new_session=True
    )
    try:
        out, err = proc.communicate(timeout=timeout)
    except BaseException:
        # Timeout and Ctrl-C alike: never leave the build group running behind a raised error.
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        raise
    if proc.returncode:
        raise subprocess.CalledProcessError(proc.returncode, argv, out, err)
    return out or ""
