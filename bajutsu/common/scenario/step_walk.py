"""The one walk over the step tree: which step fields nest further steps, and how to visit them.

A walk takes a container from `STEP_CONTAINERS` by its *kind*, never by naming a step field, so a
new container step is one new entry here (BE-0452).
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    # For annotations alone: the scenario model's own load-time checks import this walk.
    from bajutsu.common.scenario.models import Step

# What a walk may leave out:
# `flow`      runs its body under the wrapper's own target (`if` / `forEach` / `while`);
# `context`   switches the driver context (`web` / `app`), so its ids are not the target's own;
# `parallel`  holds `http` steps alone;
# `group`     is gone after component expansion;
# `block`     is a bare `steps` list (a target group, or a conditional `setup` block).
ContainerKind = Literal["flow", "context", "parallel", "group", "block"]


@dataclass(frozen=True)
class StepContainer:
    """One place a step nests further steps."""

    name: str
    kind: ContainerKind
    # The model attribute path, and the YAML key path for a rewrite of raw YAML (BE-0471).
    attrs: tuple[str, ...]
    keys: tuple[str, ...]
    # A run takes at most one of a step's exclusive bodies.
    exclusive: bool = False
    # The body runs on a DOM context, out of the native driver's reach.
    dom: bool = False


STEP_CONTAINERS: tuple[StepContainer, ...] = (
    StepContainer("steps", "block", ("steps",), ("steps",)),
    StepContainer("if > then", "flow", ("if_", "then"), ("if", "then"), exclusive=True),
    StepContainer("if > else", "flow", ("if_", "else_"), ("if", "else"), exclusive=True),
    StepContainer("forEach", "flow", ("for_each", "steps"), ("forEach", "steps")),
    StepContainer("while", "flow", ("while_", "steps"), ("while", "steps")),
    StepContainer("web", "context", ("web", "steps"), ("web", "steps"), dom=True),
    StepContainer("app", "context", ("app", "steps"), ("app", "steps")),
    StepContainer("parallel", "parallel", ("parallel", "steps"), ("parallel", "steps")),
    StepContainer("group", "group", ("group", "steps"), ("group", "steps")),
)


def step_bodies(
    step: Step, *, skip: Collection[ContainerKind] = ()
) -> Iterator[tuple[StepContainer, list[Step]]]:
    """Each body *step* holds, one level deep, for a walk that carries state down the tree.

    Args:
        step: The step whose bodies to read.
        skip: The kinds of container to leave out.
    """
    for container in STEP_CONTAINERS:
        if container.kind in skip:
            continue
        body: Any = step
        for attr in container.attrs:
            body = getattr(body, attr, None)
        if body is not None:
            yield container, body


def iter_steps(
    steps: list[Step], *, skip: Collection[ContainerKind] = ()
) -> Iterator[tuple[str, Step]]:
    """Every step of *steps* with the name of its container, depth first, parents before children.

    A step of *steps* itself has the name `""`. A skipped container hides everything inside it.
    """
    for step in steps:
        yield "", step
        for container, body in step_bodies(step, skip=skip):
            for name, nested in iter_steps(body, skip=skip):
                yield name or container.name, nested


def map_bodies(
    step: Step,
    fn: Callable[[StepContainer, list[Step]], list[Step]],
    *,
    skip: Collection[ContainerKind] = (),
) -> dict[str, object]:
    """The `model_copy` updates that replace each body of *step* with `fn(container, body)`.

    Empty when *step* holds no body of a wanted kind.
    """
    updates: dict[str, Any] = {}
    for container, body in step_bodies(step, skip=skip):
        new = fn(container, body)
        if len(container.attrs) == 1:
            updates[container.attrs[0]] = new
            continue
        owner, field = container.attrs
        holder = updates.get(owner, getattr(step, owner))
        updates[owner] = holder.model_copy(update={field: new})
    return updates


def nested_steps(steps: list[Step]) -> Iterator[Step]:
    """Every step of *steps*, each followed by the steps its bodies hold, except a `group`'s."""
    return (step for _, step in iter_steps(steps, skip={"group"}))


def body_steps(step: Step, *, group: bool, contexts: bool) -> Iterator[Step]:
    """The steps directly inside *step*'s bodies, one level deep, for a walk that recurses itself.

    Args:
        step: The step whose bodies to read.
        group: Also read a `group` body. Expansion removes it before `run`, so only a walk that
            sees unexpanded scenarios needs it.
        contexts: Also read a `web` / `app` body. A walk over native selectors stops at them, since
            a DOM or other-app id is not one of the target's own.
    """
    skip: set[ContainerKind] = set()
    if not group:
        skip.add("group")
    if not contexts:
        skip.add("context")
    for _, body in step_bodies(step, skip=skip):
        yield from body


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
