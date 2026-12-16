"""The reduce-simulator-services action turns its whole list off in one spawn (BE-0517)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ACTION = Path(__file__).resolve().parents[1] / ".github/actions/reduce-simulator-services"
LABELS = [
    line
    for line in (ACTION / "disabled-services.txt").read_text(encoding="utf-8").splitlines()
    if line.strip() and not line.startswith("#")
]

# Stands in for `xcrun`: logs each call, and answers the spawn with $REFUSED and $SPAWN_EXIT.
_FAKE_XCRUN = """#!/bin/bash
echo "$*" >> "$CALLS"
if [ "$1 $2" = "simctl spawn" ]; then
  printf '%s' "$REFUSED"
  exit "${SPAWN_EXIT:-0}"
fi
"""


def _script(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)


def _apply(
    tmp_path: Path, mode: str, refused: str = "", spawn_exit: int = 0
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    calls = tmp_path / "calls"
    _script(tmp_path / "bin/xcrun", _FAKE_XCRUN)
    env = {
        **os.environ,
        "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}",
        "CALLS": str(calls),
        "REFUSED": refused,
        "SPAWN_EXIT": str(spawn_exit),
    }
    done = subprocess.run(
        ["bash", str(ACTION / "apply.sh"), "UDID", mode],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return done, calls.read_text(encoding="utf-8").splitlines()


def test_reduced_mode_spawns_once_with_every_label(tmp_path: Path) -> None:
    done, calls = _apply(tmp_path, "reduced", refused=f"{LABELS[0]}\n")
    assert done.returncode == 0, done.stderr
    spawns = [call.split() for call in calls if call.startswith("simctl spawn")]
    assert len(spawns) == 1
    assert spawns[0][4:] == LABELS
    # The helper it spawns is the one it just built from disable-services.c.
    [build] = [call.split() for call in calls if "clang" in call]
    assert build[-1] == str(ACTION / "disable-services.c")
    assert spawns[0][3] == build[build.index("-o") + 1]
    assert f"not disabled: {LABELS[0]}" in done.stdout
    assert f"simulator-services disable_failed=1 of {len(LABELS)}" in done.stdout
    assert calls[-3:] == ["simctl shutdown UDID", "simctl boot UDID", "simctl bootstatus UDID -b"]


def test_stock_mode_only_reboots(tmp_path: Path) -> None:
    done, calls = _apply(tmp_path, "stock")
    assert done.returncode == 0, done.stderr
    assert calls == ["simctl shutdown UDID", "simctl boot UDID", "simctl bootstatus UDID -b"]


@pytest.mark.parametrize(
    ("refused", "spawn_exit"), [("\n".join(LABELS), 0), ("", 1)], ids=["all-refused", "spawn-fails"]
)
def test_a_simulator_left_stock_fails_the_step(
    tmp_path: Path, refused: str, spawn_exit: int
) -> None:
    done, calls = _apply(tmp_path, "reduced", refused, spawn_exit)
    assert done.returncode != 0
    assert "simctl shutdown UDID" not in calls
    assert "::error::" in done.stderr


def test_a_failed_spawn_still_reports_the_labels_it_refused(tmp_path: Path) -> None:
    done, _ = _apply(tmp_path, "reduced", refused=f"{LABELS[0]}\n", spawn_exit=1)
    assert done.returncode == 1
    assert done.stdout == f"not disabled: {LABELS[0]}\n"


@pytest.fixture
def helper(tmp_path: Path) -> Path:
    """The helper built for the host, where a fake root stands in for the Simulator runtime."""
    compiler = shutil.which("cc")
    if compiler is None:
        pytest.skip("no C compiler")
    binary = tmp_path / "disable-services"
    subprocess.run(
        [compiler, "-Wall", "-Wextra", "-Werror", "-o", binary, ACTION / "disable-services.c"],
        check=True,
    )
    return binary


def test_helper_runs_the_runtimes_launchctl_for_each_label(helper: Path, tmp_path: Path) -> None:
    root = tmp_path / "root"
    _script(
        root / "bin/launchctl",
        f'#!/bin/bash\necho "$*" >> "{tmp_path}/ran"\n[ "$2" != system/label.3 ]\n',
    )
    labels = [f"label.{n}" for n in range(20)]
    done = subprocess.run(
        [helper, *labels],
        env={**os.environ, "SIMULATOR_ROOT": str(root)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout == "label.3\n"
    ran = (tmp_path / "ran").read_text(encoding="utf-8").splitlines()
    assert sorted(ran) == sorted(f"disable system/{label}" for label in labels)


def test_helper_refuses_to_run_outside_a_simulator(helper: Path) -> None:
    # Without the runtime's root the only launchctl in reach is the host's own.
    env = {k: v for k, v in os.environ.items() if k != "SIMULATOR_ROOT"}
    done = subprocess.run([helper, "label"], env=env, capture_output=True, text=True, check=False)
    assert done.returncode == 1
    assert "SIMULATOR_ROOT is not set" in done.stderr
