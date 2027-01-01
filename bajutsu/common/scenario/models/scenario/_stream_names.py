"""Reject two steps that can save events under one `saveEvents` name, when the scenario loads (BE-0540).

A second write to a name fails the step at run time, since an overwrite would drop evidence without
notice; this check moves the cases a reader can see in the file to load time. Run from `Scenario`'s
own `model_validator`, and again wherever a scenario's steps are rebuilt without re-validation
(component expansion, the config's lifecycle phases), for the reason `_open_urls.py` gives.

Only a name with no `${...}` is compared: an interpolated name can differ per iteration, so the
runner checks it once substituted. A pair split between the `then` and `else` of one `if` step is
exempt, since a run takes only one branch.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING

from bajutsu.common.scenario.step_walk import step_bodies

from ._functions import _scenario_step_phases

if TYPE_CHECKING:
    from bajutsu.common.scenario.models.steps import Step

    from .scenario import Scenario

# The branches taken on the way to a step: each enclosing `if` step, by identity, and which body.
_Path = tuple[tuple[int, str], ...]


def _saves(steps: list[Step], path: _Path) -> Iterator[tuple[str, _Path]]:
    for step in steps:
        http = step.http
        if http is not None and http.save_events is not None and "${" not in http.save_events:
            yield http.save_events, path
        for container, body in step_bodies(step):
            inner = (*path, (id(step), container.name)) if container.exclusive else path
            yield from _saves(body, inner)


def _exclusive(a: _Path, b: _Path) -> bool:
    """Whether two paths took different branches of one `if`, so no run reaches both."""
    taken = dict(a)
    return any(key in taken and taken[key] != branch for key, branch in b)


def _check_stream_names(scenario: Scenario) -> None:
    """Raise when two statically visible steps of *scenario* can save under one name."""
    seen: dict[str, list[_Path]] = {}
    for steps in _scenario_step_phases(scenario):
        for name, path in _saves(steps, ()):
            earlier = seen.setdefault(name, [])
            if any(not _exclusive(path, other) for other in earlier):
                raise ValueError(
                    f"http: two steps save events as {name!r}; the second write would fail at run "
                    "time, so give each a distinct name (a component applied twice can use "
                    "`${params.*}` in it)"
                )
            earlier.append(path)
