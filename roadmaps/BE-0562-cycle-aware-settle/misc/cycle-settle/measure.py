"""Count the states each showcase cycle screen produces, for BE-0562 unit 2.

For every screen the script reads luminance grids and element trees for a full step timeout, as fast
as the driver allows and again with a pause between reads. States are counted with the product's own
matching rules. It then runs both waits with the repeating-screen rule off and on.

Build the showcase app and the runner (or resident server) first, lease a device through Simlock, and
run from the repository root (see README.md):

    uv run python roadmaps/BE-0562-cycle-aware-settle/misc/cycle-settle/measure.py \\
        --platform ios --udid <udid> --out roadmaps/BE-0562-cycle-aware-settle/misc/cycle-settle/results
"""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path
from statistics import median
from typing import Any

from bajutsu.common.config import load_config_file, resolve, resolve_preconditions
from bajutsu.common.drivers import base
from bajutsu.common.orchestrator.waits import WaitTrace, _wait, wait_render_settled
from bajutsu.common.platform_lifecycle import environment_for
from bajutsu.common.scenario import CycleSettle, RenderSettle, Wait

CONFIG = Path("demos/showcase/showcase.config.yaml")
TARGETS = {"ios": ("showcase-swiftui", "xcuitest"), "android": ("showcase-compose", "adb")}
SCREENS = ("blink", "pulse", "progress", "fade")
# A full step timeout, and the pauses that slow the capture rate. A measurement script may pause for
# a fixed time; the product's waits never do.
SPAN_S = 30.0
PAUSES_S = (0.0, 0.5)
# Between the starts of two tree reads in the paced `settled` runs: just over the blink's half second,
# the reading speed at which consecutive trees keep differing.
PACE_S = 0.6


class RealClock:
    def now(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


def states(samples: list[tuple[float, Any]], match: Callable[[Any, Any], bool]) -> dict[str, Any]:
    """Distinct states and when each first appeared, over one timed series."""
    representatives: list[Any] = []
    first_seen: list[float] = []
    gaps: list[float] = []
    for at, state in samples:
        if not any(match(r, state) for r in representatives):
            if first_seen:
                gaps.append(at - first_seen[-1])
            representatives.append(state)
            first_seen.append(at)
    steps = [b[0] - a[0] for a, b in pairwise(samples)]
    return {
        "reads": len(samples),
        "medianReadSeconds": round(median(steps), 3) if steps else None,
        "states": len(representatives),
        "lastNewStateSeconds": round(first_seen[-1], 2) if first_seen else None,
        "longestGapBetweenNewStatesSeconds": round(max(gaps), 2) if gaps else None,
    }


class App:
    def __init__(self, platform: str, udid: str, screen: str) -> None:
        target, actuator = TARGETS[platform]
        self.eff = resolve(load_config_file(CONFIG), target).rebased(
            CONFIG.parent.resolve(), confine=False
        )
        self.env = environment_for(actuator, udid)
        self.driver: Any = self.env.start(
            self.eff,
            resolve_preconditions(self.eff),
            extra_env={"SHOWCASE_UITEST": "1", "SHOWCASE_CYCLE": screen},
        )
        self.screen = screen
        self.wait_for("cycle.title")

    def wait_for(self, identifier: str) -> None:
        deadline = time.monotonic() + 30
        while not any(e["identifier"] == identifier for e in self.driver.query()):
            assert time.monotonic() < deadline, identifier

    def start_motion(self) -> None:
        """Restart the progress bar; the other screens move from launch."""
        if self.screen == "progress":
            self.driver.tap({"id": "cycle.start"})

    def close(self) -> None:
        self.env.teardown(self.driver, self.eff)


class Paced:
    """The driver with its tree reads spaced at least `PACE_S` apart."""

    def __init__(self, driver: Any) -> None:
        self.driver = driver
        self.read_at = 0.0

    def query(self) -> list[base.Element]:
        time.sleep(max(0.0, self.read_at + PACE_S - time.monotonic()))
        self.read_at = time.monotonic()
        return self.driver.query()


def settled(driver: Any, cycle: CycleSettle) -> dict[str, Any]:
    trace, begun = WaitTrace(), time.monotonic()
    _wait(
        driver,
        Wait.model_validate({"until": "settled", "timeout": 15}),
        RealClock(),
        trace=trace,
        cycle_settle=cycle,
    )
    return {
        "seconds": round(time.monotonic() - begun, 2),
        "closedBy": trace.closed_by,
        "states": trace.cycle_states,
    }


def series(read: Callable[[], Any], pause: float) -> list[tuple[float, Any]]:
    start = time.monotonic()
    samples = []
    while time.monotonic() - start < SPAN_S:
        value = read()
        samples.append((time.monotonic() - start, value))
        time.sleep(pause)
    return samples


def measure(app: App) -> dict[str, Any]:
    params = RenderSettle()

    def same_grid(a: base.RenderGrid, b: base.RenderGrid) -> bool:
        return base.changed_area(a, b, params.tolerance).fraction < params.onset_area

    found: dict[str, Any] = {"grids": {}, "trees": {}, "waits": {}}
    for pause in PAUSES_S:
        app.start_motion()
        grids = series(lambda: app.driver.render_grid(params.cell_size), pause)
        found["grids"][f"pause{pause:g}"] = states(grids, same_grid)
        app.start_motion()
        trees = series(app.driver.query, pause)
        found["trees"][f"pause{pause:g}"] = states(trees, lambda a, b: a == b)
    for enabled in (False, True):
        cycle = CycleSettle(enabled=enabled)
        label = "on" if enabled else "off"
        app.start_motion()
        trace, begun = WaitTrace(), time.monotonic()
        ok, reason = wait_render_settled(
            app.driver, params, 15, RealClock(), trace=trace, cycle=cycle
        )
        found["waits"][f"renderSettled-{label}"] = {
            "ok": ok,
            "seconds": round(time.monotonic() - begun, 2),
            "reason": reason,
            "closedBy": trace.closed_by,
            "states": trace.cycle_states,
            "overflows": trace.cycle_overflows,
        }
        app.start_motion()
        found["waits"][f"settled-{label}"] = settled(app.driver, cycle)
        app.start_motion()
        found["waits"][f"settled-paced-{label}"] = settled(Paced(app.driver), cycle)
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", choices=sorted(TARGETS), required=True)
    parser.add_argument("--udid", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--screens", nargs="+", default=list(SCREENS))
    args = parser.parse_args()
    out = args.out / f"{args.platform}.json"
    results = json.loads(out.read_text()) if out.exists() else {}
    for screen in args.screens:
        app = App(args.platform, args.udid, screen)
        try:
            results[screen] = measure(app)
        finally:
            app.close()
        out.write_text(json.dumps(results, indent=2) + "\n")
        print(screen, json.dumps(results[screen]), flush=True)


if __name__ == "__main__":
    main()
