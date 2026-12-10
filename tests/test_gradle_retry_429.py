"""scripts/gradle_retry_429.sh retries only on HTTP 429, within a bounded budget."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "gradle_retry_429.sh"


def _run(
    tmp_path: Path, outputs: list[tuple[str, int]], attempts: int | None = 3
) -> tuple[int, int]:
    """Run the script over a fake command that replays `outputs`; return (exit code, calls)."""
    counter = tmp_path / "calls"
    counter.write_text("0")
    plan = tmp_path / "plan"
    plan.write_text("\n".join(f"{rc}|{text}" for text, rc in outputs))
    fake = tmp_path / "fake.sh"
    fake.write_text(
        "#!/usr/bin/env bash\n"
        f"n=$(( $(cat {counter}) + 1 )); echo $n > {counter}\n"
        f'line=$(sed -n "${{n}}p" {plan}); echo "${{line#*|}}"; exit "${{line%%|*}}"\n'
    )
    fake.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k != "GRADLE_429_ATTEMPTS"}
    env["GRADLE_429_BACKOFF_SECONDS"] = "0"
    if attempts is not None:
        env["GRADLE_429_ATTEMPTS"] = str(attempts)
    proc = subprocess.run(
        [str(SCRIPT), str(fake)], env=env, capture_output=True, text=True, check=False
    )
    return proc.returncode, int(counter.read_text())


def test_retries_429_then_succeeds(tmp_path: Path) -> None:
    rc, calls = _run(tmp_path, [("Received status code 429 from server", 1), ("ok", 0)])
    assert (rc, calls) == (0, 2)


def test_gives_up_after_the_attempt_budget(tmp_path: Path) -> None:
    rc, calls = _run(tmp_path, [("Received status code 429 from server", 1)] * 5)
    assert (rc, calls) == (1, 3)


def test_other_failures_are_never_retried(tmp_path: Path) -> None:
    rc, calls = _run(tmp_path, [("compilation error", 7), ("ok", 0)])
    assert (rc, calls) == (7, 1)


def test_default_budget_outlasts_the_observed_throttle_window(tmp_path: Path) -> None:
    """With GRADLE_429_ATTEMPTS unset, the script's own default budget applies."""
    rc, calls = _run(tmp_path, [("Received status code 429 from server", 1)] * 8, attempts=None)
    assert (rc, calls) == (1, 5)
