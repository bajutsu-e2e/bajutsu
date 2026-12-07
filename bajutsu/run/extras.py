"""The optional packages a run's scenarios need, checked before the run does anything (BE-0533).

A missing extra surfaces as a lazy import error deep in the first step that needs it, after the
target's setup hooks have already changed the world. Checking up front turns that into one message
naming the install command, before any hook or scenario runs.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Iterable, Mapping

from bajutsu.common.config import Effective
from bajutsu.common.scenario import Scenario, Step
from bajutsu.common.scenario.fixture_refs import scenario_step_lists
from bajutsu.common.scenario.step_walk import nested_steps

WEBSOCKET_INSTALL = "pip install 'bajutsu[websocket]'"
# Both extras install the one `websockets` package, so either satisfies the check.
_WEBSOCKET_MODULE = "websockets"


def _hook_step_lists(effs: Iterable[Effective]) -> Iterable[list[Step]]:
    for eff in effs:
        defaults = eff.run_defaults
        yield defaults.setup
        for rule in defaults.cleanup:
            yield rule.steps
        for entry in defaults.interrupts:
            yield entry.steps


def uses_websocket(scenarios: Iterable[Scenario], effs: Mapping[str, Effective]) -> bool:
    """Whether any step the run can reach is a `websocket` step.

    Walks every place a step sits: a scenario's `setup`, `steps`, `cleanup` rules and interrupt
    handlers, and the same lists of each target's hooks, descending into every body a step nests
    (`if` branches, `forEach`, `web` / `app` blocks, `parallel`). A referenced component is already
    expanded into the scenario by the time the run starts.
    """
    lists = [lst for s in scenarios for lst in scenario_step_lists(s)]
    lists.extend(_hook_step_lists(effs.values()))
    return any(step.websocket is not None for steps in lists for step in nested_steps(steps))


def websocket_extra_missing() -> bool:
    """Whether the package the `websocket` step speaks through is not installed."""
    return importlib.util.find_spec(_WEBSOCKET_MODULE) is None


def websocket_problem(scenarios: Iterable[Scenario], effs: Mapping[str, Effective]) -> str | None:
    """The message to stop the run with, or None when no `websocket` step lacks its package."""
    if websocket_extra_missing() and uses_websocket(scenarios, effs):
        return (
            "a scenario uses the `websocket` step, but the websockets package is not installed; "
            f"install it with `{WEBSOCKET_INSTALL}`"
        )
    return None
