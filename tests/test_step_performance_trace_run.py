"""The BE-0407 step-latency tracer records a run's steps (it once saw none: `bajutsu run` forks)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_TRACER = (
    _ROOT
    / "roadmaps/BE-0407-step-latency-driver-internal-tuning/misc/step-performance/trace_run.py"
)


def test_trace_run_records_steps_of_a_run(tmp_path: Path) -> None:
    out = tmp_path / "trace.json"
    # A child process: the tracer patches `subprocess` and driver classes for the whole interpreter.
    proc = subprocess.run(
        [
            sys.executable,
            str(_TRACER),
            "--out",
            str(out),
            "--",
            "run",
            "--target",
            "web",
            "--backend",
            "fake",
            "--config",
            str(_ROOT / "demos/web/demo.config.yaml"),
            "--scenario",
            str(_ROOT / "demos/web/scenarios/counter.yaml"),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    # The fake screen is empty, so the scenario's own verdict (exit 1) is not what is under test.
    assert proc.returncode in (0, 1), proc.stderr
    trace = json.loads(out.read_text())
    assert trace["steps"]
    assert any(r["category"] == "driver" for r in trace["records"])
