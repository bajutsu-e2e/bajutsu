"""Reject a `group` step nested where it can never expand.

`Scenario`'s own `model_validator` calls `_check_no_nested_group` once at load time, walking the
as-loaded step tree — the only place a directly-written nesting is visible, since a `use:` step's
own component body isn't resolved yet. A `group` that arrives at a nested position only through a
`use:` call (the component's steps aren't visible here) is instead caught at expansion time, by
`expand()`'s own checks in `bajutsu/common/scenario/expand.py` (`_check_group_position`) — the two
together cover every body a `group` cannot sit in (`if.then` / `if.else_` / `for_each.steps` /
`web.steps` / `app.steps`), plus a `group` written directly inside another `group.steps`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from bajutsu.common.scenario.step_walk import step_bodies

if TYPE_CHECKING:
    from bajutsu.common.scenario.models.steps import Step

    from .scenario import Scenario


def _walk_no_nested_group(steps: list[Step], container: str | None) -> None:
    for step in steps:
        if step.group is not None and container is not None:
            raise ValueError(f"group {step.group.name!r} must not nest inside {container}")
        # A conditional block is a top-level `setup` entry, so its steps are not inside anything.
        for body_of, body in step_bodies(step, skip={"block"}):
            _walk_no_nested_group(body, "a group" if body_of.kind == "group" else body_of.keys[0])


def _check_no_nested_group(scenario: Scenario) -> None:
    """Reject a `group` written directly inside another `group`, `if`, `forEach`, `web`, or `app`.

    Neither shape has a report fold to become: a `group` inside a body would tag steps the report
    renders as part of their enclosing control-flow step, and a nested one has no outer fold to
    split. `expand()` refuses the same shapes when a component carries them in (BE-0446).
    """
    _walk_no_nested_group(scenario.steps, None)
    _walk_no_nested_group(scenario.setup, None)
    for rule in scenario.cleanup:
        _walk_no_nested_group(rule.steps, None)
    for entry in scenario.screens:
        _walk_no_nested_group(entry.steps, None)
