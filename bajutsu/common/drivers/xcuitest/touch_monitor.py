"""Streams a Simulator's log and answers whether each synthesized touch arrived (BE-0462)."""

from __future__ import annotations

import contextlib
import os
import select
import subprocess
import threading
from pathlib import Path

from bajutsu.common.backend_cli import simctl

from .touch_journal import TouchJournal
from .touch_log import TouchLog, TouchVerdict
from .touch_monitor_error import TouchMonitorError

PREDICATE = (
    'subsystem == "bajutsu.runner" OR (process == "backboardd" AND category == "TouchEvents")'
)

# What `log stream` prints once it is attached.
_PREAMBLE = b"Filtering the log data"

# Bounds on condition waits, never pauses. Over the CI recordings the fence marker's arrival lag
# reached 22 s (BE-0462 Unit 1), so a healthy stream stays inside this on a starved host.
BOUND_SECONDS = 30.0

# How often the reader looks up from an idle stream to notice it was told to stop.
_READ_POLL_SECONDS = 0.5


def stream_command(udid: str) -> list[str]:
    """The `simctl` command that streams the lines the monitor reads, as ndjson."""
    return [
        *simctl.simctl_command(),
        "spawn",
        simctl.validated_udid(udid),
        "log",
        "stream",
        "--style",
        "ndjson",
        "--predicate",
        PREDICATE,
    ]


class TouchMonitor:
    """One `log stream` process on one Simulator, living as long as the runner it watches."""

    def __init__(
        self,
        command: list[str],
        *,
        bound: float = BOUND_SECONDS,
        attach_bound: float = BOUND_SECONDS,
        journal: Path | None = None,
    ) -> None:
        """Hold the command; nothing runs until `start`.

        Args:
            command: The `log stream` invocation, or a stand-in for it.
            bound: How long a verdict or the startup marker is waited for.
            attach_bound: How long `start` waits for the stream to attach, kept apart from `bound`
                because spawning the process can take longer than a short verdict bound allows.
            journal: Where to keep what the stream delivered and what was judged from it.
        """
        self._command = command
        self._bound = bound
        self._attach_bound = attach_bound
        self._log = TouchLog()
        self._journal = TouchJournal(journal)
        self._attached = threading.Event()
        self._stopping = threading.Event()
        self._process: subprocess.Popen[bytes] | None = None
        self._reader: threading.Thread | None = None

    def start(self) -> None:
        """Spawn the stream and wait until it is attached, so no early marker is missed.

        Raises:
            TouchMonitorError: The process could not be spawned, or never attached.
        """
        # Imported here: the CLI loads this module on every host, and Windows has no `pty`.
        import pty

        # A pty, because `log stream` block-buffers into a pipe and a verdict waits on each line.
        master, slave = pty.openpty()
        try:
            self._process = subprocess.Popen(
                self._command,
                stdin=subprocess.DEVNULL,
                stdout=slave,
                # `log` reports the messages it could not deliver here.
                stderr=self._journal.stderr,
            )
        except OSError as exc:
            self._journal.close()
            os.close(master)
            os.close(slave)
            raise TouchMonitorError(f"touch monitor: could not start `log stream`: {exc}") from exc
        self._reader = threading.Thread(
            target=self._read, args=(master, slave, self._process), daemon=True
        )
        self._reader.start()
        if not self._attached.wait(self._attach_bound) or self._log.closed:
            self.stop()
            raise TouchMonitorError(
                f"touch monitor: `log stream` did not attach within {self._attach_bound:.0f}s"
            )

    @property
    def alive(self) -> bool:
        """Whether the stream is still delivering."""
        return self._process is not None and self._process.poll() is None and not self._log.closed

    def await_serving(self) -> None:
        """Prove the stream sees the runner at all, by its startup marker.

        Raises:
            TouchMonitorError: The marker did not arrive within the bound.
        """
        if not self._log.wait_serving(self._bound):
            raise TouchMonitorError(
                "touch monitor: the runner's startup marker never reached the log stream "
                f"(waited {self._bound:.0f}s); the stream died or its predicate matches nothing"
            )

    def verdict(self, synthesis_id: str) -> TouchVerdict:
        """Whether the touch the runner marked *synthesis_id* reached the app.

        Raises:
            TouchMonitorError: The stream ended before it could judge the touch.
        """
        if not self._log.wait_settled(synthesis_id, self._bound) and self._log.closed:
            raise TouchMonitorError(
                f"touch monitor: the log stream ended before touch {synthesis_id} could be judged"
            )
        verdict = self._log.verdict(synthesis_id)
        self._journal.judged(synthesis_id, verdict)
        return verdict

    def stop(self) -> None:
        """End the stream; safe to call more than once."""
        self._stopping.set()
        if self._process is not None and self._process.poll() is None:
            self._process.terminate()
            try:
                self._process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait()
        if self._reader is not None:
            self._reader.join(timeout=5)
        self._journal.close()

    def _read(self, master: int, slave: int, process: subprocess.Popen[bytes]) -> None:
        buffer = b""
        try:
            while not self._stopping.is_set():
                exited = process.poll() is not None
                # macOS drops unread output once the last slave fd closes, so `slave` stays open
                # here and the end is the child's exit, after one last drain.
                ready, _, _ = select.select([master], [], [], 0 if exited else _READ_POLL_SECONDS)
                chunk = os.read(master, 65536) if ready else b""
                if not chunk:
                    if exited:
                        break
                    continue
                *lines, buffer = (buffer + chunk).split(b"\n")
                for line in lines:
                    if line.startswith(_PREAMBLE):
                        self._attached.set()
                    else:
                        text = line.decode("utf-8", "replace")
                        self._journal.received(text)
                        self._log.feed(text)
        finally:
            self._log.close()
            self._attached.set()  # releases `start`, which then sees the stream closed
            for fd in (master, slave):
                with contextlib.suppress(OSError):
                    os.close(fd)
