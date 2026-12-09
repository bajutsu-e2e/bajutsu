"""The two Compose smoke shards split the Compose scenario set exactly (BE-0561 unit 7a).

android-e2e.yml runs `e2e-compose-a` and `e2e-compose-b` on two emulators instead of one
`e2e-compose`. A scenario in neither half would silently stop running on the gate, and one in both
would run twice, so the halves must partition `E2E_SCENARIOS`, the list a local `make e2e` runs.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
ANDROID = ROOT / "demos" / "showcase" / "android"

pytestmark = pytest.mark.skipif(shutil.which("make") is None, reason="needs make")


def _make_var(tmp_path: Path, name: str) -> list[str]:
    # `--eval` is missing from the make some hosts ship, so a wrapper makefile prints the variable.
    wrapper = tmp_path / f"print-{name}.mk"
    wrapper.write_text(f"include {ANDROID / 'Makefile'}\nprint-var:\n\t@echo $({name})\n")
    out = subprocess.run(
        ["make", "-s", "-f", str(wrapper), "print-var"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return out.split()


def test_the_compose_halves_partition_the_compose_set(tmp_path: Path) -> None:
    first = _make_var(tmp_path, "E2E_COMPOSE_A_SCENARIOS")
    second = _make_var(tmp_path, "E2E_COMPOSE_B_SCENARIOS")
    assert first and second
    assert not set(first) & set(second)
    assert first + second == _make_var(tmp_path, "E2E_SCENARIOS")


def test_the_first_half_holds_the_scenario_its_unrooted_rerun_repeats(tmp_path: Path) -> None:
    assert "gestures_multitouch" in _make_var(tmp_path, "E2E_COMPOSE_A_SCENARIOS")
    recipe = subprocess.run(
        ["make", "-n", "-C", str(ANDROID), "e2e-compose-a", "SERIAL=emulator-5554"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "gestures_multitouch (unrooted)" in recipe


@pytest.mark.parametrize("shard", ["compose-a", "compose-b", "views"])
def test_every_workflow_shard_has_its_make_target(shard: str) -> None:
    recipe = subprocess.run(
        ["make", "-n", "-C", str(ANDROID), f"e2e-{shard}", "SERIAL=emulator-5554"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "bajutsu run" in recipe
