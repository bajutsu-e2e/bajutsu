"""A step list that chains each outcome the moment the loop records it (BE-0581)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict

from bajutsu.common.drivers import tracing
from bajutsu.common.orchestrator.types import StepOutcome
from bajutsu.common.run_identity.step_chain import ScenarioChainEmitter


class _EmittingOutcomes(list[StepOutcome]):
    """The outcome list of one phase, which hands every appended outcome to a chain emitter.

    Every handler appends through the loop's one funnel (`_finish_outcome`, plus `_fail_unrouted`),
    so hooking the list covers a step kind added later with no wiring of its own. A list rebuilt
    from this one, as `dataclasses.asdict` does, carries no emitter and so emits nothing.
    """

    def __init__(
        self,
        items: Iterable[StepOutcome] = (),
        *,
        emitter: ScenarioChainEmitter | None = None,
        phase: str = "",
    ) -> None:
        super().__init__(items)
        self._emitter = emitter
        self._phase = phase

    def append(self, outcome: StepOutcome) -> None:
        super().append(outcome)
        if self._emitter is not None:
            item = asdict(outcome)
            # Dropped from the manifest too (`_scenario_dict`): raw bytes have no JSON form.
            item.pop("app_crash_artifacts", None)
            with tracing.traced_call("evidence", "step chain"):
                self._emitter.record(self._phase, item)
