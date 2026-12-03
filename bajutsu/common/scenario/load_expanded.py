"""The device-free scenario loader: parse a file and expand its components + data rows.

Lives in the scenario package (not a frontend module) so every device-free reader can share it
without pulling a frontend's stack: the CLI's `trace --explain` / `audit` / `coverage` and the serve
Web UI's coverage view (BE-0146) both load a suite the same way. `run` keeps its own setup-prefixing
loader.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import yaml

from bajutsu.common.scenario.component_file import (
    NO_CONFIG,
    ConfigDir,
    component_ref,
    load_component_file,
)
from bajutsu.common.scenario.expand import ScopedResolve, expand_components, expand_data, read_csv
from bajutsu.common.scenario.load import load_scenario_file
from bajutsu.common.scenario.models import Component, Scenario
from bajutsu.common.scenario.models.scenario.component import is_component_file_ref


def contained_ref(root: Path, base: Path, ref: str) -> Path:
    """Resolve a scenario ref (`base / ref`) and require its real path to stay within `root`.

    The containment choke point for a scenario's data and seed-photo refs, and a config's template
    files (BE-0174); a component ref goes through `component_ref` instead (BE-0549). Every
    device-free resolver routes ref resolution through here, so a scenario cannot make the loader
    read a file outside its suite. `resolve` follows symlinks, so an out-of-root link is caught the
    same as a `..` chain or an absolute path — the three ways a ref leaves the tree. On rejection the
    error names only the offending ref, never the target's contents, so the check happens *before*
    the read and closes the leak as well as the read.

    Args:
        root: The suite root the ref must stay within (the scenarios dir the load started from).
        base: The directory refs resolve against (the referring scenario file's directory).
        ref: The `dataFile`, seed photo, or template reference to resolve.

    Returns:
        The resolved real path, ready to read.

    Raises:
        ValueError: The ref is absolute, escapes the root via `..`, or symlinks outside it.
    """
    target = (base / ref).resolve()
    if not target.is_relative_to(root.resolve()):
        raise ValueError(f"reference {ref!r} resolves outside the suite root")
    return target


def parse_yaml_named[T](file: Path, parse: Callable[[str], T]) -> T:
    """Read and *parse* a YAML file, re-raising a syntax error as a `ValueError` naming *file*.

    A `yaml.YAMLError` is not a `ValueError` subclass, so a caller's `except (OSError, ValueError)`
    would leak it as a traceback. Normalizing per file — so a malformed referenced component is
    attributed to the component, not the top-level scenario — and collapsing PyYAML's multi-line
    text keeps the one-line error clean and actionable (BE-0150). An `OSError` (unreadable file) is
    left to propagate unchanged.
    """
    try:
        return parse(file.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise ValueError(f"invalid YAML in {file}: {' '.join(str(e).split())}") from e


class ComponentResolver(ScopedResolve):
    """Resolve a `use: { component: <ref> }` ref by the ref's own shape (BE-0422).

    Binding a file's own `components:` map, the config directory, and the directory refs resolve
    against into one object is what lets the deterministic `run` gate and the device-free readers
    expand the same scenario file identically — the two built separate resolvers before, and had
    already drifted on how a malformed component file reported (BE-0150).
    """

    def __init__(
        self,
        components: dict[str, Component],
        *,
        config_dir: ConfigDir,
        base: Path,
        source: Path | None,
        files: dict[Path, Component] | None = None,
    ) -> None:
        """Bind the resolver to one file's scope.

        The paths are keyword-only: they are interchangeable to the type checker, so a transposed
        `config_dir` and `base` would otherwise pass every check and quietly move the containment
        boundary.

        Args:
            components: The `components:` map a bare name resolves against.
            config_dir: The directory a component file must stay inside (BE-0549).
            base: The directory a path ref resolves against.
            source: The scenario file whose `components:` map this is, named in the error when a
                bare name misses. None marks a component file's scope, which declares no map at
                all — a different mistake, and reported as one.
            files: The component files already read, shared across the scopes of one expansion.

        Raises:
            ValueError: `source` is None alongside a non-empty map. A component-file scope exists
                precisely to hold no names, so accepting one would silently reopen the leak the
                scope swap closes.
        """
        if source is None and components:
            raise ValueError("a component-file scope declares no `components:` of its own")
        self._components = components
        self._config_dir = config_dir
        self._base = base
        self._source = source
        # Keyed on the real path, since two files can each say `./inner.yaml` and mean two files.
        self._files: dict[Path, Component] = {} if files is None else files

    def __call__(self, ref: str) -> Component:
        """The component *ref* names, a file read once per expansion.

        Raises:
            OSError: A path ref names a file that cannot be read.
            ValueError: A bare name no bound `components:` entry defines, or a path ref that
                `component_ref` refuses or `load_component_file` cannot read as a component.
        """
        if is_component_file_ref(ref):
            path = self._path(ref)
            if path not in self._files:
                self._files[path] = load_component_file(path, Component)
            return self._files[path]
        component = self._components.get(ref)
        if component is None:
            raise ValueError(f"component {ref!r} is not defined: {self._undefined_hint()}")
        return component

    def _path(self, ref: str) -> Path:
        return component_ref(self._config_dir, self._base, ref)

    def _undefined_hint(self) -> str:
        """Why a bare name missed here, which differs between a scenario file and a component file."""
        if self._source is None:
            return (
                "a component file declares no `components:` of its own, so only a ref holding a "
                "'/' or ending in .yaml / .yml resolves inside one"
            )
        return (
            f"no such entry in the `components:` of {self._source} (a ref holding a '/' or "
            "ending in .yaml / .yml resolves as a file instead)"
        )

    def key_for(self, ref: str) -> str:
        """What tells *ref*'s component apart in the cycle check: a file's real path, else *ref*."""
        return str(self._path(ref)) if is_component_file_ref(ref) else ref

    def scope_for(self, ref: str) -> ComponentResolver:
        """The resolver *ref*'s own steps expand under.

        A path ref moves to a scope that resolves beside that file and holds no names: a component
        file is a bare `params` + `steps` mapping and declares no `components:`. A bare name keeps
        this scope.
        """
        if not is_component_file_ref(ref):
            return self
        return ComponentResolver(
            {},
            config_dir=self._config_dir,
            base=self._path(ref).parent,
            source=None,
            files=self._files,
        )


def load_expanded_scenarios(
    path: Path,
    root: Path | None = None,
    *,
    config_dir: ConfigDir = NO_CONFIG,
    text: str | None = None,
) -> list[Scenario]:
    """Load a scenario file and expand its components + data rows, resolving refs relative to the file.

    Args:
        path: The scenario file to load.
        root: The suite root every data ref and seed photo must stay within (BE-0174). Defaults to
            the scenario file's own directory, so a single-file load confines them to it; a suite
            loader passes the shared scenarios dir instead.
        config_dir: The directory every component file ref must stay within (BE-0549). Without one,
            no component file ref loads.
        text: The file's content when the caller already holds it, such as the serve editor's
            unsaved buffer; *path* then only places its refs and names its stem.

    Raises:
        OSError: The scenario file or a referenced component / CSV cannot be read.
        ValueError: The content is invalid, the YAML does not parse — `parse_yaml_named`
            normalizes a `yaml.YAMLError` into a `ValueError` naming the offending file (the scenario
            or a referenced component), so its callers' `except (OSError, ValueError)` guard a
            malformed file as cleanly as a structurally-invalid one (BE-0150) — a ref resolves
            outside its boundary (`contained_ref`, `component_ref`), or a bare `use` ref names no
            entry in this file's own `components:` (`ComponentResolver`).
    """
    base = path.parent
    root = base if root is None else root
    if text is None:
        scenario_file = parse_yaml_named(path, load_scenario_file)
    else:
        try:
            scenario_file = load_scenario_file(text)
        except yaml.YAMLError as e:
            raise ValueError(f"invalid YAML in {path}: {' '.join(str(e).split())}") from e
    scenarios = scenario_file.scenarios
    # Imported here: the expander reads its component files through this module's helpers.
    from bajutsu.common.scenario.hook_components import expand_scenario_hook_uses

    expand_scenario_hook_uses(scenarios, config_dir=config_dir, base=base)
    expand_components(
        scenarios,
        ComponentResolver(scenario_file.components, config_dir=config_dir, base=base, source=path),
    )
    expanded = expand_data(
        scenarios,
        lambda ref: read_csv(contained_ref(root, base, ref).read_text(encoding="utf-8")),
    )
    for s in expanded:
        s.set_source_stem(path.stem)
        s.set_source_path(path)
        s.preconditions.resolve_seed_photos(lambda ref: str(contained_ref(root, base, ref)))
    # Imported here: the resolver reads refs through this module's `contained_ref`.
    from bajutsu.common.scenario.fixture_refs import resolve_scenario_fixtures

    resolve_scenario_fixtures(expanded, root=root, base=base)
    return expanded


def load_scenarios_dir(scenarios_dir: Path, *, config_dir: ConfigDir) -> list[Scenario]:
    """Every expanded scenario in *scenarios_dir*'s ``*.yaml`` files, sorted by filename.

    The device-free suite loader shared by `coverage` on the CLI and in the serve Web UI, so both read
    a target's suite identically. The scenarios dir is the containment root for each file's data
    refs and seed photos (BE-0174); *config_dir* bounds its component refs (BE-0549).

    Raises:
        OSError, ValueError: as `load_expanded_scenarios` — an unreadable or invalid file, or a ref
            that escapes the suite root.
    """
    return [
        s
        for f in sorted(scenarios_dir.glob("*.yaml"))
        for s in load_expanded_scenarios(f, root=scenarios_dir, config_dir=config_dir)
    ]
