"""Run a host build command under a deadline that also kills what it spawned (BE-fix #3031).

`subprocess.run(timeout=...)` kills only the direct child, so a hung `xcodebuild` under `make` would
outlive the diagnostic. Running the command in its own session lets the whole process group be
killed together. That session also takes the command out of reach of a signal sent to the caller's
own group, so on the main thread the helper passes such a stop on itself, unless the caller handles
the signal.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import threading
from collections.abc import Generator, Mapping
from pathlib import Path

from bajutsu.common.native_windows import is_native_windows, kill_process_tree


def _kill_tree(proc: subprocess.Popen[str]) -> None:
    if is_native_windows():
        kill_process_tree(proc.pid)
        return
    with contextlib.suppress(ProcessLookupError):
        os.killpg(proc.pid, signal.SIGKILL)


@contextlib.contextmanager
def _stopping_with_caller(proc: subprocess.Popen[str]) -> Generator[None]:
    """Kill *proc*'s group when a `SIGTERM` or `SIGHUP` is about to end this process.

    Only a default disposition is replaced: a caller that handles the signal stays in charge. Only
    the main thread may install a handler, and Windows has no process group to strand.
    """
    if is_native_windows() or threading.current_thread() is not threading.main_thread():
        yield
        return

    def _stop(signum: int, _frame: object) -> None:
        _kill_tree(proc)
        signal.signal(signum, signal.SIG_DFL)
        signal.raise_signal(signum)

    replaced = [
        signum
        for signum in (signal.SIGTERM, signal.SIGHUP)
        if signal.getsignal(signum) == signal.SIG_DFL
    ]
    for signum in replaced:
        signal.signal(signum, _stop)
    try:
        yield
    finally:
        for signum in replaced:
            signal.signal(signum, signal.SIG_DFL)


def run_bounded(
    argv: list[str],
    *,
    timeout: float,
    cwd: Path | None = None,
    capture: bool = False,
    env: Mapping[str, str] | None = None,
) -> str:
    """Run *argv* to completion and return its stdout (empty unless *capture*).

    Raises:
        subprocess.TimeoutExpired: The deadline passed; the whole process group is already killed.
        subprocess.CalledProcessError: The command exited non-zero (stderr kept when *capture*).
        OSError: The command could not be started.
    """
    pipe = subprocess.PIPE if capture else None
    proc = subprocess.Popen(
        argv, cwd=cwd, env=env, stdout=pipe, stderr=pipe, text=True, start_new_session=True
    )
    with _stopping_with_caller(proc):
        try:
            out, err = proc.communicate(timeout=timeout)
        except BaseException:
            # Timeout and Ctrl-C alike: never leave the build group running behind a raised error.
            _kill_tree(proc)
            proc.communicate()
            raise
    if proc.returncode:
        raise subprocess.CalledProcessError(proc.returncode, argv, out, err)
    return out or ""
