"""The scratch directories hook commands write generated credentials into (BE-0529).

A command that signs in out of band needs somewhere to leave a storage-state file that is neither
the suite checkout nor the run directory, so a live token never reaches Git or the evidence. One
temporary parent holds a run directory and one directory per scenario, which lets the sandbox mount
the lot with a single bind (BE-0491).
"""

from __future__ import annotations

import contextlib
import logging
import shutil
import tempfile
from collections.abc import Generator
from dataclasses import dataclass
from pathlib import Path

from bajutsu.common.runner.sandbox import grant_container_access

_logger = logging.getLogger(__name__)

SCRATCH_ENV = "BAJUTSU_SCRATCH_DIR"
SCRATCH_PREFIX = "bajutsu-scratch-"


@dataclass(frozen=True)
class ScratchView:
    """The scratch directories one scenario's `storageState` path may sit in."""

    roots: tuple[Path, ...]
    # The parent a hook container sees at `SCRATCH_MOUNT`; None when no command ran in one.
    mounted: Path | None = None


@dataclass(frozen=True)
class ScratchArea:
    """One run's scratch parent and the run-level directory inside it."""

    root: Path
    run_dir: Path

    @classmethod
    def create(cls) -> ScratchArea:
        """A fresh owner-only parent under the system temporary directory, with its run directory."""
        # Resolved, since a containment check compares real paths and the temporary directory is
        # itself a symbolic link on macOS.
        root = Path(tempfile.mkdtemp(prefix=SCRATCH_PREFIX)).resolve()
        run_dir = root / "run"
        run_dir.mkdir(mode=0o700)
        return cls(root, run_dir)

    @contextlib.contextmanager
    def scenario(self, *, sandboxed: bool) -> Generator[Path]:
        """One scenario's own directory, removed on every path out of the block."""
        path = Path(tempfile.mkdtemp(prefix="scenario-", dir=self.root))
        try:
            if sandboxed:
                grant_container_access(path)
            yield path
        finally:
            remove_scratch(path)


def remove_scratch(path: Path) -> None:
    """Delete a scratch directory, saying so when it could not: it may hold a live token."""
    try:
        shutil.rmtree(path)
    except FileNotFoundError:
        return
    except OSError as e:
        _logger.warning(
            "the scratch directory could not be removed: %s — remove %s by hand", e, path
        )
