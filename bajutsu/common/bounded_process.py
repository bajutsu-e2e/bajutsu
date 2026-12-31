"""Run a host build command under a deadline that also kills what it spawned (BE-fix #3031).

`subprocess.run(timeout=...)` kills only the direct child, so a hung `xcodebuild` under `make` would
outlive the diagnostic. Running the command in its own session lets the whole process group be
killed together. That session also takes the command out of reach of a signal sent to the caller's
own group, so on the main thread the helper passes such a stop on itself, unless the caller handles
the signal. A caller that handles it cooperatively (`graceful_sigterm`) only sets a flag, so the
helper also watches that flag, from any thread, and stops the group once a cancel is requested.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Generator, Mapping
from pathlib import Path

from bajutsu.common.cancellation import CancelSource, RunCancelled, active_cancel_source
from bajutsu.common.native_windows import is_native_windows, kill_process_tree

# How often a running command looks for a cancel request.
_CANCEL_POLL_SECONDS = 0.2


def _kill_tree(proc: subprocess.Popen[str]) -> None:
    if is_native_windows():
        kill_process_tree(proc.pid)
        return
    with contextlib.suppress(ProcessLookupError):
        os.killpg(proc.pid, signal.SIGKILL)


@contextlib.contextmanager
def _stopping_with_caller() -> Generator[Callable[[subprocess.Popen[str]], None]]:
    """Kill the child's group when a `SIGTERM` or `SIGHUP` is about to end this process.

    The caller enters this before spawning the child and hands the child over through the yielded
    callback, so a stop that lands in between is held until there is a group to kill. Only a
    default disposition is replaced: a caller that handles the signal stays in charge. Only the
    main thread may install a handler, and Windows has no process group to strand.
    """
    if is_native_windows() or threading.current_thread() is not threading.main_thread():
        yield lambda _proc: None
        return

    children: list[subprocess.Popen[str]] = []
    pending: list[int] = []

    def _stop(signum: int, _frame: object) -> None:
        if not children:
            pending.append(signum)
            return
        _kill_tree(children[0])
        signal.signal(signum, signal.SIG_DFL)
        signal.raise_signal(signum)

    def _spawned(proc: subprocess.Popen[str]) -> None:
        children.append(proc)
        if pending:
            _stop(pending[0], None)

    replaced = [
        signum
        for signum in (signal.SIGTERM, signal.SIGHUP)
        if signal.getsignal(signum) == signal.SIG_DFL
    ]
    for signum in replaced:
        signal.signal(signum, _stop)
    try:
        yield _spawned
    finally:
        for signum in replaced:
            signal.signal(signum, signal.SIG_DFL)
        # The spawn failed with a stop still held: let it end this process now.
        if pending and not children:
            signal.raise_signal(pending[0])


def _communicate(
    proc: subprocess.Popen[str], timeout: float, cancelled: CancelSource
) -> tuple[str, str]:
    """`proc.communicate` to the deadline, in slices short enough to notice a cancel."""
    deadline = time.monotonic() + timeout
    while True:
        if cancelled():
            raise RunCancelled
        remaining = max(deadline - time.monotonic(), 0)
        try:
            # Retrying after `TimeoutExpired` loses no output.
            return proc.communicate(timeout=min(remaining, _CANCEL_POLL_SECONDS))
        except subprocess.TimeoutExpired:
            if time.monotonic() >= deadline:
                raise subprocess.TimeoutExpired(proc.args, timeout) from None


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
        RunCancelled: The run was cancelled; the group is killed, or the command never started.
    """
    cancelled = active_cancel_source()
    if cancelled():
        raise RunCancelled
    pipe = subprocess.PIPE if capture else None
    with _stopping_with_caller() as spawned:
        proc = subprocess.Popen(
            argv, cwd=cwd, env=env, stdout=pipe, stderr=pipe, text=True, start_new_session=True
        )
        spawned(proc)
        try:
            out, err = _communicate(proc, timeout, cancelled)
        except BaseException:
            # Timeout, cancel, and Ctrl-C alike: never leave the build group running behind a raised error.
            _kill_tree(proc)
            proc.communicate()
            raise
    if proc.returncode:
        raise subprocess.CalledProcessError(proc.returncode, argv, out, err)
    return out or ""
