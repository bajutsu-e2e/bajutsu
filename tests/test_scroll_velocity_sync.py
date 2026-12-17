"""The runner's scroll speed-band edge and the edge the conformance suite measures agree (BE-0587).

The edge lives in Swift, and the on-device suite states it again to place its steps. Drift would
leave the suite measuring lengths away from the edge, and pass.
"""

from __future__ import annotations

import re
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent


def _one(path: str, pattern: str) -> float:
    found = re.findall(pattern, (_ROOT / path).read_text())
    assert len(found) == 1, f"{path}: expected one match for {pattern!r}, found {found}"
    return float(found[0])


def test_the_conformance_suite_measures_beside_the_runners_own_band_edge() -> None:
    runner = _one(
        "BajutsuKit/Sources/BajutsuRunner/ScrollVelocity.swift",
        r"let longDragLength: Double = ([\d.]+)",
    )
    suite = _one("tests/test_driver_conformance_ondevice.py", r"scroll_band_edge = ([\d.]+)")
    assert runner == suite
