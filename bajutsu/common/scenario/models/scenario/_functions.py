"""Small helpers the scenario-level checks share: the phases that hold steps."""

from __future__ import annotations

from typing import TYPE_CHECKING

from bajutsu.common.scenario.models.steps.interrupt import screen_entries

if TYPE_CHECKING:
    from bajutsu.common.scenario.models.steps import Step

    from .scenario import Scenario


def _scenario_step_phases(scenario: Scenario) -> list[list[Step]]:
    """The top-level step lists of *scenario*: main steps, setup, each cleanup rule, each interrupt."""
    phases = [scenario.steps, scenario.setup]
    phases.extend(rule.steps for rule in scenario.cleanup)
    phases.extend(entry.steps for entry in screen_entries(scenario.interrupts))
    return phases
