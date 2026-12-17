"""The places that restate the runner's scroll speed bands agree with it (BE-0587).

The bands live in Swift. The on-device suite states the edge again to place its steps, and drift
would leave it measuring lengths away from the edge, and pass. The `/scroll` description spells the
bands out for a reader of the contract. `docs/reference/config-scroll-velocity.md` words them
differently, so a band change updates that page by hand.
"""

from __future__ import annotations

import re
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_SWIFT = "BajutsuKit/Sources/BajutsuRunner/ScrollVelocity.swift"


def _one(path: str, pattern: str) -> float:
    found = re.findall(pattern, (_ROOT / path).read_text())
    assert len(found) == 1, f"{path}: expected one match for {pattern!r}, found {found}"
    return float(found[0])


def test_the_conformance_suite_measures_beside_the_runners_own_band_edge() -> None:
    runner = _one(_SWIFT, r"let longDragLength: Double = ([\d.]+)")
    suite = _one("tests/test_driver_conformance_ondevice.py", r"scroll_band_edge = ([\d.]+)")
    assert runner == suite


def test_the_scroll_description_states_the_bands_the_runner_implements() -> None:
    # The digest pin in `test_runner_protocol.py` catches an edit to the description, not a band
    # change that should have caused one.
    edge = _one(_SWIFT, r"let longDragLength: Double = ([\d.]+)")
    short = _one(_SWIFT, r"let shortDragSpeed: Double = ([\d.]+)")
    fast = _one(_SWIFT, r"let longDragSpeed: Double = ([\d.]+)")
    stated = (
        f"{short:g} points per second under {edge:g} points, and {fast:g} from {edge:g} points up"
    )
    openapi = (_ROOT / "BajutsuKit/Sources/BajutsuRunner/openapi.yaml").read_text(encoding="utf-8")
    assert stated in " ".join(openapi.split())
