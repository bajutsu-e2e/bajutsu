"""Host build subprocesses are bounded, so a hung xcodebuild fails with a diagnostic."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

from bajutsu.common.backend_cli import simctl
from bajutsu.common.platform_lifecycle.environments import _bundled_runner
from bajutsu.common.platform_lifecycle.environments.xcuitest import _functions

HANG = f"{sys.executable} -c 'import time; time.sleep(30)'"


def test_runner_build_times_out(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(_functions, "_RUNNER_BUILD_TIMEOUT_SECONDS", 0.2)
    with pytest.raises(simctl.DeviceError, match=r"timed out after 0\.2s"):
        _functions._build_runner(HANG, "runner", tmp_path)


def test_bundle_rebuild_times_out(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(_bundled_runner, "_REBUILD_TIMEOUT_SECONDS", 0.2)
    monkeypatch.setattr(shutil, "which", lambda _n: "/bin/true")
    (tmp_path / "Makefile").write_text("runner-bundle:\n\tsleep 30\n")
    monkeypatch.setattr(_bundled_runner, "repo_root", lambda: tmp_path)
    with pytest.raises(simctl.DeviceError, match=r"timed out after 0\.2s"):
        _bundled_runner._rebuild_bundle()
