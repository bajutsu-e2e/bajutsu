"""Keep the reports serve rendered, so opening a run again does not render it again."""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path

# The files a run rewrites when what its report says changes. Each write replaces the file, so its
# identity and times move even when two writes land within one clock tick.
_SOURCES = ("manifest.json", "scenario.yaml")
_MAX_REPORTS = 8

_Stamp = tuple[tuple[int, int, int], ...]


class ReportCache:
    """The last rendered reports, each valid until its run's `manifest.json` or plan changes."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._reports: OrderedDict[Path, tuple[_Stamp, bytes]] = OrderedDict()

    def get(self, run_dir: Path, render: Callable[[Path], str]) -> bytes:
        """*run_dir*'s report, from the cache or from *render*.

        Raises:
            OSError: A source file of the run is missing or unreadable.
        """
        # Read before rendering: a write that lands mid-render leaves an old stamp behind, so the
        # next view renders again.
        stamp = self._stamp(run_dir)
        with self._lock:
            held = self._reports.get(run_dir)
            if held is not None and held[0] == stamp:
                self._reports.move_to_end(run_dir)
                return held[1]
        body = render(run_dir).encode("utf-8")
        with self._lock:
            self._reports[run_dir] = (stamp, body)
            self._reports.move_to_end(run_dir)
            while len(self._reports) > _MAX_REPORTS:
                self._reports.popitem(last=False)
        return body

    @staticmethod
    def _stamp(run_dir: Path) -> _Stamp:
        stats = [(run_dir / name).stat() for name in _SOURCES]
        return tuple((s.st_mtime_ns, s.st_size, s.st_ino) for s in stats)
