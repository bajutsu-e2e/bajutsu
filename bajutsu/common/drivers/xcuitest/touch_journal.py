"""Keeps what the touch monitor's stream delivered, so a missed drop can be explained (BE-0462)."""

from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path
from typing import IO

from .touch_log import TouchVerdict


class TouchJournal:
    """A file of the lines that decide a verdict, each stamped with its arrival on the host.

    A CI run once recorded a dropped drag that the live monitor did not report, and nothing said
    what the monitor's own stream had delivered. Every write is best-effort: this is evidence, and
    losing it must never change a verdict or fail a run.
    """

    def __init__(self, path: Path | None) -> None:
        """Open *path* truncated; None, or a path that cannot be opened, keeps nothing."""
        self._lock = threading.Lock()
        self._lines = 0
        self._file: IO[str] | None = None
        if path is not None:
            try:
                # Truncated like the runner log beside it: a later spawn that draws the same port
                # would otherwise leave two spawns in one journal.
                self._file = path.open("w", encoding="utf-8", buffering=1)
            except OSError:
                self._file = None

    @property
    def stderr(self) -> IO[str] | int:
        """Where the stream process's stderr goes."""
        return subprocess.DEVNULL if self._file is None else self._file

    def received(self, line: str) -> None:
        """Keep *line* when it is a marker, a drop, or not a log event at all."""
        with self._lock:
            self._lines += 1
        if "bajutsu.synthesis" in line or "skipping event" in line or not line.startswith("{"):
            self._write(line.rstrip())

    def judged(self, synthesis_id: str, verdict: TouchVerdict) -> None:
        """Keep a verdict, with how many lines the stream had delivered by then."""
        self._write(f"verdict {synthesis_id} {verdict} after {self._lines} lines")

    def close(self) -> None:
        """Close the file; safe to call more than once."""
        with self._lock:
            if self._file is not None:
                self._file.close()
                self._file = None

    def _write(self, text: str) -> None:
        with self._lock:
            if self._file is None:
                return
            try:
                self._file.write(f"{time.time():.6f} {text}\n")
            except OSError:
                self._file = None
