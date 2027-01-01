"""The shared step-tree walk: every nesting step field is in the table, and the helpers over it."""

from __future__ import annotations

from typing import get_args

from bajutsu.common.scenario import Step
from bajutsu.common.scenario.step_walk import (
    STEP_CONTAINERS,
    iter_steps,
    map_bodies,
    step_bodies,
)

_TAP = {"tap": {"id": "a.b"}}
_EXISTS = {"exists": {"id": "a.b"}}


def _step_fields(annotation: object) -> bool:
    return annotation == list[Step] or any(_step_fields(a) for a in get_args(annotation))


def test_the_table_lists_every_field_that_nests_steps() -> None:
    # A new container step fails here until it joins `STEP_CONTAINERS`, which every walk reads.
    expected: set[tuple[str, ...]] = set()
    for name, field in Step.model_fields.items():
        if _step_fields(field.annotation):
            expected.add((name,))
            continue
        for model in (field.annotation, *get_args(field.annotation)):
            expected |= {
                (name, inner)
                for inner, info in getattr(model, "model_fields", {}).items()
                if _step_fields(info.annotation)
            }
    assert {container.attrs for container in STEP_CONTAINERS} == expected


def _tree() -> list[Step]:
    web = {"web": {"within": {"id": "a.webview"}, "steps": [_TAP]}}
    return [Step.model_validate({"if": {"condition": _EXISTS, "then": [web], "else": [_TAP]}})]


def test_iter_steps_names_each_container_depth_first() -> None:
    assert [name for name, _ in iter_steps(_tree())] == ["", "if > then", "web", "if > else"]


def test_iter_steps_skips_everything_under_a_skipped_kind() -> None:
    assert [name for name, _ in iter_steps(_tree(), skip={"flow"})] == [""]


def test_map_bodies_replaces_both_branches_of_one_holder() -> None:
    step = _tree()[0]
    updated = step.model_copy(update=map_bodies(step, lambda _, body: body * 2))
    assert [(c.name, len(body)) for c, body in step_bodies(updated)] == [
        ("if > then", 2),
        ("if > else", 2),
    ]
    assert step.if_ is not None and len(step.if_.then) == 1


def test_map_bodies_replaces_a_bare_steps_list() -> None:
    block = Step.model_validate({"target": "app", "steps": [_TAP]})
    updated = block.model_copy(update=map_bodies(block, lambda _, body: body * 2))
    assert updated.steps is not None and len(updated.steps) == 2


def test_only_the_web_body_runs_on_a_dom_context() -> None:
    assert [c.name for c in STEP_CONTAINERS if c.dom] == ["web"]
