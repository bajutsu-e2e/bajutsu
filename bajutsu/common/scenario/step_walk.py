"""Walk a step list into every body a step nests, for checks that must see each step (BE-0452)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    # For annotations alone: the scenario model's own load-time checks import this walk.
    from bajutsu.common.scenario.models import Step

# Where a step nests further steps, as (model attribute path, YAML key path). `nested_steps` walks
# the models by the first and a template file's `use` rewrite (BE-0471) walks raw YAML by the second,
# so a container added here reaches both. A target group (BE-0437) is never flattened in a config, so
# its own `steps` count too.
STEP_CONTAINERS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("steps",), ("steps",)),
    (("if_", "then"), ("if", "then")),
    (("if_", "else_"), ("if", "else")),
    (("for_each", "steps"), ("forEach", "steps")),
    (("while_", "steps"), ("while", "steps")),
    (("web", "steps"), ("web", "steps")),
    (("app", "steps"), ("app", "steps")),
    (("parallel", "steps"), ("parallel", "steps")),
)


def nested_steps(steps: list[Step]) -> Iterator[Step]:
    """Every step of *steps*, each followed by the steps its bodies hold, depth first."""
    for step in steps:
        yield step
        for attrs, _ in STEP_CONTAINERS:
            nested: Any = step
            for attr in attrs:
                nested = getattr(nested, attr, None)
            yield from nested_steps(nested or [])


# The bodies that switch the driver context rather than control flow; a walk over native selectors
# stops at them, since a DOM or other-app id is not one of the target's own.
_CONTEXT_CONTAINERS = frozenset({"web", "app"})


def body_steps(step: Step, *, group: bool, contexts: bool) -> Iterator[Step]:
    """The steps directly inside *step*'s bodies, one level deep, for a walk that recurses itself.

    Reads `STEP_CONTAINERS`, so a per-step analysis walk names no container of its own and a new
    one reaches them all.

    Args:
        step: The step whose bodies to read.
        group: Also read a `group` body. Expansion removes it before `run`, so only a walk that
            sees unexpanded scenarios needs it.
        contexts: Also read a `web` / `app` body.
    """
    for attrs, _ in STEP_CONTAINERS:
        if attrs[0] in _CONTEXT_CONTAINERS and not contexts:
            continue
        nested: Any = step
        for attr in attrs:
            nested = getattr(nested, attr, None)
        yield from nested or []
    if group and step.group is not None:
        yield from step.group.steps


def reject_scenario_only(steps: list[Step], where: str, how: str = "") -> None:
    """Fail a step that has a meaning only inside one scenario's own steps.

    `group:` folds steps under a report heading of one scenario, and `setMocks` arms the control
    channel `run` sets up per scenario (BE-0365 unit 4); neither has a meaning for steps that wrap
    many scenarios, so both fail at load rather than reach the step loop unarmed.

    Raises:
        ValueError: A step of *steps* is a group or sets mocks.
    """
    if any(s.group is not None or s.report_group is not None for s in steps):
        raise ValueError(
            f"{where} cannot use a group (`group`){how}: a group belongs to one scenario's report"
        )
    if any(s.set_mocks is not None for s in steps):
        raise ValueError(
            f"{where} cannot use setMocks{how}: a stub table belongs to one scenario, so "
            "replace it from that scenario's own steps"
        )
