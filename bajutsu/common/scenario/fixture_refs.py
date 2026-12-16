"""Resolve and contain the fixture files a step sends (BE-0535).

An `http` step's `bodyFile` and its `multipart` file parts, and a `chooseFiles` step's `files`, name
a file by a ref relative to the file that holds the step. Every ref is checked when the scenario loads, before any run starts: a step at
run time knows no suite root, so a later check would have nothing to compare against. The resolved
path lives in a private attribute the serialized step excludes, so the run's `scenario.yaml`, the
report, and the scenario fingerprint carry the authored ref alone; this module also copies that
attribute across the dump-and-rebuild a substitution or a data row makes.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from bajutsu.common.scenario.load_expanded import contained_ref
from bajutsu.common.scenario.models import Interrupt, Scenario, Step
from bajutsu.common.scenario.step_walk import STEP_CONTAINERS


def _children(step: Step) -> Iterator[list[Step]]:
    """Each body *step* nests, in `STEP_CONTAINERS` order."""
    for attrs, _ in STEP_CONTAINERS:
        nested: Any = step
        for attr in attrs:
            nested = getattr(nested, attr, None)
        if nested:
            yield nested


def numbered_screen_interrupts(scenario: Scenario) -> Iterator[tuple[int, Interrupt]]:
    """Each screen interrupt with its 1-origin position in the authored `interrupts` list.

    `Scenario.screens` drops `systemAlert` / `tipKit` entries, so counting it would number a screen
    entry by its place among screens, not where the author wrote it.
    """
    for n, entry in enumerate(scenario.interrupts, start=1):
        if isinstance(entry, Interrupt):
            yield n, entry


def labelled_step_lists(scenario: Scenario) -> Iterator[tuple[str, list[Step]]]:
    """Every top-level step list of *scenario* with the phase that owns it.

    The single enumeration of phases, so a new lifecycle phase is added here once.
    """
    yield "setup", scenario.setup
    yield "steps", scenario.steps
    for n, rule in enumerate(scenario.cleanup, start=1):
        yield f"cleanup[{n}]", rule.steps
    for n, entry in numbered_screen_interrupts(scenario):
        yield f"interrupts[{n}]", entry.steps


def scenario_step_lists(scenario: Scenario) -> Iterator[list[Step]]:
    """Every top-level step list of *scenario*: `setup`, `steps`, each `cleanup` rule, `interrupts`."""
    for _, steps in labelled_step_lists(scenario):
        yield steps


def _check_ref(ref: str, *, root: Path, base: Path) -> Path:
    """The contained, readable real path of fixture *ref*.

    Raises:
        ValueError: The ref holds a `${...}` token, leaves *root*, or names no readable file. The
            message names the authored ref alone, never a resolved path.
    """
    if "${" in ref:
        raise ValueError(
            f"fixture {ref!r} holds a ${{...}} token; only ${{params.*}} and ${{row.*}} substitute "
            "before a fixture resolves"
        )
    path = contained_ref(root, base, ref)
    if not path.is_file() or not os.access(path, os.R_OK):
        raise ValueError(f"fixture {ref!r} does not name a readable file")
    return path


def _resolve_websocket(step: Step, *, root: Path, base: Path) -> None:
    for i, entry in enumerate(step.websocket.send or [] if step.websocket else []):
        if entry.file is None:
            continue
        try:
            entry.set_resolved(_check_ref(entry.file, root=root, base=base))
        except ValueError as e:
            raise ValueError(f"websocket: send entry {i + 1}: {e}") from None


def _resolve_step(step: Step, *, root: Path, base: Path) -> None:
    if step.choose_files is not None:
        choose = step.choose_files
        resolved: list[Path] = []
        for ref in choose.files:
            try:
                resolved.append(_check_ref(ref, root=root, base=base))
            except ValueError as e:
                raise ValueError(f"chooseFiles: {e}") from None
        choose.set_resolved(resolved)
    _resolve_websocket(step, root=root, base=base)
    http = step.http
    if http is None:
        return
    where = "http"
    if http.body_file is not None:
        try:
            http.set_resolved_body_file(_check_ref(http.body_file, root=root, base=base))
        except ValueError as e:
            raise ValueError(f"{where}: bodyFile: {e}") from None
    for part in http.multipart or []:
        if part.file is None:
            continue
        try:
            part.set_resolved(_check_ref(part.file, root=root, base=base))
        except ValueError as e:
            raise ValueError(f"{where}: multipart part {part.name!r}: {e}") from None


def resolve_step_fixtures(steps: list[Step], *, root: Path, base: Path) -> None:
    """Resolve every fixture ref in *steps* and the bodies they nest, in place.

    A step carrying its own fixture base (a `hooks.use` component file's directory) resolves against
    that, and so does every step nested in it.

    Args:
        steps: The step list to walk.
        root: The directory every fixture must stay within.
        base: The directory a ref resolves against when no step overrides it.

    Raises:
        ValueError: A ref holds a `${...}` token, leaves *root*, or names no readable file.
    """
    for step in steps:
        own = step.fixture_base or base
        _resolve_step(step, root=root, base=own)
        for body in _children(step):
            resolve_step_fixtures(body, root=root, base=own)


def resolve_scenario_fixtures(scenarios: Iterable[Scenario], *, root: Path, base: Path) -> None:
    """Resolve every fixture ref in each of *scenarios*' step lists, nested bodies included.

    Runs after components and data rows expand, so a `${params.*}` or `${row.*}` token has already
    substituted.

    Raises:
        ValueError: As `resolve_step_fixtures`, prefixed with the scenario's name.
    """
    for s in scenarios:
        try:
            for steps in scenario_step_lists(s):
                resolve_step_fixtures(steps, root=root, base=base)
        except ValueError as e:
            raise ValueError(f"scenario {s.name!r}: {e}") from None


def copy_fixture_state(source: Step, target: Step) -> None:
    """Copy *source*'s fixture base and resolved paths onto *target*, at every depth.

    *target* is *source* rebuilt from its dump (a substitution or a data row), so the two have the
    same shape and walk in step; a pair that differs anywhere is left as it is.
    """
    target.set_fixture_base(source.fixture_base)
    if source.choose_files is not None and target.choose_files is not None:
        target.choose_files.set_resolved(source.choose_files.resolved_files)
    if source.websocket is not None and target.websocket is not None:
        for ws_src, ws_dst in zip(
            source.websocket.send or [], target.websocket.send or [], strict=False
        ):
            if (path := ws_src.resolved_file) is not None:
                ws_dst.set_resolved(path)
    if source.http is not None and target.http is not None:
        if (path := source.http.resolved_body_file) is not None:
            target.http.set_resolved_body_file(path)
        for src, dst in zip(source.http.multipart or [], target.http.multipart or [], strict=False):
            if (path := src.resolved_file) is not None:
                dst.set_resolved(path)
    for src_body, dst_body in zip(_children(source), _children(target), strict=False):
        copy_step_lists(src_body, dst_body)


def copy_step_lists(source: list[Step], target: list[Step]) -> None:
    """`copy_fixture_state` for each pair of two step lists of the same shape."""
    for src, dst in zip(source, target, strict=False):
        copy_fixture_state(src, dst)


def copy_scenario_fixture_state(source: Scenario, target: Scenario) -> None:
    """`copy_fixture_state` for every step list of *target*, a rebuild of *source*."""
    for src, dst in zip(scenario_step_lists(source), scenario_step_lists(target), strict=False):
        copy_step_lists(src, dst)


def _walk(steps: list[Step]) -> Iterator[Step]:
    for step in steps:
        yield step
        for body in _children(step):
            yield from _walk(body)


def fixture_digests(scenarios: Iterable[Scenario]) -> list[tuple[str, str]]:
    """Each fixture the scenarios send, as (authored ref, `sha256:` digest), in step order.

    The digest is what lets the scenario fingerprint start a new history when a fixture's bytes
    change, while the authored ref keeps it stable across checkouts. A fixture that no longer reads
    is recorded as unreadable rather than failing the run's metadata.
    """
    out: list[tuple[str, str]] = []
    for s in scenarios:
        for steps in scenario_step_lists(s):
            for step in _walk(steps):
                if step.choose_files is not None:
                    choose = step.choose_files
                    resolved = choose.resolved_files
                    for i, ref in enumerate(choose.files):
                        out.append((ref, _digest(resolved[i] if i < len(resolved) else None)))
                if step.websocket is not None:
                    out.extend(
                        (e.file, _digest(e.resolved_file))
                        for e in step.websocket.send or []
                        if e.file is not None
                    )
                http = step.http
                if http is None:
                    continue
                paths = (
                    [(http.body_file, http.resolved_body_file)]
                    if http.body_file is not None
                    else [(p.file, p.resolved_file) for p in http.multipart or [] if p.file]
                )
                for ref, path in paths:
                    assert ref is not None
                    out.append((ref, _digest(path)))
    return out


def _digest(path: Path | None) -> str:
    if path is None:
        return "unresolved"
    try:
        return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return "unreadable"


def holds_fixture_ref(scenarios: Iterable[Scenario], *, steps_only: bool = False) -> str | None:
    """A description of the first step that sends a fixture file, or None when none does.

    Args:
        scenarios: The scenarios to scan.
        steps_only: Look at each scenario's `steps` alone, for a caller that replays nothing else.
    """
    for s in scenarios:
        for steps in [s.steps] if steps_only else scenario_step_lists(s):
            for step in _walk(steps):
                if step.websocket is not None and step.websocket.sends_files:
                    refs = ", ".join(repr(r) for r in step.websocket.fixture_refs())
                    return f"scenario {s.name!r}: a websocket step sends {refs}"
                if step.http is not None and step.http.sends_files:
                    refs = ", ".join(repr(r) for r in step.http.fixture_refs())
                    return (
                        f"scenario {s.name!r}: the http step {step.http.method} {step.http.url} "
                        f"sends {refs}"
                    )
                if step.choose_files is not None:
                    refs = ", ".join(repr(r) for r in step.choose_files.files)
                    return f"scenario {s.name!r}: the chooseFiles step hands {refs} to a file input"
    return None
